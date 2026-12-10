# -*- coding: utf-8 -*-
"""TSKX 官方更新清单:按单位展开资源类别,X/非 X 分层,缺称号登记为问题。

本模块只消费官方 catalog 重建的下载清单(``<game>.download.json``),不把
本地离线快照当作更新范围来源。清单回答三件事:

1. 每次官方更新新增了哪些单位;
2. 每个单位应有哪些资源类别,哪些层已提供、哪些层是 X(adult)版;
3. 哪些必选资源或称号缺失。缺失写进清单的 ``errors``/``warnings``,不静默通过。

官方 catalog 没有单位名:名字来自资源库当前代际的 ``book.json``(游戏内图鉴)。
新单位第一次出现时图鉴里还没有它,缺名登记为警告并提示重新导入图鉴;图鉴里
有该单位却没有名字才算清单损坏。``--titles`` 仍可显式传入人工整理的名字表,
但不再作为默认兜底。

下载范围按类别收窄:默认只真正下载头像(``avatar``)与基本立绘(``portrait``),
其余类别只记入清单;``--download full`` 才扩展到全部必选类别。

类别基线按有角色剧情的单位确定:头像、基本立绘、静态立绘、Cutin、图鉴动画、
剧情章、剧情语音、图鉴语音八类为必选;SD 只有部分单位有,列为可选。
必选类别只认 ``HighQuality``;X 层(``adult``)存在时单独记录,下载时一并精准
拉取,不把 LowQuality 或其它质量层混进必选范围。
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

#: 类别顺序固定,清单与文档都按这个顺序输出。
CATEGORY_ORDER = (
    "avatar",
    "portrait",
    "still",
    "cutin",
    "anim",
    "story",
    "voice",
    "bookVoice",
    "sd",
)


@dataclass(frozen=True)
class CategorySpec:
    """一个资源类别的清单口径。

    Attributes:
        name: 类别名。
        mandatory: 是否属于更新必选类别。
        basic: 是否属于默认实际下载的最小集合(头像 + 基本立绘)。
        has_quality: 路径里是否带 ``HighQuality``/``LowQuality`` 质量段。
        has_layer: 路径里是否带 ``general``/``adult`` 层段。
        required_layers: 必选层级键;空元组表示不要求任何层。
        paths: 人读的官方路径模式,写进清单与文档。
    """

    name: str
    mandatory: bool
    basic: bool
    has_quality: bool
    has_layer: bool
    required_layers: tuple[str, ...]
    paths: str


#: 资源类别表。路径模式只描述官方下载清单里的 location key。
CATEGORY_SPECS: dict[str, CategorySpec] = {
    "avatar": CategorySpec(
        "avatar", True, True, False, True, ("general",),
        "Assets/AssetBundles/Sprites/Chara/**/chara_<unit>_*.png 与 chara_<unit>.png",
    ),
    "portrait": CategorySpec(
        "portrait", True, True, True, True, ("HighQuality/general",),
        "Assets/AssetBundles/Characters/HighQuality/{general,adult}/ch_<unit>/",
    ),
    "still": CategorySpec(
        "still", True, False, False, False, ("general",),
        "Assets/AssetBundles/Stills/st_<unit>/",
    ),
    "cutin": CategorySpec(
        "cutin", True, False, True, True, ("HighQuality/general",),
        "Assets/AssetBundles/Cutin/Characters/HighQuality/{general,adult}/<unit>/",
    ),
    "anim": CategorySpec(
        "anim", True, False, True, True, ("HighQuality/general",),
        "Assets/AssetBundles/GachaCharaAnim/HighQuality/{general,adult}/tf_<unit>/",
    ),
    "story": CategorySpec(
        "story", True, False, False, False, ("general",),
        "Assets/Adventure/ImportChara/<unit>.chapter.asset",
    ),
    "voice": CategorySpec(
        "voice", True, False, False, False, ("general",),
        "Assets/AssetBundles/Sound/Voice/ImportChara/<unit>/",
    ),
    "bookVoice": CategorySpec(
        "bookVoice", True, False, False, False, ("general",),
        "Assets/AssetBundles/Sound/Voice/<unit>/",
    ),
    "sd": CategorySpec(
        "sd", False, False, True, True, (),
        "Assets/AssetBundles/CharactersSD/sd_<unit>/、"
        "Assets/AssetBundles/Sisters/{HighQuality,LowQuality}/sd_<unit>/、"
        "Assets/AssetBundles/Sprites/Chara/**/sd_<unit>_*.png",
    ),
}

#: 更新必选类别:八个类别缺一即问题。
MANDATORY_CATEGORIES = frozenset(
    name for name, spec in CATEGORY_SPECS.items() if spec.mandatory
)

#: 默认实际下载的最小集合:头像 + 基本立绘。
BASIC_CATEGORIES = frozenset(
    name for name, spec in CATEGORY_SPECS.items() if spec.basic
)

_RE_STORY = re.compile(r"^Assets/Adventure/ImportChara/(\d{7})\.chapter\.asset$")
_RE_VOICE = re.compile(r"^Assets/AssetBundles/Sound/Voice/ImportChara/(\d{7})/")
_RE_BOOK_VOICE = re.compile(r"^Assets/AssetBundles/Sound/Voice/(\d{7})/")
_RE_STILL = re.compile(r"^Assets/AssetBundles/Stills/st_(\d{7})(?:/|$)")
_RE_PORTRAIT = re.compile(
    r"^Assets/AssetBundles/Characters/(HighQuality|LowQuality)/(general|adult)/ch_(\d{7})/"
)
_RE_CUTIN = re.compile(
    r"^Assets/AssetBundles/Cutin/Characters/(HighQuality|LowQuality)/(general|adult)/(\d{7})/"
)
_RE_ANIM = re.compile(
    r"^Assets/AssetBundles/GachaCharaAnim/(HighQuality|LowQuality)/(general|adult)/tf_(\d{7})/"
)
_RE_AVATAR = re.compile(
    r"^Assets/AssetBundles/Sprites/Chara/(?:[^/]+/)*chara_(\d{7})(?:_\d+_\d+)?\.png$"
)
_RE_SD_SPRITE = re.compile(
    r"^Assets/AssetBundles/Sprites/Chara/(?:[^/]+/)*sd_(\d{7})(?:_\d+_\d+)?\.png$"
)
_RE_SD_CHARACTERS = re.compile(r"^Assets/AssetBundles/CharactersSD/sd_(\d{7})(?:/|\.png$)")
_RE_SD_SISTERS = re.compile(
    r"^Assets/AssetBundles/Sisters/(HighQuality|LowQuality)/sd_(\d{7})/"
)


def layer_name(quality: str | None, layer: str) -> str:
    """把质量段与层段合成清单里的层级键。

    Args:
        quality: ``HighQuality``/``LowQuality``;无质量段的类别传 ``None``。
        layer: ``general`` 或 ``adult``。

    Returns:
        str: 有质量段时为 ``<quality>/<layer>``,否则为 ``<layer>``。

    Complexity:
        时间/空间 O(1)。
    """
    return f"{quality}/{layer}" if quality else layer


def categorize_key(key: str) -> tuple[str, str, str | None, str] | None:
    """按官方 location key 判定单位、类别、质量与层。

    Args:
        key: 官方下载清单里的资源键。

    Returns:
        tuple | None: ``(unit_id, category, quality, layer)``。不是角色资源时返回
        ``None``。``quality`` 只有立绘/Cutin/动画/Sisters 带,其余类别为 ``None``;
        ``layer`` 对无层段类别固定为 ``general``。

    Complexity:
        时间 O(len(key)),空间 O(1)。
    """
    if not isinstance(key, str) or not key:
        return None

    match = _RE_STORY.match(key)
    if match:
        return match.group(1), "story", None, "general"

    match = _RE_VOICE.match(key)
    if match:
        return match.group(1), "voice", None, "general"

    match = _RE_BOOK_VOICE.match(key)
    if match:
        return match.group(1), "bookVoice", None, "general"

    match = _RE_STILL.match(key)
    if match:
        return match.group(1), "still", None, "general"

    match = _RE_PORTRAIT.match(key)
    if match:
        return match.group(3), "portrait", match.group(1), match.group(2)

    match = _RE_CUTIN.match(key)
    if match:
        return match.group(3), "cutin", match.group(1), match.group(2)

    match = _RE_ANIM.match(key)
    if match:
        return match.group(3), "anim", match.group(1), match.group(2)

    match = _RE_SD_SPRITE.match(key)
    if match:
        layer = "adult" if "/adult/" in key else "general"
        return match.group(1), "sd", None, layer

    match = _RE_SD_CHARACTERS.match(key)
    if match:
        return match.group(1), "sd", None, "general"

    match = _RE_SD_SISTERS.match(key)
    if match:
        return match.group(2), "sd", match.group(1), "general"

    match = _RE_AVATAR.match(key)
    if match:
        layer = "adult" if "/adult/" in key else "general"
        return match.group(1), "avatar", None, layer

    return None


def _book_units(book: Mapping[str, Any] | Iterable[Mapping[str, Any]] | None) -> dict[str, Mapping[str, Any]]:
    """把 ``book.json`` 文档或单位列表整理成 ``unitId -> 单位`` 映射。

    Args:
        book: ``book.json`` 文档、单位列表或 ``None``。

    Returns:
        dict[str, Mapping]: 字符串单位号到单位记录的映射。

    Complexity:
        时间 O(单位数),空间 O(单位数)。
    """
    if book is None:
        return {}
    rows = book.get("units") if isinstance(book, Mapping) else book
    if not isinstance(rows, Iterable):
        return {}
    result: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        unit_id = str(row.get("unitId") or "")
        # 常规单位是 7 位；社区名册里有 6 位特殊单位（如 600102），
        # 不能因为位数不同就把它从对账里丢掉。
        if re.fullmatch(r"\d{6,7}", unit_id):
            result[unit_id] = row
    return result


def _title_units(titles: Mapping[str, Any] | None) -> dict[str, Mapping[str, Any]]:
    """从称号快照里取出 ``unitId -> 记录`` 映射。

    Args:
        titles: ``unit-titles.json`` 文档或 ``None``。

    Returns:
        dict[str, Mapping]: 只保留合法 7 位单位号的记录。

    Complexity:
        时间 O(记录数),空间 O(记录数)。
    """
    if not isinstance(titles, Mapping):
        return {}
    rows = titles.get("units")
    if not isinstance(rows, Mapping):
        return {}
    return {
        str(unit_id): row
        for unit_id, row in rows.items()
        if isinstance(row, Mapping) and re.fullmatch(r"\d{7}", str(unit_id))
    }


def load_unit_titles(path: str | Path) -> dict[str, Any]:
    """读取并校验称号兜底快照。

    Args:
        path: ``unit-titles.json`` 路径。

    Returns:
        dict[str, Any]: 已校验的文档。

    Raises:
        FileNotFoundError: 文件不存在。
        ValueError: 顶层结构、单位号或称号字段不合法。

    Complexity:
        时间/空间 O(文件大小)。
    """
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"称号快照不存在: {file_path}")
    try:
        document = json.loads(file_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"称号快照不是合法 JSON: {file_path}") from exc
    if not isinstance(document, dict) or not isinstance(document.get("units"), dict):
        raise ValueError(f"称号快照缺少 units 对象: {file_path}")
    for unit_id, row in document["units"].items():
        if not re.fullmatch(r"\d{7}", str(unit_id)):
            raise ValueError(f"称号快照单位号必须是 7 位数字: {unit_id!r}")
        if not isinstance(row, dict):
            raise ValueError(f"称号快照 {unit_id} 的记录必须是对象")
        if not str(row.get("title") or "").strip():
            raise ValueError(f"称号快照 {unit_id} 缺少非空 title")
    return document


def apply_unit_titles(
    units: list[dict[str, Any]], titles: Mapping[str, Any] | None
) -> list[dict[str, Any]]:
    """用称号快照补齐单位记录里的空 ``unitName``。

    只填空值,不覆盖图鉴/游戏接口已有的称号。记录里带 ``characterName`` 时先做
    角色名比对,不一致则跳过,避免内部号与 Wiki 号错位时写错称号。

    Args:
        units: ``book.json`` 的单位列表,就地修改。
        titles: 称号快照文档。

    Returns:
        list[dict[str, Any]]: 实际补写称号的单位记录(按单位号排序)。

    Complexity:
        时间 O(单位数),空间 O(补写数)。
    """
    by_id = _title_units(titles)
    filled: list[dict[str, Any]] = []
    for unit in units:
        if str(unit.get("unitName") or "").strip():
            continue
        unit_id = str(unit.get("unitId") or "")
        record = by_id.get(unit_id)
        if record is None:
            continue
        expected_name = str(record.get("characterName") or "").strip()
        actual_name = str(unit.get("characterName") or "").strip()
        if expected_name and actual_name and expected_name != actual_name:
            continue
        title = str(record.get("title") or "").strip()
        if not title:
            continue
        unit["unitName"] = title
        unit["unitNameSource"] = str(record.get("source") or "unit-titles.json")
        filled.append(unit)
    filled.sort(key=lambda item: str(item.get("unitId") or ""))
    return filled


def _entry_signature(entry: Mapping[str, Any]) -> str:
    """计算一条清单条目的身份行:键 + 排序后的包名。

    Args:
        entry: 下载清单条目。

    Returns:
        str: ``<key>\\t<comma-joined bundle names>``。

    Complexity:
        时间 O(引用数),空间 O(引用数)。
    """
    names = sorted(
        str(ref.get("name") or "")
        for ref in entry.get("bundle_refs") or []
        if str(ref.get("name") or "")
    )
    return f"{str(entry.get('key') or '')}\t{','.join(names)}"


def _fingerprint(entries: Iterable[Mapping[str, Any]]) -> str:
    """对一组条目做稳定摘要,用于发现键集合或包名变化。

    Args:
        entries: 同一单位、类别、层的清单条目。

    Returns:
        str: 排序后身份行的 SHA-256 前 16 位。

    Complexity:
        时间 O(条目数 × 引用数),空间 O(条目数)。
    """
    lines = sorted(_entry_signature(entry) for entry in entries)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]


def _bundle_names(entry: Mapping[str, Any]) -> frozenset[str]:
    """取出条目引用的官方包名集合。"""
    return frozenset(
        str(ref.get("name") or "")
        for ref in entry.get("bundle_refs") or []
        if str(ref.get("name") or "")
    )


def _library_index(
    library_entries: Iterable[Mapping[str, Any]] | None,
) -> tuple[dict[str, frozenset[str]], dict[tuple[str, str, str], set[str]]]:
    """整理当前库索引里的键与分层包摘要。

    Args:
        library_entries: 当前代际索引条目;``None`` 表示不做已下载/内容对比。

    Returns:
        tuple: ``(键 -> 官方包名集合, (单位, 类别, 层) -> 包摘要集合)``。
        包摘要优先用 ``sha256``;缺失时退回包名,避免把空摘要当成相同内容。

    Complexity:
        时间 O(索引条目数),空间 O(索引条目数)。
    """
    by_key: dict[str, frozenset[str]] = {}
    by_layer: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for entry in library_entries or ():
        key = str(entry.get("key") or "")
        if not key:
            continue
        by_key[key] = frozenset(
            str(ref.get("name") or "")
            for ref in entry.get("source_bundles") or []
            if str(ref.get("name") or "")
        )
        info = categorize_key(key)
        if info is None:
            continue
        unit_id, category, quality, layer = info
        digests = {
            str(ref.get("sha256") or ref.get("name") or "")
            for ref in entry.get("source_bundles") or []
        }
        digests.discard("")
        if digests:
            by_layer[(unit_id, category, layer_name(quality, layer))].update(digests)
    return by_key, by_layer


def _required_for(spec: CategorySpec, unit_is_new: bool) -> bool:
    """判断某类别对该单位是否必选。

    ``story`` 只对新单位强制:老单位里存在像 1006001 这样没有角色章的初始单位,
    不能把既有例外当成新更新错误。其余必选类别对所有单位都要求。
    """
    if not spec.mandatory:
        return False
    if spec.name == "story" and not unit_is_new:
        return False
    return True


def _resolve_title(
    book_unit: Mapping[str, Any] | None,
    title_record: Mapping[str, Any] | None,
) -> tuple[str, str, str | None]:
    """按图鉴优先、快照兜底的顺序解析单位称号。

    Args:
        book_unit: ``book.json`` 里的单位记录;新单位可能为 ``None``。
        title_record: ``unit-titles.json`` 里的记录;可能为 ``None``。

    Returns:
        tuple: ``(称号, 来源, 冲突说明)``。来源为 ``book``、
        ``unit-titles.json`` 或 ``missing``;两边都有但不同时第三项为说明文本。

    Complexity:
        时间/空间 O(称号长度)。
    """
    book_title = str((book_unit or {}).get("unitName") or "").strip()
    fallback_title = str((title_record or {}).get("title") or "").strip()
    mismatch = None
    if book_title and fallback_title and book_title != fallback_title:
        mismatch = f"图鉴称号 {book_title!r} 与称号快照 {fallback_title!r} 不一致"
    if book_title:
        return book_title, "book", mismatch
    if fallback_title:
        return fallback_title, "unit-titles.json", mismatch
    return "", "missing", mismatch


def _unit_record(
    unit_id: str,
    grouped: Mapping[tuple[str, str, str], list[Mapping[str, Any]]],
    book_unit: Mapping[str, Any] | None,
    title_record: Mapping[str, Any] | None,
    library_keys: Mapping[str, frozenset[str]] | None,
    library_layers: Mapping[tuple[str, str, str], set[str]],
) -> dict[str, Any]:
    """构造一个单位的清单记录。"""
    is_new = book_unit is None
    title, title_source, title_mismatch = _resolve_title(book_unit, title_record)
    character_name = str(
        (book_unit or {}).get("characterName")
        or (title_record or {}).get("characterName")
        or ""
    ).strip()

    categories: dict[str, Any] = {}
    for name in CATEGORY_ORDER:
        spec = CATEGORY_SPECS[name]
        layers: dict[str, Any] = {}
        for layer in sorted(
            (key[2] for key in grouped if key[0] == unit_id and key[1] == name),
            key=lambda value: (0 if "general" in value else 1, value),
        ):
            rows = grouped[(unit_id, name, layer)]
            downloaded = (
                sum(1 for row in rows if str(row.get("key") or "") in library_keys)
                if library_keys is not None
                else None
            )
            layers[layer] = {
                "count": len(rows),
                "fingerprint": _fingerprint(rows),
                "bundles": len({
                    bundle
                    for row in rows
                    for bundle in _bundle_names(row)
                }),
                "sample": sorted(str(row.get("key") or "") for row in rows)[:3],
                "downloaded": downloaded,
            }

        record: dict[str, Any] = {
            "present": bool(layers),
            "required": _required_for(spec, is_new),
            "requiredLayers": list(spec.required_layers),
            "layers": layers,
        }
        if spec.has_layer:
            general_key = layer_name("HighQuality" if spec.has_quality else None, "general")
            adult_key = layer_name("HighQuality" if spec.has_quality else None, "adult")
            general_digests = library_layers.get((unit_id, name, general_key), set())
            adult_digests = library_layers.get((unit_id, name, adult_key), set())
            distinct = None
            if general_digests and adult_digests:
                distinct = general_digests != adult_digests
            record["x"] = {
                "present": adult_key in layers,
                "distinct": distinct,
            }
        categories[name] = record

    problems: list[dict[str, Any]] = []
    if not title:
        if book_unit is None:
            # 官方 catalog 不提供单位名：新单位不在图鉴里时，名字只能等下一次
            # 图鉴导入。下载本身不受影响，登记为警告而不是让更新失败。
            problems.append({
                "code": "missing_title",
                "severity": "warning",
                "unitId": int(unit_id),
                "category": "title",
                "message": (
                    f"{unit_id} 是官方清单里的新单位，资源库图鉴还没有它的名字；"
                    "先启动游戏导入一次图鉴，名字会随图鉴数据补齐"
                ),
            })
        else:
            problems.append({
                "code": "missing_title",
                "severity": "error",
                "unitId": int(unit_id),
                "category": "title",
                "message": f"{unit_id} 的图鉴记录缺少称号(unitName)",
            })
    if title_mismatch:
        problems.append({
            "code": "title_mismatch",
            "severity": "warning",
            "unitId": int(unit_id),
            "category": "title",
            "message": f"{unit_id}: {title_mismatch}",
        })

    return {
        "unitId": int(unit_id),
        "characterName": character_name,
        "unitName": title,
        "unitNameSource": title_source,
        "inBook": book_unit is not None,
        "new": is_new,
        "categories": categories,
        "problems": problems,
    }


def build_update_manifest(
    entries: Iterable[Mapping[str, Any]],
    *,
    book: Mapping[str, Any] | Iterable[Mapping[str, Any]] | None = None,
    titles: Mapping[str, Any] | None = None,
    library_entries: Iterable[Mapping[str, Any]] | None = None,
    units: Iterable[str | int] | None = None,
    source: Mapping[str, Any] | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """按官方下载清单展开一次更新的完整资源盘点。

    Args:
        entries: 官方 catalog 重建的下载清单条目。
        book: ``book.json`` 文档或单位列表;用于识别新单位与取已有称号。
        titles: 可选的 ``unit-titles.json`` 文档;只在调用方显式传入时覆盖图鉴
            缺名,默认不参与。
        library_entries: 当前代际索引条目;用于记录已下载数量与 X 层是否同内容。
        units: 只保留这些单位号(调试用);``None`` 表示全部。
        source: 写进清单的来源说明(下载清单路径、版本、代际等)。
        generated_at: 生成时间;``None`` 用当前 UTC 时间,测试可传固定值。

    Returns:
        dict[str, Any]: schema 1 更新清单。``errors`` 只放必须修的问题,
        ``warnings`` 放既有例外与称号冲突。

    Raises:
        ValueError: ``entries`` 里有非对象条目。

    Complexity:
        时间 O(清单条目数 + 库索引条目数 + 单位数 × 类别数),空间 O(清单条目数)。
    """
    rows: list[Mapping[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise ValueError("下载清单条目必须是对象")
        rows.append(entry)

    grouped: dict[tuple[str, str, str], list[Mapping[str, Any]]] = defaultdict(list)
    story_units: set[str] = set()
    for entry in rows:
        info = categorize_key(str(entry.get("key") or ""))
        if info is None:
            continue
        unit_id, category, quality, layer = info
        grouped[(unit_id, category, layer_name(quality, layer))].append(entry)
        if category == "story":
            story_units.add(unit_id)

    book_by_id = _book_units(book)
    title_by_id = _title_units(titles)
    catalog_units = set(grouped)
    # 名册有、官方下载清单没有的单位单独列出。它们仍留在盘点里，
    # 但数量差要作为警告出现，不能静默消失。
    book_only = sorted((set(book_by_id) - catalog_units) - story_units)
    unit_ids = sorted(set(book_by_id) | story_units)
    if units is not None:
        wanted = {str(unit) for unit in units}
        unit_ids = [unit_id for unit_id in unit_ids if unit_id in wanted]

    library_keys: dict[str, frozenset[str]] | None = None
    library_layers: dict[tuple[str, str, str], set[str]] = {}
    if library_entries is not None:
        library_keys, library_layers = _library_index(library_entries)
    unit_records = [
        _unit_record(
            unit_id,
            grouped,
            book_by_id.get(unit_id),
            title_by_id.get(unit_id),
            library_keys,
            library_layers,
        )
        for unit_id in unit_ids
    ]

    manifest: dict[str, Any] = {
        "schema": 1,
        "game": "tskx",
        "generatedAt": generated_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": dict(source or {}),
        "categories": {
            name: {
                "mandatory": spec.mandatory,
                "basic": spec.basic,
                "hasQuality": spec.has_quality,
                "hasLayer": spec.has_layer,
                "requiredLayers": list(spec.required_layers),
                "paths": spec.paths,
            }
            for name, spec in CATEGORY_SPECS.items()
        },
        "units": unit_records,
    }
    problems = validate_update_manifest(manifest)
    for unit_id in book_only:
        unit = book_by_id.get(unit_id) or {}
        name = str(unit.get("characterName") or unit.get("unitName") or "").strip()
        label = f"{unit_id} {name}".strip()
        problems.append({
            "code": "not_in_catalog",
            "severity": "warning",
            "unitId": int(unit_id),
            "category": "unit",
            "message": (
                f"{label} 在资源库名册里，但官方下载清单没有；"
                "保留名册记录，不参与本次更新范围"
            ),
        })
    manifest["problems"] = problems
    manifest["errors"] = [p for p in problems if p["severity"] == "error"]
    manifest["warnings"] = [p for p in problems if p["severity"] == "warning"]

    category_summary: dict[str, dict[str, int]] = {}
    for name in CATEGORY_ORDER:
        present = [u for u in unit_records if u["categories"][name]["present"]]
        required = [u for u in unit_records if u["categories"][name]["required"]]
        missing = [u for u in required if not u["categories"][name]["present"]]
        category_summary[name] = {
            "unitsWithResources": len(present),
            "unitsRequired": len(required),
            "unitsMissing": len(missing),
        }
    manifest["summary"] = {
        "units": len(unit_records),
        "newUnits": [u["unitId"] for u in unit_records if u["new"]],
        "missingTitles": [
            u["unitId"] for u in unit_records if not u["unitName"]
        ],
        "errors": len(manifest["errors"]),
        "warnings": len(manifest["warnings"]),
        "bookOnlyUnits": book_only,
        "categories": category_summary,
    }
    return manifest


def validate_update_manifest(manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    """校验更新清单里的必选资源与称号。

    新单位缺任何必选类别报 ``error``;既有单位缺类别报 ``warning``(既有例外不能
    阻断更新,但要在报告里看得见)。称号缺失按单位是否已进图鉴区分:图鉴里有却
    没名字是 ``error``,官方清单里新出现、图鉴还没收录的单位是 ``warning``。

    Args:
        manifest: :func:`build_update_manifest` 产出的清单。

    Returns:
        list[dict[str, Any]]: 按严重程度、单位号、类别排序的问题列表。

    Complexity:
        时间 O(单位数 × 类别数),空间 O(问题数)。
    """
    problems: list[dict[str, Any]] = []
    for unit in manifest.get("units") or ():
        if not isinstance(unit, Mapping):
            continue
        unit_id = int(unit.get("unitId") or 0)
        is_new = bool(unit.get("new"))
        for problem in unit.get("problems") or ():
            if isinstance(problem, Mapping):
                problems.append(dict(problem))
        for name in CATEGORY_ORDER:
            record = (unit.get("categories") or {}).get(name)
            if not isinstance(record, Mapping) or not record.get("required"):
                continue
            layers = record.get("layers") or {}
            missing = [
                layer for layer in record.get("requiredLayers") or ()
                if layer not in layers
            ]
            if not missing:
                continue
            problems.append({
                "code": "missing_resources",
                "severity": "error" if is_new else "warning",
                "unitId": unit_id,
                "category": name,
                "layers": missing,
                "message": (
                    f"{unit_id} 缺少必选类别 {name} 的层 {', '.join(missing)}"
                    + ("(新单位)" if is_new else "(既有单位,登记为警告)")
                ),
            })
    problems.sort(key=lambda item: (
        0 if item.get("severity") == "error" else 1,
        int(item.get("unitId") or 0),
        str(item.get("category") or ""),
        str(item.get("code") or ""),
    ))
    return problems


def select_update_entries(
    entries: Iterable[Mapping[str, Any]],
    *,
    units: Iterable[str | int],
    categories: Iterable[str] | None = None,
    library_entries: Iterable[Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """挑出真正需要下载的官方条目。

    必选类别只认 ``HighQuality``;头像/SD 等无质量段的类别按路径判定。传入
    ``library_entries`` 时跳过已入库且官方包名未变化的键,实现增量下载;不传则
    返回所选类别的全部条目。

    Args:
        entries: 官方下载清单条目。
        units: 单位号集合;必填,避免把敌人或非角色资源当成更新范围。
        categories: 要下载的类别;``None`` 表示全部必选类别。
        library_entries: 当前代际索引条目;``None`` 表示不做增量对比。

    Returns:
        list[dict[str, Any]]: 按键排序的待下载条目。

    Raises:
        ValueError: ``categories`` 含未知类别。

    Complexity:
        时间 O(清单条目数),空间 O(待下载条目数)。
    """
    selected_categories = set(categories) if categories is not None else set(MANDATORY_CATEGORIES)
    unknown = selected_categories - set(CATEGORY_SPECS)
    if unknown:
        raise ValueError(f"未知资源类别: {', '.join(sorted(unknown))}")
    unit_set = {str(unit) for unit in units}
    library_keys: dict[str, frozenset[str]] | None = None
    if library_entries is not None:
        library_keys, _ = _library_index(library_entries)

    selected: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        info = categorize_key(str(entry.get("key") or ""))
        if info is None:
            continue
        unit_id, category, quality, _layer = info
        if unit_id not in unit_set or category not in selected_categories:
            continue
        spec = CATEGORY_SPECS[category]
        if spec.has_quality and quality != "HighQuality":
            continue
        key = str(entry.get("key") or "")
        if library_keys is not None and key in library_keys:
            official_bundles = _bundle_names(entry)
            if not official_bundles or official_bundles == library_keys[key]:
                continue
        selected.append(dict(entry))
    selected.sort(key=lambda item: str(item.get("key") or ""))
    return selected


def _selected_keys(entries: Iterable[Mapping[str, Any]], *, units: Iterable[str | int],
                   categories: Iterable[str]) -> list[str]:
    """按类别与单位取键列表(不做增量对比)。"""
    return [
        str(entry.get("key") or "")
        for entry in select_update_entries(entries, units=units, categories=categories)
    ]


def mandatory_keys(
    entries: Iterable[Mapping[str, Any]], units: Iterable[str | int]
) -> list[str]:
    """返回八个必选类别的全部键(仅 HighQuality,含已存在的 adult 层)。

    Args:
        entries: 官方下载清单条目。
        units: 单位号集合。

    Returns:
        list[str]: 排序后的键列表。

    Complexity:
        时间 O(清单条目数),空间 O(键数)。
    """
    return _selected_keys(entries, units=units, categories=MANDATORY_CATEGORIES)


def basic_keys(
    entries: Iterable[Mapping[str, Any]], units: Iterable[str | int]
) -> list[str]:
    """返回头像与基本立绘的键列表。

    Args:
        entries: 官方下载清单条目。
        units: 单位号集合。

    Returns:
        list[str]: 排序后的键列表。

    Complexity:
        时间 O(清单条目数),空间 O(键数)。
    """
    return _selected_keys(entries, units=units, categories=BASIC_CATEGORIES)
