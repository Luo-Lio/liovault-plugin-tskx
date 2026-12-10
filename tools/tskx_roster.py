#!/usr/bin/env python3
"""把公开的全量单位表整理成本库可用的「单位名册」。

背景：游戏接口 ``/api/book/list`` 只返回**账号已收集**的单位（抓包时全部
``is_get=1``），所以只靠本机抓包永远补不齐未持有单位。官方 CDN 的
Addressables 目录能给出单位 ID 与素材，但不含阵营/定位/名字。

本工具读取社区维护的全量单位表（``charadata.txt``，JSON 数组），转换成
``book.json`` 的字段口径，供 ``tools/import_offline.py --roster`` 在官方数据缺项时
兜底。它不写库、不碰代际，只输出一份独立 JSON，方便核对来源与差异。

用法::

    python -B tools/tskx_roster.py --source data/cache/tskx/charadata.txt --out data/cache/tskx/roster.json
    python -B tools/tskx_roster.py --url https://example.invalid/charadata.txt --out ...
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

#: 社区全量单位表的默认地址。
DEFAULT_URL = "https://twinklestarknights-library.pages.dev/data/charadata.txt"

#: 表里的定位缩写 → 库里的数字定位（1 攻击 / 2 速度 / 3 防御 / 4 辅助 / 5 治疗）。
ROLE_CODES = {"ATK": 1, "SPD": 2, "DEF": 3, "SUP": 4, "ヒール": 5, "HEAL": 5}

#: 表里的种族 → 库里的阵营编号（1 人族 / 2 神族 / 3 魔族）。
CAMP_CODES = {"人間": 1, "神族": 2, "魔族": 3}


def to_unit_id(raw: object) -> int:
    """把表里的 6 位单位号换成游戏接口的 7 位单位号。

    表里写成 ``038004``，游戏接口与素材路径写成 ``1038004``；已经是 7 位及
    以上的原样返回，避免把特殊 ID 改坏。

    Args:
        raw: 表里的 ``id`` 字段。

    Returns:
        int: 7 位单位号；无法转换时返回 0。
    """
    text = str(raw or "").strip()
    if not text.isdigit():
        return 0
    if len(text) == 6:
        return int("1" + text)
    return int(text)


def role_code(raw: object) -> int:
    """定位缩写转数字；未知值返回 0，不猜。"""
    return ROLE_CODES.get(str(raw or "").strip().upper(), 0) or ROLE_CODES.get(str(raw or "").strip(), 0)


def camp_code(raw: object) -> int:
    """种族名转阵营编号；``人間/セカンド種族：魔族`` 这类复合值取第一个能识别的。"""
    text = str(raw or "").strip()
    if not text:
        return 0
    for part in text.replace("／", "/").replace("//", "/").split("/"):
        code = CAMP_CODES.get(part.strip())
        if code:
            return code
    return 0


def parse_rows(rows: object) -> list[dict]:
    """把全量单位表整理成库内单位记录。

    Args:
        rows: 已解析的 JSON 数组。

    Returns:
        list[dict]: 每个可识别单位一条，字段与 ``book.json`` 的 ``units`` 对齐；
        同名同号的重复项只保留第一条。
    """
    if not isinstance(rows, list):
        return []
    units: dict[int, dict] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        unit_id = to_unit_id(row.get("id"))
        if not unit_id or unit_id in units:
            continue
        name = str(row.get("name") or "").strip()
        units[unit_id] = {
            "unitId": unit_id,
            "characterName": name,
            "characterNameKana": name,
            "unitName": str(row.get("title") or "").strip(),
            "camp": camp_code(row.get("race")),
            "role": role_code(row.get("role")),
            "release": str(row.get("implementation_date") or "").strip(),
        }
    return [units[key] for key in sorted(units)]


def load_source(path: Path | None, url: str | None, timeout: int = 60) -> tuple[list[dict], dict]:
    """读取并解析来源；返回单位列表与来源说明。"""
    if path is not None:
        text = path.read_text(encoding="utf-8")
        source = {"kind": "file", "path": str(path)}
    else:
        request = urllib.request.Request(url or DEFAULT_URL, headers={"User-Agent": "liovault/1"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            text = response.read().decode("utf-8")
        source = {"kind": "url", "url": url or DEFAULT_URL, "fetchedAt": time.strftime("%Y-%m-%dT%H:%M:%S")}
    return parse_rows(json.loads(text)), source


def build_roster(units: list[dict], source: dict) -> dict:
    """组装输出文档。"""
    return {
        "schema": 1,
        "game": "tskx",
        "source": source,
        "counts": {
            "units": len(units),
            "withCamp": sum(1 for unit in units if unit["camp"]),
            "withRole": sum(1 for unit in units if unit["role"]),
            "withName": sum(1 for unit in units if unit["characterName"]),
        },
        "units": units,
    }


def main(argv: list[str] | None = None) -> int:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description="整理 TSKX 全量单位名册")
    parser.add_argument("--source", type=Path, help="本地全量单位表（charadata.txt）")
    parser.add_argument("--url", default=DEFAULT_URL, help="全量单位表地址")
    parser.add_argument("--out", type=Path, required=True, help="输出 JSON 路径")
    args = parser.parse_args(argv)
    try:
        units, source = load_source(args.source, None if args.source else args.url)
    except (OSError, ValueError) as exc:
        print(f"读取单位表失败：{exc}", file=sys.stderr)
        return 1
    if not units:
        print("单位表为空或格式不符", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(build_roster(units, source), ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"已写出 {args.out}：{len(units)} 个单位")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
