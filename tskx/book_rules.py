"""TSKX 单位号与图鉴语音共用的推导规则。

单位号形如 ``1 + 3 位角色号 + 3 位服装号``，8 位特殊号段取前 3 位；同一角色
的不同服装由此得到同一个角色号。图鉴语音 ID 为 ``vo_c<单位号>_<后缀>``，
同一后缀在所有单位上名称一致，可以从已有图鉴行复用。``vo_h`` 与 ``vo_z``
是剧情语音，不属于图鉴语音。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

#: 图鉴语音 ID：``vo_c<7 位单位号>_<后缀>``（后缀形如 0001、0900、0044_2）。
VOICE_ID_RE = re.compile(r"vo_c(\d{7})_([\w]+)$", re.UNICODE)
#: 图鉴语音文件名：``vo_c<单位>_<后缀>.ogg``，按单位归集后缀。
VOICE_FILE_RE = re.compile(r"vo_c(\d{7})_([\w]+)\.(?:ogg|m4a|wav)$", re.UNICODE)

_STORY_VOICE_PREFIXES = ("vo_h", "vo_z")
_FALLBACK_PREFIX = "未命名语音（"


def character_id_for(unit_id: int) -> int | None:
    """按单位号推角色号：7 位取第 3–5 位，8 位特殊号段取前 3 位。

    6 位特殊号段取首位（如 ``600102`` 的角色号为 6）。

    Args:
        unit_id: 游戏单位号。

    Returns:
        int | None：角色号；号段不认识时返回 ``None``，不硬造角色。
    """
    if unit_id >= 10_000_000:
        return unit_id // 100_000
    if unit_id >= 1_000_000:
        return unit_id // 1000 % 1000
    if unit_id >= 100_000:
        return unit_id // 100_000
    return None


def voice_suffix(voice_id: object) -> str | None:
    """取图鉴语音 ID 的后缀；不是图鉴语音时返回 ``None``。"""
    match = VOICE_ID_RE.fullmatch(str(voice_id or ""))
    return match.group(2) if match else None


def is_story_voice(voice_id: object) -> bool:
    """判断语音 ID 是否属于剧情语音 ``vo_h`` / ``vo_z``。"""
    return str(voice_id or "").startswith(_STORY_VOICE_PREFIXES)


def fallback_voice_name(suffix: str) -> str:
    """给没有名称来源的图鉴后缀一个明确标记，不冒用其他语音名。"""
    return f"{_FALLBACK_PREFIX}{suffix}）"


def is_fallback_voice_name(name: object) -> bool:
    """判断名称是否是本模块生成的占位名，便于后续拿到真名时替换。"""
    return str(name or "").startswith(_FALLBACK_PREFIX)


def voice_name_for(
    voice_id: object,
    prior_name: object,
    suffix_names: Mapping[str, str],
) -> str:
    """给一条图鉴语音选显示名。

    已有可读名称时保留；名称缺失、等于资源号或仍是占位名时，按后缀复用其他
    单位一致的图鉴名，没有名称来源就明确标成未命名，不冒用日文名。

    Args:
        voice_id: 图鉴语音 ID。
        prior_name: 单位行里原有的名称。
        suffix_names: :func:`voice_suffix_names` 得到的后缀→名称。

    Returns:
        str: 用于显示的语音名。
    """
    value = str(voice_id or "")
    suffix = voice_suffix(value)
    if suffix is None:
        return str(prior_name or "").strip() or value
    name = str(prior_name or "").strip()
    if not name or name == value or is_fallback_voice_name(name):
        return suffix_names.get(suffix) or fallback_voice_name(suffix)
    return name


def normalize_voice_rows(
    voices: Iterable[Mapping[str, Any]],
    suffix_names: Mapping[str, str],
) -> list[dict[str, Any]]:
    """清洗单位行的图鉴语音：剔除剧情语音，补可读名，保留其他字段。

    Args:
        voices: 单位行的 ``voices`` 列表。
        suffix_names: :func:`voice_suffix_names` 得到的后缀→名称。

    Returns:
        list[dict[str, Any]]: 清洗后的语音行；空 ID 占位保留，``vo_h``/``vo_z`` 丢弃。
    """
    rows: list[dict[str, Any]] = []
    for voice in voices or []:
        if not isinstance(voice, Mapping):
            continue
        voice_id = str(voice.get("id") or "")
        if is_story_voice(voice_id):
            continue
        row = dict(voice)
        if voice_id:
            row["name"] = voice_name_for(voice_id, voice.get("name"), suffix_names)
        rows.append(row)
    return rows


def voice_suffix_names(
    units: Iterable[Mapping[str, Any]],
) -> tuple[dict[str, str], list[str]]:
    """从图鉴语音学「后缀 → 名称」与规范顺序。

    同一个后缀（``vo_c<单位>_00NN`` 的 ``00NN``）在所有单位上名字完全一致，
    因此可以拿已知单位的语音表给缺语音清单的单位补名；名字出现分歧的后缀
    直接丢弃，不猜。空名、文件名本身和解放条件占位都不参与名称映射。

    Args:
        units: 图鉴单位列表。

    Returns:
        tuple[dict[str, str], list[str]]: 后缀→名称，以及后缀在图鉴里的规范顺序。
    """
    names: dict[str, str] = {}
    conflicts: set[str] = set()
    order: list[str] = []
    seen: set[str] = set()
    for unit in sorted(units, key=lambda item: int(item.get("unitId") or 0)):
        for voice in unit.get("voices") or []:
            if not isinstance(voice, Mapping):
                continue
            voice_id = str(voice.get("id") or "")
            match = VOICE_ID_RE.fullmatch(voice_id)
            if not match:
                continue
            suffix = match.group(2)
            name = str(voice.get("name") or "").strip()
            # 空名是图鉴里的“未解锁占位”，文件名与解放条件是回退值，都不算名称。
            if (not name or name == voice_id or is_fallback_voice_name(name)
                    or name.startswith("解放条件") or name == "キャラ獲得時に解放"):
                continue
            if suffix not in names:
                names[suffix] = name
            elif names[suffix] != name:
                conflicts.add(suffix)
            if suffix not in seen:
                seen.add(suffix)
                order.append(suffix)
    cleaned = {suffix: name for suffix, name in names.items() if suffix not in conflicts}
    return cleaned, [suffix for suffix in order if suffix in cleaned]
