"""从官方 ADV 主表生成「剧本名字 → 立绘骨架」派生表。

剧本里的角色名是「角色名-服装」，服装后缀有一百多种，而每个单位只入库
``m0`` / ``m1`` 两套立绘。仅凭后缀猜不出去掉是哪一套，单单位角色甚至无法
判断库里有没有这套衣服。官方客户端把答案写在 ADV 主表里：

``Assets/Adventure/Master.chapter.asset`` 的 ``settingList[0]`` 记录
``CharacterName → FileName``，``FileName`` 直接指向
``Characters/ch_<单位>/ch_<单位>_<变体>_SkeletonData.asset``。本工具把这张表
抽成派生 JSON，viewer 先查表、查不到再退回后缀启发式。

输出只记名字、单位号与变体号，不记资源路径：路径由代际索引决定，重新采集后
仍然有效。

@module tools/tskx-chara-table
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

SCHEMA = 1
GAME = "tskx"
CHAPTER_ASSET = "Assets/Adventure/Master.chapter.asset"
SHEET = "settingList[0]"
TARGET_RE = re.compile(
    r"^Characters/ch_(\d{7})/ch_\d{7}_([a-z0-9]+)_SkeletonData\.asset$",
)
SKELETON_SUFFIX = ".skel.bytes"
ATLAS_SUFFIX = ".atlas.txt"


def parse_target(file_name: str) -> tuple[str, str] | None:
    """把官方 ``FileName`` 解析成单位号与立绘变体。

    Args:
        file_name: ``settingList[0]`` 里 ``FileName`` 列的值。

    Returns:
        ``(单位号, 变体)``；不是 Spine 角色骨架时返回 ``None``。

    Examples:
        >>> parse_target("Characters/ch_1107003/ch_1107003_m1_SkeletonData.asset")
        ('1107003', 'm1')
        >>> parse_target("") is None
        True
    """
    match = TARGET_RE.match(str(file_name or "").strip())
    if not match:
        return None
    return match.group(1), match.group(2)


def parse_chapter_rows(rows: Iterable[dict[str, Any]]) -> tuple[list[dict[str, str]], Counter[str]]:
    """从 ``settingList[0].rows`` 里抽角色名与骨架目标。

    表头、注释行、短行、非 Spine 行都跳过；同名行必须指向同一个目标，
    指向不同骨架时说明主表本身有冲突，直接报错，不静默挑一条。

    Args:
        rows: ``Master.chapter`` 的 ``settingList[0]["rows"]``。

    Returns:
        ``(字符列表, 跳过原因计数)``。字符列表按名字排序，元素形如
        ``{"name": "ロロット-水着", "unit": "1107003", "variant": "m1"}``。
    """
    characters: dict[str, dict[str, str]] = {}
    skipped: Counter[str] = Counter()
    for row in rows:
        if not isinstance(row, dict) or row.get("isCommentOut"):
            skipped["comment-or-invalid"] += 1
            continue
        strings = row.get("strings") or []
        if not isinstance(strings, list) or len(strings) < 13:
            skipped["short-row"] += 1
            continue
        name = str(strings[1] or "").strip()
        if not name or name == "CharacterName":
            skipped["header-or-empty"] += 1
            continue
        if str(strings[12] or "").strip() != "Spine":
            skipped["not-spine"] += 1
            continue
        target = parse_target(str(strings[10] or ""))
        if target is None:
            skipped["bad-file-name"] += 1
            continue
        unit, variant = target
        entry = {"name": name, "unit": unit, "variant": variant}
        previous = characters.get(name)
        if previous and (previous["unit"] != unit or previous["variant"] != variant):
            raise ValueError(
                f"主表里同名角色指向不同骨架: {name} -> "
                f"{previous['unit']}_{previous['variant']} / {unit}_{variant}"
            )
        characters[name] = entry
    return [characters[name] for name in sorted(characters)], skipped


def build_document(characters: list[dict[str, str]], source: dict[str, Any]) -> dict[str, Any]:
    """组装派生文档。

    Args:
        characters: :func:`parse_chapter_rows` 的结果。
        source: 来源信息（asset、bundle、sha256、sheet）。

    Returns:
        含 schema、game、source、count 与 characters 的文档。
    """
    rows = [
        {"name": row["name"], "unit": row["unit"], "variant": row["variant"]}
        for row in characters
    ]
    return {"schema": SCHEMA, "game": GAME, "source": source, "count": len(rows), "characters": rows}


def _read_json(path: Path) -> Any:
    """读 JSON；缺文件时报出具体路径。"""
    if not path.is_file():
        raise FileNotFoundError(f"缺少文件: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _active_index(library_root: Path) -> tuple[Path, dict[str, Any]]:
    """按库清单找到 TSKX 的活动代际索引与游戏标记。

    Args:
        library_root: 资源库根。

    Returns:
        ``(索引路径, 库清单里的 tskx 游戏行)``。
    """
    manifest = _read_json(library_root / "manifest.json")
    games = manifest.get("games") if isinstance(manifest, dict) else None
    if not isinstance(games, list):
        raise ValueError("manifest.games 必须是数组")
    game = next((item for item in games if isinstance(item, dict) and item.get("id") == GAME), None)
    if not game or not game.get("generation"):
        raise ValueError("库清单里没有激活的 TSKX 资料")
    index_path = library_root / GAME / "index" / f"{game['generation']}.json"
    return index_path, game


def _chapter_entry(index: dict[str, Any]) -> dict[str, Any]:
    """在代际索引里找 ADV 主表条目。"""
    entries = index.get("entries") if isinstance(index, dict) else None
    if not isinstance(entries, list):
        raise ValueError("索引 entries 必须是数组")
    for entry in entries:
        if isinstance(entry, dict) and entry.get("key") == CHAPTER_ASSET:
            return entry
    raise ValueError(f"索引里没有 {CHAPTER_ASSET}")


def _chapter_tree(bundle_path: Path) -> dict[str, Any]:
    """从 bundle 里读出 ``Master.chapter`` 的类型树。

    UnityPy 只在真正解析时才需要，放在函数里导入，纯函数测试不依赖它。
    """
    import UnityPy  # noqa: PLC0415 - 可选重依赖，只在需要解析时加载

    environment = UnityPy.load(str(bundle_path))
    for obj in environment.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        try:
            tree = obj.read_typetree()
        except Exception:  # noqa: BLE001 - 读不了的对象跳过，真目标在下面找不到时报错
            continue
        if isinstance(tree, dict) and tree.get("m_Name") == "Master.chapter":
            return tree
    raise ValueError(f"bundle 里没有 Master.chapter: {bundle_path.name}")


def _index_targets(index: dict[str, Any]) -> set[tuple[str, str]]:
    """取索引里三件套齐全的 ``(单位号, 变体)`` 集合。

    只认 HighQuality/general 与 LowQuality/general 下同目录、同主干同时有
    ``.skel.bytes``、``.atlas.txt`` 与位图的骨架。atlas 被官方起错名字的
    个别单位不算齐全，由调用方作为单点缺口报告。
    """
    entries = index.get("entries") or []
    by_dir: dict[str, set[str]] = {}
    for entry in entries:
        key = entry.get("key") if isinstance(entry, dict) else None
        if not isinstance(key, str):
            continue
        slash = key.rfind("/")
        if slash < 0:
            continue
        by_dir.setdefault(key[:slash], set()).add(key)

    targets: set[tuple[str, str]] = set()
    pattern = re.compile(
        r"^Assets/AssetBundles/Characters/(?:HighQuality|LowQuality)/(?:general|adult)/"
        r"ch_(\d{7})/ch_\1_([a-z0-9]+)\.skel\.bytes$",
    )
    for directory, keys in by_dir.items():
        for key in keys:
            match = pattern.match(key)
            if not match:
                continue
            unit, variant = match.group(1), match.group(2)
            stem = f"{directory}/ch_{unit}_{variant}"
            if f"{stem}{ATLAS_SUFFIX}" not in keys:
                continue
            if not any(f"{stem}{ext}" in keys for ext in (".png", ".webp")):
                continue
            targets.add((unit, variant))
    return targets


def build_table(library_root: Path, cache_dir: Path) -> tuple[dict[str, Any], list[tuple[str, str]]]:
    """生成文档，并返回库内缺件的目标列表。

    Args:
        library_root: 资源库根。
        cache_dir: bundle 缓存目录。

    Returns:
        ``(派生文档, 缺件目标列表)``。
    """
    index_path, _game = _active_index(library_root)
    index = _read_json(index_path)
    entry = _chapter_entry(index)
    bundles = entry.get("source_bundles") or []
    if not bundles:
        raise ValueError(f"{CHAPTER_ASSET} 没有 source_bundles")
    bundle_name = str(bundles[0].get("name") or "")
    if not bundle_name:
        raise ValueError(f"{CHAPTER_ASSET} 的 source_bundles[0].name 为空")
    bundle_path = cache_dir / bundle_name
    if not bundle_path.is_file():
        raise FileNotFoundError(f"缓存里没有 {bundle_name}: {bundle_path}")
    digest = hashlib.sha256(bundle_path.read_bytes()).hexdigest()
    expected = str(bundles[0].get("sha256") or "")
    if expected and expected != digest:
        raise ValueError(f"bundle 校验不一致: {bundle_name} 索引 {expected} 实际 {digest}")

    tree = _chapter_tree(bundle_path)
    sheets = tree.get("settingList") or []
    if not isinstance(sheets, list) or not sheets:
        raise ValueError("Master.chapter.settingList 为空")
    rows = sheets[0].get("rows") if isinstance(sheets[0], dict) else None
    characters, skipped = parse_chapter_rows(rows or [])
    document = build_document(characters, {
        "asset": CHAPTER_ASSET,
        "bundle": bundle_name,
        "sha256": digest,
        "sheet": SHEET,
    })
    present = _index_targets(index)
    missing = sorted({
        (row["unit"], row["variant"]) for row in characters
        if (row["unit"], row["variant"]) not in present
    })
    if skipped:
        detail = ", ".join(f"{key}={value}" for key, value in sorted(skipped.items()))
        print(f"跳过行: {detail}")
    return document, missing


def main(argv: list[str] | None = None) -> int:
    """命令行入口。

    Args:
        argv: 参数列表；省略时读 ``sys.argv``。

    Returns:
        进程退出码。
    """
    parser = argparse.ArgumentParser(description="从 TSKX Master.chapter 生成角色名→立绘表")
    parser.add_argument("--library-root", type=Path, default=Path("data/library-root"))
    parser.add_argument("--cache", type=Path, default=Path("data/cache/tskx/bundle"))
    parser.add_argument("--out", type=Path, default=None, help="缺省写到 <library-root>/derived/tskx/chara-table.json")
    args = parser.parse_args(argv)

    document, missing = build_table(args.library_root, args.cache)
    out = args.out or args.library_root / "derived" / GAME / "chara-table.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    missing_targets = set(missing)
    missing_names = [
        row for row in document["characters"]
        if (row["unit"], row["variant"]) in missing_targets
    ]
    print(f"名字 {document['count']} 条 → {out}")
    print(f"库内齐全 {document['count'] - len(missing_names)} 条，缺 {len(missing_names)} 条（{len(missing_targets)} 个骨架）")
    for unit, variant in missing:
        names = "、".join(row["name"] for row in missing_names if (row["unit"], row["variant"]) == (unit, variant))
        print(f"  缺件 {unit}_{variant}: {names}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
