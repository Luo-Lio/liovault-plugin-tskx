"""TSKX 资源包的扫描、选择与派生文档重建。

TSKX 没有 DOTABYSS 的 ``catalog.json``：角色身份来自 ``derived/book.json`` 的
单位表，剧情层级来自 ``derived/story.json``，索引里的 ``story`` 条目按章节
资源名成组。这里把这三份数据对齐，并按章节整包展开剧情引用素材。

剧情是整章一个包，R18 话与普通话在同一章里，无法按集拆开，因此导入只提供
「立绘 / 语音 / 剧情」三类，不单列「仅 R18」。
"""

from __future__ import annotations

import copy
import re
from collections import Counter, defaultdict
from typing import Any, Iterable, Mapping

from core.library import schema
from core.jsonutil import indented_json_bytes
from core.library.schema import GenerationIndex, IndexEntry, SourceRef
from games.tskx.book_rules import normalize_voice_rows, voice_suffix_names
from games.tskx.unit_evidence import (
    chapter_aliases,
    chapter_units,
    character_art_units,
    id_set,
    qualified_rows,
)
from tools.import_common import (
    PackageError,
    PackageReader,
    derived_path,
)

GAME = "tskx"
CATEGORIES = ("sprites", "voice", "story")
STORY_GROUPS = (("main", "主线剧情"), ("event", "活动剧情"))

_SPRITE_PREFIXES = ("ch", "sd", "st")
#: 剧情章节引用的素材类别；与批量下载的章节范围一致。
_CHAPTER_ASSET_KINDS = frozenset({"bg", "bgm", "se", "ui", "cutin", "chara", "picturebook", "voice"})
#: 单位头像：``chara_<单位号>_2_1.png``，取所有缩略图尺寸。
_UNIT_ICON = re.compile(r"chara_([0-9]{7})_2_1\.png\Z")
#: 单位语音：``Sound/Voice/<单位>/`` 与 ``Sound/Voice/ImportChara/<单位>/``。
_UNIT_VOICE = re.compile(r"/Sound/Voice/(?:ImportChara/)?([0-9]{7})/")
_TITLEBAND_DIR = "derived/titleband"


def _json_bytes(document: dict[str, Any]) -> bytes:
    """按派生文档的读法序列化：UTF-8、保留中文、两格缩进。"""
    return indented_json_bytes(document)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _merge_group_lists(target: dict[str, Any], extra: Mapping[str, Any]) -> None:
    """把素材组表按键合并去重；不认识的键与非列表值原样跳过。"""
    for key, values in extra.items():
        if not isinstance(key, str) or not isinstance(values, list):
            continue
        bucket = target.setdefault(key, [])
        if not isinstance(bucket, list):
            continue
        for value in values:
            if isinstance(value, str) and value and value not in bucket:
                bucket.append(value)
        bucket.sort()


def _official_unit_ids(book: dict[str, Any]) -> set[str] | None:
    """读取完整且格式有效的官方单位覆盖；无效值不作为资格名单。"""
    return id_set(_as_dict(book.get("source")).get("officialUnitIds"))


def _qualified_snapshot(book, coverage):
    values = id_set(_as_dict(book.get("source")).get("qualifiedUnitIds"))
    return values if coverage is not None and values is not None and values <= coverage else None


def _index_identity(index: Any) -> tuple[Any, Any, Any]:
    source = getattr(index, "source", None)
    to_dict = getattr(source, "to_dict", None)
    if callable(to_dict):
        source = to_dict()
    return (
        getattr(index, "game", None),
        getattr(index, "generation", None),
        source,
    )


def _package_rows(book, entries, aliases, *, character_art=None):
    coverage = _official_unit_ids(book)
    if character_art is None:
        character_art = character_art_units(entries)
    snapshot = _qualified_snapshot(book, coverage)
    allowed = snapshot if snapshot is not None else coverage
    if allowed is not None and coverage is not None:
        allowed = allowed | (character_art & coverage)
    return qualified_rows(
        book, allowed, chapter_units(entries), aliases,
        character_art=character_art, discover=True,
    )


