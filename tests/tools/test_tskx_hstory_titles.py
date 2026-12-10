"""第♥話副标题工具：Wiki 解析、官方 adv_name 合并与文档形状。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.tskx_hstory_titles import (
    apply_official,
    build,
    build_document,
    build_titles,
    main,
    official_source,
    parse_official_love_data,
    parse_official_story_list,
    parse_rows,
    r18_chapters,
    split_name,
)

HTML = """
<table>
<tr><th>画像</th><th>名前</th><th>サブタイ</th><th>体位</th><th>内容</th></tr>
<tr><td><img src="x"></td><td>［ナギサフォーム］アポロ</td><td>渚の<br>羞恥心</td><td>正常位</td><td>場所：海</td></tr>
<tr><td></td><td>［サマーエクラエル］聖沙</td><td>聖沙とリゾートラブラブ寝側位</td><td>側位</td><td>内容</td></tr>
<tr><td></td><td>短い行</td></tr>
<tr><td></td><td>名前だけ</td><td></td><td></td><td></td></tr>
</table>
"""

UNITS = [
    {"unitId": 1004004, "unitName": "ナギサフォーム", "characterName": "アポロ"},
    {"unitId": 1067002, "unitName": "サマーエクラエル", "characterName": "聖沙"},
]

OFFICIAL = {
    "code": 1000,
    "result": {
        "love_lv_list": [
            {
                "love_lv": 0,
                "unlock_adv_list": [{"adv_id": 100400401, "adv_name": "海で遊ぶぞ！"}],
            },
            {
                "love_lv": 7,
                "unlock_adv_list": [{"adv_id": 100400405, "adv_name": "渚の羞恥心"}],
            },
            {
                "love_lv": 7,
                "unlock_adv_list": [{"adv_id": 100400406, "adv_name": ""}],
            },
        ]
    },
}

STORY_LIST = {
    "code": 1000,
    "result": {
        "unit_list": [
            {
                "unit_id": 1004004,
                "character_name": "アポロ",
                "scenario_list": [
                    {
                        "adv_id": 100400401,
                        "scenario_no": "第1話",
                        "scenario_name": "海で遊ぶぞ！",
                        "is_r": 0,
                    },
                    {
                        "adv_id": 100400405,
                        "scenario_no": "第♥話",
                        "scenario_name": "渚の羞恥心",
                        "is_r": 1,
                    },
                ],
            },
            {
                "unit_id": 1067002,
                "scenario_list": [
                    {
                        "adv_id": 106700205,
                        "scenario_no": "第♥話",
                        "scenario_name": "聖沙とリゾートラブラブ寝側位",
                        "is_r": True,
                    }
                ],
            },
        ]
    },
}


def test_parse_rows_reads_name_and_subtitle():
    """只取「名前」「サブタイ」两列，短行跳过，``<br>`` 转空格。"""
    rows = parse_rows(HTML)
    assert rows == [
        ("［ナギサフォーム］アポロ", "渚の 羞恥心"),
        ("［サマーエクラエル］聖沙", "聖沙とリゾートラブラブ寝側位"),
    ]


def test_split_name_keeps_parenthesized_character_suffix():
    """``(大人)`` 属于角色名，不能当成形态的一部分丢掉。"""
    assert split_name("［ナギサフォーム］アポロ") == ("ナギサフォーム", "アポロ")
    assert split_name("［グロウンヒーロー］アポロ(大人)") == ("グロウンヒーロー", "アポロ(大人)")
    assert split_name("アポロ") is None
    assert split_name("") is None


def test_build_titles_maps_units_and_reports_missing():
    """按 unitName + characterName 对齐；库里没有的章节单独报出来。"""
    titles, missing = build_titles(parse_rows(HTML), UNITS, ["1004004", "1067002", "103402"])
    assert set(titles) == {"1004004", "1067002"}
    assert titles["1004004"]["subtitle"] == "渚の 羞恥心"
    assert titles["1004004"]["source"] == "wiki"
    assert missing == ["103402"]


def test_build_titles_rejects_conflicting_duplicate():
    """同一单位在 Wiki 上有两个不同标题时报错，不静默挑一条。"""
    rows = [
        ("［ナギサフォーム］アポロ", "标题一"),
        ("［ナギサフォーム］アポロ", "标题二"),
    ]
    with pytest.raises(ValueError, match="两个不同副标题"):
        build_titles(rows, UNITS, ["1004004"])


def test_parse_official_love_data_takes_only_lv7():
    """官方只取親愛度 Lv7 的 adv_name，空标题忽略。"""
    official = parse_official_love_data(OFFICIAL)
    assert official == {"1004004": {"subtitle": "渚の羞恥心", "advId": 100400405}}


def test_parse_official_love_data_rejects_conflicting_duplicate():
    """同一单位出现两个不同官方标题时直接报错。"""
    document = {
        "result": {
            "love_lv_list": [
                {"love_lv": 7, "unlock_adv_list": [{"adv_id": 100400405, "adv_name": "甲"}]},
                {"love_lv": 7, "unlock_adv_list": [{"adv_id": 100400405, "adv_name": "乙"}]},
            ]
        }
    }
    with pytest.raises(ValueError, match="两个不同标题"):
        parse_official_love_data(document)


def test_apply_official_overrides_wiki_and_marks_source():
    """官方数据覆盖 Wiki 标题，条目来源改为 ``official-api``。"""
    titles = {
        "1004004": {
            "subtitle": "旧标题",
            "unit": "ナギサフォーム",
            "character": "アポロ",
            "source": "wiki",
        }
    }
    merged, covered = apply_official(
        titles,
        {"1004004": {"subtitle": "渚の羞恥心", "advId": 100400405}},
        UNITS,
    )
    assert covered == ["1004004"]
    assert merged["1004004"]["subtitle"] == "渚の羞恥心"
    assert merged["1004004"]["source"] == "official-api"
    assert merged["1004004"]["advId"] == 100400405


def test_r18_chapters_deduplicates_and_sorts():
    """同一章节多集 R18 时只留一条，按字典序。"""
    story = {
        "episodes": [
            {"chapterAsset": "1067002", "r18": True},
            {"chapterAsset": "1004004", "r18": True},
            {"chapterAsset": "1004004", "r18": True},
            {"chapterAsset": "1001001", "r18": False},
            {"chapterAsset": "", "r18": True},
        ]
    }
    assert r18_chapters(story) == ["1004004", "1067002"]


def _write_derived(derived: Path, chapters: list[str]) -> None:
    """在给定派生目录里造 book.json 与 story.json。"""
    derived.mkdir(parents=True, exist_ok=True)
    (derived / "book.json").write_text(
        json.dumps({"schema": 1, "units": UNITS}, ensure_ascii=False), encoding="utf-8"
    )
    (derived / "story.json").write_text(
        json.dumps(
            {
                "schema": 1,
                "episodes": [{"chapterAsset": chapter, "r18": True} for chapter in chapters],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def _write_manifest(root: Path, *, path: str) -> None:
    """写一份最小清单，把 tskx 指向给定游戏目录。"""
    manifest = {
        "schema": 1,
        "tool_version": "0.0.1",
        "generated_at": "2026-11-13T00:00:00Z",
        "games": [
            {
                "id": "tskx",
                "generation": "g0001",
                "path": path,
                "source_asset_version": "test",
                "entry_count": 1,
                "complete": True,
                "index": f"{path}/index/g0001.json",
            }
        ],
    }
    (root / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )


def _write_library(root: Path) -> None:
    """造旧布局最小库：派生表在 ``derived/tskx``，没有清单。"""
    _write_derived(root / "derived" / "tskx", ["1004004", "1067002", "103402"])


def _write_flat_library(root: Path, chapters: list[str]) -> None:
    """造当前布局最小库：派生表在 ``<game>/derived``，清单指向 ``tskx``。"""
    _write_derived(root / "tskx" / "derived", chapters)
    _write_manifest(root, path="tskx")


def test_build_merges_official_and_wiki(tmp_path: Path):
    """官方条目优先，Wiki 条目保留；未覆盖的章节仍算缺口。"""
    _write_library(tmp_path)
    source = {"kind": "wiki", "page": "Hストーリー一覧"}
    document, missing = build(
        tmp_path,
        HTML,
        source,
        official_documents=[OFFICIAL],
        official_files=[Path("LoveLevelData__1.json")],
    )
    assert document["titles"]["1004004"]["source"] == "official-api"
    assert document["titles"]["1004004"]["subtitle"] == "渚の羞恥心"
    assert document["titles"]["1067002"]["source"] == "wiki"
    assert [item["kind"] for item in document["sources"]] == ["wiki", "official-api"]
    assert missing == ["103402"]


def test_build_official_only_has_no_wiki_source(tmp_path: Path):
    """只给官方数据时，主来源就是官方接口。"""
    _write_library(tmp_path)
    document, missing = build(
        tmp_path,
        "",
        official_source([Path("LoveLevelData__1.json")]),
        official_documents=[OFFICIAL],
        official_files=[Path("LoveLevelData__1.json")],
    )
    assert document["source"]["kind"] == "official-api"
    assert document["sources"] == [document["source"]]
    assert document["titles"]["1004004"]["source"] == "official-api"
    assert "1067002" in missing


def test_build_reads_flat_layout_through_manifest(tmp_path: Path):
    """当前布局把派生表放在 <game>/derived/，按清单能找到。"""
    _write_flat_library(tmp_path, ["1004004", "1067002", "103402"])
    source = {"kind": "wiki", "page": "Hストーリー一覧"}
    document, missing = build(tmp_path, HTML, source)
    assert set(document["titles"]) == {"1004004", "1067002"}
    assert missing == ["103402"]


def test_build_prefers_active_tree_over_legacy_derived(tmp_path: Path):
    """两种布局并存时，以清单指向的游戏目录为准，不读旧派生目录。"""
    _write_flat_library(tmp_path, ["1004004"])
    _write_derived(tmp_path / "derived" / "tskx", ["1067002"])
    document, missing = build(tmp_path, HTML, {"kind": "wiki"})
    assert set(document["titles"]) == {"1004004"}
    assert missing == []


def test_build_reports_missing_derived_file(tmp_path: Path):
    """两种布局都没有派生表时，报出缺的是哪个文件。"""
    with pytest.raises(FileNotFoundError, match="book.json"):
        build(tmp_path, HTML, {"kind": "wiki"})


def test_parse_official_story_list_takes_only_r18() -> None:
    """剧情一览只取 is_r=1 的那一话，非 R18 与布尔 true 都按同一口径处理。"""
    official = parse_official_story_list(STORY_LIST)
    assert official == {
        "1004004": {"subtitle": "渚の羞恥心", "advId": 100400405},
        "1067002": {"subtitle": "聖沙とリゾートラブラブ寝側位", "advId": 106700205},
    }


def test_parse_official_story_list_ignores_malformed_rows() -> None:
    """缺 adv_id、空标题、非字典行都跳过，不抛异常。"""
    document = {
        "result": {
            "unit_list": [
                {
                    "scenario_list": [
                        {"scenario_name": "无 id", "is_r": 1},
                        {"adv_id": 100400405, "scenario_name": "   ", "is_r": 1},
                        "not-a-dict",
                        {"adv_id": 100400405, "scenario_name": "标题", "is_r": 0},
                    ]
                }
            ]
        }
    }
    assert parse_official_story_list(document) == {}


def test_parse_official_story_list_ignores_container_name() -> None:
    """剧情行挂在哪个键下都能认出来：探针落盘的实体外层字段名不稳定。"""
    document = {
        "chapter_list": [
            {"chapters": [{"scenario_list": [{"adv_id": 100400405, "scenario_name": "渚の羞恥心", "is_r": 1}]}]}
        ]
    }
    assert parse_official_story_list(document) == {
        "1004004": {"subtitle": "渚の羞恥心", "advId": 100400405}
    }


def test_parse_official_story_list_rejects_conflicting_duplicate() -> None:
    """同一单位两个不同 R18 标题时报错。"""
    document = {
        "result": {
            "unit_list": [
                {"scenario_list": [{"adv_id": 100400405, "scenario_name": "甲", "is_r": 1}]},
                {"scenario_list": [{"adv_id": 100400405, "scenario_name": "乙", "is_r": 1}]},
            ]
        }
    }
    with pytest.raises(ValueError, match="两个不同标题"):
        parse_official_story_list(document)


def test_build_accepts_story_list_shape(tmp_path: Path) -> None:
    """剧情一览形状的官方响应也能覆盖 Wiki 条目。"""
    _write_library(tmp_path)
    source = {"kind": "wiki", "page": "Hストーリー一覧"}
    document, missing = build(
        tmp_path,
        HTML,
        source,
        official_documents=[STORY_LIST],
        official_files=[Path("tap_UnitStoryChapterEntity_latest.json")],
    )
    assert document["titles"]["1004004"]["source"] == "official-api"
    assert document["titles"]["1004004"]["subtitle"] == "渚の羞恥心"
    assert document["titles"]["1004004"]["advId"] == 100400405
    assert missing == ["103402"]


def test_build_document_shape():
    """文档带 schema、game、来源与标题。"""
    document = build_document({"1004004": {"subtitle": "x"}}, {"kind": "wiki"})
    assert document["schema"] == 1
    assert document["game"] == "tskx"
    assert document["source"] == {"kind": "wiki"}
    assert document["titles"] == {"1004004": {"subtitle": "x"}}


def test_main_writes_official_only_document(tmp_path: Path):
    """命令行只给官方响应也能产出覆盖表。"""
    _write_library(tmp_path)
    official_path = tmp_path / "LoveLevelData__1.json"
    official_path.write_text(json.dumps(OFFICIAL, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "overrides" / "story-titles.json"
    assert main([
        "--official-json",
        str(official_path),
        "--library-root",
        str(tmp_path),
        "--out",
        str(out),
    ]) == 0
    document = json.loads(out.read_text(encoding="utf-8"))
    assert document["source"]["kind"] == "official-api"
    assert document["titles"]["1004004"]["subtitle"] == "渚の羞恥心"
    assert document["titles"]["1004004"]["source"] == "official-api"


@pytest.mark.parametrize("layout", ["flat", "legacy"])
def test_main_default_out_follows_active_game_root(tmp_path: Path, layout: str):
    """默认覆盖表落在当前游戏目录；旧代际布局也写到观看层能读到的位置。"""
    if layout == "flat":
        _write_flat_library(tmp_path, ["1004004"])
        expected = tmp_path / "tskx" / "overrides" / "story-titles.json"
    else:
        game_root = tmp_path / "generations" / "tskx" / "g0001"
        _write_derived(game_root / "derived", ["1004004"])
        _write_manifest(tmp_path, path="generations/tskx/g0001")
        expected = game_root / "overrides" / "story-titles.json"
    official_path = tmp_path / "LoveLevelData__1.json"
    official_path.write_text(json.dumps(OFFICIAL, ensure_ascii=False), encoding="utf-8")
    assert main([
        "--official-json",
        str(official_path),
        "--library-root",
        str(tmp_path),
    ]) == 0
    document = json.loads(expected.read_text(encoding="utf-8"))
    assert document["titles"]["1004004"]["source"] == "official-api"
