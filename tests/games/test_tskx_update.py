"""TSKX 更新清单:类别识别、X 层、增量下载与称号兜底。"""

import json

import pytest

from games.tskx.update import (
    BASIC_CATEGORIES,
    CATEGORY_ORDER,
    MANDATORY_CATEGORIES,
    apply_unit_titles,
    basic_keys,
    build_update_manifest,
    categorize_key,
    load_unit_titles,
    mandatory_keys,
    select_update_entries,
    validate_update_manifest,
)


def _entry(key, bundles=("b1.bundle",)):
    """构造一条官方下载清单条目。"""
    return {
        "key": key,
        "kind": "chara",
        "bundle_refs": [
            {"name": name, "url": f"https://example.invalid/{name}", "bytes": 0, "sha256": ""}
            for name in bundles
        ],
    }


def _library(key, digests):
    """构造一条库索引条目。"""
    return {
        "key": key,
        "source_bundles": [
            {"name": f"{digest}.bundle", "sha256": digest}
            for digest in digests
        ],
    }


def _unit_entries(unit_id, *, adult=True):
    """一个单位完整的八类资源;adult=False 时只给一般层。"""
    rows = [
        _entry(f"Assets/AssetBundles/Sprites/Chara/Thumb_003/chara_{unit_id}_2_1.png"),
        _entry(f"Assets/AssetBundles/Characters/HighQuality/general/ch_{unit_id}/ch_{unit_id}_b.png"),
        _entry(f"Assets/AssetBundles/Stills/st_{unit_id}/st_{unit_id}.png"),
        _entry(f"Assets/AssetBundles/Cutin/Characters/HighQuality/general/{unit_id}/bc_{unit_id}.png"),
        _entry(f"Assets/AssetBundles/GachaCharaAnim/HighQuality/general/tf_{unit_id}/tf_{unit_id}.png"),
        _entry(f"Assets/Adventure/ImportChara/{unit_id}.chapter.asset"),
        _entry(f"Assets/AssetBundles/Sound/Voice/ImportChara/{unit_id}/vo_{unit_id}.ogg"),
        _entry(f"Assets/AssetBundles/Sound/Voice/{unit_id}/vo_c{unit_id}.ogg"),
    ]
    if adult:
        rows.extend([
            _entry(f"Assets/AssetBundles/Sprites/Chara/Thumb_009/adult/chara_{unit_id}.png"),
            _entry(f"Assets/AssetBundles/Characters/HighQuality/adult/ch_{unit_id}/ch_{unit_id}_b.png"),
            _entry(f"Assets/AssetBundles/Cutin/Characters/HighQuality/adult/{unit_id}/bc_{unit_id}.png"),
            _entry(f"Assets/AssetBundles/GachaCharaAnim/HighQuality/adult/tf_{unit_id}/tf_{unit_id}.png"),
        ])
    return rows


def test_categorize_key_covers_all_categories():
    cases = {
        "Assets/AssetBundles/Sprites/Chara/Thumb_003/chara_1004007_2_1.png": ("1004007", "avatar", None, "general"),
        "Assets/AssetBundles/Characters/HighQuality/general/ch_1004007/ch_1004007_b.png": ("1004007", "portrait", "HighQuality", "general"),
        "Assets/AssetBundles/Stills/st_1004007/st_1004007.png": ("1004007", "still", None, "general"),
        "Assets/AssetBundles/Cutin/Characters/HighQuality/adult/1004007/bc_1004007.png": ("1004007", "cutin", "HighQuality", "adult"),
        "Assets/AssetBundles/GachaCharaAnim/HighQuality/general/tf_1004007/tf_1004007.png": ("1004007", "anim", "HighQuality", "general"),
        "Assets/Adventure/ImportChara/1004007.chapter.asset": ("1004007", "story", None, "general"),
        "Assets/AssetBundles/Sound/Voice/ImportChara/1004007/vo_c1004007_0001.ogg": ("1004007", "voice", None, "general"),
        "Assets/AssetBundles/Sound/Voice/1004007/vo_c1004007_0001.ogg": ("1004007", "bookVoice", None, "general"),
        "Assets/AssetBundles/CharactersSD/sd_1004007.png": ("1004007", "sd", None, "general"),
        "Assets/AssetBundles/Sisters/HighQuality/sd_1004007/sd_1004007_m1.png": ("1004007", "sd", "HighQuality", "general"),
        "Assets/AssetBundles/Sprites/Chara/Thumb_009/adult/chara_1004007.png": ("1004007", "avatar", None, "adult"),
    }
    for key, expected in cases.items():
        assert categorize_key(key) == expected, key