def load(reader: PackageReader, index: GenerationIndex) -> dict[str, Any]:
    """读取并校验包内的 ``book.json`` 与 ``story.json``。"""
    book = reader.read_json(reader.derived["book"], "derived/book.json")
    story = reader.read_json(reader.derived["story"], "derived/story.json")
    if book.get("schema") != 1:
        raise PackageError(f"资源包 book.json schema 不兼容: {book.get('schema')!r}")
    book_source = _as_dict(book.get("source"))
    if book_source.get("game") not in (None, GAME):
        raise PackageError(f"资源包 book.json 游戏身份不匹配: {book_source.get('game')!r}")
    story_source = _as_dict(story.get("source"))
    if story_source.get("game") not in (None, GAME):
        raise PackageError(f"资源包 story.json 游戏身份不匹配: {story_source.get('game')!r}")
    for field in ("units", "characters", "camps"):
        if not isinstance(book.get(field, []), list):
            raise PackageError(f"资源包 book.json.{field} 必须是数组")
    for field in ("chapters", "episodes", "libraryOnly"):
        if not isinstance(story.get(field, []), list):
            raise PackageError(f"资源包 story.json.{field} 必须是数组")
    if not isinstance(_as_dict(story.get("main")).get("parts", []), list) or not isinstance(
        _as_dict(story.get("event")).get("events", []), list
    ) or not isinstance(_as_dict(story.get("chara")).get("characters", []), list):
        raise PackageError("资源包 story.json 的主线/活动/角色剧情结构无效")
    docs = {"book": book, "story": story}
    reader._tskx_import_docs = (
        _index_identity(index),
        docs,
    )
    return docs


def _entry_groups(entries: Iterable[IndexEntry], kind: str) -> set[str]:
    return {
        entry.group for entry in entries
        if entry.kind == kind and isinstance(entry.group, str)
    }


def _unit_icons(entries: Iterable[IndexEntry]) -> dict[str, list[IndexEntry]]:
    result: dict[str, list[IndexEntry]] = {}
    for entry in entries:
        if entry.kind != "icon":
            continue
        match = _UNIT_ICON.fullmatch(entry.key.rsplit("/", 1)[-1])
        if match:
            result.setdefault(match.group(1), []).append(entry)
    return result


def _unit_voices(entries: Iterable[IndexEntry]) -> dict[str, list[IndexEntry]]:
    result: dict[str, list[IndexEntry]] = {}
    for entry in entries:
        if entry.kind != "voice":
            continue
        match = _UNIT_VOICE.search(entry.key)
        if match:
            result.setdefault(match.group(1), []).append(entry)
    return result


def _story_entries(entries: Iterable[IndexEntry]) -> dict[str, list[IndexEntry]]:
    result: dict[str, list[IndexEntry]] = {}
    for entry in entries:
        if entry.kind == "story" and isinstance(entry.group, str):
            result.setdefault(entry.group, []).append(entry)
    return result


