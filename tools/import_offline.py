#!/usr/bin/env python3
"""从 TSKX 离线版导入只读目录与素材缺口报告。

离线版把游戏接口应答存进 ``store.jsonl``，正文是 Base64 + 固定 XOR keystream。
本工具只读离线版，不修改它；输出写到 ``data/derived/tskx``（``data/`` 已在
``.gitignore`` 中），供观看层与补采范围使用。

数据来源：
- ``BepInEx/plugins/OfflineSnapshot/store.jsonl`` 的 ``PictureBookList`` / ``UnitList``；
- ``BepInEx/plugins/OfflineSnapshot/{main,event,chara}_story_master.json``；
- 当前代际的 ``index.json`` 与 ``story/catalog.json``；
- ``data/index/tskx/tskx.download.json``（含完整 ``unitResourceIds`` 的官方下载清单）；
- ``BepInEx/plugins/UnitLister/out/latest.json``（运行中的客户端导出的持有单位，
  只补官方图鉴记录中的空字段）。

完整官方 ``unitResourceIds`` 只证明资源存在。单位还需图鉴、持有单位或同号角色章
佐证；剧情别名不单列为单位。UnitLister 只补官方
图鉴缺失的字段，声音资源只用于补图鉴语音名称；不读取社区名册或 Wiki 日期、称号。

输出：
- ``book.json``：按官方名单过滤的图鉴单位，来源中保存本次完整 ``officialUnitIds``；
- ``story.json``：主线/活动/角色剧情的部-章-集层级；
- ``coverage.json``：按单位统计立绘/剧情语音/图鉴语音/过场/演出/角色剧情的缺口；
- ``summary.md``：人读摘要；
- ``ids-*.txt`` / ``prefix-voice.txt`` / ``prefix-book-voice.txt`` / ``prefix-bgm.txt``：
  可直接交给采集器的范围文件。

用法::

    D:\\Python\\python.exe tools/import_offline.py
    D:\\Python\\python.exe tools/import_offline.py --offline-root "E:\\agent\\dmm\\TSKX离线版"
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import shutil
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import sys
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import MAIN_ROOT as _MAIN_ROOT  # noqa: E402,F401

from core.library.layout import active_game_root, active_index_path
from core.library.manifest import read_manifest
from games.tskx.book_rules import (
    VOICE_FILE_RE as _VOICE_FILE_RE,
    VOICE_ID_RE as _VOICE_ID_RE,
    character_id_for as _character_id_for,
    voice_suffix_names as _voice_suffix_names,
)
from games.tskx.story_assets import program_asset_refs
from games.tskx.unit_evidence import chapter_aliases, chapter_units, id_set, minimal_unit, qualified_rows

# 游戏接口正文的固定 24 字节 XOR keystream（见 OfflineSnapshot.cs）。
_RESP_KEY = bytes(
    [
        0x4B, 0x61, 0x28, 0x47, 0x71, 0x2A, 0x39, 0x43, 0x71, 0x4D, 0x23, 0x78,
        0x7E, 0x55, 0x52, 0x38, 0x71, 0x66, 0x36, 0x75, 0x2F, 0x4D, 0x39, 0x48,
    ]
)

_STYLE_RE = re.compile(r"<[^<>]{1,64}>", re.UNICODE)
_VOICE_ROLE_RE = re.compile(r"/ImportChara/(\d{7})/", re.UNICODE)
_FULLWIDTH_DIGIT_TRANSLATION = str.maketrans("０１２３４５６７８９", "0123456789")
_BOOK_VOICE_ROLE_RE = re.compile(
    r"/Sound/Voice/(?P<unit>\d{7})/(?P<voice>vo_[^/]+)\.ogg$", re.UNICODE
)


def _decode_payload(encoded: str) -> Any:
    """解一条接口正文。

    Args:
        encoded: ``bodyB64`` 字段。

    Returns:
        Any: 解码后的 JSON 值。

    Raises:
        ValueError: Base64 或 JSON 不合法。
    """
    raw = base64.b64decode(encoded, validate=True)
    plain = bytes(value ^ _RESP_KEY[index % len(_RESP_KEY)] for index, value in enumerate(raw))
    return json.loads(plain.decode("utf-8"))


def _read_store(store_path: Path, wanted: set[str]) -> dict[str, Any]:
    """从 ``store.jsonl`` 读取指定接口的最后一条成功应答。

    Args:
        store_path: 离线版 ``store.jsonl``。
        wanted: 需要的 ``api`` 名集合。

    Returns:
        dict[str, Any]: ``api`` 到解码后正文的映射；缺失的接口不会出现在结果里。

    Raises:
        FileNotFoundError: 文件不存在。
        ValueError: 需要的接口正文不合法。
    """
    if not store_path.is_file():
        raise FileNotFoundError(f"离线版缺少 store.jsonl: {store_path}")
    latest: dict[str, tuple[int, str]] = {}
    with store_path.open("r", encoding="utf-8", errors="replace") as handle:
        for line_no, line in enumerate(handle, 1):
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(record, dict):
                continue
            api = record.get("api")
            if not isinstance(api, str) or api not in wanted or record.get("status") != 200:
                continue
            latest[api] = line_no, record.get("bodyB64")
    found = {}
    for api, (line_no, body) in latest.items():
        try:
            if not isinstance(body, str) or not body:
                raise ValueError("应答没有正文")
            found[api] = _decode_payload(body)
        except ValueError as exc:
            raise ValueError(f"store.jsonl 第 {line_no} 行 {api} 正文无效") from exc
    return found


def _plain_name(value: Any) -> str:
    """去掉 ``full_name`` 里的富文本标记。

    Args:
        value: 原始字段。

    Returns:
        str: 去掉 ``<style=...>`` 等标记后的文本。
    """
    return _STYLE_RE.sub("", str(value or "")).strip()


def _optional_text(*values: Any) -> str:
    """取第一个非空文本字段；接口没有名字时保持空串，不按数字猜名称。"""
    for value in values:
        if not isinstance(value, str):
            continue
        text = _plain_name(value).strip()
        if text:
            return text
    return ""


def _read_json(path: Path) -> Any:
    """读取 UTF-8 JSON，并在缺文件时给出可定位的错误。"""
    if not path.is_file():
        raise FileNotFoundError(f"缺少文件: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class _DownloadCatalog:
    """一次导入共享一份下载索引，防止各派生阶段读到不同版本。"""

    path: Path
    document: dict[str, Any]
    available: bool

    @property
    def entries(self) -> list[dict[str, Any]]:
        return self.document["entries"] if self.available else []

    @classmethod
    def read(cls, source: Path | _DownloadCatalog) -> _DownloadCatalog:
        if isinstance(source, cls):
            return source
        try:
            document = _read_json(source)
        except (FileNotFoundError, ValueError):
            document = {}
        if not isinstance(document, dict):
            document = {}
        entries = document.get("entries")
        available = (document.get("game") in (None, "tskx") and isinstance(entries, list)
                     and all(isinstance(r, dict) and isinstance(r.get("key"), str) for r in entries))
        return cls(source, document, available)


def _load_book(offline_plugin: Path) -> dict[str, Any]:
    """把离线图鉴与持有单位合成统一目录。

    Returns:
        dict[str, Any]: ``book.json`` 文档。
    """
    docs = _read_store(offline_plugin / "store.jsonl", {"PictureBookList", "UnitList"})
    if "PictureBookList" not in docs:
        raise ValueError("离线版 store.jsonl 没有 PictureBookList")
    if "UnitList" not in docs:
        raise ValueError("离线版 store.jsonl 没有 UnitList")

    owned = {int(unit["unit_id"]): unit for unit in docs["UnitList"]["result"].get("unit_list", [])}
    units: list[dict[str, Any]] = []
    for camp in docs["PictureBookList"]["result"].get("unit_book_list", []):
        for raw in camp.get("unit_list", []):
            unit_id = int(raw["unit_id"])
            held = owned.get(unit_id, {})
            camp_name = _optional_text(
                raw.get("camp_name"), raw.get("camp_label"),
                camp.get("camp_name"), camp.get("camp_label"),
            )
            role_name = _optional_text(raw.get("role_name"), raw.get("role_label"))
            voices = [
                {
                    "name": str(voice.get("voice_name") or ""),
                    "id": str(voice.get("voice_id") or ""),
                    "unlock": int(voice.get("is_unlock") or 0),
                    "condition": voice.get("unlock_condition"),
                }
                for voice in raw.get("voice_list", [])
            ]
            units.append(
                {
                    "unitId": unit_id,
                    "unitEvidence": "picture-book",
                    "illustId": int(raw.get("unit_illust_id") or unit_id),
                    "characterId": int(held["character_id"]) if held.get("character_id") is not None else None,
                    "characterName": str(raw.get("character_name") or ""),
                    "characterNameKana": str(raw.get("character_name_kana") or ""),
                    "fullName": _plain_name(raw.get("full_name")),
                    "unitName": str(raw.get("unit_name") or ""),
                    "rarity": int(raw.get("rarity") or 0),
                    "maxRarity": int(raw.get("max_rarity") or 0),
                    "attrType": int(raw.get("attr_type") or 0),
                    "camp": int(raw.get("camp") or 0),
                    "campName": camp_name,
                    "role": int(raw.get("role") or 0),
                    "roleName": role_name,
                    "attackType": int(raw.get("attack_type") or 0),
                    "birthday": str(raw.get("birthday") or ""),
                    "constellation": raw.get("constellation"),
                    "guardianStar": str(raw.get("guardian_star") or ""),
                    "affiliation": int(raw.get("affiliation") or 0),
                    "affiliationList": [int(value) for value in raw.get("affiliation_list", [])],
                    "schoolYear": raw.get("school_year"),
                    "committee": str(raw.get("committee") or ""),
                    "club": raw.get("club"),
                    "hobby": str(raw.get("hobby") or ""),
                    "cv": str(raw.get("cv") or ""),
                    "profile": str(raw.get("profile") or ""),
                    "isGet": bool(raw.get("is_get")),
                    "voices": voices,
                }
            )

    for uid in owned.keys() - {r["unitId"] for r in units}:
        unit = minimal_unit(uid, "unit-list")
        unit["characterId"] = owned[uid].get("character_id")
        units.append(unit)
    units.sort(key=lambda item: item["unitId"])
    return {
        "schema": 1,
        "source": {
            "kind": "offline-picture-book",
            "game": "tskx",
            "appVersion": docs["PictureBookList"].get("pfm_data", {}).get("app_ver"),
            "assetHash": docs["PictureBookList"].get("pfm_data", {}).get("asset_hash"),
        },
        "counts": {},
        "camps": [],
        "characters": [],
        "units": units,
    }


def _group_characters(units: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把单位按角色 ID 归组；没有角色 ID 的单位（官方新单位）不参与。

    Args:
        units: 已排序的单位列表。

    Returns:
        list[dict[str, Any]]: 按角色 ID 升序的角色记录。
    """
    by_character: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for unit in units:
        if unit.get("characterId") is not None:
            by_character[int(unit["characterId"])].append(unit)

    characters: list[dict[str, Any]] = []
    for character_id, character_units in sorted(by_character.items()):
        names = Counter(unit["characterName"] for unit in character_units)
        primary = names.most_common(1)[0][0]
        characters.append(
            {
                "characterId": character_id,
                "name": primary,
                "names": sorted(names),
                "unitIds": [unit["unitId"] for unit in character_units],
                "unitCount": len(character_units),
            }
        )
    return characters


