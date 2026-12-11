# -*- coding: utf-8 -*-
"""TSKX 的清单、下载计划、纯数据扩展与 Utage 剧情解析。

剧情扫描保留 B0 的不可播边界；convert/native_ui 仍是显式占位。
"""

from __future__ import annotations

import difflib
import email.utils
import hashlib
import json
import math
import os
import re
import urllib.error
import urllib.request
import copy
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from core.catalog.addressables import Catalog
from core.library.report import StoryCoverage
from core.library.schema import IndexEntry
from core.module import BundleRef, Ctx, DownloadPlan, PlanEntry
from games.tskx.book_rules import (
    character_id_for,
    is_story_voice,
    voice_name_for,
    voice_suffix,
    voice_suffix_names,
)
from games.tskx.classify import SECTION_KIND, SKIP_SECTIONS, SUB_KIND, classify as classify_key
from games.tskx.story_assets import merge_asset_refs, program_asset_refs
from games.tskx.unit_evidence import (
    chapter_aliases,
    chapter_units,
    character_art_units,
    qualified_rows,
)


CDN = "https://dz87n5pasv7ep.cloudfront.net/assetbundle-win/game/"
MAIN_NAME = "catalog_0.0.0.json"
SOUND_NAME = "catalog_sound.bundle"
HASH_NAME = "catalog_0.0.0.hash"

#: 下载清单投影规则版本。分类跳过、条目字段或 bundle 引用规则变化时递增，
#: 让同版本官方目录下的旧清单也重建，而不是继续沿用旧投影。
MANIFEST_RULES_VERSION = 3

# 只接受实测的 Sprites 图鉴路径，Prefabs 下同名 UI 预制体不是图鉴素材。
_ASSET_PREFIX = "Assets/AssetBundles/"
_PICTUREBOOK_PREFIX = _ASSET_PREFIX + "Sprites/PictureBook/"
_STILL_PREFIX = _PICTUREBOOK_PREFIX + "Still/"
_EMBLEM_PREFIX = _PICTUREBOOK_PREFIX + "Emblem/"

#: 与观看层 ``story-start.js`` 一致的收尾清理指令；这些指令之间重复出现的
#: ``endscenario`` 属于同一个分集边界，不另算一集。
_ENDING_CLEANUP_OPS = frozenset({
    "stopbgm", "fadeout", "fadein", "characteroff", "bgoff", "wait", "zoomcamera",
})


def _scenario_number(value: Any) -> int | None:
    """把「第９話」「第9話」这类话数还原成整数，便于旧目录按集合并。"""
    text = str(value or "")
    normalized = "".join(
        chr(ord(char) - 0xFEE0) if "０" <= char <= "９" else char
        for char in text
    )
    match = re.search(r"(\d+)", normalized)
    return int(match.group(1)) if match else None

# 角色维度只认文档 §4.1 列出的数字 id 键形。头像单独保存候选键，
# 这样可以在多层质量或尺寸目录中稳定选出字母序最小的头像。
_ROLE_STORY_RE = re.compile(
    r"^Assets/Adventure/ImportChara/(?P<id>\d+)\.chapter\.asset$"
)
_ROLE_AVATAR_RE = re.compile(
    r"^Assets/AssetBundles/Sprites/Chara/(?:.*/)?"
    r"chara_(?P<id>\d+)_\d+_\d+\.png$"
)
_ROLE_CHARA_RE = re.compile(
    r"^(?P<prefix>Assets/AssetBundles/Characters/[^/]+/[^/]+/"
    r"ch_(?P<id>\d+))(?:/|$)"
)
_ROLE_STILL_RE = re.compile(
    r"^(?P<prefix>Assets/AssetBundles/Stills/"
    r"st_(?P<id>\d+))(?:/|$)"
)
_ROLE_VOICE_RE = re.compile(
    r"^(?P<prefix>Assets/AssetBundles/Sound/Voice/ImportChara/"
    r"(?P<id>\d+))(?:/|$)"
)
_UNIT_RESOURCE_PATTERNS = tuple(re.compile(pattern, re.ASCII) for pattern in (
    r"^Assets/Adventure/ImportChara/(?P<id>\d+)\.chapter\.asset$",
    r"^Assets/AssetBundles/Sprites/Chara/(?:[^/]+/)*chara_(?P<id>\d+)(?:_\d+_\d+)?\.png$",
    r"^Assets/AssetBundles/Characters/[^/]+/[^/]+/ch_(?P<id>\d+)(?:/|$)",
    r"^Assets/AssetBundles/Stills/st_(?P<id>\d+)(?:/|$)",
    r"^Assets/AssetBundles/Sound/Voice/ImportChara/(?P<id>\d+)(?:/|$)",
    r"^Assets/AssetBundles/Sound/Voice/(?P<id>\d+)(?:/|$)",
    r"^Assets/AssetBundles/CharactersSD/sd_(?P<id>\d+)(?:/|\.png$)",
    r"^Assets/AssetBundles/Sisters/(?:HighQuality|LowQuality)/sd_(?P<id>\d+)(?:/|$)",
    r"^Assets/AssetBundles/Sprites/Chara/(?:[^/]+/)*sd_(?P<id>\d+)(?:_\d+_\d+)?\.png$",
))
_UNIT_ID_GROUP_RE = re.compile(r"\d+", re.ASCII)
_UNIT_ANIM_GROUP_RE = re.compile(r"tf_(\d+)", re.ASCII)
_UNIT_CUTIN_KEY_RE = re.compile(
    r"^Assets/AssetBundles/Cutin/Characters/[^/]+/[^/]+/(?P<id>\d+)/", re.ASCII
)
_UNIT_ANIM_KEY_RE = re.compile(
    r"^Assets/AssetBundles/GachaCharaAnim/(?:HighQuality|LowQuality)/"
    r"(?:general|adult)/tf_(?P<id>\d+)/",
    re.ASCII,
)
_UPDATE_CHAPTER_KEY_RE = re.compile(
    r"^Assets/Adventure/(?P<section>MainScenario|ImportChara|[A-Za-z0-9]+EventScenario)/"
    r"(?P<chapter>[A-Za-z0-9_-]+)\.chapter\.asset$",
    re.ASCII,
)


def _catalog_unit_resource_ids(catalog: Any) -> list[str]:
    """从完整 catalog 键表识别角色专属资源 ID，不依赖采集计划的筛选结果。

    Args:
        catalog: 合并的官方主目录与声音目录。

    Returns:
        list[str]: 去重后按数值升序排列的单位 ID。

    Complexity:
        时间 O(K × P)，空间 O(U)，K 为 catalog 键数、P 为固定路径规则数、U 为单位数。
    """
    unit_ids: set[str] = set()

    def add(unit_id: str) -> None:
        number = int(unit_id)
        if number > 0:
            unit_ids.add(str(number))

    for _, key_type, value in catalog.keys:
        if key_type != "str" or not isinstance(value, str):
            continue
        for pattern in _UNIT_RESOURCE_PATTERNS:
            match = pattern.match(value)
            if match:
                add(match.group("id"))
                break
        else:
            info = classify_key(value)
            if not info:
                continue
            if info["kind"] == "cutin":
                match = _UNIT_CUTIN_KEY_RE.match(value)
                if (match and match.group("id") == str(info["group"])
                        and _UNIT_ID_GROUP_RE.fullmatch(str(info["group"]))):
                    add(match.group("id"))
            elif info["kind"] == "anim":
                path_match = _UNIT_ANIM_KEY_RE.match(value)
                group_match = _UNIT_ANIM_GROUP_RE.fullmatch(str(info["group"]))
                if (path_match and group_match
                        and path_match.group("id") == group_match.group(1)):
                    add(group_match.group(1))
    return sorted(unit_ids, key=lambda unit_id: (int(unit_id), unit_id))


def _has_full_catalog_keys(catalog: Any, keys: list[str] | None) -> bool:
    """仅对合并双目录及其完整字符串键选择声明覆盖元数据。

    Args:
        catalog: 单份或合并的 catalog。
        keys: 计划显式选择的字符串键；``None`` 表示全量。

    Returns:
        bool: 合并双目录且选择集合覆盖完整字符串键表时为 ``True``。
    """
    if not isinstance(catalog, _MergedCatalog):
        return False
    if keys is None:
        return True
    if any(not isinstance(key, str) for key in keys):
        return False
    full_keys = {
        value for _, kind, value in catalog.keys
        if kind == "str" and isinstance(value, str)
    }
    return set(keys) == full_keys

_LIBRARY_SECTIONS = [
    {"id": "story", "label": "剧情", "kinds": ["story"]},
    {"id": "chara", "label": "立绘", "kinds": ["chara"]},
    {"id": "picturebook", "label": "图鉴", "kinds": ["picturebook"]},
    {"id": "cutin", "label": "过场", "kinds": ["cutin"]},
    {"id": "anim", "label": "演出", "kinds": ["anim"]},
    {"id": "bg", "label": "背景", "kinds": ["bg"]},
    {"id": "icon", "label": "图标", "kinds": ["icon"]},
    {
        "id": "voice",
        "label": "语音",
        "keyPrefix": "Assets/AssetBundles/Sound/Voice/",
    },
    {
        "id": "bgvoice",
        "label": "背景语音",
        "keyPrefix": "Assets/AssetBundles/Sound/BgVoice/",
    },
    {
        "id": "bgm",
        "label": "音乐",
        "keyPrefix": "Assets/AssetBundles/Sound/Bgm/",
    },
    {
        "id": "se",
        "label": "音效",
        "keyPrefix": "Assets/AssetBundles/Sound/Se/",
    },
    {
        "id": "bgse",
        "label": "环境音效",
        "keyPrefix": "Assets/AssetBundles/Sound/BgSe/",
    },
    {"id": "ui", "label": "界面", "kinds": ["ui"]},
    {"id": "font", "label": "字体", "kinds": ["font"]},
    {"id": "other", "label": "其他", "kinds": ["other"]},
]
_VIEWER_KINDS = frozenset({
    "story", "chara", "picturebook", "cutin", "anim", "bg", "icon", "voice",
    "bgm", "se", "ui", "font", "other",
})
_ASSETS_PREFIX = "Assets/"


def _role_prefixes(
    role_prefixes: dict[str, dict[str, set[str]]],
    role: str,
    key: str,
    match: re.Match[str] | None,
) -> None:
    """把一个路径匹配加入角色前缀索引。

    Args:
        role_prefixes: 按角色来源和角色 id 记录可取回前缀的索引。
        role: ``chara``、``still``、``story`` 或 ``voice`` 来源名。
        key: 当前索引条目的资源键。
        match: 对应来源正则的匹配结果。

    Returns:
        None.

    Raises:
        无。

    复杂度:
        时间 O(1)，空间 O(1)（不含集合扩容）。
    """
    if match is None:
        return
    role_id = match.group("id")
    prefix = match.groupdict().get("prefix")
    if prefix is None:
        # 剧情前缀按文档约定停在数字 id，不包含扩展名。
        prefix = key[: match.end("id")]
    elif key.startswith(prefix + "/"):
        prefix += "/"
    role_prefixes.setdefault(role, {}).setdefault(role_id, set()).add(prefix)


def _build_roles(
    role_prefixes: dict[str, dict[str, set[str]]],
    avatar_keys: dict[str, set[str]],
    counts: dict[str, dict[str, int]],
) -> dict[str, Any]:
    """按角色 id 生成观看层消费的角色声明。

    Args:
        role_prefixes: 四类角色来源到可取回前缀的索引。
        avatar_keys: 角色 id 到头像候选键集合。
        counts: 角色 id 到按 kind 统计的本代际条目数。

    Returns:
        dict[str, Any]: ``source`` 与按数字 id 升序排列的 ``items``。

    Raises:
        无。

    复杂度:
        时间 O(R log R + A log A)，空间 O(R + A)，R 为角色数，A 为头像键数。
    """
    role_ids = set(counts)
    for sources in role_prefixes.values():
        role_ids.update(sources)
    role_ids.update(avatar_keys)
    items = []
    for role_id in sorted(role_ids, key=lambda value: (int(value), value)):
        prefixes: list[str] = []
        # 文档示例的四类来源顺序保持稳定；同一来源的多层目录按字母序。
        for source in ("chara", "still", "story", "voice"):
            prefixes.extend(sorted(role_prefixes.get(source, {}).get(role_id, ())))
        items.append({
            "id": role_id,
            "icon": min(avatar_keys[role_id]) if role_id in avatar_keys else None,
            "counts": dict(sorted(counts.get(role_id, {}).items())),
            "prefixes": prefixes,
        })
    return {"source": "asset-id", "items": items}

# 全量复算确认共 34 种非标签命令；新增九种出自 CharaScenario* /
# ItemEventScenario* / MainScenario* 一类章节，设计文档 §2 的统计表是子集口径，漏了它们。
# Ambience / StopAmbience 各只出现 1 行，成对出现在 MainScenario0011.xlsx:Main01103，
# 形态像环境音循环与其停止（Ambience: Arg1=音效键、Arg2=TRUE、Arg3=秒数）。
_STORY_UNVERIFIED_COMMANDS = (
    "BgEvent", "BgSe", "BgVoice", "StopBgSe", "StopBgVoice", "Param", "BgEventOff",
    "Ambience", "StopAmbience",
)
_STORY_COMMANDS = (
    "CharacterOff", "Sprite", "Tween", "Se", "Wait", "FadeOut", "Bg", "FadeIn",
    "SpriteOff", "StopBgm", "Selection", "Bgm", "Shake", "EndScenario",
    "WaitCustom", "HideMessageWindow", "ShowMessageWindow", "BgOff", "StopSe",
    "ZoomCamera", "WaitInput", "Jump", "ImageEffect", "ImageEffectOff",
    "ChangeSoundVolume", *_STORY_UNVERIFIED_COMMANDS,
)
_STORY_FIELDS = (
    "Arg1", "Arg2", "Arg3", "Arg4", "Arg5", "Arg6", "Skin", "SpineAnim",
    "SpineSubAnim", "AnimCompType", "AnimSpd", "WaitType", "Text", "PageCtrl",
    "Voice", "WindowType",
)
_STORY_COLUMNS = frozenset(("Command", *_STORY_FIELDS))
_STORY_OP_ARGS = {command.lower(): _STORY_FIELDS for command in _STORY_COMMANDS}
_STORY_OP_ARGS.update({
    "bg": ("Arg1", "Arg6", "Arg2", "Arg3", "Arg4", "Arg5", *_STORY_FIELDS[6:]),
    "wait": ("Arg6", *_STORY_FIELDS[:5], *_STORY_FIELDS[6:]),
    "text": ("Arg1", "Text", "Voice", "Arg2", "Arg3", "Arg4", "Arg5", "Arg6",
             "Skin", "SpineAnim", "SpineSubAnim", "AnimCompType", "AnimSpd",
             "WaitType", "PageCtrl", "WindowType"),
    "label": ("label",),
})
# 这些问题允许返回诊断产物，但接收器已把章节标成不可播，不能拿去回放。
_STORY_DIAGNOSTIC_ONLY = frozenset({
    "empty_chapter", "grid_order_unverified", "command_semantics_unverified",
    "row_padding", "row_overflow_duplicate_text", "negative_duration",
})

# grid 名形如 ``Assets/…/CharaScenario1002002.xls:Ch10020021``:冒号前是 xls 路径,
# 冒号后是 sheet 名,sheet 名末尾的十进制数字就是作者写的表序号。
_STORY_SHEET_TAIL = re.compile(r"^(?P<book>.*?):(?P<sheet>.*?)(?P<index>\d+)$")


@dataclass(frozen=True)
class StoryAsset:
    """调用方已用 UnityPy 解出的单章剧情资产，不接收不明确的 bundle 入口。

    Attributes:
        key: 原章节资源键，原样写入 StoryProgram，不用 m_Name 猜键。
        book: obj.read_typetree() 的含 importGridList 的类型树。
        coverage: 显式保留诊断；调用方传给 write_coverage_report 落工作区。
            多章可共享接收器，不依赖 TskxModule 单例的可变状态。
    """

    key: str
    book: Mapping[str, Any]
    coverage: StoryCoverage = field(default_factory=StoryCoverage)


class StoryParseError(ValueError):
    """剧情编译失败；diagnostic_program 仅用于排查，禁止作为可播产物落库。"""

    def __init__(self, diagnostic_program: dict[str, Any], issues: list[dict[str, Any]]) -> None:
        """保留失败时的已识别指令及全部致命诊断。

        Args:
            diagnostic_program: 仍符合固定字段的部分指令流，只作统计和排查。
            issues: 本次扫描的致命问题，完整扫描后统一抛出。

        Returns:
            None.

        Raises:
            无。

        复杂度:
            时间/空间 O(首条诊断长度)，不复制完整指令流。
        """
        self.diagnostic_program = diagnostic_program
        self.issues = issues
        first = issues[0]
        detail = first.get("command", first.get("column", first["reason"]))
        super().__init__(f"{first['reason']}: {detail!r}, grid={first['grid']!r}, "
                         f"line={first['line']}, key={first['key']!r} ({len(issues)} 个问题)")


