"""官方 ADV 名表:FileName 解析、行抽取、文档形状与库内齐全度。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.tskx_chara_table import (
    _active_index,
    _index_targets,
    build_document,
    parse_chapter_rows,
    parse_target,
)


def _row(strings, *, comment=False):
    """造一条 settingList 行。"""
    return {"strings": strings, "isCommentOut": 1 if comment else 0}


def _row_for(name: str, file_name: str, *, sheet_type: str = "Spine"):
    """造一条完整的角色行，列顺序按官方表。"""
    strings = [""] * 23
    strings[1] = name
    strings[2] = name
    strings[10] = file_name
    strings[12] = sheet_type
    return _row(strings)


TARGET = "Characters/ch_1107003/ch_1107003_m1_SkeletonData.asset"


def test_parse_target_reads_unit_and_variant():
    """官方路径里的单位号与变体号都能取出来。"""
    assert parse_target(TARGET) == ("1107003", "m1")
    assert parse_target("Characters/ch_1001001/ch_1001001_m0_SkeletonData.asset") == ("1001001", "m0")
    for bad in ("", "Characters/ch_1001001/ch_1001001_m0.skel.bytes", "Characters/ch_1/a_SkeletonData.asset", None):
        assert parse_target(bad) is None


def test_parse_chapter_rows_skips_header_comments_and_non_spine():
    """表头、注释、短行与 Scene 行都跳过，只留 Spine 角色。"""
    rows = [
        _row(["", "CharacterName", "NameText", "Pattern", "X", "Y", "Z", "Pivot", "Scale", "Conditional", "FileName", "SubFileName", "FileType"]),
        _row_for("ロロット-水着", TARGET),
        _row_for("背景", "Backgrounds/bg_001", sheet_type="Scene"),
        _row_for("", TARGET),
        {"strings": ["", "半行"], "isCommentOut": 0},
        _row(["", "注释角色", "", "", "", "", "", "", "", "", TARGET, "", "Spine"], comment=True),
    ]
    characters, skipped = parse_chapter_rows(rows)
    assert characters == [{"name": "ロロット-水着", "unit": "1107003", "variant": "m1"}]
    assert skipped["header-or-empty"] >= 2
    assert skipped["short-row"] == 1
    assert skipped["not-spine"] == 1
    assert skipped["comment-or-invalid"] == 1


def test_parse_chapter_rows_sorts_and_deduplicates():
    """同名重复行只留一条；结果按名字排序。"""
    rows = [
        _row_for("ナナカ-水着", "Characters/ch_1106002/ch_1106002_m1_SkeletonData.asset"),
        _row_for("アルモタヘル（幼少）-水着", "Characters/ch_1086002/ch_1086002_m1_SkeletonData.asset"),
        _row_for("ナナカ-水着", "Characters/ch_1106002/ch_1106002_m1_SkeletonData.asset"),
    ]
    characters, _ = parse_chapter_rows(rows)
    assert [row["name"] for row in characters] == ["アルモタヘル（幼少）-水着", "ナナカ-水着"]


def test_parse_chapter_rows_rejects_conflicting_duplicate():
    """同名行指向不同骨架时直接报错，不静默挑一条。"""
    rows = [
        _row_for("ロロット-水着", TARGET),
        _row_for("ロロット-水着", "Characters/ch_1107001/ch_1107001_m0_SkeletonData.asset"),
    ]
    with pytest.raises(ValueError, match="同名角色指向不同骨架"):
        parse_chapter_rows(rows)


def test_parse_chapter_rows_handles_empty_and_non_list_rows():
    """空输入与非法行不抛错，全部计入跳过。"""
    characters, skipped = parse_chapter_rows([])
    assert characters == []
    assert sum(skipped.values()) == 0
    characters, skipped = parse_chapter_rows([None, "x", {}, {"strings": None}])
    assert characters == []
    assert skipped["comment-or-invalid"] == 2
    assert skipped["short-row"] == 2
    assert skipped["header-or-empty"] == 0


def test_build_document_records_source_and_count():
    """文档只保留名字、单位号、变体号，并记录来源。"""
    source = {"asset": "Assets/Adventure/Master.chapter.asset", "bundle": "x.bundle", "sha256": "a" * 64, "sheet": "settingList[0]"}
    characters = [{"name": "ロロット-水着", "unit": "1107003", "variant": "m1"}]
    doc = build_document(characters, source)
    assert doc["schema"] == 1
    assert doc["game"] == "tskx"
    assert doc["source"] == source
    assert doc["count"] == 1
    assert doc["characters"] == characters
    assert json.loads(json.dumps(doc))["characters"][0]["unit"] == "1107003"


def test_index_targets_requires_complete_skeleton_parts(tmp_path: Path):
    """三件套齐全才算可解析;atlas 起错名的不算。"""
    base = "Assets/AssetBundles/Characters/HighQuality/general"

    def entry(key):
        return {"key": key}

    index = {"entries": [
        entry(f"{base}/ch_1107003/ch_1107003_m1.skel.bytes"),
        entry(f"{base}/ch_1107003/ch_1107003_m1.atlas.txt"),
        entry(f"{base}/ch_1107003/ch_1107003_m1.png"),
        entry(f"{base}/ch_1014004/ch_1014004_m0.skel.bytes"),
        entry(f"{base}/ch_1014004/ch_1014004_m0.png"),
        entry(f"{base}/ch_1014004/ch_1014001_m0.atlas.txt"),
    ]}
    assert _index_targets(index) == {("1107003", "m1")}


def test_active_index_uses_manifest_generation(tmp_path: Path):
    """活动代际取 manifest 里 tskx 的 generation。"""
    (tmp_path / "manifest.json").write_text(json.dumps({
        "games": [{"id": "dotabyss", "generation": "g1"}, {"id": "tskx", "generation": "g0062"}],
    }), encoding="utf-8")
    index_path, game = _active_index(tmp_path)
    assert index_path == tmp_path / "tskx" / "index" / "g0062.json"
    assert game["generation"] == "g0062"
    with pytest.raises(ValueError, match="没有激活的 TSKX"):
        (tmp_path / "manifest.json").write_text(json.dumps({"games": []}), encoding="utf-8")
        _active_index(tmp_path)
