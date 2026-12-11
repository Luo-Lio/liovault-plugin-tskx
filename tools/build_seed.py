"""从本机 TSKX 资源库构建可随插件发布的目录快照。"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from pathlib import Path
from typing import Any, Mapping

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
from workspace_paths import main_root  # noqa: E402

MAIN_ROOT = main_root(REPO_ROOT)
sys.path.insert(0, str(MAIN_ROOT))

from tools import seed_pack  # noqa: E402
from tskx.story_assets import merge_asset_refs, program_asset_refs  # noqa: E402
from tskx.view_index import build_docs  # noqa: E402

GAME = "tskx"
PLACEHOLDER_TITLES = {"待补全", "未下载", "标题待补全"}
ICON_PRIORITIES = ("/Thumb_005/L/", "/Thumb_003/", "/Thumb_004/a/", "/Thumb_001/")


class BuildSeedError(ValueError):
    """快照输入缺失或结构不符合预期。"""


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise BuildSeedError(f"无法读取 JSON {path}: {exc}") from None


def _json_bytes(document: Any) -> bytes:
    return json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _active_game(manifest: Mapping[str, Any]) -> Mapping[str, Any]:
    games = manifest.get("games")
    if not isinstance(games, list):
        raise BuildSeedError("manifest.games 必须是数组")
    matches = [row for row in games if isinstance(row, Mapping) and row.get("id") == GAME]
    if len(matches) != 1:
        raise BuildSeedError("manifest 中必须恰有一个 tskx 激活代际")
    return matches[0]


def _select_icons(index: Mapping[str, Any], units: list[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    by_unit: dict[str, list[tuple[int, Mapping[str, Any]]]] = {}
    for entry in index.get("entries", []):
        if not isinstance(entry, Mapping) or entry.get("kind") != "icon":
            continue
        key = entry.get("key")
        if not isinstance(key, str):
            continue
        filename = key.rsplit("/", 1)[-1]
        match = re.fullmatch(r"chara_(\d+)_2_1\.png", filename)
        if not match:
            continue
        priority = next((i for i, token in enumerate(ICON_PRIORITIES) if token in key), None)
        if priority is not None:
            by_unit.setdefault(match.group(1), []).append((priority, entry))

    selected: dict[str, Mapping[str, Any]] = {}
    for unit in units:
        unit_id = str(unit.get("unitId") or "")
        candidates = by_unit.get(unit_id, [])
        if not candidates:
            raise BuildSeedError(f"单位 {unit_id} 缺少 chara_{unit_id}_2_1.png 头像")
        selected[unit_id] = min(candidates, key=lambda item: item[0])[1]
    return selected


def _chapter_asset(row: Mapping[str, Any]) -> str:
    value = row.get("chapterAsset")
    return str(value) if value is not None else ""


def _mark_chapter(row: dict[str, Any], library_only: set[str]) -> bool:
    asset = _chapter_asset(row)
    if asset in library_only:
        return False
    row["playable"] = False
    row.setdefault("completionStatus", "download-pending")
    episodes = row.get("episodes")
    if isinstance(episodes, list):
        row["episodes"] = [
            episode for episode in episodes
            if isinstance(episode, dict) and _mark_episode(episode, library_only)
        ]
        row["episodeCount"] = len(row["episodes"])
    return True


def _mark_episode(episode: dict[str, Any], library_only: set[str]) -> bool:
    if _chapter_asset(episode) in library_only:
        return False
    episode["playable"] = False
    return True


def transform_story(
    document: Mapping[str, Any], official_chapters: set[str] | None = None
) -> dict[str, Any]:
    """移除本地专有章节，并将所有保留目录状态标记为待下载。

    离线导入会把「目录里有、三份主表没登记」的章节记进 ``libraryOnly``。其中
    一部分其实是官方目录新增的章节，只是本地主表落后；这类章节必须留下，否则
    新剧情永远不会出现在总览。调用方传入官方目录的章节集合后，只删除不在该
    集合里的 ``libraryOnly`` 章节。
    """
    story = copy.deepcopy(dict(document))
    official = {
        str(value) for value in (official_chapters or ()) if isinstance(value, str)
    }
    raw_only = story.get("libraryOnly")
    library_only = (
        {str(value) for value in raw_only if isinstance(value, str)}
        if isinstance(raw_only, list) else set()
    )
    library_only -= official

    chapters = story.get("chapters")
    if isinstance(chapters, list):
        story["chapters"] = [
            chapter for chapter in chapters
            if isinstance(chapter, dict) and _mark_chapter(chapter, library_only)
        ]
    main = story.get("main")
    if isinstance(main, dict) and isinstance(main.get("parts"), list):
        parts = []
        for part in main["parts"]:
            if not isinstance(part, dict):
                continue
            part_chapters = part.get("chapters")
            if isinstance(part_chapters, list):
                part["chapters"] = [
                    chapter for chapter in part_chapters
                    if isinstance(chapter, dict) and _mark_chapter(chapter, library_only)
                ]
            if part.get("chapters"):
                parts.append(part)
        main["parts"] = parts
    for parent_name, collection_name in (("event", "events"), ("chara", "characters")):
        parent = story.get(parent_name)
        if not isinstance(parent, dict) or not isinstance(parent.get(collection_name), list):
            continue
        kept = []
        for row in parent[collection_name]:
            if not isinstance(row, dict):
                continue
            episodes = row.get("episodes")
            if isinstance(episodes, list):
                row["episodes"] = [
                    episode for episode in episodes
                    if isinstance(episode, dict) and _mark_episode(episode, library_only)
                ]
                row["episodeCount"] = len(row["episodes"])
                if not row["episodes"]:
                    continue
            elif _chapter_asset(row) in library_only:
                continue
            row["playable"] = False
            row.setdefault("completionStatus", "download-pending")
            kept.append(row)
        parent[collection_name] = kept
    episodes = story.get("episodes")
    if isinstance(episodes, list):
        story["episodes"] = [
            episode for episode in episodes
            if isinstance(episode, dict) and _mark_episode(episode, library_only)
        ]
    # 官方目录新增、但三份主表没有部/章归属的主线章节只存在于扁平
    # ``chapters``。页面主线视图只读 ``main.parts``，这里补一个「其他章节」
    # 组把它们显示出来；运行期重建也会按同样的空部号归组。
    if isinstance(story.get("chapters"), list):
        main = story.get("main")
        if isinstance(main, dict) and isinstance(main.get("parts"), list):
            covered = {
                _chapter_asset(chapter)
                for part in main["parts"] if isinstance(part, dict)
                for chapter in (part.get("chapters") or []) if isinstance(chapter, dict)
            }
            extra_main = [
                chapter for chapter in story["chapters"]
                if isinstance(chapter, dict)
                and chapter.get("area") == "main"
                and _chapter_asset(chapter)
                and _chapter_asset(chapter) not in covered
                and _chapter_asset(chapter) in official
            ]
            if extra_main:
                main["parts"].append({
                    "partNumber": None,
                    "chapters": extra_main,
                })
    story["libraryOnly"] = []

    counts = story.setdefault("counts", {})
    if not isinstance(counts, dict):
        counts = {}
        story["counts"] = counts
    counts["chapters"] = len(story.get("chapters", []))
    counts["episodes"] = len(story.get("episodes", []))
    counts["playableChapters"] = 0
    counts["playableEpisodes"] = 0
    counts["libraryOnlyChapters"] = 0
    return story


def _ensure_chara_defaults(chapter: dict[str, Any]) -> None:
    """角色剧情章补回 cutin / st_<单位号> 默认组，不覆盖剧本引用的静帧。"""
    if chapter.get("area") != "chara":
        return
    asset = str(chapter.get("chapterAsset") or chapter.get("characterId") or "")
    if not asset:
        return
    assets = chapter.get("assets")
    if not isinstance(assets, dict):
        assets = {}
        chapter["assets"] = assets
    for key, group in (("cutin", asset), ("still", f"st_{asset}")):
        values = assets.get(key) if isinstance(assets.get(key), list) else []
        merged = {str(name) for name in values if isinstance(name, str) and name}
        merged.add(group)
        assets[key] = sorted(merged)


def enrich_story_assets(story: dict[str, Any], story_root: Path) -> None:
    """按已编译的剧本程序补齐章节素材组，再同步到目录视图。

    资源库里的 ``derived/story.json`` 可能由旧版提取逻辑生成，只记 bg/se/ui/voice。
    seed 是首次安装的唯一目录来源，必须在这里重算；否则用户第一次下载章节仍会漏掉
    BGM、图鉴静帧与剧情立绘。``story_root`` 下的 ``<章节>.json`` 是编译产物，缺失时
    保留原 assets，不猜。
    """
    chapters = [row for row in story.get("chapters") or [] if isinstance(row, dict)]
    name_units: dict[str, str] = {}
    table_path = story_root.parent / "derived" / "chara-table.json"
    if table_path.is_file():
        try:
            table = json.loads(table_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            table = None
        rows = table.get("characters") if isinstance(table, Mapping) else None
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, Mapping):
                continue
            name = str(row.get("name") or "")
            unit = str(row.get("unit") or "")
            if name and unit:
                name_units[name] = unit
    assets_by_asset: dict[str, dict[str, Any]] = {}
    for chapter in chapters:
        asset = str(chapter.get("chapterAsset") or "")
        if not asset:
            continue
        program_path = story_root / f"{asset}.json"
        if program_path.is_file():
            try:
                program = json.loads(program_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, ValueError):
                program = None
            if isinstance(program, dict):
                chapter["assets"] = merge_asset_refs(
                    chapter.get("assets"),
                    program_asset_refs(program, name_units=name_units),
                )
        _ensure_chara_defaults(chapter)
        assets_by_asset[asset] = copy.deepcopy(chapter.get("assets") or {})

    def copy_assets(row: dict[str, Any]) -> None:
        asset = str(row.get("chapterAsset") or "")
        if asset in assets_by_asset:
            row["assets"] = copy.deepcopy(assets_by_asset[asset])

    for part in (story.get("main") or {}).get("parts") or []:
        if not isinstance(part, dict):
            continue
        for nested in part.get("chapters") or []:
            if isinstance(nested, dict):
                copy_assets(nested)
    for row in (story.get("event") or {}).get("events") or []:
        if not isinstance(row, dict):
            continue
        episode_assets: list[str] = []
        for candidate in [row.get("chapterAsset")] + [
            episode.get("chapterAsset") for episode in row.get("episodes") or []
            if isinstance(episode, dict)
        ]:
            asset = str(candidate or "")
            if asset and asset not in episode_assets:
                episode_assets.append(asset)
        if len(episode_assets) == 1:
            copy_assets(row)
            continue
        if not episode_assets:
            continue
        row["parts"] = [
            {"asset": asset, "assets": copy.deepcopy(assets_by_asset.get(asset, {}))}
            for asset in episode_assets
        ]
        merged: dict[str, Any] = {}
        for part in row["parts"]:
            for key, values in part["assets"].items():
                bucket = merged.setdefault(key, [])
                for name in values if isinstance(values, list) else []:
                    if name not in bucket:
                        bucket.append(name)
                bucket.sort()
        row["assets"] = merged
    for row in (story.get("chara") or {}).get("characters") or []:
        if isinstance(row, dict):
            copy_assets(row)


def transform_coverage(
    document: Mapping[str, Any], index: Mapping[str, Any], download: Mapping[str, Any],
) -> dict[str, Any]:
    """生成不含本机路径且反映快照缺少完整素材的观看层覆盖文档。"""
    source = index.get("source")
    if not isinstance(source, Mapping):
        raise BuildSeedError("索引 source 必须是对象")
    old_categories = document.get("categories")
    old_categories = old_categories if isinstance(old_categories, Mapping) else {}
    categories: dict[str, dict[str, Any]] = {}
    for name in ("chara", "voice", "cutin", "anim", "bookVoice"):
        original = old_categories.get(name)
        row = copy.deepcopy(dict(original)) if isinstance(original, Mapping) else {}
        entries = row.get("entries", 0)
        if not isinstance(entries, int) or isinstance(entries, bool) or entries < 0:
            entries = 0
        row.update({
            "units": row.get("units") if isinstance(row.get("units"), int) else 299,
            "unitsWithMissing": 299,
            "entries": entries,
            "present": 0,
            "complete": 0,
            "missing": entries,
            "missingBundles": 0,
        })
        categories[name] = row
    old_story = old_categories.get("story")
    story = copy.deepcopy(dict(old_story)) if isinstance(old_story, Mapping) else {}
    story["units"] = story.get("units") if isinstance(story.get("units"), int) else 299
    story["playable"] = 0
    story["episodes"] = 0
    categories["story"] = story
    return {
        "schema": 1,
        "game": GAME,
        "source": {
            "asset_version": source.get("asset_version", ""),
            "catalog_hash": source.get("catalog_hash", ""),
        },
        "library": {"entries": len(index.get("entries", [])), "complete": 0},
        "download": {
            "entries": len(download.get("entries", [])),
            "available": True,
        },
        "categories": categories,
    }


def build_seed(library_root: Path, download_index: Path, out: Path) -> dict[str, Any]:
    manifest = _read_json(library_root / "manifest.json")
    if not isinstance(manifest, Mapping):
        raise BuildSeedError("manifest 必须是对象")
    active = _active_game(manifest)
    generation = active.get("generation")
    index_relative = active.get("index")
    if not isinstance(generation, str) or not generation:
        raise BuildSeedError("manifest 中 tskx.generation 无效")
    expected_index = f"tskx/index/{generation}.json"
    if index_relative != expected_index:
        raise BuildSeedError(f"manifest index 应为 {expected_index!r}，收到 {index_relative!r}")

    game_root = library_root / "tskx"
    index = _read_json(game_root / "index" / f"{generation}.json")
    if not isinstance(index, Mapping) or index.get("game") != GAME or index.get("generation") != generation:
        raise BuildSeedError("manifest generation 与索引身份不一致")
    source = index.get("source")
    if not isinstance(source, Mapping) or not isinstance(source.get("asset_version"), str) or not isinstance(source.get("catalog_hash"), str):
        raise BuildSeedError("索引 source 缺少 asset_version/catalog_hash")
    book = _read_json(game_root / "derived" / "book.json")
    if not isinstance(book, Mapping) or not isinstance(book.get("source"), Mapping):
        raise BuildSeedError("book.json source 必须是对象")
    units = book.get("units")
    if not isinstance(units, list) or any(not isinstance(row, Mapping) or row.get("unitId") is None for row in units):
        raise BuildSeedError("book.json units 必须包含 unitId")
    story_doc = _read_json(game_root / "derived" / "story.json")
    coverage_doc = _read_json(game_root / "derived" / "coverage.json")
    availability = _read_json(game_root / "derived" / "view" / "availability.json")
    chara_table = game_root / "derived" / "chara-table.json"
    story_catalog = game_root / "story" / "catalog.json"
    if not story_catalog.is_file():
        raise BuildSeedError(f"缺少章节标题清单: {story_catalog}")
    catalog_doc = _read_json(story_catalog)
    if not isinstance(catalog_doc, Mapping) or not isinstance(catalog_doc.get("entries"), list):
        raise BuildSeedError("story/catalog.json entries 必须是数组")
    official_chapters = {
        str(row["chapter"])
        for row in catalog_doc["entries"]
        if isinstance(row, Mapping) and isinstance(row.get("chapter"), str)
    }
    native_entry = next(
        (
            entry
            for entry in index.get("entries", [])
            if isinstance(entry, Mapping)
            and entry.get("key") == "native-ui/tskx.json"
            and "native-ui" in (entry.get("tags") or [])
        ),
        None,
    )
    if native_entry is None:
        raise BuildSeedError("索引缺少 native-ui/tskx.json 条目")
    native_sources: dict[str, Path] = {}
    for item in native_entry.get("files") or []:
        if not isinstance(item, Mapping) or not isinstance(item.get("path"), str):
            continue
        relative = str(item["path"])
        if (
            not relative.startswith("native-ui/")
            or relative.startswith("/")
            or "\\" in relative
            or ".." in relative.split("/")
        ):
            raise BuildSeedError(f"原生界面路径不安全: {relative!r}")
        native_sources[relative] = game_root.joinpath(*relative.split("/"))
    download_raw = download_index.read_bytes()
    download_doc = json.loads(download_raw.decode("utf-8"))
    if not isinstance(download_doc, Mapping) or not isinstance(download_doc.get("entries"), list):
        raise BuildSeedError("官方下载清单 entries 必须是数组")

    icon_entries = _select_icons(index, units)
    story_entry = next(
        (
            entry
            for entry in index.get("entries", [])
            if isinstance(entry, Mapping) and entry.get("key") == "story/catalog.json"
        ),
        None,
    )
    if story_entry is None:
        raise BuildSeedError("索引缺少 story/catalog.json 条目")
    story_files = {
        item.get("path")
        for item in (story_entry.get("files") or [])
        if isinstance(item, Mapping)
    }
    if "story/catalog.json" not in story_files:
        raise BuildSeedError("story/catalog.json 条目没有登记对应文件")
    icon_paths: set[str] = set()
    icon_sources: dict[str, Path] = {}
    for unit_id, entry in icon_entries.items():
        files = entry.get("files")
        file_rows = [
            item for item in files
            if isinstance(item, Mapping) and isinstance(item.get("path"), str)
        ] if isinstance(files, list) else []
        if not file_rows:
            raise BuildSeedError(f"单位 {unit_id} 头像条目没有文件")
        for file_row in file_rows:
            relative = str(file_row["path"])
            if relative.startswith("/") or "\\" in relative or ".." in relative.split("/"):
                raise BuildSeedError(f"头像路径不安全: {relative!r}")
            if relative in icon_sources:
                raise BuildSeedError(f"多个单位选择了同一头像文件: {relative}")
            icon_paths.add(relative)
            icon_sources[relative] = game_root.joinpath(*relative.split("/"))

    keep_paths = set(icon_paths)
    keep_paths.add("story/catalog.json")
    keep_paths.update(native_sources)
    slim_index = seed_pack.strip_index(index, keep_paths)
    if len(slim_index["entries"]) != len(index.get("entries", [])):
        raise BuildSeedError("裁剪索引条目数发生变化")
    rewritten_story = transform_story(story_doc, official_chapters)
    enrich_story_assets(rewritten_story, game_root / "story")
    rewritten_coverage = transform_coverage(coverage_doc, index, download_doc)
    availability = copy.deepcopy(availability)
    availability_source = availability.get("source")
    if not isinstance(availability_source, dict):
        raise BuildSeedError("availability.source 必须是对象")
    availability_source.update({
        "generation": generation,
        "asset_version": source["asset_version"],
        "catalog_hash": source["catalog_hash"],
    })
    views = build_docs(slim_index, GAME, generation, str(source["asset_version"]))
    writer = seed_pack.SeedWriter(out, game=GAME, generation=generation, source=source)

    def populate(target: Any) -> None:
        target.set_index(slim_index)
        for relative, path in icon_sources.items():
            target.add_path(relative, path)
        target.add_path("story/catalog.json", story_catalog)
        for relative, path in native_sources.items():
            target.add_path(relative, path)
        target.add_path("derived/book.json", game_root / "derived" / "book.json")
        target.add_bytes("derived/story.json", _json_bytes(rewritten_story))
        target.add_bytes("derived/coverage.json", _json_bytes(rewritten_coverage))
        target.add_path("derived/chara-table.json", chara_table)
        target.add_bytes("derived/view/availability.json", _json_bytes(availability))
        for name, document in views.items():
            target.add_bytes(f"derived/view/{name}.json", _json_bytes(document))
        target.set_download(download_raw, gzip_compress=True)

    descriptor = writer.build(populate)
    return descriptor


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--library-root", type=Path,
        default=MAIN_ROOT.parent / "data" / "library-root",
    )
    parser.add_argument(
        "--download-index", type=Path,
        default=MAIN_ROOT.parent / "data" / "index" / "tskx" / "tskx.download.json",
    )
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "tskx" / "seed")
    args = parser.parse_args(argv)
    descriptor = build_seed(args.library_root, args.download_index, args.out)
    file_rows = descriptor["files"]
    physical_files = [path for path in args.out.rglob("*") if path.is_file()]
    total_bytes = sum(path.stat().st_size for path in physical_files)
    story = _read_json(args.out / "derived" / "story.json")
    print(
        f"generation={descriptor['generation']} entries={descriptor['entry_count']} "
        f"icons={sum(1 for row in file_rows if row['path'].startswith('assets/'))} "
        f"chapters={story['counts']['chapters']} episodes={story['counts']['episodes']} "
        f"files={len(physical_files)} bytes={total_bytes} out={args.out.resolve()}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