def _story_ops() -> dict[str, Any]:
    """生成与解析器共用位置定义的 ops 数据，每次返回独立列表。

    Args:
        无。

    Returns:
        dict: op 到 args 源列名与 types 的映射；label 类型已去除星号并完成作用域规范化。

    Raises:
        无。

    复杂度:
        时间/空间 O(指令数 × 列数)。
    """
    result = {}
    for op, columns in _STORY_OP_ARGS.items():
        types = []
        for column in columns:
            if column == "Arg6":
                types.append("number|empty-string")
            elif column == "label" or (op in ("jump", "selection") and column == "Arg1"):
                types.append("label")
            else:
                types.append("string")
        result[op] = {"args": list(columns), "types": types}
    return result


def _story_grid_key(name: str) -> tuple[int, str, int, str]:
    """给出"表在书内的执行顺序键",按同一 xls 路径与 sheet 末尾序号比较。

    为什么不能用字典序:grid 名形如 ``…/CharaScenario1002002.xls:Ch10020021``,序号是
    十进制但**位数不定**。字典序会把 ``Ch100200210`` 排在 ``Ch10020022`` 之前,序号一
    跨位数顺序就反了;而 Utage 导出的一本书内所有表都来自同一个 xls,sheet 名只差末尾
    数字,所以按"同一路径 + 数字序号"排序才是作者顺序。

    取证:缓存 ``2df5c5b8613a37397a852e06700ea300.bundle`` 的全部书与表都守
    "同 xls + 序号唯一"规则,且序列化顺序本身就等于序号升序,零例外。

    Args:
        name: grid 原始名,期望形如 ``<xls 路径>:<sheet 名>``。

    Returns:
        tuple: ``(分组, xls 路径, 序号, 原名)``。分不清序号的名字排在最后并退回字典序,
        保证排序是全序、可复现,不会因不可解析而静默乱序。

    复杂度:
        时间/空间 O(len(name))。
    """
    match = _STORY_SHEET_TAIL.match(name)
    if match is None:
        return (1, name, 0, name)
    return (0, match.group("book"), int(match.group("index")), name)


def _same_speech(left: str, right: str) -> bool:
    """判断两段文本是不是同一句台词的两种写法。

    只用于给超长行定性:表格尾部多出来的单元格在运行时按列名读取,Utage 根
    本不会碰它们。若多出来的内容是和同行 Text 几乎一样的台词(作者在表里留了
    改写稿),忽略它不损失任何信息;若是别的值(语音名、参数等),说明这一行
    可能整体右移,仍按致命处理。

    Args:
        left: 尾列里的非空值。 right: 同一行 Text 列的值。

    Returns:
        bool: 去掉标记与空白后相似度不低于 0.8。

    复杂度:
        时间 O(两串长度之积),空间 O(两串长度)。
    """
    def normalize(text: str) -> str:
        return re.sub(r"<[^>]+>|\s+", "", text)

    a, b = normalize(left), normalize(right)
    if not a or not b:
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def _story_grid(source: StoryAsset, raw: Any) -> tuple[str, list[tuple[int, dict[str, str]]]]:
    """验证单张表，按名读列并记录原始行长与文本长度，不猜读坏表头。

    实测超长行里只有 1 行的超出部分带非空值，其余都是 Excel 尾部空填充，
    不含信息。把它们当成致命溢出会让整批章节因零信息损失全部被拒。
    因此空尾列只记 row_padding，带值尾列默认仍记致命 row_overflow；
    唯一的例外是尾值明显是同行 Text 的改写稿，此时记 row_overflow_duplicate_text
    并按非致命处理——运行时本来就不读这些列。

    Args:
        source: 带资源键和诊断接收器的剧情资产。
        raw: importGridList 的原始元素。

    Returns:
        tuple: 原始 grid 名及 (rowIndex, 具名列值) 列表；坏表返回空行列表。

    Raises:
        无；结构错误记录为 invalid_grid，build_story 在完整扫描后统一抛错。

    复杂度:
        时间 O(全部单元格字符数)，空间 O(行数 × 具名列数 + 问题数据量)。
    """
    coverage = source.coverage
    if not isinstance(raw, Mapping):
        coverage.record_issue(source.key, "", None, "invalid_grid", detail="grid 必须是字典")
        return "", []
    name, rows = raw.get("name"), raw.get("rows")
    if not isinstance(name, str) or not name or not isinstance(rows, list):
        coverage.record_issue(source.key, name if isinstance(name, str) else "", None,
                              "invalid_grid", detail="缺少 grid 名或 rows 数组")
        return "", []
    for row in rows:
        if (not isinstance(row, Mapping) or type(row.get("rowIndex")) is not int
                or row["rowIndex"] < 0 or not isinstance(row.get("strings"), list)
                or any(not isinstance(cell, str) for cell in row["strings"])):
            coverage.record_issue(source.key, name, None, "invalid_grid", detail="非法 rowIndex 或 strings")
            return name, []

    # Unity 的 String.Length 以 UTF-16 码元计。包含表头和所有尾列，不是只数 Text 列。
    actual = sum(len(cell.encode("utf-16-le", errors="surrogatepass")) // 2
                 for row in rows for cell in row["strings"])
    expected = raw.get("textLength")
    matches = type(expected) is int and expected >= 0 and actual == expected
    coverage.text_lengths.append({"key": source.key, "grid": name, "expected": expected,
                                  "actual": actual, "matches": matches})
    if not matches:
        coverage.record_issue(source.key, name, None, "text_length_mismatch", expected=expected, actual=actual)

    header_row = raw.get("headerRow")
    if type(header_row) is not int or not 0 <= header_row < len(rows):
        coverage.record_issue(source.key, name, None, "invalid_header_row", header_row=header_row)
        return name, []
    header = rows[header_row]["strings"]
    header_line = rows[header_row]["rowIndex"]
    positions: dict[str, int] = {}
    valid = True
    for index, column in enumerate(header):
        if not column:
            continue
        if column not in _STORY_COLUMNS:
            coverage.record_issue(source.key, name, header_line, "unknown_header", column=column)
            valid = False
        elif column in positions:
            coverage.record_issue(source.key, name, header_line, "duplicate_header", column=column)
            valid = False
        else:
            positions[column] = index
    if "Command" not in positions:
        coverage.record_issue(source.key, name, header_line, "missing_command_header")
        valid = False
    parsed = []
    for row in rows[header_row + 1:]:
        strings, line = row["strings"], row["rowIndex"]
        if len(strings) > len(header):
            nonempty = [{"index": index, "name": header[index] if index < len(header) else "", "value": value}
                        for index, value in enumerate(strings) if value]
            extra_nonempty = [item for item in nonempty if item["index"] >= len(header)]
            if extra_nonempty:
                text_index = positions.get("Text")
                text_value = strings[text_index] if text_index is not None and text_index < len(strings) else ""
                duplicated = bool(text_value) and all(
                    _same_speech(item["value"], text_value) for item in extra_nonempty)
                coverage.record_issue(
                    source.key, name, line,
                    "row_overflow_duplicate_text" if duplicated else "row_overflow",
                    blocking=not duplicated,
                    header_columns=len(header), row_columns=len(strings),
                    nonempty_columns=nonempty, extra_nonempty_columns=extra_nonempty)
            else:
                # 尾部空填充不含信息，只如实记录，不当作阻断回放的问题。
                coverage.record_issue(source.key, name, line, "row_padding",
                                      blocking=False, row_columns=len(strings))
        unnamed = [{"index": index, "name": "", "value": value}
                   for index, value in enumerate(strings[:len(header)]) if value and not header[index]]
        if unnamed:
            coverage.record_issue(source.key, name, line, "unnamed_column_data", nonempty_columns=unnamed)
        if not valid:
            # 坏表头不允许猜列，但仍保留原始行长诊断，避免只报表头就漏掉长行。
            continue
        # 缺列和显式空值均保留为空串，不能按行长推断台词或立绘语义。
        values = {column: strings[index] if (index := positions.get(column)) is not None and index < len(strings) else ""
                  for column in _STORY_COLUMNS}
        parsed.append((line, values))
    return name, parsed


def _story_args(source: StoryAsset, grid: str, line: int, op: str,
                values: Mapping[str, str]) -> list[Any] | None:
    """按 ops 的同一位置表生成参数，并校验时长列。

    Args:
        source: 剧情资产及诊断接收器。
        grid: 原始表名。
        line: 原始 rowIndex。
        op: 已白名单验证的规范化指令。
        values: 按列名取出的原值；跳转 Arg1 已规范化。

    Returns:
        list | None: 固定长度参数；`Arg6` 非数值时记录致命错误并返回 None。
            负数值原样保留（实测只出现在 `Tween` 的 `-.5` 这类写法），同时记
            一条阻断性 `negative_duration`：符号语义未实测，不得当已知。

    Raises:
        无。

    复杂度:
        时间 O(列数 + 时长字符串长度)，空间 O(列数)。
    """
    duration: str | float = values["Arg6"]
    if duration != "":
        try:
            duration = float(duration)
        except ValueError:
            duration = math.nan
        if not math.isfinite(duration):
            source.coverage.record_issue(source.key, grid, line, "invalid_duration", value=values["Arg6"])
            return None
        if duration < 0:
            # 实测负时长只出现在 Tween（如 '-.5'）。原样保留负值，
            # 不取绝对值也不归零：反向补间只是可能解释，语义未实测。
            source.coverage.record_issue(source.key, grid, line, "negative_duration",
                                         op=op, value=values["Arg6"])
    return [duration if column == "Arg6" else values[column] for column in _STORY_OP_ARGS[op]]


def build_viewer_ext(entries: Iterable[IndexEntry | Mapping[str, Any]]) -> dict[str, Any] | None:
    """从真实索引或库索引生成图鉴、素材分组、角色与剧情 ops，不修改输入。

    Args:
        entries: 下载/原始索引字典或 ``IndexEntry`` 的可迭代集合。

    Returns:
        dict | None: schema/id/version、图鉴、素材分区、角色和 ops；无条目时为 None。
        图鉴立绘只按相同文件名配对 ``Still/Thumb/``；缺缩略图为 None，徽章也为 None。

    Raises:
        TypeError: entries 不是可迭代集合（如 None）。
        AttributeError: 集合中的条目既不是索引字典也不具有索引对象字段。

    复杂度:
        时间 O(N + P log P + R log R)，空间 O(N + P + R)，N 为输入数，P 为图鉴键数，
        R 为角色 id 数（不含键长）。
    """
    picturebook_keys: set[str] = set()
    has_material = False
    role_prefixes: dict[str, dict[str, set[str]]] = {}
    avatar_keys: dict[str, set[str]] = {}
    role_counts: dict[str, dict[str, int]] = {}
    for entry in entries:
        if isinstance(entry, Mapping):
            key, tags = entry.get("key", ""), entry.get("tags", [])
            kind = entry.get("kind", "")
        else:
            key, tags = entry.key, entry.tags
            kind = entry.kind
        # 派生条目不可反过来成为图鉴、角色或素材分区来源，避免合并后自引用。
        if "viewer-ext" in (tags or []):
            continue
        if not isinstance(key, str) or not key:
            continue
        if key.startswith(_PICTUREBOOK_PREFIX):
            picturebook_keys.add(key)

        story_match = _ROLE_STORY_RE.match(key)
        avatar_match = _ROLE_AVATAR_RE.match(key)
        chara_match = _ROLE_CHARA_RE.match(key)
        still_match = _ROLE_STILL_RE.match(key)
        voice_match = _ROLE_VOICE_RE.match(key)
        _role_prefixes(role_prefixes, "chara", key, chara_match)
        _role_prefixes(role_prefixes, "still", key, still_match)
        _role_prefixes(role_prefixes, "story", key, story_match)
        _role_prefixes(role_prefixes, "voice", key, voice_match)
        if avatar_match is not None:
            role_id = avatar_match.group("id")
            avatar_keys.setdefault(role_id, set()).add(key)

        role_matches = (story_match, avatar_match, chara_match, still_match, voice_match)
        matched_ids = {
            match.group("id") for match in role_matches if match is not None
        }
        if matched_ids or kind == "story":
            has_material = True
        elif kind in _VIEWER_KINDS and key.startswith(_ASSETS_PREFIX):
            has_material = True
        if matched_ids and isinstance(kind, str) and kind:
            for role_id in matched_ids:
                by_kind = role_counts.setdefault(role_id, {})
                by_kind[kind] = by_kind.get(kind, 0) + 1
    groups = []
    for key in sorted(picturebook_keys):
        for kind, prefix in (("still", _STILL_PREFIX), ("emblem", _EMBLEM_PREFIX)):
            if not key.startswith(prefix):
                continue
            name = key[len(prefix):]
            # 仅直接子级的 PNG 是原图；Thumb/ 和其他嵌套目录不能凭名字猜成原图。
            if "/" in name or not name.endswith(".png"):
                continue
            thumb_key = _STILL_PREFIX + "Thumb/" + name
            groups.append({
                "id": name.removesuffix(".png"),
                "kind": kind,
                "image": key,
                "thumb": thumb_key if kind == "still" and thumb_key in picturebook_keys else None,
            })
    if groups:
        has_material = True
    if not has_material:
        return None
    result = {
        "schema": 1,
        "id": "tskx-ui",
        "version": 2,
        "ops": _story_ops(),
        "pictureBook": {"groups": groups},
        # 游戏路径知识留在游戏模块；观看层仅消费前缀和 kind 声明。
        "librarySections": [dict(section) for section in _LIBRARY_SECTIONS],
    }
    result["roles"] = _build_roles(role_prefixes, avatar_keys, role_counts)
    return result


class _MergedCatalog(Catalog):
    """两个 Addressables 清单的只读合并视图。

    主清单优先解决重复键。保留每个源 ``Catalog``，这样 bundle 闭包仍能
    使用源清单自己的字节偏移、bucket 和 ordinal，而不必复制或重编码数十万
    条 entry。
    """

    def __init__(self, main: Catalog, sound: Catalog) -> None:
        """建立主清单优先的合并键表和 bundle 来源表。

        Args:
            main: 主清单解析结果。
            sound: 声音清单解析结果。

        Returns:
            None.

        Complexity:
            时间 O(K_main + K_sound)，空间 O(K_main + K_sound)，其中 K 为键数。
        """
        self.label = "merged"
        self.main_catalog = main
        self.sound_catalog = sound

        # 主清单先入表，声音清单中同值键因此自动服从主清单优先规则。
        merged_keys: list[tuple[int, str, object]] = []
        seen: set[tuple[str, object]] = set()
        self._ordinal_sources: list[tuple[Catalog, int]] = []
        for source in (main, sound):
            for ordinal, key in enumerate(source.keys):
                identity = (key[1], key[2])
                if identity in seen:
                    continue
                seen.add(identity)
                merged_keys.append(key)
                self._ordinal_sources.append((source, ordinal))
        self.keys = merged_keys

        sound_map = sound.key_to_bundle()
        main_map = main.key_to_bundle()
        self._key_to_bundle = {**sound_map, **main_map}
        self._bundle_sources: dict[str, Catalog] = {}
        for source in (sound, main):
            for _, kind, value in source.keys:
                if kind == "str" and isinstance(value, str) and value.endswith(".bundle"):
                    # 主清单最后写入，因此同名 bundle 遵循主清单优先。
                    self._bundle_sources[value] = source

        # 这些属性让这个视图保持 Catalog 的最小形状；真正的 entry 操作转发
        # 到源清单，避免为大清单重新拼装 entry_data。
        self.providers = list(dict.fromkeys(main.providers + sound.providers))
        self.internal_ids = []
        self.prefixes = []
        self.buckets: dict[int, list[int]] = {}
        self.entry_data = b"\x00\x00\x00\x00"
        self.entry_count = 0
        self.asset_provider = main.asset_provider
        self.bundle_provider = main.bundle_provider

    def key_to_bundle(self) -> dict[str, str]:
        """返回主清单优先的合并键到 bundle 映射。

        Returns:
            dict[str, str]: 合并后的资源键到 bundle 名映射。

        Complexity:
            时间 O(B)，空间 O(B)，B 为可解析映射数量。
        """
        return dict(self._key_to_bundle)

    def bundle_of_ordinal(self, ordinal: int) -> str | None:
        """把合并视图中的 ordinal 转发到其源清单。

        Args:
            ordinal: 合并键表中的序号。

        Returns:
            str | None: 可解析的 bundle 名；越界或解析失败时为 ``None``。

        Complexity:
            时间 O(桶内条目数)，空间 O(1)。
        """
        if not 0 <= ordinal < len(self._ordinal_sources):
            return None
        source, source_ordinal = self._ordinal_sources[ordinal]
        return source.bundle_of_ordinal(source_ordinal)

    def catalog_for_bundle(self, bundle: str) -> Catalog | None:
        """找到负责解析指定 bundle 的源清单。

        Args:
            bundle: bundle 文件名。

        Returns:
            Catalog | None: 主清单优先的源清单；找不到时为 ``None``。

        Complexity:
            时间 O(1) 平均，空间 O(1)。
        """
        return self._bundle_sources.get(bundle)


