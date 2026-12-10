#!/usr/bin/env python3
"""抓取攻略 Wiki 的角色一览，给库内单位标注上架（实装）日期。

游戏本体的图鉴与剧情主表都不带日期，上架时间只能取外部整理好的资料。
数据源是 twinklestarknights.wikiru.jp 的「キャラクター一覧」页：每行一个
单位，带 ★、角色名与实装日。这里抓一次页面，按 ``单位名 + 角色名`` 对回
``book.json`` 的单位，产出 ``games/tskx/release-dates.json``。

对回的键是 ``unitName + characterName`` 的拼接（Wiki 的角色名列就是这个
格式，全角/半角差异先做 NFKC 归一）；同名多档稀有度时按 ★ 挑同档的。
产出是人工复核过的快照：Wiki 改版不会自动影响库，重跑本脚本才会更新。

用法::

    D:\\Python\\python.exe tools/build_release_dates.py
    D:\\Python\\python.exe tools/build_release_dates.py --library-root data/library-root
"""

from __future__ import annotations

import argparse
import html
import json
import re
import unicodedata
import urllib.request
from datetime import date
from pathlib import Path

WIKI_URL = (
    "https://twinklestarknights.wikiru.jp/index.php"
    "?%E3%82%AD%E3%83%A3%E3%83%A9%E3%82%AF%E3%82%BF%E3%83%BC%E4%B8%80%E8%A6%A7"
)
OUT_PATH = Path(__file__).resolve().parents[1] / "tskx" / "release-dates.json"


def _normalize(name: str) -> str:
    return unicodedata.normalize("NFKC", name).strip()


def _fetch_rows(url: str) -> list[dict[str, str]]:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 dmm-story-vault"})
    with urllib.request.urlopen(request, timeout=30) as response:
        raw = response.read().decode("utf-8", errors="replace")
    text = re.sub(r"<script.*?</script>|<style.*?</style>", "", raw, flags=re.S)
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", text, flags=re.S)
    parsed: list[dict[str, str]] = []
    for row in rows:
        cells = [
            html.unescape(re.sub(r"<[^>]+>", "", cell)).strip()
            for cell in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S)
        ]
        if len(cells) >= 19 and re.match(r"^20\d\d/\d{1,2}/\d{1,2}$", cells[17]):
            parsed.append({"star": cells[1], "name": _normalize(cells[3]), "date": cells[17], "source": cells[18]})
    return parsed


def _match_units(units: list[dict], wiki_rows: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    by_name: dict[str, list[dict[str, str]]] = {}
    for row in wiki_rows:
        by_name.setdefault(row["name"], []).append(row)

    result: dict[str, dict[str, str]] = {}
    misses: list[str] = []
    for unit in units:
        character_name = _normalize(str(unit.get("characterName") or ""))
        unit_name = _normalize(str(unit.get("unitName") or ""))
        candidates: list[dict[str, str]] = []
        for probe in (unit_name + character_name, character_name, unit_name + re.sub(r"《[^》]*》", "", character_name)):
            candidates.extend(by_name.get(probe, []))
        if not candidates:
            misses.append(f"{unit['unitId']} {unit_name} {character_name}")
            continue
        pick = next((row for row in candidates if row["star"] == str(unit.get("rarity"))), candidates[0])
        result[str(unit["unitId"])] = pick
    if misses:
        raise SystemExit("这些单位没对上 Wiki 行，请人工核对后补映射：\n" + "\n".join(misses))
    used = [f"{row['name']}@{row['date']}" for row in result.values()]
    duplicated = {name for name in used if used.count(name) > 1}
    if duplicated:
        raise SystemExit("多个单位对到了同一 Wiki 行：" + "、".join(sorted(duplicated)))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library-root", default="data/library-root", help="资源库根目录（读 derived/tskx/book.json）")
    args = parser.parse_args()

    book_path = Path(args.library_root) / "derived" / "tskx" / "book.json"
    book = json.loads(book_path.read_text(encoding="utf-8"))
    units = book["units"]
    print(f"book.json: {len(units)} 个单位")

    wiki_rows = _fetch_rows(WIKI_URL)
    print(f"Wiki 行: {len(wiki_rows)} 条（{_normalize(wiki_rows[0]['name'])} 等）")
    matched = _match_units(units, wiki_rows)
    print(f"对上: {len(matched)}/{len(units)}")

    payload = {
        "source": WIKI_URL,
        "fetchedAt": date.today().isoformat(),
        "units": {
            unit_id: {
                "date": row["date"].replace("/", "-"),
                "source": row["source"],
                "wikiName": row["name"],
            }
            for unit_id, row in sorted(matched.items())
        },
    }
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已写出 {OUT_PATH}（{len(payload['units'])} 条，抓取日 {payload['fetchedAt']}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
