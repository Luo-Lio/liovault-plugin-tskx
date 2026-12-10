#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读查看原版客户端：catalog 键 → bundle → 本地字节 → 库内条目。

为什么需要它
------------
库里看到的缺口有两种完全不同的成因：对象在本地包里但导出规则不覆盖（缺口
口径里的 ``rule-gap``），或者这个键压根不在当前代际里。判断是哪一种，必须
回到原版客户端的 catalog 与 blobs，而不是靠猜。本工具只读客户端与本地缓存，
不修改任何一侧。

客户端定位
----------
依次尝试 ``--client``、``%APPDATA%\\dmmgameplayer5\\dmmgame.cnf`` 里
``productId=tskx`` 的安装路径、以及 ``E:\\dmm\\Twinkle_StarKnightsX``。

清单来源
--------
优先读**运行中客户端**写在 ``%USERPROFILE%\\AppData\\LocalLow\\<公司>\\<产品>\\
com.unity.addressables\\*.json`` 的清单（基础清单与内容更新清单会分开放），
没有才退回离线插件的 ``catalog_seed``。离线种子可能落后一次版本，先看
``清单 ... 键`` 那几行再下结论；``--catalog`` 可显式指定。

子命令
------
``key <文本>``
    在 catalog 里按键名子串查找，列出：所属 bundle、客户端 blobs 有没有、
    本地采集缓存有没有、当前代际里有没有这条以及它是否完整。
``bundle <包名>``
    列出一个包里的对象名与类型（UnityPy）；加 ``--stem`` 与 ``--out`` 可以
    取出某个对象的字节。
``extract <键>``
    按 catalog 键解析到包与包内对象名，取出字节写到 ``--out``。
``diff``
    比对 catalog 键与当前代际条目，按目录前缀汇总「客户端有、库里没有」。

用法::

    python tools/client_lookup.py key AE_0010
    python tools/client_lookup.py bundle 877ca75562d1a2b2b0a32aa1259a68cf.bundle
    python tools/client_lookup.py extract "Assets/AssetBundles/Adventure/Effects/AE_0010.prefab" --out build/lookup
    python tools/client_lookup.py diff --limit 5

依赖：Python 3 标准库 + UnityPy（与采集侧同一套）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(ROOT))
from tools import MAIN_ROOT as _MAIN_ROOT  # noqa: E402,F401

from collector.unity import read_bundle  # noqa: E402
from core.catalog.addressables import Catalog  # noqa: E402
from core.library.gaps import entry_stem  # noqa: E402
from core.library.layout import active_index_path  # noqa: E402

DEFAULT_CLIENT = Path(r"E:\dmm\Twinkle_StarKnightsX")
DMM_CONFIG = Path(os.environ.get("APPDATA", "")) / "dmmgameplayer5" / "dmmgame.cnf"
DATA_ROOT = _MAIN_ROOT.parent / "data"
DEFAULT_LIBRARY = DATA_ROOT / "library-root"
DEFAULT_CACHE = DATA_ROOT / "cache" / "tskx" / "bundle"


def find_client(explicit: Path | None) -> Path:
    """定位原版客户端根目录。

    Args:
        explicit: ``--client`` 给出的路径；``None`` 时按配置与默认值探测。

    Returns:
        Path: 存在的客户端根目录。

    Raises:
        SystemExit: 三种来源都找不到时，打印可执行的提示后退出。
    """
    if explicit is not None:
        if not (explicit / "BepInEx" / "plugins" / "OfflineSnapshot").is_dir():
            raise SystemExit(f"客户端目录不像装了 OfflineSnapshot: {explicit}")
        return explicit
    for candidate in (_client_from_dmm_config(), DEFAULT_CLIENT):
        if candidate and (candidate / "BepInEx" / "plugins" / "OfflineSnapshot").is_dir():
            return candidate
    raise SystemExit("找不到原版客户端，请用 --client 指定（例如 E:\\dmm\\Twinkle_StarKnightsX）")


