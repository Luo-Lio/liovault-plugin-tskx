"""图鉴分组矩阵：真实计数、精确配对、缺图、派生条目与混合输入。"""

import pytest

from core.library.schema import IndexEntry
from games.tskx import module


def test_picturebook_counts_match_spec(real_index_entries):
    """给定真实索引，计数须为 64 立绘 / 7 徽章 / 71 组；无返回，失败抛断言；O(索引大小)。

    64 = `Still/` 直下原图张数(官方清单里也有一张 `sample.png`)；7 = `Emblem/`；
    `Window/` 21 张是图鉴窗口装饰，不属图鉴内容，故不进组；只有缩略图没有原图的条目
    不产生组。2026-12-01 官方清单 `3148268e` 新增一张静帧，旧基线为 63/70。
    原图张数随官方清单版本变化，刷新下载清单后需按同一口径复核。
    """
    g = module.build_viewer_ext(real_index_entries)["pictureBook"]["groups"]
    assert (sum(1 for x in g if x["kind"] == "still"), sum(1 for x in g if x["kind"] == "emblem"), len(g)) == (64, 7, 71)


def test_missing_thumb_is_null_not_dropped(entries_without_thumb):
    """给定缺缩略图立绘，仍保留一组且 thumb 为 None；无返回，失败抛断言；O(条目数)。"""
    doc = module.build_viewer_ext(entries_without_thumb)
    assert doc["pictureBook"]["groups"][0]["thumb"] is None and len(doc["pictureBook"]["groups"]) == 1


def test_empty_entries_yields_none():
    """无参数，空条目没有扩展；无返回，失败抛断言；时间空间 O(1)。"""
    assert module.build_viewer_ext([]) is None


def test_pairs_exact_keys_independent_of_order_and_input_shape(entries_without_thumb):
    """给定混合索引对象及字典，缩略图按完整键配对且徽章无缩略图；O(N log N)。"""
    image = entries_without_thumb[0]
    thumb_key = "Assets/AssetBundles/Sprites/PictureBook/Still/Thumb/still_001.png"
    thumb = IndexEntry(thumb_key, "ui", "still_001", [], [], [], [], False, {})
    emblem = {**image, "key": "Assets/AssetBundles/Sprites/PictureBook/Emblem/emblem_01.png", "group": "emblem_01"}
    doc = module.build_viewer_ext([thumb, emblem, image, image])
    assert (doc["schema"], doc["id"], doc["version"]) == (1, "tskx-ui", 2)
    assert {group["id"]: group for group in doc["pictureBook"]["groups"]} == {
        "still_001": {"id": "still_001", "kind": "still", "image": image["key"], "thumb": thumb_key},
        "emblem_01": {"id": "emblem_01", "kind": "emblem", "image": emblem["key"], "thumb": None},
    }
    assert module.TskxModule().build_viewer_ext([thumb, emblem, image]) == doc
    assert module.build_viewer_ext([image, emblem, thumb]) == doc
    assert image.get("ext") is None  # 生成数据不能悄悄改写输入清单。


@pytest.mark.parametrize("key,tags", [
    ("", []),
    ("Assets/AssetBundles/Prefabs/PictureBook/Still/still_001.prefab", []),
    ("Assets/AssetBundles/Sprites/PictureBook/Still/Thumb/still_001.png", []),
    ("Assets/AssetBundles/Sprites/PictureBook/Still/nested/still_001.png", []),
    ("Assets/AssetBundles/Sprites/PictureBook/Emblem/Thumb/emblem_01.png", []),
    ("Assets/AssetBundles/Sprites/PictureBook/Still/still_001.prefab", []),
    ("Assets/AssetBundles/Sprites/PictureBook/Still/still_001.png", ["viewer-ext"]),
])
def test_non_images_or_derived_entries_do_not_create_groups(key, tags):
    """给定非法形状、孤立缩略图或派生标记，不产生图鉴组或角色；O(键长)。"""
    entry = IndexEntry(key, "ui", "g", tags, [], [], [], False, {})
    doc = module.build_viewer_ext([entry])
    if "viewer-ext" in tags or not key:
        assert doc is None
    else:
        assert doc["pictureBook"] == {"groups": []}
        assert doc["roles"] == {"source": "asset-id", "items": []}


def test_none_is_not_an_entry_collection():
    """无参数，None 应显式拒绝而非伪装为空集合；无返回，漏拒绝抛断言；O(1)。"""
    with pytest.raises(TypeError):
        module.build_viewer_ext(None)


def test_library_sections_distinguish_bgm_se_and_voice(entries_without_thumb):
    """给定图鉴条目，声明按内容维度覆盖全部素材分区；O(声明数)。"""
    sections = module.build_viewer_ext(entries_without_thumb)["librarySections"]
    by_id = {section["id"]: section for section in sections}
    assert len(by_id) == len(sections)
    assert list(by_id) == [
        "story", "chara", "picturebook", "cutin", "anim", "bg", "icon", "voice",
        "bgvoice", "bgm", "se", "bgse", "ui", "font", "other",
    ]
    assert by_id["story"]["kinds"] == ["story"]
    assert by_id["chara"]["kinds"] == ["chara"]
    assert by_id["picturebook"]["kinds"] == ["picturebook"]
    assert by_id["anim"]["kinds"] == ["anim"]
    assert by_id["font"]["kinds"] == ["font"]
    assert by_id["bgm"]["keyPrefix"] == "Assets/AssetBundles/Sound/Bgm/"
    assert by_id["se"]["keyPrefix"] == "Assets/AssetBundles/Sound/Se/"
    assert by_id["voice"]["keyPrefix"] == "Assets/AssetBundles/Sound/Voice/"
    assert by_id["bgvoice"]["keyPrefix"] == "Assets/AssetBundles/Sound/BgVoice/"
    assert by_id["bgse"]["keyPrefix"] == "Assets/AssetBundles/Sound/BgSe/"
    assert all(section["id"] and section["label"] for section in sections)