def test_categorize_key_rejects_non_character_assets():
    assert categorize_key("Assets/AssetBundles/Sprites/Shop/shop_001.png") is None
    assert categorize_key("Assets/AssetBundles/Sound/Voice/ImportChara/100400/vo.ogg") is None
    assert categorize_key("Assets/AssetBundles/Characters/HighQuality/general/ch_1900001/ch_1900001_b.png")[0] == "1900001"


def test_build_update_manifest_marks_new_unit_and_missing_title():
    entries = _unit_entries("1000002")
    book = {"units": [{"unitId": 1000001, "characterName": "既存", "unitName": "既存称号"}]}
    # 既有单位只给七类,缺静态立绘 → 警告而非错误。
    entries += [row for row in _unit_entries("1000001", adult=False) if "/Stills/" not in row["key"]]
    titles = {"units": {"1000002": {"title": "新称号", "characterName": "新角色"}}}

    manifest = build_update_manifest(entries, book=book, titles=titles, generated_at="2026-11-13T00:00:00+00:00")
    units = {unit["unitId"]: unit for unit in manifest["units"]}

    assert units[1000002]["new"] is True
    assert units[1000002]["unitName"] == "新称号"
    assert units[1000002]["unitNameSource"] == "unit-titles.json"
    assert units[1000002]["categories"]["portrait"]["x"] == {"present": True, "distinct": None}
    assert units[1000001]["new"] is False
    assert units[1000001]["categories"]["still"]["present"] is False
    assert manifest["summary"]["newUnits"] == [1000002]
    assert manifest["summary"]["missingTitles"] == []
    assert manifest["summary"]["categories"]["story"] == {
        "unitsWithResources": 2, "unitsRequired": 1, "unitsMissing": 0,
    }
    assert manifest["summary"]["categories"]["sd"] == {
        "unitsWithResources": 0, "unitsRequired": 0, "unitsMissing": 0,
    }
    assert manifest["errors"] == []
    assert [p["code"] for p in manifest["warnings"]] == ["missing_resources"]
    assert manifest["warnings"][0]["unitId"] == 1000001
    assert manifest["warnings"][0]["category"] == "still"


def test_build_update_manifest_reports_roster_only_units():
    # 名册有、官方下载清单没有的单位:不能因为号段不同被丢掉,
    # 也不能静默消失,要留在盘点里并给出 not_in_catalog 警告。
    manifest = build_update_manifest(
        _unit_entries("1000002"),
        book={"units": [
            {"unitId": 600102, "characterName": "名簿のみ", "unitName": "名簿称号"},
            {"unitId": 1000001, "characterName": "既存", "unitName": "既存称号"},
        ]},
        generated_at="2026-11-13T00:00:00+00:00",
    )
    units = {unit["unitId"]: unit for unit in manifest["units"]}

    assert units[600102]["new"] is False
    assert units[600102]["unitName"] == "名簿称号"
    assert manifest["summary"]["bookOnlyUnits"] == ["1000001", "600102"]
    roster_only = [
        problem for problem in manifest["warnings"]
        if problem["code"] == "not_in_catalog"
    ]
    assert [problem["unitId"] for problem in roster_only] == [1000001, 600102]
    assert manifest["errors"] == []