def _client_from_dmm_config() -> Path | None:
    """从 DMM GAME PLAYER 的 dmmgame.cnf 里读 tskx 的安装路径。

    Returns:
        Path | None: 读不到、或该条目没有 path 时返回 ``None``。
    """
    try:
        doc = json.loads(DMM_CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for item in doc.get("contents") or []:
        if item.get("productId") == "tskx":
            path = (item.get("detail") or {}).get("path")
            return Path(path) if path else None
    return None


def runtime_cache_dir(client: Path) -> Path:
    """返回运行中客户端的 Addressables 缓存目录（LocalLow）。

    游戏启动后会把当前版本的清单写在这里，比离线插件的
    ``catalog_seed`` 新；目录名由 ``app.info`` 的公司名与产品名拼成。

    Args:
        client: 客户端根目录。

    Returns:
        Path: 缓存目录（可能不存在）。
    """
    info = client / "twinkle_starknightsX_Data" / "app.info"
    try:
        company, product = info.read_text(encoding="utf-8").splitlines()[:2]
    except (OSError, ValueError):
        company, product = "FANZAGAMES", "twinkle_starknightsX"
    local = Path(os.environ.get("USERPROFILE", "")) / "AppData" / "LocalLow"
    return local / company.strip() / product.strip() / "com.unity.addressables"


def catalog_paths(client: Path, explicit: list[Path] | None) -> list[Path]:
    """按优先级给出要读的清单文件。

    运行时目录里的每一份 ``*.json`` 都读（Addressables 会把基础清单与内容更新
    清单分开放），运行时不存在的才退回插件的 ``catalog_seed``。

    Args:
        client: 客户端根目录。
        explicit: 命令行显式给出的清单路径；非空时只读这些。

    Returns:
        list[Path]: 现存清单文件，按「运行时优先、种子兜底」排序。
    """
    if explicit:
        missing = [p for p in explicit if not p.is_file()]
        if missing:
            raise SystemExit("清单不存在: " + ", ".join(str(p) for p in missing))
        return list(explicit)
    live = runtime_cache_dir(client)
    found = sorted(live.glob("*.json")) if live.is_dir() else []
    if found:
        # 基础清单先读、内容更新清单后读，后者覆盖前者；名字以 catalog 开头的
        # 是基础清单，其余（哈希名）是更新清单。
        return sorted(found, key=lambda p: (0 if p.name.startswith("catalog") else 1, p.name))
    seed = client / "BepInEx" / "plugins" / "OfflineSnapshot" / "catalog_seed" / "catalog_0.0.0.json"
    if not seed.is_file():
        raise SystemExit(f"找不到清单：运行时缓存 {live} 与种子 {seed} 都不存在")
    return [seed]


def load_mapping(paths: list[Path]) -> tuple[dict[str, str], list[tuple[str, int, int]]]:
    """解析多份清单并合并成 ``键 -> 包`` 映射。

    后读的文件覆盖先读的（内容更新清单排后面）。

    Args:
        paths: 清单文件路径列表。

    Returns:
        tuple[dict[str, str], list[tuple[str, int, int]]]:
            合并后的映射，以及每份清单的 ``(文件名, 键数, 包数)``。
    """
    mapping: dict[str, str] = {}
    report: list[tuple[str, int, int]] = []
    for path in paths:
        catalog = Catalog(path.read_bytes(), path.name)
        part = catalog.key_to_bundle()
        mapping.update(part)
        report.append((path.name, len(part), len(set(part.values()))))
    return mapping, report


def load_library_index(library: Path) -> dict[str, dict]:
    """读当前代际的索引，返回 ``key -> 条目``。

    Args:
        library: 库根目录。

    Returns:
        dict[str, dict]: 以条目 ``key`` 为键的映射；读不到时为空字典。

    Complexity:
        时间 O(索引大小)，空间同阶（完整索引可达上百 MB）。
    """
    manifest_path = library / "manifest.json"
    if not manifest_path.is_file():
        return {}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    game = next((g for g in manifest.get("games") or [] if g.get("id") == "tskx"), None)
    if not game:
        return {}
    try:
        index_path = active_index_path(library, "tskx")
    except (OSError, ValueError):
        return {}
    if not index_path.is_file():
        return {}
    entries = json.loads(index_path.read_text(encoding="utf-8")).get("entries") or []
    return {str(e.get("key") or ""): e for e in entries if e.get("key")}


def local_paths(bundle: str, plugin: Path, cache: Path) -> list[Path]:
    """返回这个 bundle 在本机的现存副本（客户端 blob 与采集缓存）。

    Args:
        bundle: catalog 里的 bundle 名（通常是哈希 + ``.bundle``）。
        plugin: 客户端插件目录。
        cache: 采集缓存目录。

    Returns:
        list[Path]: 存在的文件路径，按「客户端优先」排序。
    """
    name = Path(bundle).name
    found = [p for p in (plugin / "blobs" / name, cache / name) if p.is_file()]
    return found


def _raw_objects(path: Path) -> list[tuple[str, str]]:
    """枚举包内全部对象（含无名组件），供分析预制体结构用。

    Args:
        path: 包文件路径。

    Returns:
        list[tuple[str, str]]: ``(类型名, 对象名)`` 列表；对象名可能为空串。
    """
    import UnityPy  # 延迟导入：只有 --all 才需要

    env = UnityPy.load(path.read_bytes())
    rows: list[tuple[str, str]] = []
    for obj in env.objects:
        try:
            name = getattr(obj.read(), "m_Name", "") or ""
        except Exception:  # noqa: BLE001 - 单个对象读不了不影响整体枚举
            name = ""
        rows.append((obj.type.name, str(name)))
    return rows


def describe_entry(entry: dict | None) -> str:
    """把库内条目压成一行可读状态。"""
    if entry is None:
        return "库里没有这个键"
    roles = sorted({str(f.get("role")) for f in entry.get("files") or []})
    return "kind=%s complete=%s files=%d roles=%s" % (
        entry.get("kind"), entry.get("complete"), len(entry.get("files") or []),
        ",".join(roles) or "-",
    )


def cmd_key(args, mapping: dict[str, str], plugin: Path, cache: Path, library: dict[str, dict]) -> int:
    """按键名子串列出 catalog 命中与本地状态。"""
    hits = [(k, v) for k, v in mapping.items() if args.text in k]
    print(f"命中 {len(hits)} 条（catalog 共 {len(mapping)} 键）")
    for key, bundle in hits[: args.limit]:
        paths = local_paths(bundle, plugin, cache)
        where = "、".join(
            ("客户端blob" if p.parent.name == "blobs" else "采集缓存") for p in paths
        ) or "两侧都没有"
        print(f"\n{key}")
        print(f"  包   {Path(bundle).name}")
        print(f"  字节 {where}")
        print(f"  库   {describe_entry(library.get(key))}")
    if len(hits) > args.limit:
        print(f"\n还有 {len(hits) - args.limit} 条未显示，用 --limit 调大")
    return 0


def cmd_bundle(args, plugin: Path, cache: Path) -> int:
    """列出一个包的对象表，或按对象名取字节。"""
    paths = local_paths(args.name, plugin, cache)
    if not paths:
        print(f"本机没有这个包: {args.name}")
        return 1
    path = paths[0]
    print(f"包 {path.name}（{path.stat().st_size} B，来源={path.parent.name}）")
    scan = read_bundle(path, {args.stem} if args.stem else set())
    print(f"对象 {len(scan.objects)} 个")
    for name, kinds in sorted(scan.objects.items()):
        print(f"  {','.join(kinds):24s} {name}")
    if args.all:
        print("\n原始对象表（含无名组件）：")
        for kind, name in _raw_objects(path):
            print(f"  {kind:24s} {name or '(无名)'}")
    if args.stem:
        data = scan.blobs.get(args.stem)
        if not data:
            print(f"\n取不到 {args.stem} 的字节（对象类型不可导出或不存在）")
            return 1
        out = Path(args.out or ".") / f"{args.stem}.bin"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        print(f"\n写出 {out}（{len(data)} B）")
    return 0


def cmd_extract(args, mapping: dict[str, str], plugin: Path, cache: Path) -> int:
    """按 catalog 键取字节。"""
    bundle = mapping.get(args.key)
    if not bundle:
        print(f"catalog 里没有这个键: {args.key}")
        return 1
    paths = local_paths(bundle, plugin, cache)
    if not paths:
        print(f"包不在本机: {Path(bundle).name}")
        return 1
    stem = entry_stem(args.key)
    scan = read_bundle(paths[0], {stem})
    data = scan.blobs.get(stem)
    if not data:
        kinds = scan.objects.get(stem) or []
        print(f"包在（{paths[0].parent.name}），但取不到 {stem} 的字节；包内类型={kinds or '未命中'}")
        return 1
    out = Path(args.out or "build/lookup") / Path(args.key).name
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    print(f"{args.key}\n  包 {Path(bundle).name}（{paths[0].parent.name}）\n  写出 {out}（{len(data)} B）")
    return 0


def cmd_diff(args, mapping: dict[str, str], library: dict[str, dict]) -> int:
    """汇总「客户端 catalog 有、当前代际没有」的键。"""
    missing = [k for k in mapping if k not in library]
    print(f"catalog 键 {len(mapping)}，代际条目 {len(library)}，客户端有而库里没有 {len(missing)}")
    buckets = Counter("/".join(k.split("/")[:3]) for k in missing)
    print("\n按目录前缀 Top 20：")
    for prefix, count in buckets.most_common(20):
        print(f"  {count:7d}  {prefix}")
    if args.limit:
        print(f"\n样例（{min(args.limit, len(missing))} 条）：")
        for key in missing[: args.limit]:
            print(f"  {key}  ->  {Path(mapping[key]).name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """命令行入口。"""
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="只读查看原版客户端 catalog / bundles / 库内条目")
    parser.add_argument("--client", type=Path, default=None, help="客户端根目录（缺省自动探测）")
    parser.add_argument("--library-root", type=Path, default=DEFAULT_LIBRARY)
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="采集缓存里的 bundle 目录")
    parser.add_argument("--catalog", type=Path, action="append", default=None,
                        help="显式指定清单文件（可多次）；缺省读运行中客户端在 LocalLow 的清单")
    sub = parser.add_subparsers(dest="command", required=True)

    key = sub.add_parser("key", help="按 catalog 键名子串查找")
    key.add_argument("text")
    key.add_argument("--limit", type=int, default=20)

    bundle = sub.add_parser("bundle", help="列出一个包的对象表")
    bundle.add_argument("name")
    bundle.add_argument("--stem", default=None, help="取出这个对象的字节")
    bundle.add_argument("--out", default=None, help="字节输出目录（配合 --stem）")
    bundle.add_argument("--all", action="store_true", help="连无名组件一起列出原始对象表")

    extract = sub.add_parser("extract", help="按 catalog 键取字节")
    extract.add_argument("key")
    extract.add_argument("--out", default=None, help="输出目录（缺省 build/lookup）")

    diff = sub.add_parser("diff", help="比对 catalog 键与当前代际条目")
    diff.add_argument("--limit", type=int, default=0, help="附带多少条样例")

    args = parser.parse_args(argv)
    client = find_client(args.client)
    plugin = client / "BepInEx" / "plugins" / "OfflineSnapshot"
    print(f"客户端 {client}")

    if args.command == "bundle":
        return cmd_bundle(args, plugin, args.cache)

    paths = catalog_paths(client, args.catalog)
    mapping, report = load_mapping(paths)
    for name, keys, bundles in report:
        print(f"清单 {name}: {keys} 键 / {bundles} 包")
    print(f"合并 {len(mapping)} 键")

    if args.command == "diff":
        return cmd_diff(args, mapping, load_library_index(args.library_root))
    if args.command == "extract":
        return cmd_extract(args, mapping, plugin, args.cache)
    return cmd_key(args, mapping, plugin, args.cache, load_library_index(args.library_root))


if __name__ == "__main__":
    raise SystemExit(main())