def _role_entry(key, kind, tags=None):
    """构造角色维度测试条目。"""
    return {"key": key, "kind": kind, "tags": [] if tags is None else tags}


def test_roles_single_id_counts_prefixes_and_null_icon():
    """单角色覆盖四类来源，缺头像的角色仍保留且头像为 None。"""
    entries = [
        _role_entry("Assets/Adventure/ImportChara/1001001.chapter.asset", "story"),
        _role_entry(
            "Assets/AssetBundles/Characters/HighQuality/adult/ch_1001001/body.atlas",
            "chara",
        ),
        _role_entry(
            "Assets/AssetBundles/Stills/st_1001001/st_1001001.png", "chara"
        ),
        _role_entry(
            "Assets/AssetBundles/Sound/Voice/ImportChara/1001001/001.wav", "voice"
        ),
        _role_entry("Assets/Adventure/ImportChara/1001002.chapter.asset", "story"),
    ]

    items = module.build_viewer_ext(entries)["roles"]["items"]
    assert [item["id"] for item in items] == ["1001001", "1001002"]
    assert items[0] == {
        "id": "1001001",
        "icon": None,
        "counts": {"chara": 2, "story": 1, "voice": 1},
        "prefixes": [
            "Assets/AssetBundles/Characters/HighQuality/adult/ch_1001001/",
            "Assets/AssetBundles/Stills/st_1001001/",
            "Assets/Adventure/ImportChara/1001001",
            "Assets/AssetBundles/Sound/Voice/ImportChara/1001001/",
        ],
    }
    assert items[1] == {
        "id": "1001002",
        "icon": None,
        "counts": {"story": 1},
        "prefixes": ["Assets/Adventure/ImportChara/1001002"],
    }


def test_roles_multiple_ids_choose_lexical_avatar_and_ignore_sample():
    """多角色、多质量目录和示例图按稳定规则选头像并统计实际条目。"""
    entries = [
        _role_entry(
            "Assets/AssetBundles/Sprites/Chara/Thumb_004/b/chara_1001001_1_1.png",
            "icon",
        ),
        _role_entry(
            "Assets/AssetBundles/Sprites/Chara/Thumb_001/z/chara_1001001_1_1.png",
            "icon",
        ),
        _role_entry(
            "Assets/AssetBundles/Sprites/Chara/Thumb_001/a/chara_1001001_1_2.png",
            "icon",
        ),
        _role_entry(
            "Assets/AssetBundles/Sprites/Chara/Thumb_001/a/sample.png", "icon"
        ),
        _role_entry(
            "Assets/AssetBundles/Characters/LowQuality/adult/ch_1001001/body.png",
            "chara",
        ),
        _role_entry(
            "Assets/AssetBundles/Characters/HighQuality/adult/ch_1001001/body.png",
            "chara",
        ),
        _role_entry(
            "Assets/AssetBundles/Sound/Voice/ImportChara/1001001/001.wav", "voice"
        ),
        _role_entry(
            "Assets/AssetBundles/Sprites/Chara/Thumb_002/a/chara_1001003_1_1.png",
            "icon",
        ),
        _role_entry(
            "Assets/AssetBundles/Stills/st_1001003/still.png", "chara"
        ),
        _role_entry(
            "Assets/AssetBundles/Sprites/Chara/Thumb_002/a/chara_1001003_1_1.png",
            "icon",
            ["viewer-ext"],
        ),
    ]

    items = module.TskxModule().build_viewer_ext(entries)["roles"]["items"]
    assert [item["id"] for item in items] == ["1001001", "1001003"]
    first, second = items
    assert first["icon"] == (
        "Assets/AssetBundles/Sprites/Chara/Thumb_001/a/chara_1001001_1_2.png"
    )
    assert first["counts"] == {"chara": 2, "icon": 3, "voice": 1}
    assert first["prefixes"] == [
        "Assets/AssetBundles/Characters/HighQuality/adult/ch_1001001/",
        "Assets/AssetBundles/Characters/LowQuality/adult/ch_1001001/",
        "Assets/AssetBundles/Sound/Voice/ImportChara/1001001/",
    ]
    assert second["icon"] == (
        "Assets/AssetBundles/Sprites/Chara/Thumb_002/a/chara_1001003_1_1.png"
    )
    assert second["counts"] == {"chara": 1, "icon": 1}
    assert second["prefixes"] == ["Assets/AssetBundles/Stills/st_1001003/"]


def test_viewer_ext_tags_are_not_material_or_role_sources():
    """派生扩展条目不得自引用图鉴、角色、头像或统计。"""
    derived = _role_entry(
        "Assets/Adventure/ImportChara/9999999.chapter.asset", "story", ["viewer-ext"]
    )
    assert module.build_viewer_ext([derived]) is None


def test_roles_are_empty_when_material_has_no_role_id():
    """有普通素材但没有角色键时保留空角色列表。"""
    doc = module.build_viewer_ext([_role_entry("Assets/Fonts/main.ttf", "font")])
    assert doc["roles"] == {"source": "asset-id", "items": []}