#: 原生 UI 导出缓存的"未计算"哨兵(允许把 ``None`` 当成有效结果缓存下来)。
_UNSET = object()

# AAC 目标码率按源格式取:实测语音与音效是 Vorbis(约 54–90 kbps),BGM 与
# 背景语音是 PCM。按源同量级编码,库体积才不会反过来超过下载量。
VOICE_AAC_BITRATE = 64_000
BGV_AAC_BITRATE = 96_000
SE_AAC_BITRATE = 96_000
BGM_AAC_BITRATE = 160_000
DEFAULT_AAC_BITRATE = 128_000


def _aac_bitrate(key: str) -> int:
    """按资源路径给 TSKX 音轨选 AAC 目标码率。

    Args:
        key: Addressables location key。

    Returns:
        int: 目标码率(bps)。BGM 160 kbps,音效与背景语音 96 kbps,语音 64 kbps,
        其它音频沿用 128 kbps。

    复杂度:
        时间 O(len(key)),空间 O(1)。
    """
    if "/Sound/Bgm/" in key:
        return BGM_AAC_BITRATE
    if "/Sound/Se/" in key:
        return SE_AAC_BITRATE
    if "/Sound/BgVoice/" in key:
        return BGV_AAC_BITRATE
    if "/Sound/Voice/" in key:
        return VOICE_AAC_BITRATE
    return DEFAULT_AAC_BITRATE


#: 可重放粒子特效的目录与命名:客户端里 ``Adventure/Effects/AE_*`` 是剧情
#: ``sprite`` 指令按名字引用的演出特效,其余预制体是 UI/窗口,不在此列。
EFFECT_DIR = "Assets/AssetBundles/Adventure/Effects/"

#: 特效文档的 format 字段;播放层按它选择校验口径(与像素深渊区分)。
TSKX_EFFECT_FORMAT = "tskx-effect"


def _is_effect_prefab(entry: Mapping[str, Any]) -> bool:
    """判断一条条目是不是剧情演出特效预制体。

    Args:
        entry: 清单条目,含 ``key`` 与 ``role``。

    Returns:
        bool: ``role == "prefab"``、位于 :data:`EFFECT_DIR` 下,且文件名以
        ``AE_`` 开头时为真。

    复杂度:
        时间 O(key 长度),空间 O(1)。
    """
    key = str(entry.get("key") or "")
    if entry.get("role") != "prefab" or not key.startswith(EFFECT_DIR):
        return False
    return key.rsplit("/", 1)[-1].startswith("AE_")


def _export_effects(
    raw: bytes,
    entries: list[dict[str, Any]],
    files: list[tuple[str, str, str, bytes]],
    failures: list[str],
    not_exportable: list[str],
) -> None:
    """把特效预制体导成粒子文档与贴图,就地追加到导出结果。

    特效包把材质与贴图一并带上(实测 ``AE_0010`` 的贴图就在同一个包里),
    因此不需要依赖闭包;有粒子在发射却一层都解析不出时记失败,不产出半套特效。
    没有可发射粒子的预制体记入 ``not_exportable``,不让整个代际因它标成不完整。

    Args:
        raw: 该包字节。
        entries: 已确认是特效预制体的条目。
        files: 成功文件列表(就地追加)。
        failures: 失败原因列表(就地追加)。
        not_exportable: 不可导出键列表(就地追加)。

    Returns:
        None.

    复杂度:
        时间 O(包内对象数 + 节点数 + 贴图像素),空间 O(贴图位图)。
    """
    if not entries:
        return
    from collector.effects import EffectEmpty, EffectError, export_effect

    for entry in entries:
        key = str(entry.get("key") or "")
        stem = key.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        try:
            exported = export_effect(raw, stem, format=TSKX_EFFECT_FORMAT)
        except EffectEmpty:
            not_exportable.append(key)
            continue
        except EffectError as exc:
            failures.append(f"{key}: {exc}")
            continue
        except Exception as exc:  # noqa: BLE001 - 解析期异常统一记进导出失败
            failures.append(f"{key}: 演出特效导出异常:{exc!r}")
            continue
        files.append((key, "effect", stem + ".json", exported.document))
        for name, data in exported.images:
            files.append((key, "image", name, data))


def _looks_like_mp4(data: bytes) -> bool:
    """字节是否带 ISO BMFF 的 ``ftyp`` 盒(前 12 字节内出现即可)。

    Args:
        data: 待检查字节。

    Returns:
        bool: 命中 ``ftyp`` 时为真;空字节或过短时为假。

    复杂度:
        O(1)。
    """
    return isinstance(data, (bytes, bytearray)) and b"ftyp" in bytes(data[:12])


def _looks_like_font(data: bytes) -> bool:
    """字节是否是 TrueType/OpenType 字体文件。

    Args:
        data: 待检查字节。

    Returns:
        bool: ``\\x00\\x01\\x00\\x00``(TTF)、``OTTO``(OTF)、``true``(旧 TTF)
        或 ``ttcf``(字体集合)开头时为真。

    复杂度:
        O(1)。
    """
    if not isinstance(data, (bytes, bytearray)):
        return False
    return bytes(data[:4]) in (b"\x00\x01\x00\x00", b"OTTO", b"true", b"ttcf")


def _export_videos(
    raw: bytes,
    entries: list[dict[str, Any]],
    files: list[tuple[str, str, str, bytes]],
    failures: list[str],
) -> None:
    """把 VideoClip 的外置 ``.resource`` 流切出来,还原成原始 mp4。

    游戏把视频字节放在同一个 bundle 内的 ``CAB-*.resource`` 流里,VideoClip
    只记 ``m_ExternalResources`` 的流名、偏移与长度,不内嵌字节。这里按这三个
    字段切片,不做转码:切片结果本身就是播放器能直接吃的 mp4。

    Args:
        raw: 该包字节。
        entries: 已确认 ``role == "video"`` 的条目。
        files: 成功文件列表(就地追加)。
        failures: 失败原因列表(就地追加)。

    Returns:
        None.

    复杂度:
        时间 O(包内对象数 + 视频字节数),空间 O(单个视频字节数)。
    """
    if not entries:
        return
    import UnityPy

    try:
        env = UnityPy.load(raw)
    except Exception as exc:  # noqa: BLE001 - 整包读不了按失败上报,不抛给上层
        failures.extend(f"{str(entry.get('key'))}: 读取失败:{exc!r}" for entry in entries)
        return
    streams = getattr(getattr(env, "file", None), "files", {}) or {}
    clips: dict[str, bytes] = {}
    for obj in env.objects:
        if obj.type.name != "VideoClip":
            continue
        try:
            tree = obj.read_typetree()
        except Exception:  # noqa: BLE001 - 单个对象坏了不拖垮整包
            continue
        external = tree.get("m_ExternalResources") or {}
        try:
            offset = int(external.get("m_Offset") or 0)
            size = int(external.get("m_Size") or 0)
        except (TypeError, ValueError):
            continue
        source = str(external.get("m_Source") or "")
        stream = streams.get(source.rsplit("/", 1)[-1])
        data = getattr(stream, "bytes", None)
        if not isinstance(data, (bytes, bytearray)) or size <= 0 or offset + size > len(data):
            continue
        clips[str(tree.get("m_Name") or "")] = bytes(data[offset:offset + size])
    for entry in entries:
        key = str(entry.get("key") or "")
        filename = key.rsplit("/", 1)[-1]
        stem = filename.rsplit(".", 1)[0]
        blob = clips.get(stem)
        if not blob:
            failures.append(f"{key}: 未找到 VideoClip 的 mp4 数据")
            continue
        if not _looks_like_mp4(blob):
            failures.append(f"{key}: 魔数不符:video 导出字节不含 ftyp(前 12 字节 {blob[:12]!r})")
            continue
        files.append((key, "video", filename, blob))


def _export_fonts(
    raw: bytes,
    entries: list[dict[str, Any]],
    files: list[tuple[str, str, str, bytes]],
    failures: list[str],
) -> None:
    """把 Font 资产里内嵌的字体文件原样取出来。

    Unity 的 Font 把原字体字节存在 ``m_FontData``;清单里的 ``.otf`` 键就是它的
    来源路径,所以落盘名沿用清单文件名,内容不做任何改写。

    Args:
        raw: 该包字节。
        entries: 已确认 ``role == "font"`` 的条目。
        files: 成功文件列表(就地追加)。
        failures: 失败原因列表(就地追加)。

    Returns:
        None.

    复杂度:
        时间 O(包内对象数 + 字体字节数),空间 O(单个字体字节数)。
    """
    if not entries:
        return
    import UnityPy

    try:
        env = UnityPy.load(raw)
    except Exception as exc:  # noqa: BLE001
        failures.extend(f"{str(entry.get('key'))}: 读取失败:{exc!r}" for entry in entries)
        return
    fonts: dict[str, bytes] = {}
    for obj in env.objects:
        if obj.type.name != "Font":
            continue
        try:
            tree = obj.read_typetree()
        except Exception:  # noqa: BLE001
            continue
        payload = tree.get("m_FontData")
        if isinstance(payload, (bytes, bytearray)):
            blob = bytes(payload)
        elif isinstance(payload, list) and payload:
            try:
                blob = bytes(payload)
            except (TypeError, ValueError):
                continue
        else:
            continue
        fonts[str(tree.get("m_Name") or "")] = blob
    for entry in entries:
        key = str(entry.get("key") or "")
        filename = key.rsplit("/", 1)[-1]
        stem = filename.rsplit(".", 1)[0]
        blob = fonts.get(stem)
        if not blob:
            failures.append(f"{key}: 未找到 Font 的内嵌数据")
            continue
        if not _looks_like_font(blob):
            failures.append(f"{key}: 魔数不符:font 导出字节不是 TTF/OTF(前 4 字节 {blob[:4]!r})")
            continue
        files.append((key, "font", filename, blob))