def _book_totals(units: list[dict[str, Any]], characters: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """重算 ``counts`` 与 ``camps``（补单位之后必须整册重算，不能沿用旧值）。

    Args:
        units: 全部单位。
        characters: 已按单位归好的角色列表。

    Returns:
        tuple[dict, list]: ``(counts, camps)``。
    """
    camps = Counter(unit["camp"] for unit in units)
    camp_names = {}
    for unit in units:
        if unit.get("campName") and unit["camp"] not in camp_names:
            camp_names[unit["camp"]] = unit["campName"]
    counts = {
        "units": len(units),
        "characters": len(characters),
        # 空名字是“图鉴还没给名字”，不能算一个显示名。
        "names": len({unit["characterName"] for unit in units if unit.get("characterName")}),
        "voices": sum(len(unit.get("voices") or []) for unit in units),
    }
    rows = [
        {"id": camp, "name": camp_names.get(camp, ""), "unitCount": count}
        for camp, count in sorted(camps.items())
    ]
    return counts, rows


def _chapter_asset(adv_file_name: Any) -> str:
    """从 ``adv_file_name`` 取章节资源名。

    ``MainScenario/MainScenario0017`` → ``MainScenario0017``。
    """
    text = str(adv_file_name or "")
    return text.rsplit("/", 1)[-1]


def _episode(
    *,
    kind: str,
    chapter_asset: str,
    raw: dict[str, Any],
    playable: bool,
    catalog_title: str,
    allow_chapter_title: bool = False,
    event_id: int | None = None,
    event_name: str = "",
    part_number: int | None = None,
    chapter_no: int | None = None,
    chapter_name: str = "",
) -> dict[str, Any]:
    """把三种主表里形状略有差异的一集归一成同一结构。

    ``catalog_title`` 是章级标题(= 第一章的标题),只在 ``allow_chapter_title``
    (单集章)时兜底:多集章里母数据没给名字的一集(如角色剧情的第♥話)借不到
    名字就留空,观看层显示话数即可——借章标题会让第 5 集顶着第 1 集的标题
    出现(2026-10-25 修)。
    """
    label = str(raw.get("adv_label_name") or raw.get("label") or "")
    adv_id = raw.get("adv_id")
    title = str(raw.get("scenario_name") or raw.get("name") or (catalog_title if allow_chapter_title else "") or "")
    scenario_no = str(raw.get("scenario_no") or raw.get("no") or "")
    # R18 标记(角色剧情主表的 is_r:0/1;labfull 是 R18 追加的 label 前缀,不是开关):
    # 观看层的"仅R18"筛选靠它。
    is_r18 = bool(int(raw.get("is_r") or 0))
    return {
        "id": f"{chapter_asset}:{label or adv_id or scenario_no}",
        "kind": kind,
        "chapterAsset": chapter_asset,
        "label": label,
        "advId": int(adv_id) if adv_id is not None else None,
        "scenarioNo": scenario_no,
        "title": title,
        "r18": is_r18,
        "playable": playable,
        "eventId": event_id,
        "eventName": event_name,
        "partNumber": part_number,
        "chapterNo": chapter_no,
        "chapterName": chapter_name,
    }


def _speaker_base(name: Any) -> str:
    """说话人标签(``フィオナ-制服``)还原成角色名;``？``后缀的变体也归并掉。"""
    base = str(name or "").split("-")[0].strip()
    return base.rstrip("？?").strip()


@lru_cache(maxsize=4)
def _chapter_name_units(story_dir: Path) -> dict[str, str]:
    """读取 ``derived/chara-table.json`` 的剧本显示名到单位号映射。

    剧情立绘组是 ``ch_<单位号>``，而剧本台词只写 ``煌嶺-制服`` 这类显示名；
    没有映射时只能收集资源名形式的立绘，带机位的台词立绘会漏进下载范围。
    """
    table_path = story_dir.parent / "derived" / "chara-table.json"
    if not table_path.is_file():
        return {}
    try:
        table = _read_json(table_path)
    except (OSError, ValueError):
        return {}
    rows = table.get("characters") if isinstance(table, dict) else None
    mapping: dict[str, str] = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "")
        unit = str(row.get("unit") or "")
        if name and unit:
            mapping[name] = unit
    return mapping


def _chapter_asset_refs(story_dir: Path, chapter_asset: str) -> dict[str, list[str]]:
    """从编译程序提取章节引用的场景与语音组名(「剧情」下载要一并拉取)。

    组名口径与更新流水线共用 :func:`games.tskx.story_assets.program_asset_refs`：
    ``bg`` 取背景、BE_ 特效、情绪符号与小图，``bgm`` 取曲目，``se`` 取音效与
    环境音，``ui`` 取演出骨架，``still`` 取图鉴静帧，``chara`` 取剧情立绘与全幅
    静帧，``voice`` 取台词配音，``bgvoice`` 取背景语音。过场 cutin 仍按章节资源名
    对组(角色剧情的 cutin 组 = 单位 id)。

    Returns:
        dict[str, list[str]]: 非空的 ``bg`` / ``bgm`` / ``se`` / ``ui`` / ``still`` /
            ``chara`` / ``voice`` / ``bgvoice`` 列表；程序缺失或解析失败时为空 dict
            (下载仍可用,只是只拿章节包)。
    """
    if not chapter_asset or not re.fullmatch(r"\w+", chapter_asset):
        return {}
    path = story_dir / f"{chapter_asset}.json"
    if not path.is_file():
        return {}
    try:
        program = _read_json(path)
    except (OSError, ValueError):
        return {}
    return program_asset_refs(program, name_units=_chapter_name_units(story_dir))


