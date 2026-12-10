"""TSKX 的采集 CLI 维护流程。

只保留 TSKX 特有的官方更新清单：先按官方 catalog 重建下载清单，再按单位与
类别挑选缺失资源，最后走通用采集发布新代际。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from collector.download_index import merge_bundle_measurements, merge_index_measurements
from collector.pipeline import Scope, collect
from core.cli_contract import CliHandlers
from core.fsutil import atomic_write_json
from core.library.library_json import ensure_library
from core.library.layout import active_game_root, active_index_path
from core.library.manifest import read_manifest
from core.library.schema import IncompatibleLibrary
from core.paths import (
    default_cache_dir,
    default_catalog_cache_root,
    default_index_path,
    default_update_index_path,
    default_update_manifest_path,
)

from .update import (
    BASIC_CATEGORIES,
    CATEGORY_ORDER,
    MANDATORY_CATEGORIES,
    build_update_manifest,
    load_unit_titles,
    select_update_entries,
)


def _cdn(module: Any) -> str:
    """取插件声明的默认 CDN；缺失时 fail-closed。"""
    value = getattr(module, "CDN", "")
    if not isinstance(value, str) or not value:
        raise ValueError("TSKX 插件未提供 CDN，请显式传入 --cdn")
    return value


def handle_update(args: argparse.Namespace, module: Any, library_root: Path) -> int:
    """生成官方更新清单，并按需下载头像与基本立绘。"""
    download = args.download or "basic"
    if download not in {"none", "basic", "full", "all"}:
        raise ValueError("TSKX 的 --download 只支持 none / basic / full / all")
    workers = 1 if args.workers is None else args.workers
    keep = 3 if args.keep is None else args.keep
    if args.check and args.refresh:
        raise ValueError("--check 与 --refresh 不能同时使用")

    from collector.fetch import no_proxy_opener

    cdn = args.cdn or _cdn(module)
    catalog_cache = args.cache or default_catalog_cache_root(args.game)
    index_path = args.index or default_index_path(args.game)
    out_path = args.out or default_update_manifest_path(args.game)

    if args.check:
        snapshot = module.fetch_snapshot(cdn, catalog_cache, no_proxy_opener(), refresh=True)
        official = module.asset_version(snapshot["main_bytes"], snapshot["sound_bytes"])
        old = ""
        if index_path.is_file():
            try:
                old = str(
                    json.loads(index_path.read_text(encoding="utf-8")).get(
                        "source_asset_version"
                    )
                    or ""
                )
            except (OSError, ValueError):
                old = ""
        if not old:
            print(f"本地清单不存在;官方版本 {official[:16]}…")
            return 1
        if old == official:
            print(f"已是最新:{official[:16]}…")
            return 0
        print(f"官方有更新:本地 {old[:16]}… → 官方 {official[:16]}…")
        return 1

    if args.refresh:
        snapshot = module.fetch_snapshot(cdn, catalog_cache, no_proxy_opener(), refresh=True)
        catalog = module.parse_catalogs(snapshot["main_bytes"], snapshot["sound_bytes"])
        keys = [value for _, kind, value in catalog.keys if kind == "str"]
        plan = module.plan_for_keys(catalog, keys)
        download_doc = module.build_download_manifest(
            snapshot, plan, getattr(plan, "skipped", 0)
        )
        old_doc: dict[str, Any] | None = None
        if index_path.is_file():
            try:
                loaded = json.loads(index_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                loaded = None
            if isinstance(loaded, dict):
                old_doc = loaded
        official_identity = {
            "source_asset_version": module.asset_version(
                snapshot["main_bytes"], snapshot["sound_bytes"]
            ),
            "catalog_hash": snapshot.get("hash_text"),
        }

        def matches_official_identity(candidate: Any) -> bool:
            return (
                isinstance(candidate, dict)
                and isinstance(official_identity["source_asset_version"], str)
                and bool(official_identity["source_asset_version"])
                and candidate.get("source_asset_version")
                == official_identity["source_asset_version"]
                and isinstance(official_identity["catalog_hash"], str)
                and bool(official_identity["catalog_hash"])
                and candidate.get("catalog_hash") == official_identity["catalog_hash"]
            )

        previous_matches = matches_official_identity(old_doc)
        download_matches = matches_official_identity(download_doc)
        carried = (
            merge_bundle_measurements(old_doc, download_doc)
            if previous_matches and download_matches
            else 0
        )
        if carried:
            print(f"沿用 {carried} 个未变化 bundle 的摘要")
        # 旧清单可能在上一次刷新时被清空摘要；当前代际索引的 source_bundles
        # 是上一次成功采集的包名与 SHA-256，用它补齐后增量复用才能生效。
        index_doc: dict[str, Any] | None = None
        try:
            loaded_index = json.loads(
                active_index_path(library_root, args.game).read_text(encoding="utf-8")
            )
        except (OSError, TypeError, ValueError, AttributeError, IncompatibleLibrary):
            loaded_index = None
        if isinstance(loaded_index, dict):
            index_doc = loaded_index
        source = index_doc.get("source") if index_doc else None
        active_matches = (
            isinstance(source, dict)
            and source.get("asset_version") == official_identity["source_asset_version"]
            and source.get("catalog_hash") == official_identity["catalog_hash"]
        )
        indexed = (
            merge_index_measurements(index_doc, download_doc)
            if active_matches and download_matches
            else 0
        )
        if indexed:
            print(f"从当前索引补入 {indexed} 个 bundle 的摘要")
        index_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(index_path, download_doc)
        print(f"官方下载清单:{index_path}")
    else:
        if not index_path.is_file():
            raise FileNotFoundError(
                f"官方下载清单不存在:{index_path};先跑 dsv update --refresh"
            )
        download_doc = json.loads(index_path.read_text(encoding="utf-8"))
    entries = download_doc.get("entries")
    if not isinstance(entries, list):
        raise ValueError(f"下载清单格式不合法: {index_path}")

    manifest = read_manifest(library_root)
    game_manifest = next(
        (item for item in (manifest.games if manifest else []) if item.id == args.game),
        None,
    )
    book_path = args.book
    if book_path is None:
        if game_manifest is None or not game_manifest.generation:
            raise FileNotFoundError("库清单里没有已激活的 tskx 代际;先完成一次采集")
        book_path = (
            active_game_root(library_root, args.game, manifest=manifest)
            / "derived"
            / "book.json"
        )
    if not book_path.is_file():
        raise FileNotFoundError(f"book.json 不存在:{book_path};先跑 tools/import_offline.py")
    book = json.loads(book_path.read_text(encoding="utf-8"))

    titles_path = args.titles
    if titles_path is None:
        default_titles = Path(__file__).resolve().parent / "unit-titles.json"
        if default_titles.is_file():
            titles_path = default_titles
    titles = load_unit_titles(titles_path) if titles_path is not None else None

    library_entries = None
    generation = ""
    if game_manifest is not None and game_manifest.generation:
        generation = game_manifest.generation
        library_index = active_index_path(library_root, args.game, manifest=manifest)
        if library_index.is_file():
            library_doc = json.loads(library_index.read_text(encoding="utf-8"))
            library_entries = library_doc.get("entries")

    update_manifest = build_update_manifest(
        entries,
        book=book,
        titles=titles,
        library_entries=library_entries,
        source={
            "downloadIndex": str(index_path),
            "sourceAssetVersion": str(download_doc.get("source_asset_version") or ""),
            "catalogHash": str(download_doc.get("catalog_hash") or ""),
            "entryCount": len(entries),
            "book": str(book_path),
            "titles": str(titles_path) if titles_path is not None else "",
            "libraryGeneration": generation,
        },
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(out_path, update_manifest)

    summary = update_manifest["summary"]
    print(
        f"更新清单:{summary['units']} 个单位,新增 {len(summary['newUnits'])} 个;"
        f"错误 {summary['errors']},警告 {summary['warnings']}"
    )
    for name in CATEGORY_ORDER:
        row = summary["categories"][name]
        if row["unitsRequired"]:
            print(f"  {name}: {row['unitsWithResources']}/{row['unitsRequired']} 有资源")
        else:
            print(
                f"  {name}: {row['unitsWithResources']}/{summary['units']} 有资源"
                "(对既有单位非必选)"
            )
    if summary["missingTitles"]:
        print("缺称号: " + ", ".join(str(unit_id) for unit_id in summary["missingTitles"]))
    roster_only = summary.get("bookOnlyUnits") or []
    if roster_only:
        print("名册独有(官方下载清单无): " + ", ".join(str(unit_id) for unit_id in roster_only))
    for problem in update_manifest["errors"][:20]:
        print(f"  [错误] {problem['message']}")
    if len(update_manifest["errors"]) > 20:
        print(f"  …另有 {len(update_manifest['errors']) - 20} 条错误,见 {out_path}")
    print(f"清单: {out_path}")

    if download == "none":
        return 1 if update_manifest["errors"] else 0

    categories = {
        "basic": BASIC_CATEGORIES,
        "full": MANDATORY_CATEGORIES,
        "all": frozenset(CATEGORY_ORDER),
    }[download]
    unit_ids = args.units or [unit["unitId"] for unit in update_manifest["units"]]
    selected = select_update_entries(
        entries,
        units=unit_ids,
        categories=categories,
        library_entries=library_entries,
    )
    if not selected:
        print("无需下载:所选类别的资源都已入库且官方包名未变化。")
        return 1 if update_manifest["errors"] else 0

    update_index = default_update_index_path(args.game)
    scoped_doc = {
        **download_doc,
        "entries": selected,
        "update_scope": {
            "categories": sorted(categories),
            "units": unit_ids,
            "manifest": str(out_path),
        },
    }
    update_index.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(update_index, scoped_doc)
    ensure_library(library_root)
    scope = Scope(limit=0, quality="all", layer="all")
    result = collect(
        library_root=library_root,
        game_id=args.game,
        scope=scope,
        cdn=cdn,
        cache_dir=default_cache_dir(args.game),
        index_path=update_index,
        allow_version_change=True,
        report_path=out_path.parent / "update-coverage.json",
        prune_keep=keep,
        download_workers=workers,
    )
    print(f"下载 {len(selected)} 条,已激活 {result.generation}")
    return 1 if update_manifest["errors"] else 0


HANDLERS = CliHandlers(update=handle_update)