class TskxModule:
    """TSKX 采集模块(M1 清单与下载计划实现)。"""

    #: 逐包导出:TSKX 整库有数万个包、合计几十 GiB,非流式路径会把全部包同时
    #: 留在内存里,超过本机可用内存,必然 OOM。声明后流水线按包
    #: 复读缓存并立即写出(见 ``collector.pipeline._export_selected_streaming``)。
    stream_bundles = True

    #: 与模块级常量同值；``load_game_modules`` 返回实例，刷新逻辑从实例读规则版本。
    MANIFEST_RULES_VERSION = MANIFEST_RULES_VERSION

    #: 通用采集与 CLI 的默认 CDN。
    CDN = CDN

    #: 更新任务需要把刚刷新的完整清单绑定给采集模块。
    collect_module_update_task = True

    #: 刷新清单后按完整官方单位覆盖重建 unitResourceIds。
    unit_resource_coverage = True

    #: 下载清单里的 role 可能来自旧分类器;采集时按当前分类器对齐,否则新增的
    #: 导出角色(如 ``.otf`` 的 ``font``)在旧清单上永远轮不到。
    refresh_roles_from_classifier = True

    def __init__(
        self,
        *,
        download_manifest: Mapping[str, Any] | None = None,
        bundle_cache_dir: str | Path | None = None,
        update_task: bool = False,
        official_unit_ids: Iterable[str] | None = None,
    ) -> None:
        """保存本次采集绑定的完整官方清单、缓存和可选展示快照。"""
        self.download_manifest = dict(download_manifest) if download_manifest is not None else None
        self.bundle_cache_dir = Path(bundle_cache_dir) if bundle_cache_dir is not None else None
        self.update_task = bool(update_task)
        if official_unit_ids is None:
            self.official_unit_ids = None
        else:
            values = [str(value) for value in official_unit_ids]
            if any(re.fullmatch(r"[1-9][0-9]*", value) is None for value in values):
                raise ValueError("官方 unitResourceIds 必须是正整数文本")
            self.official_unit_ids = sorted(set(values), key=lambda value: (int(value), value))
        # 按角色或按剧情下载也会绑定完整清单与官方单位表。这类任务不做全量
        # 刷新，但缓存里的章节包必须编译进 story.json 与目录，否则页面只能
        # 停在 seed 的目录标题上，剧情永远显示「未下载」。
        self.story_sync = bool(
            self.update_task or (self.download_manifest is not None and self.official_unit_ids)
        )
        self.generation_artifact_replace_tags = (
            ("story-program", "story-catalog") if self.story_sync else ()
        )
        self._update_story_rows: list[dict[str, Any]] = []
        self._chapter_speakers: dict[str, dict[str, int]] = {}
        self._changed_avatar_ids: set[str] = set()
        self._completion_message = ""

    @staticmethod
    def import_profile() -> Any:
        """返回 TSKX 的资源包导入契约。"""
        from core.library.import_profile import ImportProfile

        from .import_package import CATEGORIES, GAME, STORY_GROUPS

        return ImportProfile(
            game=GAME,
            categories=CATEGORIES,
            story_groups=STORY_GROUPS,
            supports_ui=False,
            package_files=(
                ("book", "derived/book.json"),
                ("story", "derived/story.json"),
            ),
            view_shards=False,
        )

    @staticmethod
    def import_load(reader: Any, index: Any, catalog: Any) -> Any:
        """读取并校验包内 ``book.json`` 与 ``story.json``。"""
        from . import import_package

        return import_package.load(reader, index)

    @staticmethod
    def import_local_docs(library_root: Path, game: str) -> dict[str, Any]:
        """读取本地 book/story，供派生重建合并。"""
        from core.library.layout import derived_file_path

        def read_local_json(relative: str) -> dict[str, Any] | None:
            try:
                path = derived_file_path(library_root, game, relative)
                document = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                return None
            return document if isinstance(document, dict) else None

        return {
            "book": read_local_json("book.json"),
            "story": read_local_json("story.json"),
        }

    @staticmethod
    def import_scan(reader: Any, index: Any, docs: Any) -> dict[str, Any]:
        """扫描包内单位、分类可用性与章节数。"""
        from . import import_package

        return import_package.scan(reader, index, docs)

    @staticmethod
    def import_select(
        reader: Any,
        index: Any,
        docs: Any,
        selection: Any,
        story_groups: Any,
        ui: bool,
    ) -> Any:
        """按单位与分组展开 TSKX 索引条目。"""
        from . import import_package

        return import_package.select(reader, index, docs, selection, story_groups)

    @staticmethod
    def import_derive(
        final_index: Any,
        docs: Any,
        local_index: Any,
        local_docs: Any,
        selection: Any,
        staged_paths: Any,
        library_root: Path,
        generation: str,
        source: Any,
    ) -> dict[str, bytes]:
        """按最终索引重建 book/story 与观看层文档。"""
        from . import import_package

        return import_package.derived(
            final_index,
            docs,
            local_docs,
            selection,
            staged_paths,
            library_root,
            generation,
            source,
        )

    @staticmethod
    def cli() -> Any:
        """返回 TSKX 的采集 CLI 维护流程。"""
        from .cli import HANDLERS

        return HANDLERS

    def build_collect_module(
        self,
        *,
        index_path: str | Path,
        cache_dir: str | Path,
        cdn: str,
        update_task: bool = False,
    ) -> "TskxModule":
        """绑定刚刷新的完整下载清单和 bundle 缓存，供更新派生阶段使用。"""
        path = Path(index_path)
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"读取 TSKX 下载清单失败: {exc}") from exc
        if not isinstance(document, dict) or document.get("game") != "tskx":
            raise ValueError("TSKX 采集清单的 game 字段不正确")
        entries = document.get("entries")
        if update_task and not isinstance(entries, list):
            raise ValueError("TSKX 更新清单 entries 覆盖不完整")
        source_version = document.get("source_asset_version")
        has_source_identity = (
            type(document.get("schema")) is int
            and document.get("schema") == 1
            and isinstance(source_version, str)
            and re.fullmatch(r"[a-f0-9]{64}-[a-f0-9]{64}", source_version) is not None
            and isinstance(document.get("catalog_hash"), str)
            and bool(document["catalog_hash"].strip())
        )
        has_complete_entries = isinstance(entries, list) and all(
            isinstance(entry, Mapping)
            and all(
                isinstance(entry.get(field), str) and bool(entry[field].strip())
                for field in ("key", "kind", "group")
            )
            for entry in entries
        )
        if update_task and not has_source_identity:
            raise ValueError("TSKX 更新清单缺少有效的官方来源身份")
        if update_task and not has_complete_entries:
            raise ValueError("TSKX 更新清单 entries 覆盖不完整")
        ids = document.get("unitResourceIds")
        if update_task and not isinstance(ids, list):
            raise ValueError("TSKX 更新清单缺少完整 unitResourceIds 覆盖")
        if isinstance(ids, list) and (
            any(not isinstance(value, str) or re.fullmatch(r"[1-9][0-9]*", value) is None
                for value in ids)
            or len(set(ids)) != len(ids)
        ):
            raise ValueError("TSKX 下载清单的 unitResourceIds 无效")
        return TskxModule(
            download_manifest=document,
            bundle_cache_dir=cache_dir,
            update_task=update_task,
            official_unit_ids=(
                ids if has_source_identity and has_complete_entries and isinstance(ids, list)
                else None
            ),
        )

    @staticmethod
    def _chapter_manifest_rows(document: Mapping[str, Any]) -> list[dict[str, Any]]:
        """取完整官方清单中的可编译章节资产键，并按章节键排序。"""
        result: dict[str, dict[str, Any]] = {}
        for raw in document.get("entries", []):
            if not isinstance(raw, Mapping) or raw.get("kind") != "story":
                continue
            key = str(raw.get("key") or "")
            match = _UPDATE_CHAPTER_KEY_RE.fullmatch(key)
            if match is None:
                continue
            result[match.group("chapter")] = {
                "key": key,
                "chapter": match.group("chapter"),
                "section": match.group("section"),
                "bundle_refs": [dict(ref) for ref in raw.get("bundle_refs", [])
                                if isinstance(ref, Mapping) and ref.get("name")],
            }
        return [result[key] for key in sorted(result)]

    @staticmethod
    def _bundle_signature(refs: Iterable[Mapping[str, Any]]) -> tuple[tuple[str, str], ...]:
        return tuple(sorted(
            (str(ref.get("name") or ""), str(ref.get("sha256") or "").lower())
            for ref in refs if ref.get("name")
        ))

    @staticmethod
    def _program_episodes(
        chapter: str,
        area: str,
        program: Mapping[str, Any] | None,
        event_id: Any = None,
    ) -> list[dict[str, Any]]:
        """从 StoryProgram 标题卡与 endscenario 边界恢复单集目录。

        活动章的程序通常没有 Title 卡，官方主表却按 ``endscenario`` 分段：
        一个活动章可能是 8–15 集，不能压成一集。已知活动号时按结尾边界分集，
        没有活动号的类别桶仍按一资源一集，避免把不同活动的集混进同一条目。
        """
        if not isinstance(program, Mapping):
            return []
        instructions = program.get("instructions")
        if not isinstance(instructions, list):
            return []
        episodes: list[dict[str, Any]] = []
        current: dict[str, Any] | None = None
        last_titled_end = -1
        for instruction_index, instruction in enumerate(instructions):
            if not isinstance(instruction, Mapping):
                continue
            op = str(instruction.get("op") or "")
            args = instruction.get("args") or []
            if not isinstance(args, list):
                args = []
            if op == "sprite" and len(args) > 12 and str(args[2] or "").lower() == "title":
                parts = [part.strip() for part in str(args[12] or "").split(",")]
                if len(parts) >= 2 and re.fullmatch(r"第[０-９0-9]+話|第♥話", parts[0]):
                    if current is not None:
                        episodes.append(current)
                    current = {
                        "id": f"{chapter}:{parts[0]}",
                        "kind": area,
                        "chapterAsset": chapter,
                        "label": "",
                        "advId": None,
                        "scenarioNo": parts[0],
                        "title": parts[1],
                        "r18": "♥" in parts[0],
                        "playable": True,
                        "eventId": None,
                        "eventName": "",
                        "partNumber": None,
                        "chapterNo": None,
                        "chapterName": "",
                    }
            elif op == "endscenario" and current is not None:
                episodes.append(current)
                current = None
                last_titled_end = instruction_index
        if current is not None:
            episodes.append(current)
        if last_titled_end >= 0:
            for instruction in instructions[last_titled_end + 1:]:
                if isinstance(instruction, Mapping) and instruction.get("op") == "endscenario":
                    break
                args = instruction.get("args") if isinstance(instruction, Mapping) else None
                if (
                    isinstance(instruction, Mapping)
                    and instruction.get("op") == "text"
                    and isinstance(args, list)
                    and args
                    and args[0]
                ):
                    episodes.append({
                        "id": f"{chapter}:r18",
                        "kind": area,
                        "chapterAsset": chapter,
                        "label": "",
                        "advId": None,
                        "scenarioNo": "第♥話",
                        "title": "",
                        "r18": True,
                        "playable": True,
                        "eventId": None,
                        "eventName": "",
                        "partNumber": None,
                        "chapterNo": None,
                        "chapterName": "",
                    })
                    break
        if not episodes and area == "event" and event_id is not None:
            endings: list[int] = []
            previous_ending = -1
            has_content = False
            for index, instruction in enumerate(instructions):
                if not isinstance(instruction, Mapping):
                    continue
                op = str(instruction.get("op") or "")
                if op == "endscenario":
                    if previous_ending < 0 or has_content:
                        endings.append(index)
                    else:
                        endings[-1] = index
                    previous_ending = index
                    has_content = False
                elif previous_ending >= 0 and op not in _ENDING_CLEANUP_OPS:
                    has_content = True
            if endings:
                event_number = event_id if isinstance(event_id, int) else None
                for number in range(1, len(endings) + 1):
                    episodes.append({
                        "id": f"{chapter}:{number}",
                        "kind": area,
                        "chapterAsset": chapter,
                        "label": "",
                        "advId": None,
                        "scenarioNo": f"第{number}話",
                        "title": "",
                        "r18": False,
                        "playable": True,
                        "eventId": event_number,
                        "eventName": "",
                        "partNumber": None,
                        "chapterNo": None,
                        "chapterName": "",
                    })
        if not episodes and any(
            isinstance(instruction, Mapping)
            and instruction.get("op") == "text"
            and isinstance(instruction.get("args"), list)
            and len(instruction["args"]) > 1
            and bool(instruction["args"][1])
            for instruction in instructions
        ):
            episodes.append({
                "id": f"{chapter}:1",
                "kind": area,
                "chapterAsset": chapter,
                "label": "",
                "advId": None,
                "scenarioNo": "第1話",
                "title": "",
                "r18": False,
                "playable": True,
                "eventId": None,
                "eventName": "",
                "partNumber": None,
                "chapterNo": None,
                "chapterName": "",
            })
        return episodes

    def build_generation_artifacts(
        self,
        index: Any,
        generation_root: Path,
        *,
        previous_index: Any | None = None,
        chapters: Iterable[str] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """在同一代际生成剧本程序和目录；完整更新与章节下载都同步。

        ``chapters`` 只给按需下载用：只编译本次涉及章节，避免缓存里已有大量
        章节时每次下载都把全部已下载剧情重编一遍。完整采集不传，保持全量。
        """
        if not self.story_sync:
            self._update_story_rows = []
            self._chapter_speakers = {}
            return {}
        if self.download_manifest is None or self.official_unit_ids is None:
            raise ValueError("TSKX 剧情同步缺少完整官方下载清单")

        from . import story_compiler

        old_programs = {}
        for entry in getattr(index, "entries", []) or []:
            if "story-program" not in (getattr(entry, "tags", []) or []):
                continue
            ext = getattr(entry, "ext", {})
            chapter = ext.get("chapter") if isinstance(ext, Mapping) else None
            chapter = str(chapter or entry.key.rsplit("/", 1)[-1].removesuffix(".json"))
            old_programs[chapter] = entry
        previous_entries = {
            str(entry.key): entry
            for entry in (getattr(previous_index, "entries", []) or [])
            if getattr(entry, "key", None) is not None
        }
        current_entries = {
            str(entry.key): entry for entry in (getattr(index, "entries", []) or [])
            if getattr(entry, "kind", "") == "story"
        }
        rows: list[dict[str, Any]] = []
        artifacts: dict[str, dict[str, Any]] = {}
        catalog_rows: list[dict[str, Any]] = []
        root = Path(generation_root)
        official_ids = set(self.official_unit_ids)
        previous_story = self._read_derived_json(root / "derived" / "story.json") or {}
        previous_event_ids = {
            str(row.get("chapterAsset")): row.get("eventId")
            for row in (previous_story.get("chapters") or [])
            if isinstance(row, Mapping) and row.get("chapterAsset")
        }
        previous_titles: dict[str, str] = {}
        for previous_row in previous_story.get("chapters") or []:
            if not isinstance(previous_row, Mapping):
                continue
            asset = str(previous_row.get("chapterAsset") or "")
            previous_title = str(
                previous_row.get("title") or previous_row.get("chapterName") or ""
            ).strip()
            if asset and previous_title and previous_title not in {
                "待补全", "未下载", "标题待补全",
            }:
                previous_titles[asset] = previous_title

        def avatar_signatures(source_index: Any | None) -> dict[str, tuple[Any, ...]]:
            if source_index is None:
                return {}
            from games.tskx.update import categorize_key

            values: dict[str, list[Any]] = {}
            for entry in getattr(source_index, "entries", []) or []:
                info = categorize_key(str(getattr(entry, "key", "")))
                if info is None or info[1] != "avatar":
                    continue
                refs = tuple(sorted(
                    (str(ref.get("name") or ""), str(ref.get("sha256") or "").lower())
                    for ref in (getattr(entry, "source_bundles", []) or [])
                    if isinstance(ref, Mapping) and ref.get("name")
                ))
                values.setdefault(str(info[0]), []).append((entry.key, refs))
            return {unit_id: tuple(sorted(rows)) for unit_id, rows in values.items()}

        old_avatars = avatar_signatures(previous_index)
        new_avatars = avatar_signatures(index)
        self._changed_avatar_ids = {
            unit_id for unit_id in official_ids
            if old_avatars.get(unit_id, ()) != new_avatars.get(unit_id, ())
        }

        chapter_scope = (
            {str(value) for value in chapters} if chapters is not None else None
        )
        for chapter_row in self._chapter_manifest_rows(self.download_manifest):
            chapter = chapter_row["chapter"]
            if chapter_scope is not None and chapter not in chapter_scope:
                continue
            section = chapter_row["section"]
            if section == "ImportChara" and chapter not in official_ids:
                continue
            area = "chara" if section == "ImportChara" else ("main" if section == "MainScenario" else "event")
            source_entry = current_entries.get(chapter_row["key"])
            refs = chapter_row["bundle_refs"]
            cached_bundle = None
            if self.bundle_cache_dir is not None:
                for ref in refs:
                    candidate = self.bundle_cache_dir / str(ref["name"])
                    if candidate.is_file():
                        cached_bundle = candidate
                        break
            # ``.chapter.asset`` 是编译剧情的输入，不单独导出文件，索引条目常常
            # 没有 files。章节包已在缓存里时同样算可编译，不能用条目 files 判死。
            downloaded = bool(
                (
                    source_entry is not None
                    and getattr(source_entry, "complete", False)
                    and getattr(source_entry, "files", [])
                )
                or cached_bundle is not None
            )
            old_program_entry = old_programs.get(chapter)
            old_refs = getattr(old_program_entry, "source_bundles", []) if old_program_entry else []
            same_source = bool(refs and old_program_entry) and (
                self._bundle_signature(refs) == self._bundle_signature(old_refs)
            )
            previous_chapter_entry = previous_entries.get(chapter_row["key"])
            previous_refs = (
                getattr(previous_chapter_entry, "source_bundles", [])
                if previous_chapter_entry is not None else []
            ) or old_refs
            previous_bundle_signature = self._bundle_signature(previous_refs)
            bundle_signature = self._bundle_signature(refs)
            program: dict[str, Any] | None = None
            status = "download-pending"
            if same_source:
                for file in getattr(old_program_entry, "files", []) or []:
                    try:
                        source_path = root / str(file.path)
                        candidate = json.loads(source_path.read_text(encoding="utf-8"))
                    except (OSError, ValueError, TypeError, AttributeError):
                        continue
                    if isinstance(candidate, dict) and isinstance(candidate.get("instructions"), list):
                        program = candidate
                        status = "compiled"
                        break
            if program is None and cached_bundle is not None:
                try:
                    program, _title = story_compiler.compile_one(
                        cached_bundle, chapter, chapter_row["key"]
                    )
                    if not isinstance(program, dict) or not isinstance(program.get("instructions"), list):
                        program = None
                        status = "compile-pending"
                    else:
                        status = "compiled"
                except Exception:  # bundle 与剧本损坏按待补全处理，不中止资源更新
                    program = None
                    status = "compile-pending"

            title = story_compiler.extract_title(program) if program is not None else ""
            if program is not None and not title:
                status = "title-pending"
            display_title = (
                title
                or previous_titles.get(chapter, "")
                or ("未下载" if status == "download-pending" else "待补全")
            )
            instructions = program.get("instructions") if program is not None else []
            command_count = len(instructions) if isinstance(instructions, list) else 0
            speakers = story_compiler.extract_speakers(program) if program is not None else {}
            episodes = self._program_episodes(
                chapter, area, program, event_id=previous_event_ids.get(chapter)
            )
            catalog_rows.append({
                "chapter": chapter,
                "area": area,
                "title": display_title,
                "titleSource": "official-bundle" if title else status,
                "completionStatus": status,
                "downloaded": downloaded,
                "commands": command_count,
                "speakers": speakers,
            })
            rows.append({
                "chapterAsset": chapter,
                "area": area,
                "title": display_title,
                "titleSource": "official-bundle" if title else status,
                "completionStatus": status,
                "downloaded": downloaded,
                "playable": bool(program is not None and episodes),
                "previousBundleSignature": previous_bundle_signature,
                "bundleSignature": bundle_signature,
                "bundleChanged": previous_bundle_signature != bundle_signature,
                "program": program,
                "episodes": episodes,
            })
            if program is None:
                continue
            payload = (json.dumps(program, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
            artifact_key = f"story/{chapter}.json"
            artifacts[artifact_key] = {
                "data": payload,
                "kind": "other",
                "group": "story",
                "tags": ["story-program"],
                "source_bundles": list(getattr(source_entry, "source_bundles", []) or refs),
                "depends_on": [],
                "complete": True,
                "ext": {"chapter": chapter, "commands": command_count},
            }

        # 别名的原始资源和编译程序仍可保留，角色章目录与更新摘要不重复计入它。
        aliases = chapter_aliases(self._read_derived_json(root / "derived" / "story.json"))
        catalog_rows = sorted((r for r in catalog_rows if r["chapter"] not in aliases),
                              key=lambda row: row["chapter"])
        catalog_payload = (json.dumps(
            {"schema": 1, "entries": catalog_rows}, ensure_ascii=False, indent=1
        ) + "\n").encode("utf-8")
        artifacts["story/catalog.json"] = {
            "data": catalog_payload,
            "kind": "other",
            "group": "story",
            "tags": ["story-catalog"],
            "source_bundles": [],
            "depends_on": [],
            "complete": True,
            "ext": {},
        }
        self._update_story_rows = [r for r in rows if r["chapterAsset"] not in aliases]
        self._chapter_speakers = {
            str(row["chapter"]): dict(row.get("speakers") or {})
            for row in catalog_rows
        }
        return artifacts

    @staticmethod
    def _unit_label(unit: Mapping[str, Any], unit_id: str) -> str:
        character = str(unit.get("characterName") or unit.get("fullName") or "").strip()
        title = str(unit.get("unitName") or "").strip()
        if character and title:
            return f"{character}（{title}）"
        return character or title or f"未命名单位（单位号 {unit_id}）"

    @staticmethod
    def _chapter_label(chapter: Mapping[str, Any], asset: str) -> str:
        title = str(chapter.get("title") or "").strip()
        if title and title != "待补全":
            return title
        return f"章节键 {asset}（标题待补全）"

    def _build_completion_message(
        self,
        old_book: Mapping[str, Any],
        new_book: Mapping[str, Any],
        old_story: Mapping[str, Any],
        new_story: Mapping[str, Any],
    ) -> str:
        """比较派生文档并生成任务终态摘要，不把资源键伪装成标题。"""
        from games.tskx.import_package import _chapter_map

        old_units = {
            str(row.get("unitId")): row
            for row in old_book.get("units", [])
            if isinstance(row, Mapping) and row.get("unitId") is not None
        }
        new_units = {
            str(row.get("unitId")): row
            for row in new_book.get("units", [])
            if isinstance(row, Mapping) and row.get("unitId") is not None
        }
        added_units = [unit_id for unit_id in new_units if unit_id not in old_units]
        changed_units = [
            unit_id for unit_id, unit in new_units.items()
            if unit_id in old_units and any(
                str(unit.get(field) or "") != str(old_units[unit_id].get(field) or "")
                for field in ("characterName", "unitName")
            )
        ]
        changed_units = list(dict.fromkeys([*changed_units, *sorted(self._changed_avatar_ids & new_units.keys())]))

        old_chapters = _chapter_map(dict(old_story))
        new_chapters = _chapter_map(dict(new_story))
        added_chapters: list[str] = []
        changed_chapters: list[str] = []
        for row in self._update_story_rows:
            asset = str(row.get("chapterAsset") or "")
            current = new_chapters.get(asset)
            previous = old_chapters.get(asset)
            if not asset or current is None:
                continue
            if previous is None:
                added_chapters.append(asset)
                continue
            previous_episodes = [
                (str(item.get("scenarioNo") or ""), str(item.get("title") or ""), bool(item.get("r18")))
                for item in previous.get("episodes", []) if isinstance(item, Mapping)
            ]
            current_episodes = [
                (str(item.get("scenarioNo") or ""), str(item.get("title") or ""), bool(item.get("r18")))
                for item in current.get("episodes", []) if isinstance(item, Mapping)
            ]
            if (
                str(previous.get("title") or "") != str(current.get("title") or "")
                or previous_episodes != current_episodes
                or bool(previous.get("playable")) != bool(current.get("playable"))
                or bool(row.get("bundleChanged"))
            ):
                changed_chapters.append(asset)

        removed_units = sorted(set(old_units) - set(new_units))
        removed_chapters = sorted(set(old_chapters) - set(new_chapters))
        pending_download = [row for row in self._update_story_rows if not row.get("downloaded")]
        pending_completion = [
            row for row in self._update_story_rows
            if row.get("downloaded") and row.get("completionStatus") != "compiled"
            and not bool((new_chapters.get(str(row.get("chapterAsset") or "")) or {}).get("playable"))
        ]
        changes: list[str] = []
        if added_units:
            labels = [self._unit_label(new_units[key], key) for key in added_units[:5]]
            changes.append(f"新增角色 {len(added_units)} 个（{'、'.join(labels)}）")
        if changed_units:
            labels = [self._unit_label(new_units[key], key) for key in changed_units[:5] if key in new_units]
            suffix = f"等 {len(changed_units)} 个" if len(changed_units) > 5 else f"{len(changed_units)} 个"
            changes.append(f"角色资料或头像变化 {suffix}" + (f"（{'、'.join(labels)}）" if labels else ""))
        if added_chapters:
            labels = [self._chapter_label(new_chapters[key], key) for key in added_chapters[:5]]
            changes.append(f"新增剧情章节 {len(added_chapters)} 章（{'、'.join(labels)}）")
        if changed_chapters:
            labels = [self._chapter_label(new_chapters[key], key) for key in changed_chapters[:5]]
            changes.append(f"剧情章节变化 {len(changed_chapters)} 章（{'、'.join(labels)}）")
        if removed_chapters:
            labels = [self._chapter_label(old_chapters[key], key) for key in removed_chapters[:5]]
            changes.append(
                f"退出官方剧情目录 {len(removed_chapters)} 章（{'、'.join(labels)}）"
            )
        if removed_units:
            changes.append(f"退出官方角色目录 {len(removed_units)} 个")
        if not changes:
            changes.append("无新增或变化的角色、剧情章节")
        if pending_download:
            keys = [str(row.get("chapterAsset") or "") for row in pending_download[:5]]
            changes.append(
                f"未下载剧情章节 {len(pending_download)} 章"
                + (f"（章节键：{'、'.join(keys)}）" if keys else "")
            )
        if pending_completion:
            keys = [str(row.get("chapterAsset") or "") for row in pending_completion[:5]]
            changes.append(
                f"已下载但待补全 {len(pending_completion)} 章"
                + (f"（章节键：{'、'.join(keys)}）" if keys else "")
            )
        return "本次更新：" + "；".join(changes)

    def completion_message(self) -> str:
        """返回完整更新发布后的终态变化摘要。"""
        return self._completion_message

    def _build_chara_table(self, index: Any) -> bytes | None:
        """从候选索引绑定的官方 Master bundle 生成角色名映射。"""
        if self.bundle_cache_dir is None:
            return None

        try:
            from tools.tskx_chara_table import (
                CHAPTER_ASSET,
                SHEET,
                _chapter_tree,
                build_document,
                parse_chapter_rows,
            )
        except ModuleNotFoundError:
            # 角色名表是可选派生资料；正式插件包不携带开发 CLI 工具。
            return None

        entries = getattr(index, "entries", []) or []
        entry = next((item for item in entries if getattr(item, "key", None) == CHAPTER_ASSET), None)
        if entry is None:
            return None
        refs = getattr(entry, "source_bundles", []) or []
        if not refs or not isinstance(refs[0], Mapping):
            return None
        bundle_name = refs[0].get("name")
        expected = refs[0].get("sha256")
        if (
            not isinstance(bundle_name, str)
            or not bundle_name
            or Path(bundle_name).name != bundle_name
            or not isinstance(expected, str)
            or re.fullmatch(r"[a-f0-9]{64}", expected) is None
        ):
            return None

        bundle_path = self.bundle_cache_dir / bundle_name
        if not bundle_path.is_file():
            return None
        digest = hashlib.sha256()
        with bundle_path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        actual = digest.hexdigest()
        if actual != expected:
            return None

        tree = _chapter_tree(bundle_path)
        sheets = tree.get("settingList") or []
        if not isinstance(sheets, list) or not sheets:
            raise ValueError("Master.chapter.settingList 为空")
        rows = sheets[0].get("rows") if isinstance(sheets[0], dict) else None
        if not isinstance(rows, list):
            raise ValueError("Master.chapter.settingList[0].rows 必须是数组")
        if not rows:
            raise ValueError("Master.chapter.settingList[0].rows 为空")
        characters, _skipped = parse_chapter_rows(rows)
        if not characters:
            raise ValueError("Master.chapter.settingList[0].rows 未解析出角色条目")
        document = build_document(characters, {
            "asset": CHAPTER_ASSET,
            "bundle": bundle_name,
            "sha256": actual,
            "sheet": SHEET,
        })
        return (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    def export_bundle(self, raw: bytes, entries: list[dict[str, Any]]) -> Any:
        """按 TSKX 的资源形态导出:音频重编码成 AAC,其余交给通用导出器。

        包内语音与音效本来就是 Vorbis(实测 ``m_CompressionFormat == 1``,
        约 54–90 kbps),但 UnityPy 只交出解码后的 PCM(单声道 706 kbps、
        立体声 1411 kbps),原样入库会膨胀十几倍;BGM 与背景语音是真正的 PCM。
        这里把 WAV 音轨按类别重编码成与源码率同量级的 AAC 并改名为 ``.m4a``,
        已经是 Ogg 的音轨原样保留。资源键不变,只看落盘文件路径。

        ``Adventure/Effects`` 下的 ``AE_*`` 预制体不在通用导出器的五类角色里,
        这里单独交给 :func:`collector.effects.export_effect` 导出粒子文档与
        贴图;剧本的 ``sprite`` 指令按名字引用它们。

        视频与字体同样不在通用导出器的角色表里:VideoClip 的字节存在包内
        ``CAB-*.resource`` 流里,按 ``m_ExternalResources`` 的偏移与长度切出原始
        mp4;Font 资产把字体文件放在 ``m_FontData``,原样落盘。

        Args:
            raw: bundle 原始字节。
            entries: 该包的条目列表,每项至少含 ``key`` 与 ``role``。

        Returns:
            ExportResult: 合并后的成功文件、失败原因与不可导出键;编码失败的音轨
            记进 ``failures``,不落盘成未压缩文件;包里不存在的对象原样转发到
            ``missing``(不阻断发布)。

        复杂度:
            时间 O(包内对象数 + 采样数 + 粒子节点数),空间 O(单个音频的 WAV + M4A 字节)。
        """
        from collector.audio import AudioToolingError, encode_aac
        from collector.unity import ExportResult, export_entries, looks_like_wav

        effect_entries = [entry for entry in entries if _is_effect_prefab(entry)]
        video_entries = [entry for entry in entries if entry.get("role") == "video"]
        font_entries = [entry for entry in entries if entry.get("role") == "font"]
        rest = [entry for entry in entries
                if not _is_effect_prefab(entry) and entry.get("role") not in ("video", "font")]
        exported = export_entries(raw, rest)
        files: list[tuple[str, str, str, bytes]] = list(exported.files)
        failures = list(exported.failures)
        not_exportable = list(exported.not_exportable)
        _export_effects(raw, effect_entries, files, failures, not_exportable)
        _export_videos(raw, video_entries, files, failures)
        _export_fonts(raw, font_entries, files, failures)
        converted: list[tuple[str, str, str, bytes]] = []
        for key, role, name, data in files:
            if role != "audio" or not looks_like_wav(data):
                converted.append((key, role, name, data))
                continue
            try:
                encoded = encode_aac(data, bitrate=_aac_bitrate(key))
            except AudioToolingError as exc:
                failures.append(f"{key}: {exc}")
                continue
            stem = name.rsplit(".", 1)[0] if "." in name else name
            converted.append((key, role, stem + ".m4a", encoded))
        return ExportResult(
            converted, failures, not_exportable, list(exported.missing)
        )

    def discover(self, ctx: Any) -> dict[str, str]:
        """发现资源版本与主清单地址。

        Args:
            ctx: ``dict`` 或 :class:`core.module.Ctx`；可携带两份清单字节。

        Returns:
            dict[str, str]: ``{asset_version, catalog_url}``。

        Complexity:
            时间 O(len(main_bytes) + len(sound_bytes))，空间 O(1)。
        """
        if isinstance(ctx, dict):
            main_bytes = ctx.get("main_bytes")
            sound_bytes = ctx.get("sound_bytes")
        elif isinstance(ctx, Ctx):
            main_bytes = ctx.main_bytes
            sound_bytes = ctx.sound_bytes
        else:
            main_bytes = getattr(ctx, "main_bytes", None)
            sound_bytes = getattr(ctx, "sound_bytes", None)
        version = (self.asset_version(main_bytes, sound_bytes)
                   if isinstance(main_bytes, bytes) and isinstance(sound_bytes, bytes)
                   else "")
        return {"asset_version": version, "catalog_url": CDN + MAIN_NAME}

    def parse_catalog(self, raw: bytes) -> Catalog:
        """只解析主 Addressables 清单。

        Args:
            raw: 主清单原始字节。

        Returns:
            Catalog: 主清单解析结果。

        Complexity:
            时间 O(K + E)，空间 O(K + E)，K 为键数、E 为 entry 数。
        """
        return Catalog(raw, "main")

    def classify(self, key: str) -> dict[str, Any] | None:
        """把一个 Addressables 键委托给 TSKX 分类器。

        Args:
            key: Addressables 的 location key。

        Returns:
            dict | None: ``{kind, section, group, role, tags}``;``None`` 表示不采集。

        Complexity:
            时间 O(路径分段数 + 文件名长度 × 规则数)，空间 O(路径分段数)。
        """
        return classify_key(key)

    def plan_dependencies(self, catalog: Any) -> DownloadPlan:
        """由合并或单份清单产出全量下载计划。

        Args:
            catalog: ``parse_catalog`` 的产物。

        Returns:
            DownloadPlan: 按分类结果生成的下载计划；被跳过的键数量附在
                ``skipped`` / ``skipped_count`` 属性上。

        Complexity:
            时间 O(K × (分类成本 + bundle 闭包成本))，空间 O(K + B)。
        """
        return self.plan_for_keys(catalog)

    def asset_version(self, main_bytes: bytes, sound_bytes: bytes) -> str:
        """计算双清单的内容身份。

        Args:
            main_bytes: 主清单原始字节。
            sound_bytes: 声音清单原始字节。

        Returns:
            str: ``<sha256(main)>-<sha256(sound)>``。

        Complexity:
            时间 O(len(main_bytes) + len(sound_bytes))，空间 O(1)。
        """
        return (f"{hashlib.sha256(main_bytes).hexdigest()}-"
                f"{hashlib.sha256(sound_bytes).hexdigest()}")

    def fetch_snapshot(self, cdn: str, cache_dir: str | Path, opener: Any, refresh: bool = False) -> dict[str, Any]:
        """通过注入的 opener 获取并缓存双清单快照。

        Args:
            cdn: bundle CDN 根地址。
            cache_dir: 缓存根目录；清单写入其 ``catalog`` 子目录。
            opener: 提供 ``open(Request)`` 的可注入取源对象。
            refresh: ``True`` 时向官方做条件请求(官方更新检测/刷新清单用);
                远端未变(304)沿用缓存,变了才重新下载并回写,失败时保持缓存原样。

        Returns:
            dict[str, Any]: ``main_bytes``、``sound_bytes``、``hash_text``、
                ``urls`` 与 ``sizes``。

        Raises:
            RuntimeError: 主清单或声音清单为空、读取失败或缓存写入失败。

        Complexity:
            时间 O(M + S + H)，空间 O(M + S + H)，M/S/H 为三份响应大小。
        """
        catalog_dir = Path(cache_dir) / "catalog"
        catalog_dir.mkdir(parents=True, exist_ok=True)
        root = cdn.rstrip("/") + "/"
        urls = {
            "main": root + MAIN_NAME,
            "sound": root + SOUND_NAME,
            "hash": root + HASH_NAME,
        }
        main = self._cached_or_fetched(catalog_dir / MAIN_NAME, urls["main"], opener, refresh=refresh)
        sound = self._cached_or_fetched(catalog_dir / SOUND_NAME, urls["sound"], opener, refresh=refresh)

        hash_path = catalog_dir / HASH_NAME
        if not refresh and hash_path.is_file() and hash_path.stat().st_size > 0:
            hash_raw = hash_path.read_bytes()
        else:
            try:
                hash_raw = self._read_url(urls["hash"], opener)
            except (OSError, urllib.error.URLError):
                # 上游可能没有发布 hash；没有服务端值时不能臆造本地摘要。
                # refresh 模式下这一步是更新检测的锚点之一,失败也要落到
                # 「无官方 hash」而不是用本地旧值冒充。
                if refresh:
                    hash_raw = b""
                elif hash_path.is_file() and hash_path.stat().st_size > 0:
                    hash_raw = hash_path.read_bytes()
                else:
                    hash_raw = b""
            if hash_raw:
                hash_path.write_bytes(hash_raw)

        hash_text = hash_raw.decode("utf-8", errors="replace").strip() if hash_raw else ""
        return {
            "main_bytes": main,
            "sound_bytes": sound,
            "hash_text": hash_text,
            "urls": urls,
            "sizes": {"main": len(main), "sound": len(sound), "hash": len(hash_raw)},
        }

    @staticmethod
    def _read_url(
        url: str,
        opener: Any,
        headers: Mapping[str, str] | None = None,
    ) -> bytes:
        """用注入 opener 读取一个 URL 的全部响应体。

        Args:
            url: 待读取的 URL。
            opener: 提供 ``open(Request)`` 的 opener。
            headers: 附加请求头；条件请求用它携带 ``If-Modified-Since``。

        Returns:
            bytes: 响应体字节。

        Raises:
            OSError: opener 或响应读取失败时向调用方传递底层错误。

        Complexity:
            时间 O(N)，空间 O(N)，N 为响应体大小。
        """
        request = urllib.request.Request(url, headers=dict(headers or {}))
        response = opener.open(request)
        try:
            return response.read()
        finally:
            close = getattr(response, "close", None)
            if close is not None:
                close()

    def _cached_or_fetched(self, path: Path, url: str, opener: Any, refresh: bool = False) -> bytes:
        """读取非空缓存，必要时向官方重新验证并回写。

        ``refresh=True`` 不再无条件重下整份清单：缓存存在时带
        ``If-Modified-Since`` 做条件请求，远端返回 304 就继续用缓存；
        只有清单真的变了才重新下载。TSKX 主清单约 64MB，无条件重下会让
        「检查更新」卡十分钟以上。

        Args:
            path: 缓存文件路径。
            url: 缓存对应的源 URL。
            opener: 注入的 opener。
            refresh: ``True`` 时向官方做条件请求；远端未变时保留缓存，
                网络失败时缓存原样保留，不误用旧值。

        Returns:
            bytes: 非空清单内容。

        Raises:
            RuntimeError: 获取失败或响应为空。

        Complexity:
            时间 O(N)，空间 O(N)，N 为文件大小。
        """
        cached = b""
        cached_mtime = 0.0
        if path.is_file():
            try:
                stat = path.stat()
                data = path.read_bytes()
            except OSError:
                data = b""
            else:
                # read_bytes 的长度必须与文件声明的实际字节数一致；同时拒绝
                # 空缓存，避免把截断文件当作成功命中。
                if data and len(data) == stat.st_size:
                    cached = data
                    cached_mtime = stat.st_mtime
        if cached and not refresh:
            return cached

        headers: dict[str, str] = {}
        if cached:
            headers["If-Modified-Since"] = email.utils.formatdate(
                cached_mtime, usegmt=True
            )
        try:
            data = self._read_url(url, opener, headers)
        except urllib.error.HTTPError as exc:
            if exc.code == 304 and cached:
                close = getattr(exc, "close", None)
                if close is not None:
                    close()
                return cached
            raise RuntimeError(f"读取清单失败:{url}") from exc
        except Exception as exc:  # noqa: BLE001 - 添加 URL 上下文
            raise RuntimeError(f"读取清单失败:{url}") from exc
        if not data:
            raise RuntimeError(f"清单响应为空:{url}")
        path.write_bytes(data)
        return data

    def parse_catalogs(self, main_bytes: bytes, sound_bytes: bytes) -> Catalog:
        """解析主清单与 UnityFS 声音清单并返回合并视图。

        Args:
            main_bytes: 主清单 JSON 字节。
            sound_bytes: ``catalog_sound.bundle`` 的 UnityFS 字节。

        Returns:
            Catalog: 主清单优先的双清单合并视图。

        Complexity:
            时间 O(K_main + K_sound + E_main + E_sound)，空间 O(K_main + K_sound)。
        """
        main = Catalog(main_bytes, "main")
        sound_json = self._catalog_json_from_bundle(sound_bytes)
        sound = Catalog(sound_json, "sound")
        return _MergedCatalog(main, sound)

    @staticmethod
    def _catalog_json_from_bundle(raw: bytes) -> bytes:
        """从 UnityFS 声音 bundle 中提取最大的 Addressables TextAsset。

        Args:
            raw: ``catalog_sound.bundle`` 的原始 UnityFS 字节。

        Returns:
            bytes: 内嵌清单 JSON 字节。

        Raises:
            RuntimeError: bundle 中没有可识别的清单 TextAsset。

        Complexity:
            时间 O(O + P)，空间 O(P)，O 为 UnityPy 对象数、P 为最大候选文本大小。
        """
        import UnityPy

        env = UnityPy.load(raw)
        best: bytes | None = None
        for obj in env.objects:
            if obj.type.name != "TextAsset":
                continue
            data = obj.read()
            body = getattr(data, "m_Script", None) or getattr(data, "script", None)
            if isinstance(body, str):
                body = body.encode("utf-8")
            if (body and b"m_KeyDataString" in body
                    and (best is None or len(body) > len(best))):
                best = body
        if best is None:
            raise RuntimeError("catalog_sound.bundle 里没有找到内嵌清单")
        return best

    def plan_for_keys(self, catalog: Catalog, keys: Iterable[str] | None = None,
                      kinds: Iterable[str] | None = None, max_depth: int = 3) -> DownloadPlan:
        """按指定键生成带 bundle 下载范围的计划。

        Args:
            catalog: 主清单或双清单合并视图。
            keys: 要考虑的字符串键；``None`` 表示清单中的全部字符串键。完整合并
                catalog 的完整键选择会在计划上附带单位资源覆盖摘要。
            kinds: 可选的 ``kind`` 白名单；``None`` 表示不按 kind 过滤。
            max_depth: bundle 闭包的最大展开深度。

        Returns:
            DownloadPlan: 去重后的分类条目；每条 ``depends_on`` 均为空。

        Complexity:
            时间 O(K × (分类成本 + 闭包成本))，空间 O(K + B)。
        """
        selected_keys = list(keys) if keys is not None else None
        unit_resource_ids = (
            _catalog_unit_resource_ids(catalog)
            if kinds is None and _has_full_catalog_keys(catalog, selected_keys)
            else None
        )
        plan, skipped = self._plan_for_keys(catalog, selected_keys, kinds, max_depth)
        setattr(plan, "skipped", skipped)
        setattr(plan, "skipped_count", skipped)
        if unit_resource_ids is not None:
            setattr(plan, "unit_resource_ids", unit_resource_ids)
        return plan

    def _plan_for_keys(self, catalog: Catalog, keys: Iterable[str] | None,
                       kinds: Iterable[str] | None, max_depth: int = 3) -> tuple[DownloadPlan, int]:
        """执行计划生成并返回计划及被跳过的键计数。

        Args:
            catalog: 清单或合并视图。
            keys: 键迭代器；``None`` 表示遍历 catalog 中的字符串键。
            kinds: 可选分类白名单。
            max_depth: bundle 闭包的最大展开深度。

        Returns:
            tuple[DownloadPlan, int]: 计划与分类返回 ``None`` 的键数。

        Complexity:
            时间 O(K × (分类成本 + 闭包成本))，空间 O(K + B)。
        """
        selected = ([value for _, kind, value in catalog.keys if kind == "str"]
                    if keys is None else list(keys))
        allowed = None if kinds is None else set(kinds)
        bundle_map = catalog.key_to_bundle()
        entries: list[PlanEntry] = []
        seen: set[tuple[str, str, str]] = set()
        skipped = 0
        closure_cache: dict[tuple[str, int], set[str]] = {}
        issue_cache: dict[tuple[str, int], list[str]] = {}
        for key in selected:
            if not isinstance(key, str):
                skipped += 1
                continue
            info = self.classify(key)
            if info is None:
                skipped += 1
                continue
            if allowed is not None and info["kind"] not in allowed:
                continue
            identity = ("tskx", key, info["role"])
            if identity in seen:
                continue
            seen.add(identity)
            primary = bundle_map.get(key)
            bundle_names: list[str] = []
            if primary:
                bundle_names.append(primary)
                cache_key = (primary, max_depth)
                if cache_key not in closure_cache:
                    closure_cache[cache_key], issue_cache[cache_key] = self._scan_bundle_closure(
                        catalog, primary, max_depth)
                for extra in sorted(closure_cache[cache_key]):
                    if extra not in bundle_names:
                        bundle_names.append(extra)
            refs = [BundleRef(name=name, url=CDN + name, bytes=0, sha256="")
                    for name in bundle_names]
            closure_issues = issue_cache[(primary, max_depth)] if primary else []
            entry = PlanEntry(
                key=key,
                kind=info["kind"],
                section=info["section"],
                group=info["group"],
                role=info["role"],
                tags=list(info.get("tags", [])),
                bundle_refs=refs,
                depends_on=[],
                closure_issues=closure_issues,
            )
            setattr(entry, "complete", not closure_issues)
            entries.append(entry)
        return DownloadPlan(entries), skipped

    def bundle_closure(self, catalog: Catalog, bundle: str, max_depth: int = 3) -> set[str]:
        """解析 bundle 级依赖闭包，不把它混入条目级依赖。

        Args:
            catalog: 主清单或双清单合并视图。
            bundle: 起始 bundle 名。
            max_depth: 最多沿依赖边展开的层数。

        Returns:
            set[str]: 额外需要下载的 bundle 名，不包含起始 bundle。

        Complexity:
            时间 O(V + E)（受 ``max_depth`` 限制），空间 O(V)。
        """
        closure, _ = self._scan_bundle_closure(catalog, bundle, max_depth)
        return closure

    def _scan_bundle_closure(self, catalog: Catalog, bundle: str,
                             max_depth: int) -> tuple[set[str], list[str]]:
        """单趟扫描 bundle 闭包，同时计算额外资源与 fail-closed 问题。

        Args:
            catalog: 主清单或双清单合并视图。
            bundle: 起始 bundle 名。
            max_depth: 最多沿依赖边展开的层数。

        Returns:
            tuple[set[str], list[str]]: (额外 bundle 集合, 问题列表)。

        Complexity:
            时间 O(V + E)（受 ``max_depth`` 限制），空间 O(V)。
        """
        result: set[str] = set()
        issues: set[str] = set()
        if max_depth < 0:
            return result, [f"truncated:{bundle}"]
        queued: set[str] = {bundle}
        queue: list[tuple[str, int]] = [(bundle, 0)]
        while queue:
            current, depth = queue.pop(0)
            source = (catalog.catalog_for_bundle(current)
                      if isinstance(catalog, _MergedCatalog) else catalog)
            offset = self._bundle_offset(source, current)
            if source is None or offset is None:
                issues.add(f"unresolved:{current}")
                continue
            # 只消费 bundle 名对应 offset 的 bucket，并筛选
            # AssetBundleProvider 自身条目；资源条目不能伪装成依赖源。
            dependencies: list[str] = []
            for entry_id in source.buckets.get(offset, ()):
                entry = source.entry(entry_id)
                if entry[1] != source.bundle_provider:
                    continue
                if entry[2] < 0:
                    # Addressables 用负 ordinal 表示该 bundle 自身条目未声明依赖；
                    # 这不是解析失败，必须 fail-open 为“无额外依赖”。
                    continue
                dependency = source.bundle_of_ordinal(entry[2])
                if dependency is None:
                    issues.add(f"unresolved:{current}")
                elif dependency != current and dependency not in queued:
                    dependencies.append(dependency)
            if dependencies and depth >= max_depth:
                issues.add(f"truncated:{bundle}")
                continue
            for dependency in dependencies:
                queued.add(dependency)
                result.add(dependency)
                queue.append((dependency, depth + 1))
        return result, sorted(issues)

    def bundle_closure_issues(self, catalog: Catalog, bundle: str, max_depth: int = 3) -> list[str]:
        """报告 bundle 闭包无法解析或受深度上限截断的问题。

        Args:
            catalog: 主清单或双清单合并视图。
            bundle: 起始 bundle 名。
            max_depth: 最多沿依赖边展开的层数。

        Returns:
            list[str]: 去重且稳定排序的问题标识；正常闭包返回空列表。

        Complexity:
            时间 O(V + E)（受 ``max_depth`` 限制），空间 O(V)。
        """
        _, issues = self._scan_bundle_closure(catalog, bundle, max_depth)
        return issues

    @staticmethod
    def _bundle_offset(catalog: Catalog | None, bundle: str) -> int | None:
        """在清单键表中定位 bundle 名对应的字节偏移。

        Args:
            catalog: 源清单；为空时不进行查找。
            bundle: 目标 bundle 名。

        Returns:
            int | None: 键表中的字节偏移；无法定位时为 ``None``。

        Complexity:
            时间 O(K)，空间 O(1)。
        """
        if catalog is None:
            return None
        offsets = getattr(catalog, "_bundle_offsets", None)
        if offsets is None:
            offsets = {
                value: offset
                for offset, kind, value in catalog.keys
                if kind == "str" and isinstance(value, str) and value.endswith(".bundle")
            }
            setattr(catalog, "_bundle_offsets", offsets)
        return offsets.get(bundle)

    def build_download_manifest(self, snapshot: dict[str, Any], plan: DownloadPlan,
                                skipped_keys: int = 0) -> dict[str, Any]:
        """将快照与下载计划转换为任务 9 消费的下载清单。

        只有全量合并目录计划带有 ``unit_resource_ids`` 时才输出
        ``unitResourceIds``；局部计划不生成不完整的覆盖声明。

        Args:
            snapshot: ``fetch_snapshot`` 返回的双清单快照。
            plan: ``plan_for_keys`` 或 ``plan_dependencies`` 的结果。
            skipped_keys: 分类器返回 ``None`` 而跳过的键数；默认值为 ``0``。

        Returns:
            dict[str, Any]: schema 1 的 TSKX 下载清单。

        Complexity:
            时间 O(N + R)，空间 O(N + R)，N 为条目数、R 为 bundle 引用数。
        """
        entries = []
        unresolved: set[str] = set()
        for item in plan.entries:
            unresolved.update(item.closure_issues)
            entries.append({
                "key": item.key,
                "kind": item.kind,
                "section": item.section,
                "group": item.group,
                "role": item.role,
                "tags": list(item.tags),
                "closure_issues": list(item.closure_issues),
                "bundle_refs": [
                    {"name": ref.name, "url": ref.url, "bytes": 0, "sha256": ""}
                    for ref in item.bundle_refs
                ],
                "depends_on": [],
            })
        return {
            "schema": 1,
            "game": "tskx",
            "rules_version": MANIFEST_RULES_VERSION,
            "source_asset_version": self.asset_version(
                snapshot["main_bytes"], snapshot["sound_bytes"]),
            "catalog_hash": snapshot.get("hash_text", ""),
            "skipped_keys": int(skipped_keys),
            "unresolved_closures": sorted(unresolved),
            "entries": entries,
            **({"unitResourceIds": list(plan.unit_resource_ids)}
               if hasattr(plan, "unit_resource_ids") else {}),
        }

    def known_sections(self) -> set[str]:
        """返回分类器已知的原始资源段名。

        Returns:
            set[str]: ``SECTION_KIND`` 与 ``SUB_KIND`` 覆盖的段名，并排除明确
                跳过的运行时段。

        Complexity:
            时间 O(S)，空间 O(S)，S 为分类表中的段名数量。
        """
        sections = {section.lower() for section in SECTION_KIND}
        sections.update(section.lower() for section, _ in SUB_KIND)
        sections.difference_update(section.lower() for section in SKIP_SECTIONS)
        return sections

    def _fill_character_chapter_units(self, units: dict[str, dict[str, Any]]) -> None:
        """给只有角色章佐证的新单位补角色号、角色名与图鉴语音清单。

        新单位没有图鉴行时，``characterId``、``characterName`` 与 ``voices``
        都可能为空。角色号按单位号推导；角色名取该章编译程序里说话次数最多的
        人；图鉴语音从官方清单的 ``Sound/Voice/<单位>`` 条目生成，只保留
        ``vo_c``，名称优先取其他单位上一致的后缀名，没有来源时明确标成未命名，
        不再把资源号或剧情语音混进图鉴列表。

        Args:
            units: ``qualified_rows`` 产出的单位表，就地修改。

        Complexity:
            时间 O(清单条目数 + 单位数 + 语音数)，空间 O(语音条目数)。
        """
        names: dict[str, str] = {}
        if self.story_sync:
            for asset, speakers in (getattr(self, "_chapter_speakers", None) or {}).items():
                if isinstance(speakers, Mapping) and speakers:
                    names[asset] = str(next(iter(speakers)))
            for row in getattr(self, "_update_story_rows", []):
                asset = str(row.get("chapterAsset") or "")
                if not asset or str(row.get("area") or "") != "chara" or asset in names:
                    continue
                speakers = row.get("speakers")
                if isinstance(speakers, Mapping) and speakers:
                    names[asset] = str(next(iter(speakers)))
        manifest_voices: dict[str, list[str]] = {}
        for entry in (self.download_manifest or {}).get("entries") or []:
            if not isinstance(entry, Mapping) or entry.get("kind") != "voice":
                continue
            key = str(entry.get("key") or "")
            match = re.match(
                r"Assets/AssetBundles/Sound/Voice/(\d+)/",
                key,
            )
            if not match:
                continue
            voice_id = str(entry.get("group") or key.rsplit("/", 1)[-1].rsplit(".", 1)[0])
            if voice_id:
                manifest_voices.setdefault(match.group(1), []).append(voice_id)
        suffix_names, suffix_order = voice_suffix_names(units.values())
        rank = {suffix: index for index, suffix in enumerate(suffix_order)}
        for unit_id, unit in units.items():
            if (not isinstance(unit, dict)
                    or unit.get("unitEvidence") not in {"character-chapter", "character-art"}):
                continue
            if unit.get("characterId") is None:
                unit["characterId"] = character_id_for(int(unit_id))
            if not str(unit.get("characterName") or "").strip():
                name = names.get(unit_id, "")
                if name:
                    unit["characterName"] = name
            ids = sorted(set(manifest_voices.get(unit_id, [])))
            if not ids:
                continue
            book_ids = [
                voice_id for voice_id in ids
                if voice_suffix(voice_id) and voice_id.startswith(f"vo_c{unit_id}_")
            ]
            if not book_ids:
                # 没有标准图鉴语音时保留旧的通用语音；剧情语音仍不混入。
                book_ids = [voice_id for voice_id in ids if not is_story_voice(voice_id)]
            if not book_ids:
                continue
            previous = {
                str(voice.get("id")): voice
                for voice in unit.get("voices") or []
                if isinstance(voice, Mapping) and voice.get("id")
            }
            rebuilt: list[dict[str, Any]] = []
            for voice_id in book_ids:
                prior = previous.get(voice_id) or {}
                rebuilt.append({
                    "name": voice_name_for(voice_id, prior.get("name"), suffix_names),
                    "id": voice_id,
                    "unlock": int(prior.get("unlock") or 1),
                    "condition": prior.get("condition"),
                })
            rebuilt.sort(key=lambda voice: (
                rank.get(voice_suffix(voice["id"]) or "", len(rank)),
                voice_suffix(voice["id"]) or voice["id"],
            ))
            unit["voices"] = rebuilt

    def build_derived(self, index: Any, generation_root: Path) -> dict[str, bytes]:
        """按当前索引重建图鉴、剧情目录与观看层三份文档。

        完整清单只界定资源覆盖。保留已有客户端单位、精确同号官方角色章，
        忽略只在素材或社区名册中出现的编号，不依赖本机是否已下载章包。
        ``derived/view`` 与索引同代发布，下载后不用再手工跑观看层构建工具。

        Args:
            index: 候选代际索引，提供 ``entries``。
            generation_root: 写入事务的活树根（``<library_root>/<game>``）。

        Returns:
            dict[str, bytes]: ``book.json`` 与 ``story.json`` 相对派生目录的
            路径到字节;流水线会统一加上 ``derived/`` 前缀。

        Raises:
            ValueError: 索引条目结构不符合单位/章节裁剪的预期。

        复杂度:
            时间 O(单位数 + 章节数 + 索引条目数)，空间 O(两份派生文档大小)。
        """
        from games.tskx.import_package import _chapter_map, _json_bytes, merge_book, merge_story
        from .view_index import build_docs

        derived = Path(generation_root) / "derived"
        book = self._read_derived_json(derived / "book.json") or {
            "schema": 1, "source": {}, "camps": [], "characters": [], "units": [],
        }
        story = self._read_derived_json(derived / "story.json") or {
            "schema": 1, "source": {}, "chapters": [], "episodes": [],
            "libraryOnly": [], "main": {"parts": []},
            "event": {"events": []}, "chara": {"characters": []},
        }
        old_book = copy.deepcopy(book)
        old_story = copy.deepcopy(story)
        entries = list(getattr(index, "entries", []) or [])
        coverage = set(self.official_unit_ids) if self.official_unit_ids is not None else None
        aliases = chapter_aliases(story)
        # 角色总览以官方清单为准：目录里已有完整角色美术、本代还没下载的
        # 单位也要建卡（文件缺失时由页面的下载入口补）。只看本地索引会把
        # 新角色藏到用户手动下载之后。
        manifest_entries = (self.download_manifest or {}).get("entries", [])
        art_entries = [
            *entries,
            *(manifest_entries if isinstance(manifest_entries, list) else []),
        ]
        chapters = chapter_units((self.download_manifest or {}).get("entries", [])
                                 if coverage is not None else entries)
        character_art = character_art_units(art_entries, official=coverage)
        units = qualified_rows(
            book, coverage, chapters, aliases,
            character_art=character_art,
            discover=True,
            use_saved_chapters=coverage is None,
        )
        self._fill_character_chapter_units(units)
        chara_table = None
        try:
            chara_table = self._build_chara_table(index)
        except (OSError, ValueError):
            pass
        chara_document: Any = None
        if chara_table is not None:
            try:
                chara_document = json.loads(chara_table.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                chara_table = None
        if chara_document is None:
            # 插件包自带 chara-table；没有客户端缓存时只沿用它做姓名到单位号的
            # 映射，不把它当成这次重建的结果再发布一次。
            fallback_table = derived / "chara-table.json"
            if fallback_table.is_file():
                try:
                    chara_document = json.loads(fallback_table.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError, ValueError):
                    chara_document = None
        name_units: dict[str, str] = {}
        if isinstance(chara_document, Mapping):
            names: dict[str, str] = {}
            rows = chara_document.get("characters")
            for row in rows if isinstance(rows, list) else []:
                if not isinstance(row, Mapping):
                    continue
                unit_id = str(row.get("unit") or "")
                name = str(row.get("name") or "").strip()
                if unit_id and name:
                    names.setdefault(unit_id, name)
                    name_units[name] = unit_id
            for unit_id, unit in units.items():
                if not str(unit.get("characterName") or "").strip() and unit_id in names:
                    unit["characterName"] = re.split(r"[-（]", names[unit_id], maxsplit=1)[0].strip()
        source = dict(book.get("source") or {})
        if coverage is None:
            source.pop("officialUnitIds", None)
            source.pop("qualifiedUnitIds", None)
        else:
            source["officialUnitIds"] = list(self.official_unit_ids)
            source["qualifiedUnitIds"] = sorted(units, key=int)
        book["source"] = source
        book["units"] = [units[uid] for uid in sorted(units, key=int)]
        merged_book = merge_book(
            {}, book, entries, aliases=aliases,
            character_art=character_art,
        )
        if self.story_sync:
            story.setdefault("chapters", [])
            if not isinstance(story["chapters"], list):
                story["chapters"] = []
            chapters = _chapter_map(story)
            units_by_id = {
                str(row.get("unitId")): row for row in merged_book.get("units", [])
                if isinstance(row, Mapping) and row.get("unitId") is not None
            }
            for update_row in self._update_story_rows:
                asset = str(update_row.get("chapterAsset") or "")
                if not asset or asset in aliases or (update_row.get("area") == "chara" and asset not in units_by_id):
                    continue
                chapter = chapters.get(asset)
                if chapter is None:
                    chapter = {"chapterAsset": asset, "episodes": [], "assets": {}}
                    story["chapters"].append(chapter)
                    chapters[asset] = chapter
                old_episode_list = [
                    episode for episode in (chapter.get("episodes") or [])
                    if isinstance(episode, dict)
                ]
                old_episodes_by_id: dict[str, list[dict[str, Any]]] = {}
                old_episodes_by_scenario: dict[int, dict[str, Any]] = {}
                for episode in old_episode_list:
                    if episode.get("id") is not None:
                        old_episodes_by_id.setdefault(str(episode["id"]), []).append(episode)
                    number = _scenario_number(episode.get("scenarioNo"))
                    if number is not None:
                        old_episodes_by_scenario.setdefault(number, episode)
                update_episodes = [
                    episode for episode in (update_row.get("episodes") or [])
                    if isinstance(episode, dict)
                ]
                episodes = []
                used_ids: set[str] = set()
                for index, episode in enumerate(update_episodes):
                    episode_id = str(episode.get("id") or "")
                    matches = old_episodes_by_id.get(episode_id, [])
                    prior = matches.pop(0) if matches else None
                    if prior is None:
                        number = _scenario_number(episode.get("scenarioNo"))
                        if number is not None:
                            prior = old_episodes_by_scenario.get(number)
                    if prior is None and len(old_episode_list) == len(update_episodes):
                        prior = old_episode_list[index]
                    merged_episode = dict(episode)
                    if prior is not None:
                        # 编译器只能按标题卡或结尾边界分集，官方主表里的场景名和
                        # ADV 标签要沿用旧目录，不能在每次资源更新后被清空。
                        for field_name in (
                            "title", "label", "advId", "eventId", "eventName",
                            "partNumber", "chapterNo", "chapterName",
                        ):
                            if (
                                not merged_episode.get(field_name)
                                and prior.get(field_name) not in (None, "", [])
                            ):
                                merged_episode[field_name] = prior[field_name]
                    episodes.append(merged_episode)
                    used_ids.add(episode_id)
                # 主线与角色章里有少量集没有标题卡：编译器只按标题卡分集时
                # 会把它们漏掉，表现为话数跳号或整章只剩一集。旧目录里有这
                # 些集，但只有当前程序仍保留同名 label 且 label 后确实有指令
                # 时才补回；`battle` 集或只有空 label 的占位段不补，避免把
                # 无法播放的条目重新塞回目录。
                area = str(update_row.get("area") or "event")
                if area in {"main", "chara"} and isinstance(
                    update_row.get("program"), Mapping
                ):
                    instructions = update_row["program"].get("instructions")
                    instruction_list = (
                        instructions if isinstance(instructions, list) else []
                    )
                    label_positions: dict[str, int] = {}
                    label_names: dict[str, str] = {}
                    for instruction_index, instruction in enumerate(instruction_list):
                        if not isinstance(instruction, Mapping):
                            continue
                        if instruction.get("op") != "label":
                            continue
                        args = instruction.get("args")
                        label = str(
                            args[0] if isinstance(args, list) and args else ""
                        ).strip().lower()
                        if label:
                            label_positions.setdefault(label, instruction_index)
                            label_names.setdefault(label, label)
                            # 角色章程序用 ``ch<单位号>`` 作主 label，旧目录里
                            # 保存的是不带 ``ch`` 的剧本名；两种写法都登记，
                            # 才能按旧集的 label 找回没有标题卡的集。
                            if label.startswith("ch") and label[2:].isdigit():
                                label_positions.setdefault(label[2:], instruction_index)
                                label_names.setdefault(label[2:], label)
                    # 主线 label 的末两位是话数。旧目录里 0 章的 label 与
                    # 话数曾错位，不能直接拿来定位程序；同名后缀才是可靠
                    # 的对应关系。战斗集的旧 label 根本不在程序里，仍跳过。
                    main_labels_by_number: dict[int, str] = {}
                    for label in label_names:
                        match = re.fullmatch(r"main(\d+)", label)
                        if match is None or len(match.group(1)) < 2:
                            continue
                        main_labels_by_number.setdefault(
                            int(match.group(1)[-2:]), label
                        )
                    for prior_episode in old_episode_list:
                        prior_scenario = str(
                            prior_episode.get("scenarioNo") or ""
                        )
                        prior_number = _scenario_number(prior_scenario)
                        if prior_number is None:
                            continue
                        prior_label = str(
                            prior_episode.get("label") or ""
                        ).strip().lower()
                        if area == "main":
                            if not prior_label or prior_label not in label_positions:
                                continue
                            suffix = re.fullmatch(r"main(\d+)", prior_label)
                            same_number = (
                                suffix is not None
                                and int(suffix.group(1)[-2:]) == prior_number
                            )
                            program_label = (
                                label_names[prior_label] if same_number
                                else main_labels_by_number.get(prior_number)
                            )
                        else:
                            program_label = label_names.get(prior_label)
                        if not program_label:
                            continue
                        position = label_positions[program_label]
                        has_content = False
                        for instruction in instruction_list[position + 1:]:
                            if not isinstance(instruction, Mapping):
                                continue
                            if instruction.get("op") in {"label", "endscenario"}:
                                break
                            has_content = True
                            break
                        if not has_content:
                            continue
                        prior_id = str(prior_episode.get("id") or "")
                        prior_adv_id = prior_episode.get("advId")
                        if any(
                            (prior_id and prior_id == str(item.get("id") or ""))
                            or (
                                program_label
                                and program_label == str(item.get("label") or "").strip().lower()
                            )
                            or (
                                prior_adv_id is not None
                                and prior_adv_id == item.get("advId")
                            )
                            or (
                                prior_number is not None
                                and prior_number == _scenario_number(item.get("scenarioNo"))
                            )
                            or (
                                prior_scenario
                                and prior_scenario == str(item.get("scenarioNo") or "")
                            )
                            for item in episodes
                        ):
                            continue
                        restored = dict(prior_episode)
                        restored["label"] = program_label
                        episodes.append(restored)
                    episodes.sort(key=lambda item: (
                        _scenario_number(item.get("scenarioNo")) is None,
                        _scenario_number(item.get("scenarioNo")) or 0,
                    ))
                # 没有可编译集时，沿用旧代主表目录，避免把活动章清空。
                if not episodes:
                    for episode in chapter.get("episodes", []):
                        if not isinstance(episode, dict) or episode.get("id") is None:
                            continue
                        episode_id = str(episode["id"])
                        if episode_id in used_ids:
                            continue
                        episodes.append(dict(episode))
                        used_ids.add(episode_id)
                chapter["area"] = area
                chapter["chapterAsset"] = asset
                chapter["episodes"] = episodes
                if area == "event":
                    if not chapter.get("eventId"):
                        chapter["eventId"] = next(
                            (episode.get("eventId") for episode in episodes
                             if isinstance(episode.get("eventId"), int)),
                            None,
                        )
                    if not chapter.get("eventName"):
                        chapter["eventName"] = next(
                            (str(episode.get("eventName")) for episode in episodes
                             if episode.get("eventName")),
                            "",
                        )
                chapter["episodeCount"] = len(episodes)
                chapter["playable"] = bool(episodes) and bool(update_row.get("program"))
                chapter["completionStatus"] = str(
                    update_row.get("completionStatus")
                    or ("compiled" if chapter["playable"] else "download-pending")
                )
                chapter["titleSource"] = str(
                    update_row.get("titleSource") or update_row.get("completionStatus")
                    or "download-pending"
                )
                new_title = str(update_row.get("title") or "").strip()
                if str(update_row.get("completionStatus") or "") == "download-pending":
                    new_title = ""
                    for field_name in ("title", "chapterName"):
                        previous_title = str(chapter.get(field_name) or "").strip()
                        if previous_title and previous_title not in {
                            "待补全", "未下载", "标题待补全",
                        }:
                            new_title = previous_title
                            break
                    if not new_title:
                        new_title = "未下载"
                else:
                    if new_title in {"待补全", "未下载", "标题待补全"}:
                        new_title = ""
                    if not new_title:
                        for field_name in ("title", "chapterName"):
                            previous_title = str(chapter.get(field_name) or "").strip()
                            if previous_title and previous_title not in {
                                "待补全", "未下载", "标题待补全",
                            }:
                                new_title = previous_title
                                break
                    if not new_title:
                        new_title = "待补全"
                chapter["assets"] = merge_asset_refs(
                    chapter.get("assets"),
                    program_asset_refs(update_row.get("program"), name_units=name_units),
                )
                if area == "chara":
                    unit = units_by_id.get(asset, {})
                    character_name = str(
                        unit.get("characterName")
                        or ""
                    ).strip()
                    chapter["characterId"] = asset
                    chapter["characterName"] = character_name
                    chapter["title"] = new_title
                    # still 也可能来自剧本里的 STILL_ 图鉴静帧；默认封面要并入，
                    # 不能因为已经有别的 still 组就跳过 st_<单位号>。
                    for key, group in (("cutin", asset), ("still", f"st_{asset}")):
                        values = chapter["assets"].get(key)
                        merged = list(values) if isinstance(values, list) else []
                        if group not in merged:
                            merged.append(group)
                        chapter["assets"][key] = sorted(merged)
                    chapter.setdefault("debut", None)
                else:
                    chapter["title"] = new_title
                if update_row.get("downloaded"):
                    chapter.pop("catalogOnly", None)
                else:
                    chapter["catalogOnly"] = True

            official_chapters = {
                str(row.get("chapterAsset") or "") for row in self._update_story_rows
            }
            # 直接调 build_derived 的调用方可能没有先跑产物构建；此时没有章节
            # 行可比对，保留原目录，不能把整份剧情表清空。
            if official_chapters:
                current_chapters = _chapter_map(story)
                story["chapters"] = [
                    chapter for asset, chapter in current_chapters.items()
                    if asset in official_chapters
                ]
            story["main"] = {"parts": []}
            story["chara"] = {"characters": []}

        # 观看层三份文档跟索引一起发布，避免下载发布新代际后 derived/view 仍停在
        # 上一代，页面只能卡在骨架或退回两百多万条的完整索引。
        view = build_docs(
            {
                "schema": int(getattr(index, "schema", 1) or 1),
                "entries": entries,
            },
            "tskx",
            str(getattr(index, "generation", "") or ""),
            str(getattr(getattr(index, "source", None), "asset_version", "") or ""),
        )
        merged_story = merge_story(story, story, entries, unit_ids=set(units))
        manifest = self.download_manifest
        if isinstance(manifest, Mapping):
            manifest_entries = manifest.get("entries")
            manifest_entries = manifest_entries if isinstance(manifest_entries, list) else []
            story_chapters: set[str] = set()
            chara_groups: set[str] = set()
            cutin_units: set[str] = set()
            voice_by_chapter: dict[str, set[str]] = {}
            for entry in manifest_entries:
                if not isinstance(entry, Mapping):
                    continue
                kind = entry.get("kind")
                key = str(entry.get("key") or "")
                group = str(entry.get("group") or "")
                if kind == "story":
                    chapter_match = _UPDATE_CHAPTER_KEY_RE.fullmatch(key)
                    if chapter_match is not None:
                        story_chapters.add(chapter_match.group("chapter"))
                elif kind == "chara":
                    chara_groups.add(group)
                elif kind == "cutin" and "/Cutin/Characters/" in key:
                    cutin_units.update(
                        part for part in key.split("/") if part.isdigit()
                    )
                elif kind == "voice":
                    voice_match = re.fullmatch(
                        r"Assets/AssetBundles/Sound/Voice/([^/]+)/([^/]+)/([^/]+)", key
                    )
                    if voice_match is not None:
                        _section, chapter_id, filename = voice_match.groups()
                        voice_name = filename.rsplit(".", 1)[0] if "." in filename else filename
                        if voice_name:
                            voice_by_chapter.setdefault(chapter_id, set()).add(voice_name)

            for chapter in merged_story.get("chapters", []):
                if not isinstance(chapter, dict):
                    continue
                chapter_id = str(chapter.get("chapterAsset") or "")
                area = chapter.get("area")
                assets = chapter.get("assets")
                if chapter_id in story_chapters and voice_by_chapter.get(chapter_id):
                    if not isinstance(assets, dict):
                        assets = {}
                        chapter["assets"] = assets
                    voices: list[str] = []
                    for name in assets.get("voice", []) if isinstance(assets.get("voice"), list) else []:
                        if isinstance(name, str) and name and name not in voices:
                            voices.append(name)
                    for name in sorted(voice_by_chapter[chapter_id]):
                        if name not in voices:
                            voices.append(name)
                    assets["voice"] = voices
                if area == "chara" and isinstance(assets, dict):
                    unit_id = chapter_id or str(chapter.get("characterId") or "")
                    if assets.get("still") == [f"st_{unit_id}"] and f"st_{unit_id}" not in chara_groups:
                        assets.pop("still", None)
                    if assets.get("cutin") == [unit_id] and unit_id not in cutin_units:
                        assets.pop("cutin", None)
        if self.story_sync:
            self._completion_message = self._build_completion_message(
                old_book, merged_book, old_story, merged_story
            )
        payloads = {
            "book.json": _json_bytes(merged_book),
            "story.json": _json_bytes(merged_story),
            "view/index.json": _json_bytes(view["index"]),
            "view/bookvoices.json": _json_bytes(view["bookvoices"]),
            "view/audio.json": _json_bytes(view["audio"]),
        }
        if isinstance(manifest, Mapping):
            raw_unit_ids = manifest.get("unitResourceIds")
            unit_ids = list(dict.fromkeys(
                value for value in raw_unit_ids
                if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*", value)
            )) if isinstance(raw_unit_ids, list) else []
            unit_id_set = set(unit_ids)
            sprite_groups: set[str] = set()
            cutin_units: set[str] = set()
            anim_units: set[str] = set()
            voice_units: set[str] = set()
            story_units: set[str] = set()
            anim_group_ids: set[str] = set()
            for entry in manifest_entries:
                if not isinstance(entry, Mapping):
                    continue
                kind = entry.get("kind")
                key = str(entry.get("key") or "")
                group = str(entry.get("group") or "")
                if kind == "chara":
                    sprite_groups.add(group)
                elif kind == "cutin" and "/Cutin/Characters/" in key:
                    cutin_units.update(part for part in key.split("/") if part in unit_id_set)
                elif kind == "anim":
                    if group in unit_id_set:
                        anim_group_ids.add(group)
                    anim_units.update(
                        unit_id for unit_id in unit_ids if f"tf_{unit_id}" in key
                    )
                elif kind == "voice":
                    match = re.match(
                        r"^Assets/AssetBundles/Sound/Voice/(?:ImportChara/)?([0-9]+)/",
                        key,
                    )
                    if match and match.group(1) in unit_id_set:
                        voice_units.add(match.group(1))
                elif kind == "story":
                    match = re.fullmatch(
                        r"Assets/Adventure/ImportChara/([0-9]+)\.chapter\.asset", key
                    )
                    if match and match.group(1) in unit_id_set:
                        story_units.add(match.group(1))

            source_ref = getattr(index, "source", None)
            source = {
                "generation": str(getattr(index, "generation", "") or ""),
                "asset_version": str(
                    getattr(source_ref, "asset_version", "")
                    or manifest.get("source_asset_version")
                    or ""
                ),
                "catalog_hash": str(
                    getattr(source_ref, "catalog_hash", "")
                    or manifest.get("catalog_hash")
                    or ""
                ),
            }
            availability = {
                "schema": 1,
                "game": "tskx",
                "source": source,
                "units": {
                    unit_id: {
                        "sprite": any(
                            f"{prefix}_{unit_id}" in sprite_groups
                            for prefix in ("ch", "sd", "st")
                        ),
                        "cutin": unit_id in cutin_units,
                        "anim": unit_id in anim_units or unit_id in anim_group_ids,
                        "voice": unit_id in voice_units,
                        "story": unit_id in story_units,
                    }
                    for unit_id in unit_ids
                },
            }
            payloads["view/availability.json"] = _json_bytes(availability)
        if chara_table is not None:
            payloads["chara-table.json"] = chara_table
        return payloads

    @staticmethod
    def _read_derived_json(path: Path) -> dict[str, Any] | None:
        """读取上一代派生 JSON；文件缺失或损坏时返回 ``None``，由调用方兜底。"""
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return None
        return document if isinstance(document, dict) else None

    def build_viewer_ext(self, entries: Iterable[IndexEntry | Mapping[str, Any]]) -> dict[str, Any] | None:
        """通过注册模块入口生成图鉴、素材分区、角色与剧情扩展。

        Args:
            entries: 合并后的库索引条目或原始索引字典。

        Returns:
            dict | None: ``build_viewer_ext`` 的纯数据结果；无条目时为 None。

        Raises:
            TypeError: entries 不可迭代。
            AttributeError: 条目字段形状不合法。

        复杂度:
            时间 O(N + P log P + R log R)，空间 O(N + P + R)，N 为输入数，P 为图鉴键数，
            R 为角色 id 数。
        """
        return build_viewer_ext(entries)

    def convert(self, bundle_ref: Any, out: Any) -> list[Any]:
        """把已下载的包导出为库文件(**M1 不实现**)。

        Args:
            bundle_ref: 已下载的包引用。
            out: 导出目标目录。

        Returns:
            list: 产出的库文件列表。

        Raises:
            NotImplementedError: M1 明确不实现(属 M4/后续)。
        """
        raise NotImplementedError("TskxModule.convert 在 M1 不实现(属 M4/后续)")

    def build_story(self, script_asset: StoryAsset) -> dict[str, Any]:
        """把已解出的单章 Utage 资产编译成固定字段 StoryProgram。

        Args:
            script_asset: StoryAsset(key, book, coverage)。key 为原章节资源键；
                book 是 UnityPy obj.read_typetree() 得到的含 importGridList 的字典，
                不接收 bundle，也不按 m_Name 猜章节键。coverage 默认独立创建，
                多章可共享。调用方把它作为 story_coverage 传入
                write_coverage_report，落 data/reports/tskx/coverage.json（不进库）。

        Returns:
            dict: 仅 schema/game/key/instructions；指令仅 op/args/line。
            line 原样取 rowIndex，仅用于诊断。所有空/缺列为 ""；Arg6 非空时
            转为有限非负 float。空章、多 grid、尾部空填充和命令语义未验证时
            仍返回诊断产物，但 coverage.not_playable 已标注，调用方不得据此播放。

        参数位置表（从 0 起，固定长度，不裁掉尾部空串）:
            V = [Arg1, Arg2, Arg3, Arg4, Arg5, Arg6, Skin, SpineAnim,
                 SpineSubAnim, AnimCompType, AnimSpd, WaitType, Text, PageCtrl,
                 Voice, WindowType]。
            B = [Arg1, Arg6, Arg2, Arg3, Arg4, Arg5, Skin, SpineAnim,
                 SpineSubAnim, AnimCompType, AnimSpd, WaitType, Text, PageCtrl,
                 Voice, WindowType]。
            W = [Arg6, Arg1, Arg2, Arg3, Arg4, Arg5, Skin, SpineAnim,
                 SpineSubAnim, AnimCompType, AnimSpd, WaitType, Text, PageCtrl,
                 Voice, WindowType]。
            T = [Arg1, Text, Voice, Arg2, Arg3, Arg4, Arg5, Arg6, Skin,
                 SpineAnim, SpineSubAnim, AnimCompType, AnimSpd, WaitType,
                 PageCtrl, WindowType]。

            op                 | args
            text               | T（Arg1 为显示名，不做 V4 猜映射）
            label              | [规范化标签]
            bg                 | B
            wait               | W
            characteroff       | V
            sprite             | V
            tween              | V
            se                 | V
            fadeout            | V
            fadein             | V
            spriteoff          | V
            stopbgm            | V
            selection          | V（Arg1 为规范化目标；Text 为选项文本）
            bgm                | V
            shake              | V
            endscenario        | V
            waitcustom         | V
            hidemessagewindow  | V
            showmessagewindow  | V
            bgoff              | V
            stopse             | V
            zoomcamera         | V
            waitinput          | V
            jump               | V（Arg1 为规范化目标；Arg2 等条件原样保留）
            imageeffect        | V
            imageeffectoff     | V
            changesoundvolume  | V
            bgevent            | V
            bgse               | V
            bgvoice            | V
            stopbgse           | V
            stopbgvoice        | V
            param              | V
            bgeventoff         | V

            viewer-ext/tskx-ui.json 的 ops 同源生成上述位置和类型。label 去掉
            首个 *；同名标签跨 grid 时用原始 grid 名加 # 前缀。优先解析表内目标，
            其次解析章内唯一目标；不根据邻接关系猜歧义目标。

        完整性与 B0 边界:
            textLength 按原表所有行、所有单元格（含表头、无名列和超长尾列）
            的 UTF-16 码元数求和，不去空格、不只数 Text。真实缓存
            2df5c5b8613a37397a852e06700ea300.bundle 的所有 grid 全匹配；
            首张为 3332 个数据字符加 110 个表头字符，合计 3442。
            样本的码点数与 UTF-16 数相同；此处保守沿 Unity String.Length。
            headerRow 是 rows 中的表头下标；它不是输出指令地址。
            多 grid 按 sheet 序号排序(见 :func:`_story_grid_key`)，不再是字典序——
            字典序在序号跨位数时会把表顺序颠倒。取证:缓存
            ``2df5c5b8613a37397a852e06700ea300.bundle`` 的全部书与表都同 xls、
            序号唯一，且序列化顺序等于序号升序，零例外。但"序列化顺序等于
            运行时执行顺序"仍只有命名与存储顺序的一致性作为依据，没有原版引擎实测，
            因此每章继续记录 grid_order_unverified，章节仍标不可播。没有入口表参数，
            也没有通过开关跳过此标注。单 grid 不声称已通过演出还原验收。
            新增七种命令只有名称与列占用证据，不推断运行时语义。每章用到的
            命令去重排序后记录 command_semantics_unverified，保留完整指令流。

        Raises:
            TypeError: 载体、资源键、类型树或 importGridList 形态不合法。
            StoryParseError: 完整扫描后存在未知表头/命令、带值的溢出尾列、无名列
                数据、非法时长、长度不符或标签歧义。全空尾列仅作非致命诊断。
                diagnostic_program 仅供统计，禁止作为可播产物落库。
            NotImplementedError: None 的旧 M1 缺资产探针仍显式拒绝；不代表
                StoryAsset 的解析功能未实现。

        复杂度:
            时间 O(C + G log G + L log L + R)，空间 O(R × 具名列数 + 诊断数据量)，
            C 为全部单元格字符数，G 为 grid 数，L 为标签数，R 为行数。
        """
        if script_asset is None:
            # 兼容只以 None 探测的 M1 注册检查；不为缺失输入猜测任何章节。
            raise NotImplementedError("build_story 不支持缺资产的 None 入口，请传入 StoryAsset")
        if not isinstance(script_asset, StoryAsset):
            raise TypeError("build_story 需要 StoryAsset(key, book, coverage)")
        source = script_asset
        if (not isinstance(source.key, str) or not source.key
                or not isinstance(source.book, Mapping)
                or not isinstance(source.book.get("importGridList"), list)
                or not isinstance(source.coverage, StoryCoverage)):
            raise TypeError("StoryAsset 需要非空 key、含 importGridList 数组的 book 和 StoryCoverage")
        coverage = source.coverage
        start_issue = len(coverage.issues)
        raw_grids = source.book["importGridList"]
        if not raw_grids:
            coverage.record_issue(source.key, "", None, "empty_chapter")
        elif len(raw_grids) > 1:
            coverage.record_issue(source.key, "", None, "grid_order_unverified", grid_count=len(raw_grids))

        grids = [_story_grid(source, raw) for raw in raw_grids]
        names: set[str] = set()
        for name, _ in grids:
            if name in names:
                coverage.record_issue(source.key, name, None, "duplicate_grid")
            names.add(name)
        # 按 sheet 序号排,而不是字典序:序号跨位数时字典序会颠倒表顺序。
        grids.sort(key=lambda item: _story_grid_key(item[0]))
        owners: dict[str, set[str]] = {}
        definitions: set[tuple[str, str]] = set()
        for name, rows in grids:
            for line, values in rows:
                command = values["Command"]
                if not command.startswith("*"):
                    continue
                label = command[1:]
                if not label:
                    coverage.record_issue(source.key, name, line, "empty_label")
                    continue
                if (name, label) in definitions:
                    coverage.record_issue(source.key, name, line, "duplicate_label", label=label)
                definitions.add((name, label))
                owners.setdefault(label, set()).add(name)
                extra = {column: values[column] for column in _STORY_FIELDS if values[column]}
                if extra:
                    coverage.record_issue(source.key, name, line, "unsupported_label_fields", values=extra)

        normalized: dict[tuple[str, str], str] = {}
        normalized_owners: dict[str, tuple[str, str]] = {}
        for name, label in sorted(definitions):
            value = f"{name}#{label}" if len(owners[label]) > 1 else label
            if value in normalized_owners:
                coverage.record_issue(source.key, name, None, "label_collision", label=value)
            normalized[(name, label)] = value
            normalized_owners[value] = (name, label)

        instructions = []
        unverified_commands: set[str] = set()
        for name, rows in grids:
            for line, values in rows:
                command = values["Command"]
                if command.startswith("*"):
                    label = normalized.get((name, command[1:]))
                    if label is not None:
                        instructions.append({"op": "label", "args": [label], "line": line})
                    continue
                if command and command not in _STORY_COMMANDS:
                    coverage.record_issue(source.key, name, line, "unknown_command", command=command)
                    continue
                if command in _STORY_UNVERIFIED_COMMANDS:
                    # 识别名称只保证无损保留；运行时语义仍按章标为未验证。
                    unverified_commands.add(command)
                op = command.lower() if command else "text"
                if op in ("jump", "selection"):
                    target = values["Arg1"].removeprefix("*")
                    candidates = owners.get(target, set())
                    if name in candidates:
                        target_grid = name
                    elif len(candidates) == 1:
                        target_grid = next(iter(candidates))
                    else:
                        reason = "ambiguous_label" if candidates else "unresolved_label"
                        coverage.record_issue(source.key, name, line, reason, target=values["Arg1"])
                        continue
                    values = {**values, "Arg1": normalized[(target_grid, target)]}
                args = _story_args(source, name, line, op, values)
                if args is not None:
                    instructions.append({"op": op, "args": args, "line": line})
        if unverified_commands:
            coverage.record_issue(source.key, "", None, "command_semantics_unverified",
                                  commands=sorted(unverified_commands))
        program = {"schema": 1, "game": "tskx", "key": source.key, "instructions": instructions}
        fatal = [issue for issue in coverage.issues[start_issue:]
                 if issue["reason"] not in _STORY_DIAGNOSTIC_ONLY]
        if fatal:
            raise StoryParseError(program, fatal)
        if not instructions and raw_grids:
            coverage.record_issue(source.key, "", None, "empty_chapter")
        return program

    def native_ui(self) -> Any:
        """产出原生 UI 规格(``NativeUiSpec`` 的 TSKX 实现,2026-10-19 起启用)。

        界面数据来自本机客户端 ``twinkle_starknightsX_Data/resources.assets``,路径由环境
        变量 ``DSV_TSKX_CLIENT`` 指定;**没装客户端时返回 ``None``**,不抛错,因为该方法
        属于可选能力(采集侧没有客户端也要能跑)。

        Returns:
            dict | None: ``{schema, game, canvas, source, sprites, root}``;客户端缺失时为 ``None``。

        Raises:
            ImportError: 采集环境缺 UnityPy。
        """
        bundle = self._native_ui_bundle()
        return None if bundle is None else bundle["document"]

    def native_ui_assets(self) -> list[tuple[str, bytes, str]]:
        """取上一步 ``native_ui()`` 引用到的图集文件。

        Returns:
            list[tuple[str, bytes, str]]: ``(文件名, PNG 字节, 角色)``;客户端缺失时为空列表。

        Raises:
            ImportError: 采集环境缺 UnityPy。
        """
        bundle = self._native_ui_bundle()
        return [] if bundle is None else list(bundle["assets"])

    def _native_ui_bundle(self) -> dict[str, Any] | None:
        """读取并缓存一次导出结果(UnityPy 载入整个 Data 目录不便宜)。

        Returns:
            dict | None: ``{name, document, assets}``;未配置客户端或目录不存在时为 ``None``。

        复杂度:
            时间 O(序列化对象数 + 图集字节),首次调用后 O(1)。
        """
        cached = getattr(self, "_native_ui_cache", _UNSET)
        if cached is not _UNSET:
            return cached
        root = os.environ.get("DSV_TSKX_CLIENT", "").strip()
        self._native_ui_cache = None
        if root:
            from games.tskx import nativeui

            self._native_ui_cache = nativeui.extract(root)
        return self._native_ui_cache


# 注册入口(games/index.json 的 "games.tskx.module:MODULE")。
MODULE = TskxModule()
