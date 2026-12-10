"""TSKX 分类器的内容维度与兼容性测试。"""

import pytest

from games.tskx.classify import classify


@pytest.mark.parametrize("key, expected_kind, expected_role", [
    (
        "Assets/Adventure/MainScenario/MainScenario0001.chapter.asset",
        "story",
        "data",
    ),
    (
        "Assets/AssetBundles/Characters/HighQuality/adult/ch_0000000/ch_0000000.png",
        "chara",
        "texture",
    ),
    (
        "Assets/AssetBundles/Sprites/PictureBook/Still/Thumb/001.png",
        "picturebook",
        "texture",
    ),
    (
        "Assets/AssetBundles/Cutin/Characters/HighQuality/general/1001001/cutin.png",
        "cutin",
        "texture",
    ),
    (
        "Assets/AssetBundles/GachaCharaAnim/gachaMovie/FHD_c1_c2.mp4",
        "anim",
        "video",
    ),
    (
        "Assets/Fonts/Jost-700-Bold.otf",
        "font",
        "font",
    ),
    (
        "Assets/AssetBundles/Adventure/BackGrounds/HighQuality/bg_adv_001_1.png",
        "bg",
        "texture",
    ),
    (
        "Assets/AssetBundles/Sprites/Chara/Thumb_001/chara_1001001_2_1.png",
        "icon",
        "texture",
    ),
    (
        "Assets/AssetBundles/Sound/Voice/ImportChara/1023001/line.ogg",
        "voice",
        "audio",
    ),
    (
        "Assets/AssetBundles/Sound/Bgm/BGM_A001_intro.ogg",
        "bgm",
        "audio",
    ),
    (
        "Assets/AssetBundles/Sound/Se/decision.ogg",
        "se",
        "audio",
    ),
    (
        "Assets/AssetBundles/Prefabs/Popup/Common/Popup.prefab",
        "ui",
        "prefab",
    ),
    (
        "Assets/Fonts/FOT-RodinNTLGPro-B SDF.asset",
        "font",
        "data",
    ),
    ("Assets/SomeNewSection/thing.png", "other", "texture"),
])
def test_content_kind_matrix(key, expected_kind, expected_role):
    """每个统一 kind 都有真实键形或 fail-closed 键形覆盖。"""
    info = classify(key)
    assert info is not None
    assert info["kind"] == expected_kind
    assert info["role"] == expected_role


@pytest.mark.parametrize(
    "key, expected_kind",
    [
        (
            "Assets/AssetBundles/Sprites/PictureBook/Still/Thumb/001.png",
            "picturebook",
        ),
        ("Assets/AssetBundles/Battle/BG/battle.png", "bg"),
        ("Assets/AssetBundles/Battle/Effects/effect.prefab", "ui"),
        (
            "Assets/AssetBundles/Sprites/Chara/Thumb_001/chara_1001001.png",
            "icon",
        ),
        ("Assets/AssetBundles/Sound/Bgm/BGM_A001_loop.ogg", "bgm"),
        ("Assets/AssetBundles/Sound/Se/click.ogg", "se"),
        ("Assets/AssetBundles/Sprites/Bg/bg_001.png", "bg"),
        ("Assets/AssetBundles/Sprites/Icon/item_001.png", "icon"),
    ],
)
def test_longest_prefix_rule_wins(key, expected_kind):
    """更具体的路径前缀覆盖同一段下的通用规则。"""
    assert classify(key)["kind"] == expected_kind


def test_unknown_section_is_fail_closed_with_section_tag():
    """未知段不应静默落入界面类别。"""
    info = classify("Assets/SomeNewSection/thing.png")
    assert info["kind"] == "other"
    assert info["tags"] == ["somenewsection"]


@pytest.mark.parametrize(
    "key",
    [
        "0123456789abcdef0123456789abcdef",
        "Assets/Debug/x.shader",
        "Assets/Test/x.shader",
        "Assets/Spine/x.shader",
        "Assets/AssetBundles/Spine/x.shader",
        "Assets/Shaders/Additive.shader",
        "Assets/AssetBundles/Shaders/Additive.shader",
        "Assets/AssetBundles/Sound/Debug/x.wav",
        "Assets/AssetBundles/Sprites/Shop/ShopTop/bg.png",
        "Assets/AssetBundles/Sprites/Gacha/Banner/banner.png",
        "Assets/AssetBundles/Sprites/UI/Window/frame.png",
        "Assets/AssetBundles/Sprites/Common/Popup.prefab",
    ],
)
def test_alias_and_skipped_keys_are_not_collected(key):
    """别名键、跳过段、Sound/Debug 与原生界面贴图均不进入下载计划。"""
    assert classify(key) is None


@pytest.mark.parametrize("key", ["", "Assets", "AssetBundles", "one-segment"])
def test_empty_and_single_segment_keys_do_not_raise(key):
    """不完整键形返回 None，而不是索引路径分段时抛异常。"""
    assert classify(key) is None


@pytest.mark.parametrize(
    "key, expected_group",
    [
        (
            "Assets/Adventure/MainScenario/MainScenario0001.chapter.asset",
            "MainScenario0001",
        ),
        (
            "Assets/Adventure/ImportChara/1001001.chapter.asset",
            "1001001",
        ),
        (
            "Assets/AssetBundles/Stills/st_1001001/st_1001001.png",
            "st_1001001",
        ),
        (
            "Assets/AssetBundles/Characters/HighQuality/adult/ch_0000000/"
            "ch_0000000_c.atlas.txt",
            "ch_0000000",
        ),
        (
            "Assets/AssetBundles/Sound/Bgm/BGM_A001_intro.ogg",
            "BGM_A001",
        ),
        (
            "Assets/AssetBundles/Sound/Bgm/BGM_A001_loop.ogg",
            "BGM_A001",
        ),
        (
            "Assets/AssetBundles/Cutin/Characters/HighQuality/general/1001001/"
            "bc_1001001.png",
            "1001001",
        ),
        (
            "Assets/Fonts/FOT-RodinNTLGPro-B SDF FFFFFF.mat",
            "FOT-RodinNTLGPro-B SDF",
        ),
    ],
)
def test_existing_group_semantics_are_unchanged(key, expected_group):
    """分类轴变化不应改变既有的组 id。"""
    assert classify(key)["group"] == expected_group