def test_missing_title_severity_depends_on_book_entry():
    # 官方新出现、图鉴还没收录:缺名是待补数据,登记为警告,不阻断更新。
    manifest = build_update_manifest(
        _unit_entries("1000002"),
        book={"units": []},
        generated_at="2026-11-13T00:00:00+00:00",
    )
    assert manifest["summary"]["missingTitles"] == [1000002]
    assert manifest["errors"] == []
    assert [p["code"] for p in manifest["warnings"]] == ["missing_title"]
    assert [p["code"] for p in validate_update_manifest(manifest)] == ["missing_title"]
    assert validate_update_manifest(manifest)[0]["severity"] == "warning"

    # 图鉴里已经有这个单位却没有名字,说明图鉴数据不完整,按错误处理。
    corrupt = build_update_manifest(
        _unit_entries("1000001"),
        book={"units": [{"unitId": 1000001, "characterName": "既存"}]},
        generated_at="2026-11-13T00:00:00+00:00",
    )
    assert [p["code"] for p in corrupt["errors"]] == ["missing_title"]
    assert corrupt["warnings"] == []


def test_new_unit_missing_mandatory_category_is_error():
    rows = [row for row in _unit_entries("1000002") if "/GachaCharaAnim/" not in row["key"]]
    manifest = build_update_manifest(
        rows,
        book={"units": []},
        titles={"units": {"1000002": {"title": "新称号"}}},
        generated_at="2026-11-13T00:00:00+00:00",
    )
    errors = [p for p in manifest["errors"] if p["code"] == "missing_resources"]
    assert errors and errors[0]["category"] == "anim"
    assert errors[0]["unitId"] == 1000002


def test_x_distinct_compares_library_bundle_digests():
    entries = _unit_entries("1000002")
    same = [
        _library("Assets/AssetBundles/Characters/HighQuality/general/ch_1000002/ch_1000002_b.png", ["aaa"]),
        _library("Assets/AssetBundles/Characters/HighQuality/adult/ch_1000002/ch_1000002_b.png", ["aaa"]),
    ]
    manifest = build_update_manifest(
        entries,
        book={"units": []},
        titles={"units": {"1000002": {"title": "新称号"}}},
        library_entries=same,
        generated_at="2026-11-13T00:00:00+00:00",
    )
    unit = manifest["units"][0]
    assert unit["categories"]["portrait"]["x"] == {"present": True, "distinct": False}

    different = [
        _library("Assets/AssetBundles/Characters/HighQuality/general/ch_1000002/ch_1000002_b.png", ["aaa"]),
        _library("Assets/AssetBundles/Characters/HighQuality/adult/ch_1000002/ch_1000002_b.png", ["bbb"]),
    ]
    manifest = build_update_manifest(
        entries,
        book={"units": []},
        titles={"units": {"1000002": {"title": "新称号"}}},
        library_entries=different,
        generated_at="2026-11-13T00:00:00+00:00",
    )
    assert manifest["units"][0]["categories"]["portrait"]["x"] == {"present": True, "distinct": True}


