# -*- coding: utf-8 -*-
"""剧情程序的素材组提取：场景、音频、图鉴静帧与立绘共用一套口径。"""

from games.tskx.story_assets import merge_asset_refs, program_asset_refs


def test_program_asset_refs_collects_all_story_resources():
    """对白语音取 text 第三列，背景语音取 bgvoice 第一列，bg_ 开头仍归背景。"""
    program = {"instructions": [
        {"op": "bg", "args": ["bg_adv_001_1"]},
        {"op": "bgvoice", "args": ["bg_rain"]},
        {"op": "bgvoice", "args": ["b0484_042_000080"]},
        {"op": "se", "args": ["SE_2006"]},
        {"op": "bgse", "args": ["SE_3258"]},
        {"op": "bgse", "args": ["bg_adv_002_1"]},
        {"op": "ambience", "args": ["SE_3259"]},
        {"op": "bgm", "args": ["BGM_A013"]},
        {"op": "bgevent", "args": ["st_1001001"]},
        {"op": "sprite", "args": ["AE_0181_1"]},
        {"op": "sprite", "args": ["EM_002"]},
        {"op": "sprite", "args": ["BE_001"]},
        {"op": "sprite", "args": ["bg_adv_019_1_front"]},
        {"op": "sprite", "args": ["minigra_004"]},
        {"op": "sprite", "args": ["STILL_031"]},
        {"op": "sprite", "args": ["ch_1001001_b"]},
        {"op": "sprite", "args": ["Title"]},
        {"op": "text", "args": ["マハムート", "", "a0484_042_000350"]},
        {"op": "text", "args": ["ロロット-水着", "", "", "", "Chara1"]},
        {"op": "text", "args": ["ナレーション"]},
    ]}

    assert program_asset_refs(program) == {
        "bg": ["BE_001", "EM_002", "bg_adv_001_1", "bg_adv_002_1", "bg_adv_019_1_front",
               "bg_rain", "minigra_004"],
        "bgm": ["BGM_A013"],
        "se": ["SE_2006", "SE_3258", "SE_3259"],
        "ui": ["AE_0181"],
        "still": ["still_031"],
        "chara": ["ch_1001001", "st_1001001"],
        "voice": ["a0484_042_000350"],
        "bgvoice": ["b0484_042_000080"],
    }
    # 带机位的说话人只在提供官方名表时归到 ch_<单位号>，缺表不猜。
    assert program_asset_refs(program, name_units={"ロロット-水着": "1107003"})["chara"] == [
        "ch_1001001", "ch_1107003", "st_1001001",
    ]


def test_program_asset_refs_returns_empty_for_missing_program():
    assert program_asset_refs(None) == {}
    assert program_asset_refs({}) == {}
    assert program_asset_refs({"instructions": "bad"}) == {}


def test_merge_asset_refs_keeps_shared_groups_and_sorts_new_keys():
    """新旧素材合并去重；cutin 由调用方保留，新键同样排序。"""
    merged = merge_asset_refs(
        {"cutin": ["1048004"], "bg": ["bg_old"], "voice": ["a001_002_0002"]},
        {"bg": ["bg_new", "bg_old"], "bgm": ["BGM_A013"], "still": ["still_031"],
         "chara": ["ch_1001001"], "voice": ["a001_002_0001"], "bgvoice": ["b001"]},
    )

    assert merged["cutin"] == ["1048004"]
    assert merged["bg"] == ["bg_new", "bg_old"]
    assert merged["bgm"] == ["BGM_A013"]
    assert merged["still"] == ["still_031"]
    assert merged["chara"] == ["ch_1001001"]
    assert merged["voice"] == ["a001_002_0001", "a001_002_0002"]
    assert merged["bgvoice"] == ["b001"]
