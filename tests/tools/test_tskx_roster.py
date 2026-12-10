"""全量单位名册:号段换算、阵营/定位映射与去重。"""

import json

from tools.tskx_roster import build_roster, camp_code, parse_rows, role_code, to_unit_id


def test_to_unit_id_prepends_one_for_six_digit_rows():
    """表里的 6 位号补成游戏接口的 7 位号;已是 7 位或更长的保持原样。"""
    assert to_unit_id("038004") == 1038004
    assert to_unit_id("124002") == 1124002
    assert to_unit_id(1038004) == 1038004
    # 8 位特殊号段（联动单位）已是完整号，不能再补 1。
    assert to_unit_id("00600102") == 600102


def test_to_unit_id_rejects_empty_and_non_numeric():
    """空值、None 与非数字返回 0,由调用方跳过,不猜号段。"""
    for bad in ("", None, "abc", "12ab34", " "):
        assert to_unit_id(bad) == 0


def test_role_code_maps_known_abbreviations_case_insensitively():
    """ATK/SPD/DEF/SUP/ヒール 与大写 HEAL 都能落到库内编号,未知值返回 0。"""
    assert role_code("ATK") == 1
    assert role_code("spd") == 2
    assert role_code("DEF") == 3
    assert role_code("SUP") == 4
    assert role_code("ヒール") == 5
    assert role_code("HEAL") == 5
    assert role_code("") == 0
    assert role_code("UNKNOWN") == 0


def test_camp_code_takes_first_recognizable_race_from_composite_values():
    """复合种族取第一个能识别的项;全不认识时返回 0。"""
    assert camp_code("人間") == 1
    assert camp_code("神族") == 2
    assert camp_code("魔族") == 3
    assert camp_code("魔族/セカンド種族：人間") == 3
    assert camp_code("神族//セカンド種族：魔族") == 2
    assert camp_code("") == 0
    assert camp_code("不明") == 0


def test_parse_rows_dedupes_and_sorts_by_unit_id():
    """重复单位号只留第一条;结果按单位号升序,方便与图鉴对齐。"""
    rows = [
        {"id": "038004", "name": "イクシリオン《色欲》", "title": "営みを愛する魔将",
         "role": "ATK", "race": "", "implementation_date": "2026-10-30"},
        {"id": "001001", "name": "フィオナ", "title": "流星の姫君",
         "role": "ATK", "race": "人間", "implementation_date": "2023-07-07"},
        {"id": "038004", "name": "重复项", "role": "SUP", "race": "魔族"},
    ]
    units = parse_rows(rows)
    assert [unit["unitId"] for unit in units] == [1001001, 1038004]
    assert units[1]["characterName"] == "イクシリオン《色欲》"
    assert units[1]["camp"] == 0
    assert units[0]["camp"] == 1
    assert units[0]["role"] == 1


def test_parse_rows_skips_malformed_rows_and_non_list_input():
    """非字典行、无号段行一律跳过;输入不是数组时返回空表。"""
    assert parse_rows(None) == []
    assert parse_rows({"units": []}) == []
    assert parse_rows([None, "x", {"name": "无号"}, {"id": "00x1001"}]) == []


def test_build_roster_counts_only_units_with_each_field():
    """counts 反映实际有值的数量,不把空串算进去。"""
    units = parse_rows([
        {"id": "001001", "name": "フィオナ", "role": "ATK", "race": "人間"},
        {"id": "038004", "name": "", "role": "SUP", "race": ""},
    ])
    doc = build_roster(units, {"kind": "file", "path": "x"})
    assert doc["counts"] == {"units": 2, "withCamp": 1, "withRole": 2, "withName": 1}
    assert doc["game"] == "tskx"
    assert json.loads(json.dumps(doc["units"]))[0]["unitId"] == 1001001