def test_select_update_entries_is_incremental():
    entries = [
        _entry("Assets/AssetBundles/Sprites/Chara/Thumb_003/chara_1000001_2_1.png", ("keep.bundle",)),
        _entry("Assets/AssetBundles/Sprites/Chara/Thumb_009/adult/chara_1000001.png", ("adult.bundle",)),
        _entry("Assets/AssetBundles/Characters/HighQuality/general/ch_1000001/ch_1000001_b.png", ("keep.bundle",)),
        _entry("Assets/AssetBundles/Characters/HighQuality/adult/ch_1000001/ch_1000001_b.png", ("adult.bundle",)),
        _entry("Assets/AssetBundles/Characters/LowQuality/general/ch_1000001/ch_1000001_b.png", ("low.bundle",)),
        _entry("Assets/AssetBundles/Sprites/Chara/Thumb_003/chara_1000002_2_1.png", ("other.bundle",)),
    ]
    library = [
        _library("Assets/AssetBundles/Sprites/Chara/Thumb_003/chara_1000001_2_1.png", ["keep"]),
        _library("Assets/AssetBundles/Characters/HighQuality/general/ch_1000001/ch_1000001_b.png", ["keep"]),
    ]
    selected = select_update_entries(
        entries, units=["1000001"], categories=BASIC_CATEGORIES, library_entries=library
    )
    assert [row["key"] for row in selected] == [
        "Assets/AssetBundles/Characters/HighQuality/adult/ch_1000001/ch_1000001_b.png",
        "Assets/AssetBundles/Sprites/Chara/Thumb_009/adult/chara_1000001.png",
    ]

    # 同一个键换了官方包名 → 重新下载。
    changed = [
        _entry("Assets/AssetBundles/Sprites/Chara/Thumb_003/chara_1000001_2_1.png", ("new.bundle",)),
    ]
    selected = select_update_entries(
        changed, units=["1000001"], categories={"avatar"}, library_entries=library
    )
    assert [row["key"] for row in selected] == [changed[0]["key"]]


def test_mandatory_and_basic_keys_ignore_low_quality():
    entries = _unit_entries("1000002") + [
        _entry("Assets/AssetBundles/Characters/LowQuality/general/ch_1000002/ch_1000002_b.png"),
        _entry("Assets/AssetBundles/GachaCharaAnim/LowQuality/adult/tf_1000002/tf_1000002.png"),
    ]
    mandatory = mandatory_keys(entries, ["1000002"])
    assert len(mandatory) == len(_unit_entries("1000002"))
    assert not any("/LowQuality/" in key for key in mandatory)
    assert set(basic_keys(entries, ["1000002"])) == {
        key for key in mandatory if categorize_key(key)[1] in BASIC_CATEGORIES
    }
    assert set(basic_keys(entries, ["1000002"])) < set(mandatory)


def test_category_sets_are_consistent():
    assert BASIC_CATEGORIES == {"avatar", "portrait"}
    assert MANDATORY_CATEGORIES == set(CATEGORY_ORDER) - {"sd"}


def test_load_unit_titles_rejects_bad_shape(tmp_path):
    good = tmp_path / "good.json"
    good.write_text(json.dumps({"units": {"1004007": {"title": "称号"}}}), encoding="utf-8")
    assert load_unit_titles(good)["units"]["1004007"]["title"] == "称号"

    bad_id = tmp_path / "bad-id.json"
    bad_id.write_text(json.dumps({"units": {"4007": {"title": "称号"}}}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_unit_titles(bad_id)

    empty_title = tmp_path / "empty-title.json"
    empty_title.write_text(json.dumps({"units": {"1004007": {"title": ""}}}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_unit_titles(empty_title)


def test_apply_unit_titles_only_fills_empty_and_matches_name():
    units = [
        {"unitId": 1004007, "characterName": "アポロ", "unitName": ""},
        {"unitId": 1122002, "characterName": "名字不对", "unitName": ""},
        {"unitId": 1034003, "characterName": "カティア", "unitName": "已有称号"},
    ]
    titles = {
        "units": {
            "1004007": {"title": "爆誕見習いメイド", "characterName": "アポロ"},
            "1122002": {"title": "空神メイド化計画", "characterName": "クーシェン"},
            "1034003": {"title": "野望を抱く魔将", "characterName": "カティア"},
        }
    }
    filled = apply_unit_titles(units, titles)
    assert [unit["unitId"] for unit in filled] == [1004007]
    assert units[0]["unitName"] == "爆誕見習いメイド"
    assert units[0]["unitNameSource"] == "unit-titles.json"
    assert units[1]["unitName"] == ""
    assert units[2]["unitName"] == "已有称号"
