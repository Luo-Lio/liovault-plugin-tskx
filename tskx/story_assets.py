"""从 TSKX 编译后的剧情程序提取下载与展示所需的素材组。

剧情下载、派生文档与资源包导入都要用同一套口径：背景（含 BE_ 特效、EM_ 情绪
与 minigra_ 小图）、BGM、音效与环境音、演出骨架、图鉴静帧、剧情立绘、剧情语音
与背景语音都从指令参数里取。这里的函数只做纯数据解析，不读文件，方便更新流水线
与离线导入共用。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any


_EFFECT_INSTANCE = re.compile(r"^(AE_\d+)_\d+$")
_CHARA_SPRITE = re.compile(r"^(ch_\d+)_[a-z0-9]+$")
_BACKGROUND_SPRITE = re.compile(r"^(?:bg_|BE_|EM_|minigra_)")


def _arg(args: Any, index: int) -> str:
    """取指令参数里的字符串，越界或非字符串时返回空串。"""
    if not isinstance(args, list) or index >= len(args):
        return ""
    value = args[index]
    return value.strip() if isinstance(value, str) else ""


def program_asset_refs(
    program: Mapping[str, Any] | None,
    *,
    name_units: Mapping[str, str] | None = None,
) -> dict[str, list[str]]:
    """收集一段剧情程序引用的全部素材组名。

    组名口径与下载清单一致：

    - ``bg``：``bg_`` 背景、``BE_`` 背景特效、``EM_`` 情绪符号、``minigra_`` 小图；
    - ``bgm``：``bgm`` 指令引用的曲目；
    - ``se``：``se`` / ``bgse`` / ``ambience`` 引用的音效；
    - ``ui``：``AE_`` 演出骨架（实例名归一为骨架组）；
    - ``still``：``STILL_`` 图鉴静帧（索引组名是小写 ``still_<号>``）；
    - ``chara``：``ch_<单位号>_b/f`` 剧情立绘、``bgevent`` 的全幅静帧
      ``st_<单位号>``，以及 ``text`` 带机位时按 ``name_units`` 查到的角色立绘；
    - ``voice``：``text`` 第三列的剧情语音；
    - ``bgvoice``：``bgvoice`` 第一列里非场景环境音的背景语音。

    返回的键只保留非空列表，避免派生文档里塞入空数组。

    Args:
        program: 已编译的 StoryProgram，含 ``instructions``。
        name_units: 剧本显示名到单位号的映射（``derived/chara-table.json``）。
            缺表时只按资源名收集，不猜角色。

    Returns:
        dict[str, list[str]]: 去重排序后的素材组名。
    """
    if not isinstance(program, Mapping):
        return {}
    instructions = program.get("instructions")
    if not isinstance(instructions, list):
        return {}

    bg: set[str] = set()
    bgm: set[str] = set()
    se: set[str] = set()
    ui: set[str] = set()
    still: set[str] = set()
    chara: set[str] = set()
    voice: set[str] = set()
    bgvoice: set[str] = set()

    def add_character(name: str) -> None:
        if not name_units:
            return
        unit = name_units.get(name)
        if unit:
            chara.add(f"ch_{unit}")

    for instruction in instructions:
        if not isinstance(instruction, Mapping):
            continue
        op = str(instruction.get("op") or "")
        args = instruction.get("args") or []
        name = _arg(args, 0)
        if op == "text":
            # 有台词机位（Chara1…）时，说话人立绘是这一幕的必需素材；旁白没有机位。
            if name and _arg(args, 4):
                add_character(name)
            spoken = _arg(args, 2)
            if spoken:
                voice.add(spoken)
            continue
        if not name:
            continue
        if op == "bg":
            if name.startswith("bg_"):
                bg.add(name)
        elif op == "bgm":
            bgm.add(name)
        elif op == "se":
            if name.startswith("SE_"):
                se.add(name)
        elif op == "bgse":
            # ``bgse`` 既能引用背景组也能引用音效表短名；漏掉任一种都会在中途报缺件。
            if name.startswith("bg_"):
                bg.add(name)
            elif name.startswith("SE_"):
                se.add(name)
        elif op == "ambience":
            # 环境音吃音效表里的短名，缺了会让播放器在场景中途报缺件。
            if name.startswith("SE_"):
                se.add(name)
        elif op == "bgvoice":
            # 背景语音里 ``bg_`` 开头的是场景环境音，不是台词配音；它归背景，
            # 其余 ``b0484_…`` 才是要随剧情一起下载的语音。
            if name.startswith("bg_"):
                bg.add(name)
            else:
                bgvoice.add(name)
        elif op == "bgevent":
            # 全幅静帧是 ``st_<单位号>`` 骨架，索引 kind 为 chara。
            if name.startswith("st_"):
                chara.add(name)
        elif op == "sprite":
            if name.startswith("AE_"):
                match = _EFFECT_INSTANCE.fullmatch(name)
                ui.add(match.group(1) if match else name)
            elif name.lower().startswith("still_"):
                still.add(name.lower())
            else:
                chara_match = _CHARA_SPRITE.fullmatch(name)
                if chara_match is not None:
                    chara.add(chara_match.group(1))
                elif _BACKGROUND_SPRITE.match(name):
                    bg.add(name)
                else:
                    add_character(name)

    result = {
        "bg": sorted(bg),
        "bgm": sorted(bgm),
        "se": sorted(se),
        "ui": sorted(ui),
        "still": sorted(still),
        "chara": sorted(chara),
        "voice": sorted(voice),
        "bgvoice": sorted(bgvoice),
    }
    return {key: values for key, values in result.items() if values}


def merge_asset_refs(
    existing: Mapping[str, Any] | None,
    incoming: Mapping[str, Any] | None,
    *,
    keys: tuple[str, ...] = (
        "bg", "bgm", "se", "ui", "still", "chara", "voice", "bgvoice",
    ),
) -> dict[str, list[str]]:
    """把新旧素材组合并成去重排序的列表，保留调用方未列出的键。"""
    result: dict[str, list[str]] = {}
    for source in (existing or {}, incoming or {}):
        if not isinstance(source, Mapping):
            continue
        for key, values in source.items():
            if not isinstance(key, str):
                continue
            bucket = result.setdefault(key, [])
            if not isinstance(values, list):
                continue
            for value in values:
                if isinstance(value, str) and value and value not in bucket:
                    bucket.append(value)
    for key in keys:
        if key in result:
            result[key] = sorted(result[key])
    return result