def _program_episodes(
    story_dir: Path, chapter_asset: str, kind: str = "chara"
) -> tuple[list[dict[str, Any]], str]:
    """从编译程序的标题卡解析单集列表(官方新单位没有离线主表)。

    Returns:
        tuple: ``(episodes, top_speaker)``;程序缺失时 ``([], "")``。
        每集 ``{id, kind, chapterAsset, label, scenarioNo, title, r18,
        playable, ...}`` 与离线主表口径对齐。
    """
    if not chapter_asset or not re.fullmatch(r"\w+", chapter_asset):
        return [], ""
    path = story_dir / f"{chapter_asset}.json"
    if not path.is_file():
        return [], ""
    try:
        program = _read_json(path)
    except (OSError, ValueError):
        return [], ""
    instructions = program.get("instructions") or []
    episodes: list[dict[str, Any]] = []
    speaker_counts: dict[str, int] = {}
    current: dict[str, Any] | None = None
    last_titled_end = -1
    for instruction_index, instruction in enumerate(instructions):
        op = str(instruction.get("op") or "")
        args = instruction.get("args") or []
        # 标题卡文本在 args[12](与播放器 story-start.js 的口径一致)。
        if op == "sprite" and len(args) > 12 and str(args[2] or "").lower() == "title":
            card = str(args[12] or "")
            parts = card.split(",")
            if len(parts) >= 2 and re.match(r"^第[０-９0-9]+話$|^第♥話$", parts[0].strip()):
                if current is not None:
                    episodes.append(current)
                no = parts[0].strip()
                current = {
                    "id": f"{chapter_asset}:{no}",
                    "kind": kind,
                    "chapterAsset": chapter_asset,
                    "label": "",
                    "advId": None,
                    "scenarioNo": no,
                    "title": parts[1].strip(),
                    "r18": "♥" in no,
                    "playable": True,
                    "eventId": None,
                    "eventName": "",
                    "partNumber": None,
                    "chapterNo": None,
                    "chapterName": "",
                }
        elif op == "text" and args and args[0]:
            speaker = _speaker_base(str(args[0]))
            if speaker:
                speaker_counts[speaker] = speaker_counts.get(speaker, 0) + 1
        elif op == "endscenario" and current is not None:
            episodes.append(current)
            current = None
            last_titled_end = instruction_index
    if current is not None:
        episodes.append(current)
    # R18 追加集(无标题卡,最后一个带标题卡的 endscenario 之后还有文本)按主表口径算一集。
    text_after_last_titled_end = False
    if last_titled_end >= 0:
        for instruction in instructions[last_titled_end + 1:]:
            if instruction.get("op") == "endscenario":
                break
            if instruction.get("op") == "text":
                text_after_last_titled_end = True
                break
    if text_after_last_titled_end:
        episodes.append({
            "id": f"{chapter_asset}:r18",
            "kind": kind,
            "chapterAsset": chapter_asset,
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
    top_speaker = max(speaker_counts.items(), key=lambda kv: kv[1])[0] if speaker_counts else ""
    return episodes, top_speaker


def _catalog_new_units(
    book_units: list[dict[str, Any]], download_index: Path | _DownloadCatalog, story_dir: Path
) -> list[dict[str, Any]]:
    """扫下载清单:有角色剧情章但不在图鉴里的单位 = 官方新增(图鉴未收录)。

    Args:
        book_units: 离线图鉴的单位列表(已解析)。
        download_index: 下载清单路径(官方 catalog 重建的)。
        story_dir: 当前代际的 story 目录，只从编译程序提取单集。

    Returns:
        list[dict[str, Any]]: 同号官方章证明的最小单位记录，不从说话人猜名字。
    """
    known = {str(unit.get("unitId")) for unit in book_units}
    story_units = sorted(chapter_units(_DownloadCatalog.read(download_index).entries))
    new_units: list[dict[str, Any]] = []
    for unit_id in story_units:
        if unit_id in known:
            continue
        episodes, _speaker = _program_episodes(story_dir, unit_id)
        new_units.append({**minimal_unit(unit_id, "character-chapter"), "_episodes": episodes})
    return new_units


def _lister_units(path: Path) -> dict[int, dict[str, Any]]:
    """读 UnitLister 导出的持有单位表。

    这份数据来自运行中的客户端（BepInEx 插件 postfix 导出），比离线图鉴新：
    图鉴还没收录的新单位只要玩家拥有，这里就有 camp / role / 名字等字段。

    Args:
        path: ``BepInEx/plugins/UnitLister/out/latest.json``。

    Returns:
        dict[int, dict[str, Any]]: 单位号 → 原始记录；缺文件或格式不符时返回空表。
    """
    if not path.is_file():
        return {}
    try:
        doc = _read_json(path)
    except (OSError, ValueError):
        return {}
    rows = doc.get("unit_list") if isinstance(doc, dict) else None
    if not isinstance(rows, list):
        return {}
    return {int(row["unit_id"]): row for row in rows if isinstance(row, dict)
            and re.fullmatch(r"[1-9][0-9]*", str(row.get("unit_id")))}


def _merge_lister_meta(
    units: list[dict[str, Any]], lister: dict[int, dict[str, Any]]
) -> list[int]:
    """用官方运行时导出补齐图鉴记录中的空元数据。

    只补图鉴没给值的字段，已有图鉴数据一律不动。调用方先按完整官方单位名单
    过滤，因此此函数不会借运行时导出扩充角色资格。

    Args:
        units: 合并后的单位列表（原地修改）。
        lister: :func:`_lister_units` 的返回值。

    Returns:
        list[int]: 被补过元数据的单位号。
    """
    filled: list[int] = []
    for unit in units:
        row = lister.get(int(unit["unitId"]))
        if not row:
            continue
        changed = False
        if not unit.get("camp"):
            camp = int(row.get("camp") or 0)
            if camp:
                unit["camp"] = camp
                changed = True
        if not unit.get("role"):
            role = int(row.get("role") or 0)
            if role:
                unit["role"] = role
                changed = True
        if unit.get("characterId") is None and row.get("character_id") is not None:
            unit["characterId"] = int(row["character_id"])
            changed = True
        pairs = (
            ("characterName", "character_name", str),
            ("characterNameKana", "character_name_kana", str),
            ("unitName", "unit_name", str),
            ("cv", "cv", str),
            ("birthday", "birthday", str),
            ("guardianStar", "guardian_star", str),
            ("committee", "committee", str),
            ("hobby", "hobby", str),
            ("profile", "profile", str),
        )
        for target, source, cast in pairs:
            if unit.get(target):
                continue
            value = row.get(source)
            if value is not None and str(value).strip():
                unit[target] = cast(value)
                changed = True
        if not unit.get("fullName"):
            full_name = _plain_name(row.get("full_name"))
            if full_name:
                unit["fullName"] = full_name
                changed = True
        if not unit.get("illustId"):
            illust_id = int(row.get("unit_illust_id") or unit["unitId"])
            if unit.get("illustId") != illust_id:
                unit["illustId"] = illust_id
                changed = True
        for target, source in (
            ("rarity", "rarity"), ("maxRarity", "max_rarity"),
            ("attrType", "attr_type"), ("affiliation", "affiliation"),
        ):
            if not unit.get(target):
                value = int(row.get(source) or 0)
                if value:
                    unit[target] = value
                    changed = True
        if not unit.get("affiliationList") and isinstance(row.get("affiliation_list"), list):
            affiliation_list = [int(value) for value in row["affiliation_list"]]
            if affiliation_list:
                unit["affiliationList"] = affiliation_list
                changed = True
        if unit.get("constellation") is None:
            if row.get("constellation") is not None:
                unit["constellation"] = row["constellation"]
                changed = True
        if unit.get("schoolYear") is None:
            if row.get("school_year") is not None:
                unit["schoolYear"] = row["school_year"]
                changed = True
        if unit.get("club") is None:
            club = row.get("club")
            if club is not None and str(club).strip():
                unit["club"] = club
                changed = True
        if changed:
            filled.append(int(unit["unitId"]))
    return filled


def _infer_missing_camp(units: list[dict[str, Any]]) -> list[int]:
    """同角色其他单位阵营唯一时，补齐缺阵营的单位。

    角色每个单位的阵营通常一致，但少数角色有跨阵营变体（如フィオナ《魔王》）。
    只有同角色已知阵营集合恰好一个值时才推断，其余留给人工确认。

    Args:
        units: 合并后的单位列表（原地修改）。

    Returns:
        list[int]: 被推断出阵营的单位号。
    """
    known: dict[int, set[int]] = defaultdict(set)
    for unit in units:
        if unit.get("characterId") is None:
            # 官方清单发现的单位记录里没有角色号，按号段补上，下面的推断才有依据。
            unit["characterId"] = _character_id_for(int(unit["unitId"]))
        character_id = unit.get("characterId")
        if character_id is None or not unit.get("camp"):
            continue
        known[int(character_id)].add(int(unit["camp"]))
    filled: list[int] = []
    for unit in units:
        character_id = unit.get("characterId")
        if character_id is None or unit.get("camp"):
            continue
        camps = known.get(int(character_id)) or set()
        if len(camps) != 1:
            continue
        unit["camp"] = next(iter(camps))
        filled.append(int(unit["unitId"]))
    return filled


def _fill_unit_voices(
    units: list[dict[str, Any]], download_index: Path | _DownloadCatalog
) -> list[int]:
    """让图鉴语音 ID 与官方清单对账，并补上图鉴没给的条目。

    图鉴接口只对已收录单位返回 ``voice_list``，而且列表里的空 id 是「未解锁
    占位」，不代表没有语音。这里按下载清单里的
    ``Sound/Voice/<单位>/vo_c<单位>_<后缀>.ogg`` 对账：没有该单位清单文件时不
    裁剪；有清单文件时，移除不在清单里的合法 ID，保留占位及非法 ID。缺的后缀
    按图鉴的规范顺序追加，名称取其他单位上一致的后缀名，命名有分歧的后缀跳过。

    Args:
        units: 合并后的单位列表（原地修改）。
        download_index: 下载清单路径。

    Returns:
        list[int]: 被裁剪或追加语音的单位号。
    """
    entries = _DownloadCatalog.read(download_index).entries
    files: dict[str, set[str]] = defaultdict(set)
    for entry in entries:
        base = str(entry.get("key") or "").rsplit("/", 1)[-1]
        match = _VOICE_FILE_RE.fullmatch(base)
        if match:
            files[match.group(1)].add(match.group(2))
    names, order = _voice_suffix_names(units)
    rank = {suffix: index for index, suffix in enumerate(order)}
    filled: list[int] = []
    for unit in units:
        unit_id = str(unit["unitId"])
        available = files.get(unit_id, set())
        if not available:
            continue

        retained: list[dict[str, Any]] = []
        existing: set[str] = set()
        changed = False
        for voice in unit.get("voices") or []:
            match = _VOICE_ID_RE.fullmatch(str(voice.get("id") or ""))
            if match and match.group(1) == unit_id:
                suffix = match.group(2)
                if suffix not in available:
                    changed = True
                    continue
                existing.add(suffix)
            retained.append(voice)

        suffixes = sorted(available, key=lambda item: (rank.get(item, len(rank)), item))
        added = [
            {"name": names[suffix], "id": f"vo_c{unit_id}_{suffix}", "unlock": 1, "condition": None}
            for suffix in suffixes
            if suffix in names and suffix not in existing
        ]
        if not changed and not added:
            continue
        unit["voices"] = retained + added
        filled.append(int(unit["unitId"]))
    return filled


def _load_story(offline_plugin: Path, story_dir: Path) -> dict[str, Any]:
    """把三份剧情主表整理成部-章-集，并标注可播放性。"""
    programs = {path.stem for path in story_dir.glob("*.json") if path.name != "catalog.json"}
    catalog_path = story_dir / "catalog.json"
    catalog: dict[str, dict[str, Any]] = {}
    if catalog_path.is_file():
        for row in _read_json(catalog_path).get("entries", []):
            if isinstance(row, dict) and isinstance(row.get("chapter"), str):
                catalog[row["chapter"]] = row

    main_doc = _read_json(offline_plugin / "main_story_master.json")
    event_doc = _read_json(offline_plugin / "event_story_master.json")
    chara_doc = _read_json(offline_plugin / "chara_story_master.json")

    main_parts: list[dict[str, Any]] = []
    for part in main_doc.get("parts", []):
        part_number = part.get("part_number")
        chapters: list[dict[str, Any]] = []
        for chapter in part.get("chapters", []):
            episodes_raw = chapter.get("episodes", [])
            chapter_asset = _chapter_asset(episodes_raw[0].get("adv_file_name")) if episodes_raw else ""
            playable = bool(chapter_asset and chapter_asset in programs)
            episodes = [
                _episode(
                    kind="main",
                    chapter_asset=chapter_asset,
                    raw=raw,
                    playable=playable,
                    catalog_title=catalog.get(chapter_asset, {}).get("title", ""),
                    allow_chapter_title=len(episodes_raw) == 1,
                    part_number=part_number,
                    chapter_no=chapter.get("chapter_no"),
                    chapter_name=str(chapter.get("chapter_name") or ""),
                )
                for raw in episodes_raw
            ]
            chapters.append(
                {
                    "chapterNo": chapter.get("chapter_no"),
                    "chapterName": str(chapter.get("chapter_name") or ""),
                    "chapterAsset": chapter_asset,
                    "playable": playable,
                    "assets": _chapter_asset_refs(story_dir, chapter_asset),
                    "episodeCount": len(episodes),
                    "episodes": episodes,
                }
            )
        main_parts.append({"partNumber": part_number, "chapters": chapters})

    events: list[dict[str, Any]] = []
    for event in event_doc.get("events", []):
        event_id = event.get("quest_id")
        event_name = str(event.get("quest_name") or "")
        episodes: list[dict[str, Any]] = []
        for raw in event.get("episodes", []):
            chapter_asset = _chapter_asset(raw.get("adv_file_name"))
            playable = bool(chapter_asset and chapter_asset in programs)
            episodes.append(
                _episode(
                    kind="event",
                    chapter_asset=chapter_asset,
                    raw=raw,
                    playable=playable,
                    catalog_title=catalog.get(chapter_asset, {}).get("title", ""),
                    allow_chapter_title=len(event.get("episodes", [])) == 1,
                    event_id=int(event_id) if event_id is not None else None,
                    event_name=event_name,
                )
            )
        events.append(
            {
                "eventId": int(event_id) if event_id is not None else None,
                "eventName": event_name,
                "bannerId": event.get("banner_id"),
                "episodeCount": len(episodes),
                "playable": any(item["playable"] for item in episodes),
                "episodes": episodes,
            }
        )

    # 角色名与"主线首次登场"。名字取该角色剧情章里说话次数最多的说话人(A26 口径,
    # 接不上就留空);登场章拿角色名去主线各章的说话人清单里找最早一章,按
    # 第 1 部 → 第 2 部 → 补录排序。母数据没有实装日期,这是本地能推出的最近似口径。
    part_rank = {1: 0, 2: 1}
    main_appear: dict[str, tuple[tuple[int, int, str], dict[str, Any]]] = {}
    for part in main_parts:
        rank = part_rank.get(part["partNumber"], 2)
        for chapter in part["chapters"]:
            row = catalog.get(chapter["chapterAsset"], {})
            speakers = row.get("speakers") if isinstance(row.get("speakers"), dict) else {}
            key = (rank, int(chapter["chapterNo"] or 0), str(chapter["chapterAsset"]))
            info = {
                "partNumber": part["partNumber"],
                "chapterNo": chapter["chapterNo"],
                "chapterName": str(chapter["chapterName"] or ""),
                "chapterAsset": chapter["chapterAsset"],
            }
            for raw_name in speakers:
                base = _speaker_base(raw_name)
                if not base:
                    continue
                current = main_appear.get(base)
                if current is None or key < current[0]:
                    main_appear[base] = (key, info)

    def _chapter_top_speaker(chapter_id: str) -> str:
        """一章里说话次数最多的说话人,还原成角色名;空章/``？？？``给空串。"""
        row = catalog.get(chapter_id, {})
        speakers = row.get("speakers") if isinstance(row.get("speakers"), dict) else {}
        if not speakers:
            return ""
        return _speaker_base(max(speakers.items(), key=lambda kv: kv[1])[0])

    def _chara_debut(chapter_id: str) -> dict[str, Any] | None:
        base = _chapter_top_speaker(chapter_id)
        if not base or base == "？？？":
            return None
        return main_appear.get(base, (None, None))[1]

    chara: list[dict[str, Any]] = []
    for character_id, episodes_raw in chara_doc.items():
        playable = str(character_id) in programs
        episodes = [
            _episode(
                kind="chara",
                chapter_asset=str(character_id),
                raw=raw,
                playable=playable,
                catalog_title=catalog.get(str(character_id), {}).get("title", ""),
                allow_chapter_title=len(episodes_raw) == 1,
            )
            for raw in episodes_raw
        ]
        chara.append(
            {
                "characterId": str(character_id),
                "chapterAsset": str(character_id),
                # 章名用角色名,不用第一集的标题——那是给集列表用的,顶到章上会让
                # 每部角色剧情都顶着"第1話"的名字(2026-10-25 修)。
                "characterName": _chapter_top_speaker(str(character_id)),
                "debut": _chara_debut(str(character_id)),
                "playable": playable,
                "assets": {
                    **_chapter_asset_refs(story_dir, str(character_id)),
                    # 角色剧情的过场与 bgevent 仍图按资源名对组(单位 id)。
                    "cutin": [str(character_id)],
                    "still": [f"st_{character_id}"],
                },
                "episodeCount": len(episodes),
                "episodes": episodes,
            }
        )

    chapters: list[dict[str, Any]] = []
    for part in main_parts:
        for chapter in part["chapters"]:
            chapters.append(
                {
                    "area": "main",
                    "partNumber": part["partNumber"],
                    "chapterNo": chapter["chapterNo"],
                    "title": chapter["chapterName"] or (chapter["episodes"][0]["title"] if chapter["episodes"] else ""),
                    "chapterAsset": chapter["chapterAsset"],
                    "playable": chapter["playable"],
                    "assets": chapter.get("assets", {}),
                    "episodeCount": chapter["episodeCount"],
                    "episodes": chapter["episodes"],
                }
            )
    for event in events:
        by_asset: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for episode in event["episodes"]:
            by_asset[episode["chapterAsset"]].append(episode)
        for chapter_asset, episodes in by_asset.items():
            chapters.append(
                {
                    "area": "event",
                    "eventId": event["eventId"],
                    "eventName": event["eventName"],
                    "title": event["eventName"] or (episodes[0]["title"] if episodes else ""),
                    "chapterAsset": chapter_asset,
                    "playable": bool(chapter_asset and chapter_asset in programs),
                    "assets": _chapter_asset_refs(story_dir, chapter_asset),
                    "episodeCount": len(episodes),
                    "episodes": episodes,
                }
            )
    for character in chara:
        chapters.append(
            {
                "area": "chara",
                "characterId": character["characterId"],
                "characterName": character["characterName"],
                "debut": character["debut"],
                "title": character["characterName"] or character["characterId"],
                "chapterAsset": character["chapterAsset"],
                "playable": character["playable"],
                "assets": character.get("assets", {}),
                "episodeCount": character["episodeCount"],
                "episodes": character["episodes"],
            }
        )

    aliases: dict[str, str] = {}

    def _episode_sequence(episode_rows: list[dict[str, Any]]) -> list[tuple[str, str, bool]]:
        return [
            (
                str(episode.get("scenarioNo") or "").translate(_FULLWIDTH_DIGIT_TRANSLATION),
                str(episode.get("title") or ""),
                bool(episode.get("r18")),
            )
            for episode in episode_rows
        ]

    # 三份主表只覆盖主线、活动、角色剧情；库里还有 Bossrush / Home / Item / Sp /
    # Subjugation 等章节。它们没有离线主表，但有剧本程序与目录标题，照样列出来，
    # 不因为缺层级就消失。
    covered_assets = {chapter["chapterAsset"] for chapter in chapters}
    library_only: list[str] = []
    for chapter_asset, row in sorted(catalog.items()):
        if chapter_asset in covered_assets:
            continue
        if re.fullmatch(r"\d{7}", chapter_asset):
            area = "chara"
        elif chapter_asset.startswith("MainScenario") or chapter_asset.startswith("MainScenar"):
            area = "main"
        else:
            area = "event"
        title = str(row.get("title") or chapter_asset)
        playable = chapter_asset in programs
        program_episodes, top_speaker = _program_episodes(
            story_dir, chapter_asset, kind=area
        )
        if program_episodes and top_speaker:
            program_sequence = _episode_sequence(program_episodes)
            for existing in chapters:
                if existing.get("area") != "chara":
                    continue
                if existing.get("characterName") != top_speaker:
                    continue
                existing_sequence = _episode_sequence(existing["episodes"])
                if program_sequence == existing_sequence:
                    aliases[chapter_asset] = str(existing["chapterAsset"])
                    break
            if chapter_asset in aliases:
                continue
        if program_episodes:
            # 离线主表可能落后于官方 catalog；已有真实 story program 时，
            # 必须从标题卡与 endscenario 边界恢复完整分集，尤其是末尾 R18 追加集。
            episodes = program_episodes
            if top_speaker:
                title = top_speaker
        else:
            episodes = [{
                "id": f"{chapter_asset}:catalog",
                "kind": area,
                "chapterAsset": chapter_asset,
                "label": "",
                "advId": None,
                "scenarioNo": "",
                "title": title,
                "r18": False,
                "playable": playable,
                "eventId": None,
                "eventName": "",
                "partNumber": None,
                "chapterNo": None,
                "chapterName": "",
            }]
        chapter = {
            "area": area,
            "title": title,
            "chapterAsset": chapter_asset,
            "playable": playable,
            "episodeCount": len(episodes),
            "libraryOnly": True,
            "episodes": episodes,
        }
        if area == "chara":
            # catalog 已收录、离线角色主表还没跟上时，章节键就是单位号。必须补
            # characterId；观看层 unitStory() 按它匹配，缺了就会把已有剧情章判成
            # 「本机没有该单位的角色剧情」。
            chapter.update(
                {
                    "characterId": chapter_asset,
                    "characterName": title,
                    "debut": _chara_debut(chapter_asset),
                    "assets": {
                        **_chapter_asset_refs(story_dir, chapter_asset),
                        "cutin": [chapter_asset],
                        "still": [f"st_{chapter_asset}"],
                    },
                }
            )
            chara.append(
                {
                    "characterId": chapter_asset,
                    "chapterAsset": chapter_asset,
                    "characterName": title,
                    "debut": chapter["debut"],
                    "playable": playable,
                    "assets": chapter["assets"],
                    "episodeCount": len(episodes),
                    "episodes": episodes,
                }
            )
        chapters.append(chapter)
        library_only.append(chapter_asset)

    episodes = [episode for chapter in chapters for episode in chapter["episodes"]]
    return {
        "schema": 1,
        "source": {"kind": "offline-story-master", "game": "tskx"},
        "counts": {
            "mainEpisodes": sum(1 for episode in episodes if episode["kind"] == "main"),
            "eventEpisodes": sum(1 for episode in episodes if episode["kind"] == "event"),
            "charaEpisodes": sum(1 for episode in episodes if episode["kind"] == "chara"),
            "episodes": len(episodes),
            "chapters": len(chapters),
            "playableChapters": sum(1 for chapter in chapters if chapter["playable"]),
            "playableEpisodes": sum(1 for episode in episodes if episode["playable"]),
            "libraryOnlyChapters": len(library_only),
        },
        "main": {"parts": main_parts},
        "event": {"events": events},
        "chara": {"characters": chara},
        "chapters": chapters,
        "episodes": episodes,
        "libraryOnly": library_only,
        "aliases": aliases,
    }


def _merge_catalog_story(
    story: dict[str, Any], catalog_units: list[dict[str, Any]], story_dir: Path
) -> None:
    """用官方清单发现的单位替换 catalog-only 角色章。

    ``_load_story`` 也会为 catalog 里的 7 位章节建角色章，但离线角色主表没有
    它们的名字与元数据；这里先移除那批占位记录，再以下载清单发现的单位为准
    写回，避免同一单位在 ``chapters`` 与 ``chara.characters`` 里各出现一次。清单
    有单位但没有本地剧集、且此前没有章节占位时，只保留 book 记录，不造空章节。
    上一轮由 ``_add_downloadable_story_placeholders`` 补的 catalogOnly 占位章也
    一并清掉，等本次按编译程序重新决定是写真实章节还是重新补占位。
    """
    catalog_unit_ids = {str(unit["unitId"]) for unit in catalog_units}
    if not catalog_unit_ids:
        return
    placeholder_assets = {
        str(chapter.get("chapterAsset") or "")
        for chapter in story["chapters"]
        if chapter.get("libraryOnly")
        and str(chapter.get("chapterAsset") or "") in catalog_unit_ids
    }
    story["chapters"] = [
        chapter for chapter in story["chapters"]
        if not (
            chapter.get("catalogOnly")
            and str(chapter.get("chapterAsset") or "") in catalog_unit_ids
        )
        and not (
            chapter.get("libraryOnly")
            and str(chapter.get("chapterAsset") or "") in catalog_unit_ids
        )
    ]
    story["libraryOnly"] = [
        asset for asset in story["libraryOnly"] if str(asset) not in catalog_unit_ids
    ]
    story["chara"]["characters"] = [
        character for character in story["chara"]["characters"]
        if str(character.get("characterId")) not in catalog_unit_ids
    ]
    for unit in catalog_units:
        episodes = unit.pop("_episodes")
        unit_id = str(unit["unitId"])
        if not episodes and unit_id not in placeholder_assets:
            continue
        playable = bool(episodes)
        story["chara"]["characters"].append({
            "characterId": unit_id,
            "chapterAsset": unit_id,
            "characterName": unit["characterName"],
            "debut": None,
            "playable": playable,
            "assets": {
                **_chapter_asset_refs(story_dir, unit_id),
                "cutin": [unit_id],
                "still": [f"st_{unit_id}"],
            },
            "episodeCount": len(episodes),
            "episodes": episodes,
        })
        story["chapters"].append({
            "area": "chara",
            "characterId": unit_id,
            "characterName": unit["characterName"],
            "title": unit["characterName"] or unit_id,
            "chapterAsset": unit_id,
            "playable": playable,
            "assets": _chapter_asset_refs(story_dir, unit_id),
            "episodeCount": len(episodes),
            "episodes": episodes,
        })


def _add_downloadable_story_placeholders(
    story: dict[str, Any],
    book_units: list[dict[str, Any]],
    download_index: Path | _DownloadCatalog,
    story_dir: Path,
) -> list[str]:
    """给已通过资格检查、清单有同号角色章的单位补一条可下载占位章。

    Args:
        story: 正在构建的 ``story.json`` 文档。
        book_units: 已合并的 ``book.json`` 单位列表。
        download_index: 全量下载清单路径。
        story_dir: 当前代际的 ``story/`` 目录。

    Returns:
        list[str]: 新补占位章的单位号。
    """
    story_groups = chapter_units(_DownloadCatalog.read(download_index).entries) - chapter_aliases(story).keys()
    if not story_groups:
        return []
    existing = {
        str(chapter.get("chapterAsset") or "")
        for chapter in story.get("chapters", [])
        if isinstance(chapter, dict)
    }
    by_id = {
        str(unit.get("unitId")): unit
        for unit in book_units
        if isinstance(unit, dict)
    }
    added: list[str] = []
    for unit_id in sorted(story_groups):
        if unit_id in existing:
            continue
        unit = by_id.get(unit_id)
        if unit is None:
            continue
        refs = _chapter_asset_refs(story_dir, unit_id)
        name = str(unit.get("characterName") or "")
        assets = {
            **refs,
            "cutin": [unit_id],
            "still": [f"st_{unit_id}"],
        }
        story.setdefault("chapters", []).append({
            "area": "chara",
            "characterId": unit_id,
            "characterName": name,
            "title": name,
            "chapterAsset": unit_id,
            "playable": False,
            "catalogOnly": True,
            "assets": assets,
            "episodeCount": 0,
            "episodes": [],
        })
        story.setdefault("chara", {}).setdefault("characters", []).append({
            "characterId": unit_id,
            "chapterAsset": unit_id,
            "characterName": name,
            "debut": None,
            "playable": False,
            "assets": assets,
            "episodeCount": 0,
            "episodes": [],
        })
        added.append(unit_id)
    return added


def _load_index(path: Path) -> list[dict[str, Any]]:
    """读取代际索引或下载清单的 entries。"""
    doc = _read_json(path)
    entries = doc.get("entries")
    if not isinstance(entries, list):
        raise ValueError(f"索引没有 entries: {path}")
    return entries


def _official_unit_resource_ids(download_index: Path | _DownloadCatalog) -> set[str] | None:
    """读取与双目录快照绑定的完整单位资源 ID 覆盖元数据。

    Args:
        download_index: 官方 TSKX 下载清单路径。

    Returns:
        set[str] | None: 元数据合法时的单位 ID 集合（空集合也表示完整覆盖）；
            清单来源或覆盖字段无效时返回 ``None``。
    """
    catalog = _DownloadCatalog.read(download_index)
    document = catalog.document
    if (not catalog.available or type(document.get("schema")) is not int
            or document.get("schema") != 1):
        return None
    if document.get("game") != "tskx":
        return None
    source_version = document.get("source_asset_version")
    if not isinstance(source_version, str) or not re.fullmatch(
        r"[a-f0-9]{64}-[a-f0-9]{64}", source_version
    ):
        return None
    catalog_hash = document.get("catalog_hash")
    if not isinstance(catalog_hash, str) or not catalog_hash.strip():
        return None
    entries = document.get("entries")
    if not isinstance(entries, list) or any(
        not isinstance(entry, dict)
        or any(
            not isinstance(entry.get(field), str) or not entry[field].strip()
            for field in ("key", "kind", "group")
        )
        for entry in entries
    ):
        return None
    return id_set(document.get("unitResourceIds"))


def _missing_bundles(entries: Iterable[dict[str, Any]]) -> list[str]:
    """取一组下载条目的去重 bundle 名。"""
    return sorted({bundle["name"] for entry in entries for bundle in entry.get("bundle_refs", [])})


def _coverage(
    book: dict[str, Any],
    story: dict[str, Any],
    library_index: Path,
    download_index: Path | _DownloadCatalog,
    story_dir: Path,
) -> dict[str, Any]:
    """按单位统计立绘、剧情语音、图鉴语音、过场与演出的素材缺口。"""
    library_entries = _load_index(library_index)
    catalog = _DownloadCatalog.read(download_index)
    download_entries = catalog.entries
    library_keys = {entry["key"] for entry in library_entries}
    library_complete = {entry["key"] for entry in library_entries if entry.get("complete")}
    programs = {path.stem for path in story_dir.glob("*.json") if path.name != "catalog.json"}
    book_voice_ids = {
        str(voice.get("id") or "")
        for unit in book["units"]
        for voice in unit.get("voices", [])
    }
    book_voice_ids.discard("")

    by_group: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    voice_by_role: dict[str, list[dict[str, Any]]] = defaultdict(list)
    book_voice_by_role: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in download_entries:
        by_group[(str(entry.get("kind")), str(entry.get("group")))].append(entry)
        if entry.get("kind") != "voice":
            continue
        key = str(entry.get("key", ""))
        book_match = _BOOK_VOICE_ROLE_RE.search(key)
        if book_match and book_match.group("voice") in book_voice_ids:
            book_voice_by_role[book_match.group("unit")].append(entry)
            continue
        match = _VOICE_ROLE_RE.search(key)
        if match:
            voice_by_role[match.group(1)].append(entry)

    units: list[dict[str, Any]] = []
    for unit in book["units"]:
        unit_id = str(unit["unitId"])
        chara = [
            entry for entry in by_group[("chara", f"ch_{unit_id}")]
            if "/HighQuality/general/" in str(entry.get("key", ""))
        ]
        cutin = [
            entry for entry in by_group[("cutin", unit_id)]
            if "/HighQuality/general/" in str(entry.get("key", ""))
        ]
        voice = voice_by_role.get(unit_id, [])
        book_voice = book_voice_by_role.get(unit_id, [])
        anim = [
            entry for entry in by_group[("anim", f"tf_{unit_id}")]
            if "/HighQuality/general/" in str(entry.get("key", ""))
        ]
        chara_chapter = next(
            (chapter for chapter in story["chapters"] if chapter.get("area") == "chara" and chapter.get("characterId") == unit_id),
            None,
        )

        def counts(entries: list[dict[str, Any]]) -> dict[str, Any]:
            present = [entry for entry in entries if entry["key"] in library_keys]
            missing = [entry for entry in entries if entry["key"] not in library_keys]
            return {
                "entries": len(entries),
                "present": len(present),
                "complete": sum(1 for entry in entries if entry["key"] in library_complete),
                "missing": len(missing),
                "missingBundles": _missing_bundles(missing),
            }

        units.append(
            {
                "unitId": unit_id,
                "characterId": unit["characterId"],
                "name": unit["characterName"],
                "unitName": unit["unitName"],
                "chara": counts(chara),
                "voice": counts(voice),
                "bookVoice": counts(book_voice),
                "cutin": counts(cutin),
                "anim": counts(anim),
                "story": {
                    "chapter": unit_id,
                    "program": unit_id in programs,
                    "episodes": chara_chapter["episodeCount"] if chara_chapter else 0,
                    "playable": bool(chara_chapter and chara_chapter["playable"]),
                },
            }
        )

    categories: dict[str, dict[str, Any]] = {}
    for name in ("chara", "voice", "bookVoice", "cutin", "anim"):
        values = [unit[name] for unit in units]
        bundles = sorted({bundle for value in values for bundle in value["missingBundles"]})
        categories[name] = {
            "units": len(values),
            "unitsWithMissing": sum(1 for value in values if value["missing"] > 0),
            "entries": sum(value["entries"] for value in values),
            "present": sum(value["present"] for value in values),
            "complete": sum(value["complete"] for value in values),
            "missing": sum(value["missing"] for value in values),
            "missingBundles": len(bundles),
        }
    categories["story"] = {
        "units": len(units),
        "playable": sum(1 for unit in units if unit["story"]["playable"]),
        "episodes": sum(unit["story"]["episodes"] for unit in units),
    }

    return {
        "schema": 1,
        "library": {
            "index": str(library_index),
            "entries": len(library_entries),
            "complete": len(library_complete),
        },
        "download": {"index": str(catalog.path), "entries": len(download_entries), "available": catalog.available},
        "categories": categories,
        "units": units,
    }


def _write_summary(out_dir: Path, book: dict[str, Any], story: dict[str, Any], coverage: dict[str, Any]) -> None:
    """写一份简短的人读摘要。"""
    lines = [
        "# TSKX 离线版目录导入",
        "",
        f"- 单位：{book['counts']['units']}",
        f"- 角色 ID：{book['counts']['characters']}",
        f"- 显示名：{book['counts']['names']}",
        f"- 图鉴语音条目：{book['counts']['voices']}",
        f"- 剧情集：{story['counts']['episodes']}（主线 {story['counts']['mainEpisodes']} / 活动 {story['counts']['eventEpisodes']} / 角色 {story['counts']['charaEpisodes']}）",
        f"- 剧情章节：{story['counts']['chapters']}，其中可播放 {story['counts']['playableChapters']}",
        "",
        "## 素材缺口",
        "",
        "| 类别 | 条目 | 已入库 | 缺失 | 涉及包 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for name, label in (
        ("chara", "立绘"),
        ("voice", "剧情语音"),
        ("bookVoice", "图鉴语音"),
        ("cutin", "过场"),
        ("anim", "演出"),
    ):
        row = coverage["categories"][name]
        lines.append(f"| {label} | {row['entries']} | {row['present']} | {row['missing']} | {row['missingBundles']} |")
    lines.extend(
        [
            "",
            "## 文件",
            "",
            "- `book.json`：单位、角色、图鉴字段与语音名。",
            "- `story.json`：主线/活动/角色剧情的部-章-集。",
            "- `coverage.json`：逐单位缺口与涉及包名。",
            "- `ids-chara.txt` / `ids-cutin.txt` / `ids-anim.txt` / `ids-story.txt` / `prefix-voice.txt` / `prefix-book-voice.txt` / `prefix-bgm.txt`：采集范围。",
            "",
        ]
    )
    (out_dir / "summary.md").write_text("\n".join(lines), encoding="utf-8")


def _write_ids(out_dir: Path, book: dict[str, Any]) -> None:
    """写采集器可直接读取的范围文件。"""
    unit_ids = [str(unit["unitId"]) for unit in book["units"]]
    (out_dir / "ids-chara.txt").write_text("\n".join(f"ch_{unit_id}" for unit_id in unit_ids) + "\n", encoding="utf-8")
    (out_dir / "ids-cutin.txt").write_text("\n".join(unit_ids) + "\n", encoding="utf-8")
    (out_dir / "ids-anim.txt").write_text("\n".join(f"tf_{unit_id}" for unit_id in unit_ids) + "\n", encoding="utf-8")
    prefixes = [f"Assets/AssetBundles/Sound/Voice/ImportChara/{unit_id}/" for unit_id in unit_ids]
    (out_dir / "prefix-voice.txt").write_text("\n".join(prefixes) + "\n", encoding="utf-8")
    book_prefixes = [f"Assets/AssetBundles/Sound/Voice/{unit_id}/" for unit_id in unit_ids]
    (out_dir / "prefix-book-voice.txt").write_text("\n".join(book_prefixes) + "\n", encoding="utf-8")


def _write_story_groups(out_dir: Path, story: dict[str, Any]) -> int:
    """写章节素材组范围 ``ids-story.txt``。

    章节里的 ``assets`` 按组名记录用到的背景、音效、界面、过场与剧情定格；
    采集器的 ``--group`` 认的就是这些组名。按组收比按 section 收窄得多，
    只带离线剧情真正会播的那部分。

    Args:
        out_dir: 范围文件输出目录。
        story: ``story.json`` 文档。

    Returns:
        int: 写出的组数。没有章节时不写空行，文件为空。

    复杂度:
        时间 O(章节数 × 每章素材数)，空间 O(组名数)。
    """
    groups: set[str] = set()
    for chapter in story.get("chapters") or []:
        for values in (chapter.get("assets") or {}).values():
            groups.update(str(value) for value in values or [] if str(value))
    lines = sorted(groups)
    (out_dir / "ids-story.txt").write_text(("\n".join(lines) + "\n") if lines else "", encoding="utf-8")
    return len(lines)


def _script_bgm_names(story_dir: Path) -> set[str]:
    """收集当前代际剧情脚本里 ``bgm`` 指令引用的曲名。

    剧本写的是短名(``bgm BGM_A001``)，库里存的是 ``BGM_A001_intro.ogg`` /
    ``BGM_A001_loop.ogg``。整库的 BGM 条目远多于剧本实际引用的曲名，按曲名
    收能省掉大半下载量。读不出的单个脚本直接跳过：缺一章范围只会少收，不会把
    范围放大成全量。

    Args:
        story_dir: 代际的 ``story/`` 目录，内含逐章指令 JSON。

    Returns:
        set[str]: 出现过的曲名；空参数不计入。

    复杂度:
        时间 O(全部脚本的指令数)，空间 O(曲名数)。
    """
    names: set[str] = set()
    for path in sorted(story_dir.glob("*.json")):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for instruction in document.get("instructions") or []:
            if instruction.get("op") != "bgm":
                continue
            arguments = instruction.get("args") or []
            name = str(arguments[0]) if arguments else ""
            if name:
                names.add(name)
    return names


def _write_bgm_prefixes(out_dir: Path, story_dir: Path, download_index: Path | _DownloadCatalog) -> tuple[int, int, list[str]]:
    """写剧本实际引用的 BGM 范围文件 ``prefix-bgm.txt``。

    每个曲名对应库里 1 到 2 条资源(``_intro`` / ``_loop``)。按曲名收而不是按
    ``kind == bgm`` 收,是因为后者会带上整库 BGM 里剧本从未引用的部分。

    Args:
        out_dir: 范围文件输出目录。
        story_dir: 代际的 ``story/`` 目录。
        download_index: 全量下载清单,用于把曲名对到真实资源键。

    Returns:
        tuple[int, int, list[str]]: ``(曲名数, 写出的资源数, 无对应资源的曲名)``。
        没有剧本可读时三者分别是 0、0、空列表，并写出空文件。调用方不要把空文件
        直接当 ``--prefix`` 参数传:空的前缀列表等于不限制前缀,会退回全量采集。

    复杂度:
        时间 O(脚本指令数 + 下载清单里 BGM 条目数)，空间 O(曲名数)。
    """
    names = _script_bgm_names(story_dir)
    stems = {entry["key"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
             for entry in _DownloadCatalog.read(download_index).entries if entry.get("kind") == "bgm"}
    wanted: set[str] = set()
    unmatched: list[str] = []
    for name in sorted(names):
        matched = {name, f"{name}_intro", f"{name}_loop"} & stems
        if matched:
            wanted |= matched
        else:
            unmatched.append(name)
    keys = sorted(f"Assets/AssetBundles/Sound/Bgm/{stem}" for stem in wanted)
    body = "\n".join(keys) + "\n" if keys else ""
    (out_dir / "prefix-bgm.txt").write_text(body, encoding="utf-8")
    return len(names), len(keys), unmatched


def main() -> int:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description="从 TSKX 离线版导入只读目录与缺口报告")
    parser.add_argument("--offline-root", type=Path, default=Path(r"E:\agent\dmm\TSKX离线版"))
    parser.add_argument("--library-root", type=Path, default=Path("data/library-root"))
    parser.add_argument("--download-index", type=Path, default=Path("data/index/tskx/tskx.download.json"))
    parser.add_argument(
        "--unit-lister", type=Path,
        default=Path(r"E:\dmm\Twinkle_StarKnightsX\BepInEx\plugins\UnitLister\out\latest.json"),
        help="官方客户端 UnitLister 导出;只补齐官方图鉴的空字段",
    )
    parser.add_argument("--out", type=Path, default=Path("data/derived/tskx"))
    args = parser.parse_args()

    offline_plugin = args.offline_root / "BepInEx" / "plugins" / "OfflineSnapshot"
    if not offline_plugin.is_dir():
        parser.error(f"离线版目录不存在: {offline_plugin}")
    manifest = read_manifest(args.library_root)
    game = next((item for item in (manifest.games if manifest else []) if item.id == "tskx"), None)
    if game is None or not game.generation:
        parser.error("库清单里没有已激活的 tskx 代际")
    try:
        game_root = active_game_root(args.library_root, "tskx", manifest=manifest)
    except (OSError, ValueError) as exc:
        parser.error(f"当前游戏目录不可用: {type(exc).__name__}")
    library_index = active_index_path(args.library_root, "tskx", manifest=manifest)
    if not library_index.is_file():
        parser.error("当前游戏索引不存在")
    story_dir = game_root / "story"

    args.out.mkdir(parents=True, exist_ok=True)
    book = _load_book(offline_plugin)
    catalog = _DownloadCatalog.read(args.download_index)
    official_unit_ids = _official_unit_resource_ids(catalog)
    if official_unit_ids is None:
        print("缺少有效的完整资源覆盖，沿用客户端单位证据，不从素材发现单位。", file=sys.stderr)
    story = _load_story(offline_plugin, story_dir)
    old_story_path = game_root / "derived" / "story.json"
    old_aliases = chapter_aliases(_read_json(old_story_path)) if old_story_path.is_file() else {}
    aliases = {**old_aliases, **chapter_aliases(story)}
    story["aliases"] = aliases
    catalog_units = [row for row in _catalog_new_units(book["units"], catalog, story_dir)
                     if official_unit_ids is not None and str(row["unitId"]) in official_unit_ids
                     and str(row["unitId"]) not in aliases]
    if catalog_units:
        print(f"官方清单发现 {len(catalog_units)} 个图鉴未收录的单位: "
              + ", ".join(f"{u['unitId']}({u['characterName'] or '未下载剧情'})" for u in catalog_units))
        book["units"].extend(catalog_units)
    lister = _lister_units(args.unit_lister)
    if lister:
        # 沿用图鉴、章记录的已有补空入口。只有持有证据的新行不引入另一条名称来源。
        merged_ids = _merge_lister_meta([u for u in book["units"] if u.get("unitEvidence") != "unit-list"], lister)
        known = {u["unitId"] for u in book["units"]}
        book["units"].extend(minimal_unit(uid, "unit-list") for uid in lister.keys() - known)
        for unit in catalog_units:
            if unit["unitId"] in lister:
                unit["unitEvidence"] = "unit-list"
        if merged_ids:
            print(f"运行时导出补齐 {len(merged_ids)} 个单位的官方资料字段: "
                  + ", ".join(str(unit_id) for unit_id in merged_ids))
    book["units"] = [u for u in book["units"] if str(u["unitId"]) not in aliases and
                     not u.get("_roster_discovered") and u.get("implementationStatus") != "not_in_catalog"]
    if official_unit_ids is not None:
        excluded_ids = [
            int(unit["unitId"]) for unit in book["units"]
            if str(unit.get("unitId")) not in official_unit_ids
        ]
        if excluded_ids:
            print(f"完整官方资源清单外的单位已排除 {len(excluded_ids)} 个: "
                  + ", ".join(str(unit_id) for unit_id in excluded_ids[:8]))
        book["units"] = [
            unit for unit in book["units"]
            if str(unit.get("unitId")) in official_unit_ids
        ]
        source = book.get("source")
        source = dict(source) if isinstance(source, dict) else {}
        source["officialUnitIds"] = sorted(official_unit_ids, key=lambda value: (int(value), value))
        source["qualifiedUnitIds"] = sorted({str(u["unitId"]) for u in book["units"]}, key=int)
        book["source"] = source
    else:
        source = book.get("source")
        if isinstance(source, dict):
            source = dict(source)
            source.pop("officialUnitIds", None)
            source.pop("qualifiedUnitIds", None)
            book["source"] = source
    # 本次采集没有资料时，只复用同号、来源可辨的旧展示值。
    previous_path = game_root / "derived" / "book.json"
    if previous_path.is_file():
        previous = _read_json(previous_path)
        old = qualified_rows(previous, official_unit_ids, {str(u["unitId"]) for u in catalog_units}, aliases)
        for row in book["units"]:
            prior = old.get(str(row["unitId"]), {})
            for key in ("characterName", "fullName", "unitName"):
                if not row.get(key) and prior.get(key):
                    row[key] = prior[key]
    inferred_ids = _infer_missing_camp(book["units"])
    if inferred_ids:
        print(f"按同角色单位推断阵营 {len(inferred_ids)} 个: "
              + ", ".join(str(unit_id) for unit_id in inferred_ids))
    voice_ids = _fill_unit_voices(book["units"], catalog)
    if voice_ids:
        print(f"按官方声音清单补回 {len(voice_ids)} 个单位的图鉴语音: "
              + ", ".join(str(unit_id) for unit_id in voice_ids))
    book["units"].sort(key=lambda item: item["unitId"])
    book["characters"] = _group_characters(book["units"])
    book["counts"], book["camps"] = _book_totals(book["units"], book["characters"])
    # 官方新增单位可能同时出现在 catalog 与下载清单，但不在离线角色主表；
    # 以清单发现的结果替换 _load_story 生成的 catalog-only 记录。
    _merge_catalog_story(story, catalog_units, story_dir)
    added_story_placeholders = (_add_downloadable_story_placeholders(
        story, book["units"], catalog, story_dir
    ) if official_unit_ids is not None else [])
    if added_story_placeholders:
        print(
            "清单里有章包但本地还没有剧集的单位补占位章: "
            + ", ".join(added_story_placeholders)
        )
    unit_rows = {str(u["unitId"]): u for u in book["units"]}
    chapter_ids = (chapter_units(catalog.entries) & unit_rows.keys()
                   if official_unit_ids is not None else unit_rows.keys())
    story["chapters"] = [c for c in story["chapters"] if c.get("chapterAsset") not in aliases
                         and (c.get("area") != "chara" or c.get("chapterAsset") in chapter_ids
                              and c.get("chapterAsset") == c.get("characterId"))]
    story["chara"]["characters"] = [c for c in story["chara"]["characters"] if c.get("chapterAsset") in chapter_ids
                                    and c.get("chapterAsset") == c.get("characterId")]
    for c in [*story["chara"]["characters"], *(c for c in story["chapters"] if c.get("area") == "chara")]:
        c["characterName"] = unit_rows[c["chapterAsset"]].get("characterName") or ""
    kept_assets = {c.get("chapterAsset") for c in story["chapters"]}
    story["libraryOnly"] = [asset for asset in story["libraryOnly"] if asset in kept_assets]
    # 占位章被移除或新增角色章写入后，所有聚合字段都从最终章节列表重算。
    story["episodes"] = [
        episode for chapter in story["chapters"] for episode in chapter["episodes"]
    ]
    story["counts"] = {
        "mainEpisodes": sum(1 for episode in story["episodes"] if episode["kind"] == "main"),
        "eventEpisodes": sum(1 for episode in story["episodes"] if episode["kind"] == "event"),
        "charaEpisodes": sum(1 for episode in story["episodes"] if episode["kind"] == "chara"),
        "episodes": len(story["episodes"]),
        "chapters": len(story["chapters"]),
        "playableChapters": sum(1 for chapter in story["chapters"] if chapter["playable"]),
        "playableEpisodes": sum(1 for episode in story["episodes"] if episode["playable"]),
        "libraryOnlyChapters": len(story["libraryOnly"]),
    }
    coverage = _coverage(book, story, library_index, catalog, story_dir)

    for name, document in (("book.json", book), ("story.json", story), ("coverage.json", coverage)):
        (args.out / name).write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _write_summary(args.out, book, story, coverage)
    _write_ids(args.out, book)
    story_groups = _write_story_groups(args.out, story)
    bgm_names, bgm_keys, bgm_unmatched = _write_bgm_prefixes(args.out, story_dir, catalog)
    if bgm_unmatched:
        print(f"剧本引用但清单里找不到的 BGM: {len(bgm_unmatched)} 个 {bgm_unmatched[:8]}")

    # 观看层只读库根；派生文档必须落到 library-root/derived 下，不能只留在工作目录。
    publish_root = game_root / "derived"
    publish_root.mkdir(parents=True, exist_ok=True)
    for name in ("book.json", "story.json", "coverage.json", "summary.md"):
        shutil.copy2(args.out / name, publish_root / name)

    print(f"单位 {book['counts']['units']} / 角色 ID {book['counts']['characters']} / 显示名 {book['counts']['names']}")
    print(f"剧情 {story['counts']['episodes']} 集 / {story['counts']['chapters']} 章，可播放 {story['counts']['playableChapters']} 章")
    for name, label in (
        ("chara", "立绘"),
        ("voice", "剧情语音"),
        ("bookVoice", "图鉴语音"),
        ("cutin", "过场"),
        ("anim", "演出"),
    ):
        row = coverage["categories"][name]
        print(f"{label}: 条目 {row['entries']}，已入库 {row['present']}，缺失 {row['missing']}，涉及 {row['missingBundles']} 包")
    print(f"BGM 范围: 剧本引用 {bgm_names} 个曲名，写出 {bgm_keys} 条资源；剧情素材组 {story_groups} 个")
    print("已更新工作目录与当前游戏派生资料。")
    print("已发布: derived/tskx/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
