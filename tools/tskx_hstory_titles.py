"""整理第♥話副标题，官方接口优先、攻略 Wiki 兜底。

角色剧情的第♥話在剧本里没有 Title 卡：标题卡里没有带 ``♥`` 的条目，所以
``<game>/derived/story.json`` 里这一集的 ``title`` 是空串。标题只在官方
接口里，游戏内的「親愛度ボーナス一覧」与「キャラクターストーリー」读的就是它：

- ``/api/unit/loveLvStrengthenData`` → ``love_lv_list[love_lv=7].unlock_adv_list[].adv_name``
- ``/api/story/charaList``（``/api/story/unitList`` 同形）→ ``scenario_list[is_r=1].scenario_name``

本工具支持两种输入：

- ``--official-json``：官方接口响应（可重复，上面两种形状都接受）。有官方数据的
  单位一律以官方字段为准，条目上的 ``source`` 记为 ``official-api``；
- ``--html``：本地保存的攻略 Wiki「Hストーリー一覧」页面。Wiki 的
  「サブタイ」列是同一字段的抄录，抽出来后按单位名对齐
  ``<game>/derived/book.json``，条目 ``source`` 记为 ``wiki``。

输出落到当前游戏目录的 ``overrides/story-titles.json``（有清单时跟随清单指向的
活树或旧代际目录）。viewer 的 ``loadTskxStoryTitles`` 读这份文件；没有文件时界面
照旧只显示话数。只写能对上的标题，不猜：缺单位、空标题都跳过并打印。

@module tools/tskx-hstory-titles
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import re
import sys
from pathlib import Path
from typing import Any

# 直接以脚本方式运行时 ``sys.path[0]`` 是 ``tools/``，补上发布根才能导入 core。
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import MAIN_ROOT as _MAIN_ROOT  # noqa: E402,F401

from core.library.layout import active_game_root, derived_file_path  # noqa: E402

SCHEMA = 1
GAME = "tskx"
LOVE_STORY_LV = 7
OFFICIAL_API = "/api/unit/loveLvStrengthenData"
OFFICIAL_FIELD = "love_lv_list[love_lv=7].unlock_adv_list[].adv_name"
DEFAULT_PAGE = "https://twinklestarknights.wikiru.jp/?H%E3%82%B9%E3%83%88%E3%83%BC%E3%83%AA%E3%83%BC%E4%B8%80%E8%A6%A7"
DEFAULT_PAGE_NAME = "Hストーリー一覧"
NAME_RE = re.compile(r"^［(?P<form>.+?)］(?P<character>.+)$")
TAG_RE = re.compile(r"<[^>]+>")


def read_json(path: Path) -> Any:
    """读 UTF-8 JSON。

    Args:
        path: 文件路径。

    Returns:
        解析后的文档。
    """
    return json.loads(path.read_text(encoding="utf-8"))


def derived_path(library_root: Path, name: str) -> Path:
    """按当前库布局定位派生文件，兼容旧版 ``derived/<game>/`` 目录。

    Args:
        library_root: 资源库根。
        name: 相对游戏派生目录的文件名，例如 ``book.json``。

    Returns:
        Path: 命中的文件。

    Raises:
        FileNotFoundError: 活树与旧路径都没有该文件。
    """
    path = derived_file_path(library_root, GAME, name)
    if not path.is_file():
        raise FileNotFoundError(
            f"{name} 不存在: {path};"
            f"先跑采集或派生工具生成 <库根>/{GAME}/derived/{name}"
        )
    return path


def default_overrides_path(library_root: Path) -> Path:
    """返回当前游戏目录下的覆盖表路径。

    有清单时跟随清单指向的游戏目录（活树或旧代际），没有清单时退回
    ``<库根>/<game>/overrides/``，与观看层 ``/lib/<game>/overrides/`` 的解析
    口径一致。

    Args:
        library_root: 资源库根。

    Returns:
        Path: ``overrides/story-titles.json`` 的默认落点。
    """
    try:
        game_root = active_game_root(library_root, GAME)
    except FileNotFoundError:
        game_root = library_root / GAME
    return game_root / "overrides" / "story-titles.json"


def cell_text(markup: str) -> str:
    """把单元格 HTML 还原成纯文本。

    Args:
        markup: ``<td>`` 内部 HTML。

    Returns:
        去掉标签、换行转空格并反转义实体后的文本。
    """
    value = re.sub(r"<br\b[^>]*>", " ", markup)
    return html_lib.unescape(TAG_RE.sub("", value)).strip()


def parse_rows(page_html: str) -> list[tuple[str, str]]:
    """从 Wiki 页面抽出「单位名 → サブタイ」。

    表格列顺序是「画像 / 名前 / サブタイ / 体位 / 内容」，只取第 2、3 列。
    表头行与不满 4 格的残缺行跳过。

    Args:
        page_html: 页面 HTML。

    Returns:
        ``(［形态］角色, 副标题)`` 列表，保持页面顺序。
    """
    rows: list[tuple[str, str]] = []
    for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", page_html, re.S | re.I):
        cells = [cell_text(cell) for cell in re.findall(r"<td\b[^>]*>(.*?)</td>", tr, re.S | re.I)]
        if len(cells) < 4:
            continue
        name, subtitle = cells[1], cells[2]
        if not name.startswith("［"):
            continue
        rows.append((name, subtitle))
    return rows


def split_name(name: str) -> tuple[str, str] | None:
    """拆分 ``［形态］角色``。

    ``(大人)`` 之类的后缀属于角色名的一部分：库里 ``アポロ(大人)`` 就是独立角色，
    去掉后缀反而匹配不到。

    Args:
        name: 表格「名前」列。

    Returns:
        ``(形态, 角色)``；不是这种格式时返回 ``None``。
    """
    match = NAME_RE.match(name.strip())
    if not match:
        return None
    return match.group("form").strip(), match.group("character").strip()


def r18_chapters(story: dict[str, Any]) -> list[str]:
    """列出带第♥話的章节资源名。

    Args:
        story: ``<game>/derived/story.json``。

    Returns:
        去重后的 ``chapterAsset``，按字典序。
    """
    assets = {
        str(episode.get("chapterAsset") or "")
        for episode in story.get("episodes") or []
        if episode.get("r18") is True
    }
    assets.discard("")
    return sorted(assets)


def build_titles(
    rows: list[tuple[str, str]],
    units: dict[str, Any],
    chapters: list[str],
) -> tuple[dict[str, dict[str, str]], list[str]]:
    """按单位名把副标题对到章节资源名。

    Args:
        rows: :func:`parse_rows` 的结果。
        units: ``book.json`` 的 ``units``。
        chapters: :func:`r18_chapters` 的结果。

    Returns:
        ``(标题表, 未匹配章节)``；标题表键是章节资源名。
    """
    by_key: dict[tuple[str, str], str] = {}
    for name, subtitle in rows:
        parts = split_name(name)
        if not parts or not subtitle:
            continue
        key = parts
        if key in by_key and by_key[key] != subtitle:
            raise ValueError(f"Wiki 同一单位出现两个不同副标题: {name}")
        by_key[key] = subtitle

    by_chapter = {str(unit.get("unitId")): unit for unit in units}
    titles: dict[str, dict[str, str]] = {}
    missing: list[str] = []
    for chapter in chapters:
        unit = by_chapter.get(chapter)
        if unit is None:
            missing.append(chapter)
            continue
        key = (str(unit.get("unitName") or "").strip(), str(unit.get("characterName") or "").strip())
        subtitle = by_key.get(key)
        if not subtitle:
            missing.append(chapter)
            continue
        titles[chapter] = {
            "subtitle": subtitle,
            "unit": key[0],
            "character": key[1],
            "source": "wiki",
        }
    return titles, missing


def parse_official_love_data(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """从官方 ``LoveLevelData`` 响应里取第♥話标题。

    只看 ``love_lv == 7`` 那一档：它是角色剧情的第♥話，官方字段是
    ``unlock_adv_list[].adv_name``。单位号从 ``adv_id`` 反推（``adv_id // 100``），
    与 ``book.json`` 的 ``unitId`` 同一口径。

    同一单位出现两个不同标题时直接报错：官方响应自相矛盾，不能静默挑一条。

    Args:
        document: 官方接口响应（已解析的 JSON）。

    Returns:
        ``{单位号: {"subtitle": 标题, "advId": 剧情 id}}``。
    """
    found: dict[str, dict[str, Any]] = {}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            rows = node.get("love_lv_list")
            if isinstance(rows, list):
                for row in rows:
                    if not isinstance(row, dict) or row.get("love_lv") != LOVE_STORY_LV:
                        continue
                    for adv in row.get("unlock_adv_list") or []:
                        if not isinstance(adv, dict):
                            continue
                        adv_id = adv.get("adv_id")
                        name = str(adv.get("adv_name") or "").strip()
                        if not isinstance(adv_id, int) or not name:
                            continue
                        unit_id = str(adv_id // 100)
                        previous = found.get(unit_id)
                        if previous and previous["subtitle"] != name:
                            raise ValueError(f"官方响应里单位 {unit_id} 出现两个不同标题")
                        found[unit_id] = {"subtitle": name, "advId": adv_id}
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(document)
    return found


def parse_official_story_list(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """从官方角色剧情一览响应里取 R18 剧集标题。

    ``/api/story/charaList`` 与 ``/api/story/unitList`` 的每条剧情都带
    ``is_r``、``scenario_no``、``scenario_name``；``is_r == 1`` 就是 R18 那一话，
    ``scenario_name`` 即官方标题。单位号同样从 ``adv_id`` 反推。

    这一路是给游戏内探针用的：探针截到的是剧情一览实体，不是亲爱度实体，
    外层容器字段名随版本变化，所以按「节点自身带 is_r 与 scenario_name」识别，
    不依赖 ``scenario_list`` 这个键名。

    Args:
        document: 官方响应（已解析的 JSON）。

    Returns:
        ``{单位号: {"subtitle": 标题, "advId": 剧情 id}}``。
    """
    found: dict[str, dict[str, Any]] = {}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if str(node.get("is_r", 0)) in ("1", "True") and node.get("scenario_name"):
                adv_id = node.get("adv_id")
                name = str(node["scenario_name"]).strip()
                if isinstance(adv_id, int) and name:
                    unit_id = str(adv_id // 100)
                    previous = found.get(unit_id)
                    if previous and previous["subtitle"] != name:
                        raise ValueError(f"官方剧情一览里单位 {unit_id} 出现两个不同标题")
                    found[unit_id] = {"subtitle": name, "advId": adv_id}
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(document)
    return found


def apply_official(
    titles: dict[str, dict[str, str]],
    official: dict[str, dict[str, Any]],
    units: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """用官方标题覆盖 Wiki 结果。

    Args:
        titles: :func:`build_titles` 的结果。
        official: :func:`parse_official_love_data` 的结果。
        units: ``book.json`` 的 ``units``。

    Returns:
        ``(合并后的标题表, 已由官方覆盖的章节号)``。
    """
    by_chapter = {str(unit.get("unitId")): unit for unit in units}
    merged: dict[str, dict[str, Any]] = {key: dict(value) for key, value in titles.items()}
    covered: list[str] = []
    for unit_id, row in sorted(official.items()):
        unit = by_chapter.get(unit_id)
        if unit is None:
            continue
        entry = merged.setdefault(
            unit_id,
            {
                "unit": str(unit.get("unitName") or "").strip(),
                "character": str(unit.get("characterName") or "").strip(),
            },
        )
        entry["subtitle"] = row["subtitle"]
        entry["source"] = "official-api"
        entry["advId"] = row["advId"]
        covered.append(unit_id)
    return merged, covered


def official_source(files: list[Path]) -> dict[str, Any]:
    """官方来源描述（只记文件名，不写本机绝对路径）。

    Args:
        files: 传入的官方响应文件。

    Returns:
        来源字典。
    """
    return {
        "kind": "official-api",
        "api": OFFICIAL_API,
        "field": OFFICIAL_FIELD,
        "files": [path.name for path in files],
    }


def build_document(
    titles: dict[str, dict[str, Any]],
    source: dict[str, Any],
    official: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """组装写入资源库的文档。

    Args:
        titles: 标题表。
        source: 主要来源（Wiki 或官方）。
        official: 官方来源描述；没有官方输入时为 ``None``。

    Returns:
        带 schema、来源列表与标题的文档。
    """
    sources = [source]
    if official is not None:
        sources.append(official)
    return {"schema": SCHEMA, "game": GAME, "source": source, "sources": sources, "titles": titles}


def build(
    library_root: Path,
    page_html: str,
    source: dict[str, Any],
    *,
    official_documents: list[dict[str, Any]] | None = None,
    official_files: list[Path] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """读库内派生表，合并官方标题与 Wiki 副标题。

    Args:
        library_root: 资源库根。
        page_html: Wiki 页面 HTML；只给官方数据时传空串。
        source: 主要来源信息。
        official_documents: 官方响应列表；``LoveLevelData`` 与角色剧情一览两种形状都接受。
        official_files: 对应的输入文件，用于记录来源。

    Returns:
        ``(文档, 未匹配章节)``。
    """
    book = read_json(derived_path(library_root, "book.json"))
    story = read_json(derived_path(library_root, "story.json"))
    units = book.get("units") or []
    chapters = r18_chapters(story)
    titles, _ = build_titles(parse_rows(page_html), units, chapters)
    official_titles: dict[str, dict[str, Any]] = {}
    for document in official_documents or []:
        for parser in (parse_official_love_data, parse_official_story_list):
            for unit_id, row in parser(document).items():
                previous = official_titles.get(unit_id)
                if previous and previous["subtitle"] != row["subtitle"]:
                    raise ValueError(f"多份官方响应里单位 {unit_id} 标题不一致")
                official_titles[unit_id] = row
    if official_titles:
        titles, _ = apply_official(titles, official_titles, units)
    missing = [chapter for chapter in chapters if chapter not in titles]
    official_info = None
    if source.get("kind") != "official-api" and (official_titles or official_files):
        official_info = official_source(official_files or [])
    return build_document(titles, source, official_info), missing


def main(argv: list[str] | None = None) -> int:
    """命令行入口。

    Args:
        argv: 参数列表；省略时读 ``sys.argv``。

    Returns:
        进程退出码。
    """
    # 标题与提示里有「♥」等非 GBK 字符，控制台编码不固定时按 UTF-8 输出。
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="整理第♥話サブタイ：官方接口优先、Wiki 兜底")
    parser.add_argument("--html", type=Path, default=None, help="本地保存的 Hストーリー一覧 页面")
    parser.add_argument(
        "--official-json",
        type=Path,
        action="append",
        default=[],
        help="官方响应（loveLvStrengthenData 或 story/charaList），可重复",
    )
    parser.add_argument("--library-root", type=Path, default=Path("data/library-root"))
    parser.add_argument("--out", type=Path, default=None, help="缺省写到当前游戏目录的 overrides/story-titles.json")
    parser.add_argument("--page-url", default=DEFAULT_PAGE)
    parser.add_argument("--page-name", default=DEFAULT_PAGE_NAME)
    parser.add_argument("--last-modified", default="", help="页面最后修改日期，原样记进来源")
    args = parser.parse_args(argv)
    if args.html is None and not args.official_json:
        parser.error("--html 与 --official-json 至少给一个")

    page_html = args.html.read_text(encoding="utf-8", errors="replace") if args.html else ""
    if args.html is not None:
        source: dict[str, Any] = {
            "kind": "wiki",
            "page": args.page_name,
            "url": args.page_url,
            "column": "サブタイ",
        }
        if args.last_modified:
            source["lastModified"] = args.last_modified
    else:
        source = official_source(args.official_json)
    official_documents = [read_json(path) for path in args.official_json]
    document, missing = build(
        args.library_root,
        page_html,
        source,
        official_documents=official_documents,
        official_files=args.official_json,
    )
    out = args.out or default_overrides_path(args.library_root)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"第♥話 {len(document['titles'])} 条 → {out}")
    if missing:
        print(f"未匹配 {len(missing)} 条: {'、'.join(missing)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