def _chapter_map(story: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for chapter in _as_list(story.get("chapters")):
        if isinstance(chapter, dict) and isinstance(chapter.get("chapterAsset"), str):
            result.setdefault(chapter["chapterAsset"], chapter)
    # 部分包只留分层结构;从主线/角色两层里补齐顶层章节缺的字段。
    for part in _as_list(_as_dict(story.get("main")).get("parts")):
        if not isinstance(part, dict):
            continue
        for chapter in _as_list(part.get("chapters")):
            if isinstance(chapter, dict) and isinstance(chapter.get("chapterAsset"), str):
                row = result.setdefault(chapter["chapterAsset"], chapter)
                row.setdefault("area", "main")
                row.setdefault("partNumber", part.get("partNumber"))
    for chapter in _as_list(_as_dict(story.get("chara")).get("characters")):
        if isinstance(chapter, dict) and isinstance(chapter.get("chapterAsset"), str):
            row = result.setdefault(chapter["chapterAsset"], chapter)
            row.setdefault("area", "chara")
    return result


def _chara_chapters(story: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for chapter in _as_list(_as_dict(story.get("chara")).get("characters")):
        if isinstance(chapter, dict) and chapter.get("characterId") is not None:
            result[str(chapter["characterId"])] = chapter
    return result


def scan(
    reader: PackageReader,
    index: GenerationIndex,
    docs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """返回 TSKX 包内单位、分类可用性与主线/活动章节数。"""
    if docs is None:
        cached = getattr(reader, "_tskx_import_docs", None)
        identity = _index_identity(index)
        if cached is not None and cached[0] == identity:
            docs = cached[1]
    if docs is None:
        docs = load(reader, index)
    book = docs["book"]
    story = docs["story"]
    entries = index.entries
    chara_groups = _entry_groups(entries, "chara")
    icons = _unit_icons(entries)
    voices = _unit_voices(entries)
    story_groups = set(_story_entries(entries))
    chapters = _chapter_map(story)
    chara = _chara_chapters(story)
    units = _package_rows(book, entries, chapter_aliases(story))
    chara = {uid: row for uid, row in chara.items() if uid in units}
    group_counts = {"main": 0, "event": 0}
    for chapter in chapters.values():
        area = chapter.get("area")
        asset = chapter.get("chapterAsset")
        if area in group_counts and asset in story_groups:
            group_counts[area] += 1

    characters: list[dict[str, Any]] = []
    empty_units = 0
    for unit_id, unit in units.items():
        has_sprite = any(
            f"{prefix}_{unit_id}" in chara_groups for prefix in _SPRITE_PREFIXES
        ) or unit_id in icons
        has_voice = unit_id in voices
        chapter = chara.get(unit_id)
        has_story = bool(
            chapter
            and chapter.get("chapterAsset") in story_groups
        )
        categories = [
            category
            for category, available in (
                ("sprites", has_sprite),
                ("voice", has_voice),
                ("story", has_story),
            )
            if available
        ]
        if not categories:
            empty_units += 1
        characters.append({
            "id": unit_id,
            "name": str(unit.get("characterName") or unit.get("fullName") or unit_id),
            "categories": categories,
            "stories": int(chapter.get("episodeCount") or 0) if chapter else 0,
        })

    warnings: list[str] = []
    if empty_units:
        warnings.append(f"包内有 {empty_units} 个单位没有任何可导入资源")
    return {
        "catalog": {
            "characters": len(characters),
            "stories": sum(group_counts.values()) + len(chara),
        },
        "characters": characters,
        "storyGroups": [
            {
                "id": group,
                "label": label,
                "count": group_counts[group],
                "unit": "章",
            }
            for group, label in STORY_GROUPS
        ],
        "ui": False,
        "warnings": warnings,
    }


def _chapter_asset_names(chapter: dict[str, Any]) -> list[str]:
    """取章节引用素材名，按 bg/bgm/se/ui/cutin/still/chara/voice/bgvoice 顺序去重。"""
    assets = _as_dict(chapter.get("assets"))
    result: list[str] = []
    for key in ("bg", "bgm", "se", "ui", "cutin", "still", "chara", "voice", "bgvoice"):
        for name in _as_list(assets.get(key)):
            if isinstance(name, str) and name and name not in result:
                result.append(name)
    return result


def _titleband_sources(reader: PackageReader) -> dict[str, bytes]:
    """复制标题卡规格与它声明的图片；缺文件时跳过。"""
    spec_path = f"{_TITLEBAND_DIR}/spec.json"
    if not reader.exists(spec_path):
        return {}
    spec = reader.read_json(spec_path, "derived/titleband/spec.json")
    paths = {spec_path}
    for sprite in _as_dict(spec.get("sprites")).values():
        if isinstance(sprite, dict) and isinstance(sprite.get("file"), str):
            candidate = f"{_TITLEBAND_DIR}/{sprite['file']}"
            try:
                paths.add(derived_path(candidate))
            except PackageError:
                continue
    result: dict[str, bytes] = {}
    for path in sorted(paths):
        if reader.exists(path):
            result[path] = reader.read_bytes(path)
    return result


def select(
    reader: PackageReader,
    index: GenerationIndex,
    docs: dict[str, Any],
    selection: list[tuple[str, list[str]]],
    story_groups: list[str],
) -> tuple[list[IndexEntry], dict[str, bytes], list[str], list[str]]:
    """把单位/分组选择展开成索引条目与标题卡派生文件。"""
    entries = index.entries
    by_key: dict[str, IndexEntry] = {entry.key: entry for entry in entries}
    by_group: dict[str, list[IndexEntry]] = {}
    for entry in entries:
        if isinstance(entry.group, str):
            by_group.setdefault(entry.group, []).append(entry)
    chara_groups = _entry_groups(entries, "chara")
    icons = _unit_icons(entries)
    voices = _unit_voices(entries)
    story_entries = _story_entries(entries)
    programs: dict[str, IndexEntry] = {}
    for entry in entries:
        if "story-program" in entry.tags:
            programs.setdefault(entry.key.rsplit("/", 1)[-1], entry)
    chapters = _chapter_map(docs["story"])
    chara = _chara_chapters(docs["story"])
    units = _package_rows(docs["book"], entries, chapter_aliases(docs["story"]))

    selected: set[str] = set()
    warnings: list[str] = []

    def add(entry: IndexEntry | None) -> None:
        if entry is not None:
            selected.add(entry.key)

    def add_chapter(chapter_asset: str) -> None:
        chapter_entries = story_entries.get(chapter_asset)
        if not chapter_entries:
            raise PackageError(f"资源包中没有剧情章节: {chapter_asset}")
        for entry in chapter_entries:
            add(entry)
        chapter = chapters.get(chapter_asset)
        program = programs.get(f"{chapter_asset}.json")
        if program is not None:
            add(program)
        elif chapter is not None and chapter.get("playable"):
            warnings.append(f"剧情程序在包内缺失: {chapter_asset}")
        if chapter is None:
            return
        for name in _chapter_asset_names(chapter):
            matches = [
                entry for entry in by_group.get(name, [])
                if entry.kind in _CHAPTER_ASSET_KINDS
            ]
            if not matches:
                warnings.append(f"剧情素材在包内缺失: {chapter_asset} 的 {name}")
                continue
            for entry in matches:
                add(entry)

    for character_id, categories in selection:
        if character_id not in units:
            raise PackageError(f"资源包中没有单位: {character_id}")
        if "sprites" in categories:
            for prefix in _SPRITE_PREFIXES:
                for entry in by_group.get(f"{prefix}_{character_id}", []):
                    if entry.kind == "chara":
                        add(entry)
            for entry in icons.get(character_id, []):
                add(entry)
        if "voice" in categories:
            for entry in voices.get(character_id, []):
                add(entry)
        if "story" in categories:
            chapter = chara.get(character_id)
            if not chapter or chapter.get("chapterAsset") not in story_entries:
                raise PackageError(f"单位没有角色剧情章节: {character_id}")
            add_chapter(str(chapter["chapterAsset"]))

    for group in story_groups:
        for chapter in chapters.values():
            if chapter.get("area") == group:
                add_chapter(str(chapter.get("chapterAsset")))

    # 章节标题、原生舞台与观看层扩展是小文件,空库导入后播放与标题都依赖它们。
    for entry in entries:
        if {"story-catalog", "native-ui", "viewer-ext"} & set(entry.tags):
            add(entry)

    derived_sources = _titleband_sources(reader)
    if not derived_sources:
        warnings.append("包内没有标题卡资源，剧情标题卡会退化为不显示")
    for relative in ("derived/coverage.json", "derived/chara-table.json", "overrides/story-titles.json"):
        if reader.exists(relative):
            derived_sources[relative] = reader.read_bytes(relative)

    pending = list(selected)
    visited: set[str] = set()
    while pending:
        key = pending.pop()
        if key in visited:
            continue
        visited.add(key)
        entry = by_key.get(key)
        if entry is None:
            continue
        for dependency in entry.depends_on:
            if (
                isinstance(dependency, str)
                and dependency in by_key
                and dependency not in selected
            ):
                selected.add(dependency)
                pending.append(dependency)

    result = [by_key[key] for key in sorted(selected) if key in by_key]
    return result, derived_sources, [], list(dict.fromkeys(warnings))


def merge_book(
    package: dict[str, Any],
    local: dict[str, Any] | None,
    entries: list[IndexEntry],
    *, aliases: dict[str, str] | None = None, local_chapters: set[str] | None = None,
    character_art: set[str] | None = None,
) -> dict[str, Any]:
    """按最终索引裁剪单位表，并合并本地已有单位与角色。

    ``character_art`` 是调用方已按官方清单核实的完整角色美术单位。重建流程
    会在本代索引之外读取下载清单，那里才有尚未下载的立绘；不传时只能按
    ``entries`` 重新计算，未下载单位会被重新判掉。
    """
    chara_groups = _entry_groups(entries, "chara")
    icons = _unit_icons(entries)
    voices = _unit_voices(entries)
    story_groups = set(_story_entries(entries))
    content_units = set(icons) | set(voices) | set(story_groups)
    for group in chara_groups:
        for prefix in _SPRITE_PREFIXES:
            if group.startswith(f"{prefix}_"):
                content_units.add(group[len(prefix) + 1:])
                break
    # 语音和剧情里混有敌人、NPC 与活动场景的数字 id，不能凭它们造单位。
    # 社区名册行不能提供单位展示字段；有效官方名单只确认资格，不会让这些字段变权威。
    # 索引里只有头像或立绘的编号多半是未实装服装，不能凭素材补成新单位。
    package_official_ids = _official_unit_ids(package)
    local_book = local if isinstance(local, dict) else {}
    local_official_ids = _official_unit_ids(local_book)
    if character_art is None:
        character_art = character_art_units(entries)
    official_ids = (
        local_official_ids
        if local_official_ids is not None
        else package_official_ids
    )
    aliases = aliases or {}
    # 最终索引已经混入包内资产。未迁移的本机册只能用先前本机记载的章和客户端行证明资格。
    local_rows = qualified_rows(
        local_book, local_official_ids, local_chapters or set(), aliases,
        character_art=character_art,
    )
    incoming = _package_rows(package, entries, aliases, character_art=character_art)
    # 完整资格快照包含尚未下载的单位。旧包里的同号章不能扩大本机已确认的范围。
    authority = local_book if local_official_ids is not None else package
    qualified = _qualified_snapshot(authority, official_ids)
    if qualified is None and local_official_ids is not None:
        qualified = set(local_rows)
    units = []
    for uid in sorted(incoming.keys() | local_rows.keys(), key=int):
        if ((official_ids is not None and uid not in official_ids)
                or (qualified is not None and uid not in qualified and uid not in character_art)):
            continue
        row = local_rows.get(uid) or incoming[uid]
        if (uid in local_rows or uid in content_units
                or row.get("unitEvidence") in {"character-chapter", "character-art"}):
            units.append(row)
    # 资源包可能来自旧版本：语音名还是资源号，或混入 vo_h/vo_z 剧情语音。
    # 合并时按后缀名归一化，保证导入与自动重建得到同一套图鉴语音。
    suffix_names, _ = voice_suffix_names(units)
    for row in units:
        if row.get("voices"):
            row["voices"] = normalize_voice_rows(row["voices"], suffix_names)
    # 聚合字段从保留的行重算，不能把旧社区角色名留在 characters.names 里。
    groups = defaultdict(list)
    camp_counts = Counter()
    camp_names = {}
    for row in units:
        if row.get("characterId") is not None:
            groups[str(row["characterId"])].append(row)
        camp = row.get("camp", 0)
        camp_counts[camp] += 1
        if row.get("campName"):
            camp_names[camp] = row["campName"]
    characters = []
    for group in groups.values():
        names = Counter(row["characterName"] for row in group if row.get("characterName"))
        characters.append({"characterId": group[0]["characterId"],
                           "name": names.most_common(1)[0][0] if names else "", "names": sorted(names),
                           "unitIds": [row["unitId"] for row in group], "unitCount": len(group)})
    camps = [{"id": c, "name": camp_names.get(c, ""), "unitCount": camp_counts[c]}
             for c in sorted(camp_counts, key=str)]
    result = dict(package or local_book)
    package_source = _as_dict(package.get("source"))
    local_source = _as_dict(local_book.get("source"))
    source = {**package_source, **local_source}
    if local_official_ids is not None:
        source["officialUnitIds"] = list(local_source["officialUnitIds"])
    elif package_official_ids is not None:
        source["officialUnitIds"] = package_source["officialUnitIds"]
    else:
        source.pop("officialUnitIds", None)
    if official_ids is not None:
        allowed = qualified if qualified is not None else ((local_rows.keys() | incoming.keys()) & official_ids)
        allowed = set(allowed) | (
            character_art & official_ids & (local_rows.keys() | incoming.keys())
        )
        source["qualifiedUnitIds"] = sorted(allowed - aliases.keys(), key=int)
    else:
        source.pop("qualifiedUnitIds", None)
    if source or "source" in package or "source" in local_book:
        result["source"] = source
    result["camps"] = camps
    result["units"] = units
    result["characters"] = characters
    result["counts"] = {
        **(_as_dict(package.get("counts"))),
        "units": len(units),
        "characters": len(characters),
        "names": len({row["characterName"] for row in units if row.get("characterName")}),
        "voices": sum(len(_as_list(row.get("voices"))) for row in units),
    }
    return result


def _merge_episodes(
    package_episodes: list[Any], local_episodes: list[Any]
) -> list[dict[str, Any]]:
    """保留包内集序列原样，仅追加本地独有的 ID。"""
    package_rows = [
        dict(row) for row in package_episodes
        if isinstance(row, dict) and row.get("id") is not None
    ]
    package_ids = {str(row["id"]) for row in package_rows}
    local_rows = [
        dict(row) for row in local_episodes
        if isinstance(row, dict)
        and row.get("id") is not None
        and str(row["id"]) not in package_ids
    ]
    return package_rows + local_rows


def _nested_chapter(chapter: dict[str, Any]) -> dict[str, Any]:
    return {
        "chapterNo": chapter.get("chapterNo"),
        "chapterName": chapter.get("chapterName") or chapter.get("title") or "",
        "chapterAsset": chapter.get("chapterAsset"),
        "title": chapter.get("title") or chapter.get("chapterName") or "",
        "playable": chapter.get("playable"),
        "completionStatus": chapter.get("completionStatus"),
        "assets": _as_dict(chapter.get("assets")),
        "episodeCount": len(_as_list(chapter.get("episodes"))),
        "episodes": _as_list(chapter.get("episodes")),
    }


def merge_story(
    package: dict[str, Any],
    local: dict[str, Any] | None,
    entries: list[IndexEntry],
    *, unit_ids: set[str] | None = None,
) -> dict[str, Any]:
    """按最终索引裁剪章节表，保留本地已有章节与集。"""
    story_groups = set(_story_entries(entries))
    local_chapters = _chapter_map(local or {})
    chapters: dict[str, dict[str, Any]] = {}
    for source in (_as_list(package.get("chapters")), list(local_chapters.values())):
        for chapter in source:
            if not isinstance(chapter, dict):
                continue
            asset = chapter.get("chapterAsset")
            if not isinstance(asset, str):
                continue
            existing = chapters.get(asset)
            if existing is None:
                chapters[asset] = {
                    **chapter,
                    "episodes": _as_list(chapter.get("episodes")),
                }
                continue
            existing["episodes"] = _merge_episodes(
                _as_list(existing.get("episodes")),
                _as_list(chapter.get("episodes")),
            )
            existing["episodeCount"] = len(existing["episodes"])
    # 官方清单里有章包、本地还没下载的章节用 catalogOnly 占位；它在索引里没有
    # 章包条目，但要在列表里留下载入口，不能被这次裁剪丢掉。真章包入索引后，
    # 下一次 import_offline 会用编译出的集数替换它。
    aliases = {**chapter_aliases(package), **chapter_aliases(local)}
    kept = [
        chapter for asset, chapter in chapters.items()
        if asset not in aliases and (asset in story_groups or chapter.get("catalogOnly"))
        and (unit_ids is None or chapter.get("area") != "chara" or
             asset in unit_ids and asset == str(chapter.get("characterId")))
    ]
    # 资源包里新角色的 story.json 可能还没写 still 组;索引里已有 st_<单位号>
    # 时补回去,下载后即可自动出 R18 封面,不必等母数据更新。
    chara_groups = _entry_groups(entries, "chara")
    for chapter in kept:
        chapter["episodes"] = [
            episode for episode in _as_list(chapter.get("episodes"))
            if isinstance(episode, dict)
        ]
        chapter["episodeCount"] = len(chapter["episodes"])
        if chapter.get("area") != "chara":
            continue
        asset = chapter.get("chapterAsset") or chapter.get("characterId")
        if not isinstance(asset, str) or not asset:
            continue
        assets = _as_dict(chapter.get("assets"))
        still = [
            str(name) for name in _as_list(assets.get("still"))
            if isinstance(name, str) and name
        ]
        still_group = f"st_{asset}"
        if still_group in chara_groups and still_group not in still:
            still.append(still_group)
        assets["still"] = still
        chapter["assets"] = assets

    main_parts: dict[Any, dict[str, Any]] = {}
    event_rows: dict[Any, dict[str, Any]] = {}
    chara_rows: dict[Any, dict[str, Any]] = {}
    package_events = {
        str(row.get("eventId")): row
        for row in _as_list(_as_dict(package.get("event")).get("events"))
        if isinstance(row, dict)
    }
    local_events = {
        str(row.get("eventId")): row
        for row in _as_list(_as_dict((local or {}).get("event")).get("events"))
        if isinstance(row, dict)
    }
    for chapter in kept:
        area = chapter.get("area")
        episodes = _as_list(chapter.get("episodes"))
        if area == "main":
            part_number = chapter.get("partNumber")
            part = main_parts.setdefault(
                part_number, {"partNumber": part_number, "chapters": []}
            )
            part["chapters"].append(_nested_chapter(chapter))
        elif area == "event":
            event_id = chapter.get("eventId")
            event = event_rows.get(event_id)
            if event is None:
                meta = package_events.get(str(event_id)) or local_events.get(str(event_id)) or {}
                event = {
                    "eventId": event_id,
                    "eventName": chapter.get("eventName") or meta.get("eventName") or "",
                    "bannerId": meta.get("bannerId", ""),
                    "chapterAsset": chapter.get("chapterAsset"),
                    "title": chapter.get("title") or chapter.get("eventName") or "",
                    "completionStatus": chapter.get("completionStatus"),
                    "assets": copy.deepcopy(_as_dict(chapter.get("assets"))),
                    "parts": [],
                    "episodeCount": 0,
                    "playable": False,
                    "episodes": [],
                }
                event_rows[event_id] = event
            asset = str(chapter.get("chapterAsset") or "")
            if asset and not any(part.get("asset") == asset for part in event["parts"]):
                event["parts"].append({
                    "asset": asset,
                    "assets": copy.deepcopy(_as_dict(chapter.get("assets"))),
                })
            _merge_group_lists(event["assets"], _as_dict(chapter.get("assets")))
            event["episodes"].extend(episodes)
        elif area == "chara":
            character_id = chapter.get("characterId")
            event = chara_rows.get(character_id)
            if event is None:
                chara_rows[character_id] = {
                    "characterId": character_id,
                    "chapterAsset": chapter.get("chapterAsset"),
                    "characterName": chapter.get("characterName") or "",
                    "chapterName": chapter.get("chapterName") or chapter.get("title") or "",
                    "title": chapter.get("title") or chapter.get("chapterName") or "",
                    "completionStatus": chapter.get("completionStatus"),
                    "debut": chapter.get("debut"),
                    "playable": chapter.get("playable"),
                    "assets": _as_dict(chapter.get("assets")),
                    "episodeCount": 0,
                    "episodes": [],
                }
                event = chara_rows[character_id]
            event["episodes"].extend(episodes)

    for part in main_parts.values():
        part["chapters"].sort(key=lambda item: (
            item.get("chapterNo") if isinstance(item.get("chapterNo"), int) else 0
        ))
    for event in event_rows.values():
        event["episodeCount"] = len(event["episodes"])
        event["playable"] = any(
            episode.get("playable") is True for episode in event["episodes"]
        )
    for row in chara_rows.values():
        row["episodeCount"] = len(row["episodes"])

    main = [
        main_parts[key]
        for key in sorted(
            main_parts,
            key=lambda value: (
                value if isinstance(value, int) else 0,
                str(value),
            ),
        )
    ]
    event = [
        event_rows[key]
        for key in sorted(
            event_rows,
            key=lambda value: (
                value if isinstance(value, int) else 0,
                str(value),
            ),
        )
    ]
    chara = [
        chara_rows[key]
        for key in sorted(chara_rows, key=lambda value: str(value))
    ]
    flat_chapters = [
        {
            **chapter,
            "episodeCount": len(_as_list(chapter.get("episodes"))),
        }
        for chapter in kept
    ]
    flat_episodes = [
        episode
        for chapter in kept
        for episode in _as_list(chapter.get("episodes"))
    ]
    library_only = []
    for value in (
        _as_list(package.get("libraryOnly"))
        + _as_list((local or {}).get("libraryOnly"))
    ):
        if isinstance(value, str) and value in story_groups and value not in library_only:
            library_only.append(value)

    result = dict(package)
    result["aliases"] = aliases
    result["main"] = {"parts": main}
    result["event"] = {"events": event}
    result["chara"] = {"characters": chara}
    result["chapters"] = flat_chapters
    result["episodes"] = flat_episodes
    result["libraryOnly"] = library_only
    result["counts"] = {
        "mainEpisodes": sum(
            len(_as_list(chapter.get("episodes")))
            for part in main
            for chapter in _as_list(part.get("chapters"))
        ),
        "eventEpisodes": sum(len(row["episodes"]) for row in event),
        "charaEpisodes": sum(len(row["episodes"]) for row in chara),
        "episodes": len(flat_episodes),
        "chapters": len(flat_chapters),
        "playableChapters": sum(
            1 for chapter in flat_chapters if chapter.get("playable") is True
        ),
        "playableEpisodes": sum(
            1 for episode in flat_episodes if episode.get("playable") is True
        ),
        "libraryOnlyChapters": len(library_only),
    }
    return result


def _coverage_counts(entries: list[IndexEntry]) -> dict[str, int]:
    """按观看层需要的字段统计一组条目。"""
    return {
        "entries": len(entries),
        "present": len(entries),
        "complete": sum(1 for entry in entries if entry.complete),
        "missing": 0,
        "missingBundles": 0,
    }


def _coverage_doc(
    index: GenerationIndex, book: dict[str, Any], story: dict[str, Any]
) -> dict[str, Any]:
    """按最终索引生成一份结构合法的缺口报告。

    包里带 ``coverage.json`` 时优先用包内版本；只有缺这份文件时才走这里，
    避免观看层因为少一份派生文档整页启动失败。

    条目按单位一次分桶，避免每个单位都重扫整份索引：真实库二十多万条
    条目乘数百个单位会把空库导入拖成分钟级。
    """
    chara: dict[str, list[IndexEntry]] = {}
    cutin: dict[str, list[IndexEntry]] = {}
    anim: dict[str, list[IndexEntry]] = {}
    voice: dict[str, list[IndexEntry]] = {}
    programs: set[str] = set()
    for entry in index.entries:
        if "story-program" in entry.tags:
            programs.add(entry.key.rsplit("/", 1)[-1])
        if entry.kind == "voice":
            match = _UNIT_VOICE.search(entry.key)
            if match:
                voice.setdefault(match.group(1), []).append(entry)
            continue
        if "/HighQuality/general/" not in entry.key:
            continue
        if entry.kind == "chara" and entry.group.startswith("ch_"):
            chara.setdefault(entry.group[3:], []).append(entry)
        elif entry.kind == "cutin":
            cutin.setdefault(entry.group, []).append(entry)
        elif entry.kind == "anim" and entry.group.startswith("tf_"):
            anim.setdefault(entry.group[3:], []).append(entry)

    chapters = {
        str(row.get("characterId")): row
        for row in _as_list(story.get("chapters"))
        if isinstance(row, dict) and row.get("area") == "chara"
    }
    units: list[dict[str, Any]] = []
    for unit in _as_list(book.get("units")):
        if not isinstance(unit, dict) or unit.get("unitId") is None:
            continue
        unit_id = str(unit["unitId"])
        chapter = chapters.get(unit_id)
        units.append({
            "unitId": unit_id,
            "characterId": unit.get("characterId"),
            "name": unit.get("characterName"),
            "unitName": unit.get("unitName"),
            "chara": _coverage_counts(chara.get(unit_id, [])),
            "voice": _coverage_counts(voice.get(unit_id, [])),
            "bookVoice": _coverage_counts([]),
            "cutin": _coverage_counts(cutin.get(unit_id, [])),
            "anim": _coverage_counts(anim.get(unit_id, [])),
            "story": {
                "chapter": unit_id,
                "program": f"{unit_id}.json" in programs,
                "episodes": int(chapter.get("episodeCount") or 0) if chapter else 0,
                "playable": bool(chapter and chapter.get("playable")),
            },
        })
    categories: dict[str, dict[str, Any]] = {}
    for name in ("chara", "voice", "bookVoice", "cutin", "anim"):
        values = [unit[name] for unit in units]
        categories[name] = {
            "units": len(values),
            "unitsWithMissing": 0,
            "entries": sum(value["entries"] for value in values),
            "present": sum(value["present"] for value in values),
            "complete": sum(value["complete"] for value in values),
            "missing": 0,
            "missingBundles": 0,
        }
    categories["story"] = {
        "units": len(units),
        "playable": sum(1 for unit in units if unit["story"]["playable"]),
        "episodes": sum(unit["story"]["episodes"] for unit in units),
    }
    return {
        "schema": 1,
        "library": {
            "index": "",
            "entries": len(index.entries),
            "complete": sum(1 for entry in index.entries if entry.complete),
        },
        "download": {"index": "", "entries": len(index.entries)},
        "categories": categories,
        "units": units,
    }


def derived(
    index: GenerationIndex,
    docs: dict[str, Any],
    local_docs: Any,
    selection: list[tuple[str, list[str]]],
    staged_paths: set[str],
    library_root: Any,
    generation: str,
    source: SourceRef,
) -> dict[str, bytes]:
    """重建 book/story 与 TSKX 观看层三份文档。"""
    from .view_index import build_docs

    local = local_docs if isinstance(local_docs, dict) else {}
    aliases = {**chapter_aliases(docs["story"]), **chapter_aliases(local.get("story"))}
    local_chapters = {uid for uid, row in _chara_chapters(local.get("story") or {}).items()
                      if uid == row.get("chapterAsset")} & chapter_units(index.entries)
    book = merge_book(docs["book"], local.get("book"), index.entries, aliases=aliases,
                      local_chapters=local_chapters)
    story = merge_story(docs["story"], local.get("story"), index.entries,
                        unit_ids={str(r["unitId"]) for r in book["units"]})
    view = build_docs(
        {
            "schema": schema.SCHEMA,
            "entries": [entry.to_dict() for entry in index.entries],
        },
        GAME,
        generation,
        source.asset_version,
    )
    outputs = {
        "derived/book.json": _json_bytes(book),
        "derived/story.json": _json_bytes(story),
        "derived/view/index.json": _json_bytes(view["index"]),
        "derived/view/bookvoices.json": _json_bytes(view["bookvoices"]),
        "derived/view/audio.json": _json_bytes(view["audio"]),
    }
    if "derived/coverage.json" not in staged_paths:
        outputs["derived/coverage.json"] = _json_bytes(_coverage_doc(index, book, story))
    return outputs
