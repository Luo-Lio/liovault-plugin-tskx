import hashlib, pytest
from core.catalog.addressables import Catalog
from games.tskx.module import TskxModule, CDN, MAIN_NAME, _MergedCatalog
from tests.fixtures_catalog import synthetic_catalog, key_str

ASSET = "Assets/AssetBundles/Stills/st_1001001/st_1001001.png"

def _cat():
    off = len(key_str("a.bundle"))
    raw = synthetic_catalog(keys=[("str", "a.bundle"), ("str", ASSET)],
                            buckets={0: [0], off: [1]},
                            entries=[(0, 0, 0, 0, 0, 0, 0), (0, 1, 0, 0, 0, 1, 0)],
                            providers=["AssetBundleProvider", "BundledAssetProvider"])
    return _MergedCatalog(Catalog(raw, "main"), _empty_catalog())

def _empty_catalog():
    raw = synthetic_catalog(keys=[], buckets={}, entries=[], providers=[
        "AssetBundleProvider", "BundledAssetProvider",
    ])
    return Catalog(raw, "sound")

def _cat_with_resource_keys(resource_keys):
    """构造合并 catalog，Voice 键进入 sound，其余资源进入 main。"""
    def build_catalog(bundle, keys, label):
        catalog_keys = [bundle, *keys]
        buckets = {}
        offset = 0
        for ordinal, key in enumerate(catalog_keys):
            buckets[offset] = [ordinal]
            offset += len(key_str(key))
        entries = [(0, 0, -1, 0, 0, 0, 0)]
        entries.extend(
            (0, 1, 0, 0, 0, ordinal, 0)
            for ordinal in range(1, len(catalog_keys))
        )
        raw = synthetic_catalog(
            keys=[("str", key) for key in catalog_keys],
            buckets=buckets,
            entries=entries,
            providers=["AssetBundleProvider", "BundledAssetProvider"],
        )
        return Catalog(raw, label)

    sound_resources = [
        key for key in resource_keys
        if key.startswith("Assets/AssetBundles/Sound/Voice/")
    ]
    main_resources = [key for key in resource_keys if key not in sound_resources]
    return _MergedCatalog(
        build_catalog("all.bundle", main_resources, "main"),
        build_catalog("sound.bundle", sound_resources, "sound"),
    )

def test_asset_version_is_double_catalog_sha256():
    want = hashlib.sha256(b"main").hexdigest() + "-" + hashlib.sha256(b"sound").hexdigest()
    assert TskxModule().asset_version(b"main", b"sound") == want

def test_asset_version_changes_on_either_side():
    m = TskxModule()
    assert m.asset_version(b"a", b"b") != m.asset_version(b"a", b"c")
    assert m.asset_version(b"a", b"b") != m.asset_version(b"z", b"b")

def test_module_declares_streaming_bundles():
    """整库包字节约 31 GiB,必须走流式导出;非流式路径会全量驻留内存导致 OOM。"""
    assert TskxModule.stream_bundles is True

def test_discover_returns_url_and_version():
    # ctx 携带清单字节时给出版本身份;未携带时为 ""(不臆造)
    m = TskxModule()
    got = m.discover({"main_bytes": b"main", "sound_bytes": b"sound"})
    assert got["catalog_url"] == CDN + MAIN_NAME
    assert got["asset_version"] == m.asset_version(b"main", b"sound")
    assert m.discover({})["asset_version"] == ""

def test_plan_for_keys_builds_bundle_refs_and_classifies():
    plan = TskxModule().plan_for_keys(_cat(), [ASSET])
    e = plan.entries[0]
    assert (e.key, e.kind, e.role, e.group) == (ASSET, "chara", "texture", "st_1001001")
    assert e.bundle_refs[0].name == "a.bundle"
    assert e.bundle_refs[0].url == CDN + "a.bundle"
    assert (e.bundle_refs[0].bytes, e.bundle_refs[0].sha256) == (0, "")   # 下载后回填

def test_plan_dependencies_public_really_wires_classification():
    # 公开方法必须真接线:对全部键分类并带出 section/group/role/tags
    got = {e.key: e for e in TskxModule().plan_dependencies(_cat()).entries}
    assert got[ASSET].kind == "chara" and got[ASSET].group == "st_1001001"
    # 非资源键(bundle 名)按 fail-closed 归 other 或跳过,不得被当成正常资源
    assert got.get("a.bundle") is None or got["a.bundle"].kind == "other"

def test_plan_for_keys_records_exact_full_catalog_unit_resource_ids(monkeypatch):
    story_key = "Assets/Adventure/ImportChara/1001001.chapter.asset"
    sound_voice_key = "Assets/AssetBundles/Sound/Voice/600102/vo_c600102_0001.ogg"
    keys = [
        story_key,
        "Assets/AssetBundles/Sprites/Chara/Thumb_001/chara_1001001_2_1.png",
        "Assets/AssetBundles/Characters/HighQuality/general/ch_1002003/ch_1002003_b.png",
        "Assets/AssetBundles/Stills/st_1003002/st_1003002.png",
        "Assets/AssetBundles/Sound/Voice/ImportChara/1004002/vo_1004002.ogg",
        sound_voice_key,
        "Assets/AssetBundles/CharactersSD/sd_1005002/sd_1005002.png",
        "Assets/AssetBundles/Sisters/HighQuality/sd_1006002/sd_1006002.png",
        "Assets/AssetBundles/Sprites/Chara/Thumb_001/sd_1007002_1_1.png",
        "Assets/AssetBundles/Cutin/Characters/HighQuality/general/1008002/bc_1008002.png",
        "Assets/AssetBundles/GachaCharaAnim/HighQuality/general/tf_1009002/tf_1009002.png",
        "Assets/AssetBundles/Spines/1000013/1000013.png",
        "Assets/AssetBundles/GachaCharaAnim/Cutin/1000014/1000014.png",
        "Assets/AssetBundles/Sprites/UI/notice_1010002.png",
        "Assets/Unknown/1011002.asset",
    ]
    catalog = _cat_with_resource_keys(keys)
    main_keys = {value for _, kind, value in catalog.main_catalog.keys if kind == "str"}
    sound_keys = {value for _, kind, value in catalog.sound_catalog.keys if kind == "str"}
    assert sound_voice_key in sound_keys
    assert sound_voice_key not in main_keys
    assert story_key in main_keys
    module = TskxModule()
    classify = module.classify
    monkeypatch.setattr(
        module,
        "classify",
        lambda key: None if key == story_key else classify(key),
    )

    all_keys = [value for _, kind, value in catalog.keys if kind == "str"]
    plan = module.plan_for_keys(catalog, all_keys)
    snapshot = {
        "main_bytes": b"main",
        "sound_bytes": b"sound",
        "hash_text": "snapshot-hash",
    }
    manifest = module.build_download_manifest(snapshot, plan)

    assert story_key not in {entry.key for entry in plan.entries}
    assert manifest["unitResourceIds"] == [
        "600102", "1001001", "1002003", "1003002", "1004002",
        "1005002", "1006002", "1007002", "1008002", "1009002",
    ]
    assert manifest["source_asset_version"] == module.asset_version(b"main", b"sound")
    assert manifest["catalog_hash"] == "snapshot-hash"

def test_partial_key_plan_does_not_claim_full_catalog_resource_coverage():
    catalog = _cat_with_resource_keys([
        "Assets/Adventure/ImportChara/1001001.chapter.asset",
        "Assets/AssetBundles/Sound/Voice/600102/vo_c600102_0001.ogg",
    ])
    plan = TskxModule().plan_for_keys(
        catalog, ["Assets/Adventure/ImportChara/1001001.chapter.asset"]
    )

    manifest = TskxModule().build_download_manifest(
        {"main_bytes": b"main", "sound_bytes": b"sound", "hash_text": "snapshot"},
        plan,
    )

    assert "unitResourceIds" not in manifest

def test_kind_filtered_full_key_plan_does_not_claim_full_catalog_coverage():
    catalog = _cat_with_resource_keys([
        "Assets/Adventure/ImportChara/1001001.chapter.asset",
        "Assets/AssetBundles/Sound/Voice/600102/vo_c600102_0001.ogg",
    ])
    all_keys = [value for _, kind, value in catalog.keys if kind == "str"]
    plan = TskxModule().plan_for_keys(catalog, all_keys, kinds=["chara"])

    manifest = TskxModule().build_download_manifest(
        {"main_bytes": b"main", "sound_bytes": b"sound", "hash_text": "snapshot"},
        plan,
    )

    assert "unitResourceIds" not in manifest

def _cat_with_bundle_dep():
    """a.bundle 的自身条目依赖 b.bundle;b.bundle 只指向自己。"""
    off_a = 0
    off_b = len(key_str("a.bundle"))
    off_asset = off_b + len(key_str("b.bundle"))
    raw = synthetic_catalog(
        keys=[("str", "a.bundle"), ("str", "b.bundle"), ("str", ASSET)],
        buckets={off_a: [0], off_b: [1], off_asset: [2]},
        entries=[(0, 0, 1, 0, 0, 0, 0),      # a 的自身条目:c[2]=1 -> "b.bundle"
                 (0, 0, 1, 0, 0, 1, 0),      # b 的自身条目:c[2]=1 -> 自己(不产生额外依赖)
                 (0, 1, 0, 0, 0, 2, 0)],     # 资源条目:c[2]=0 -> "a.bundle"
        providers=["AssetBundleProvider", "BundledAssetProvider"])
    return Catalog(raw, "main")

def test_bundle_closure_collects_extra_bundles_and_stops_at_self():
    cat = _cat_with_bundle_dep()
    assert TskxModule().bundle_closure(cat, "a.bundle") == {"b.bundle"}   # 额外依赖被收集
    assert TskxModule().bundle_closure(cat, "b.bundle") == set()          # 只指向自己 -> 无额外
    assert TskxModule().bundle_closure(cat, "no-such.bundle") == set()    # 解析不出 -> 空,不猜

def test_bundle_closure_issues_report_unresolved_and_truncated():
    # 落实审查意见 3:闭包解析失败 / 深度截断必须可检出,不得当成"没有额外依赖"
    cat = _cat_with_bundle_dep()
    assert TskxModule().bundle_closure_issues(cat, "a.bundle") == []                 # 正常解析
    assert TskxModule().bundle_closure_issues(cat, "no-such.bundle") == ["unresolved:no-such.bundle"]
    assert TskxModule().bundle_closure_issues(cat, "a.bundle", max_depth=0) == ["truncated:a.bundle"]

def test_bundle_closure_treats_negative_ordinal_as_no_dependency():
    # 真实数据里 bundle 自身条目恒为 c[2] = -1(= 未声明依赖),不得记成 unresolved。
    # 这条是 2026-10-15 实测 bug 的单元级护栏(合成夹具曾掩盖它)。
    off_a = 0
    raw = synthetic_catalog(keys=[("str", "a.bundle"), ("str", ASSET)],
                            buckets={off_a: [0], len(key_str("a.bundle")): [1]},
                            entries=[(0, 0, -1, 0, 0, 0, 0),      # a 的自身条目:c[2] = -1 -> 无依赖
                                     (0, 1, 0, 0, 0, 1, 0)],
                            providers=["AssetBundleProvider", "BundledAssetProvider"])
    cat = Catalog(raw, "main")
    assert TskxModule().bundle_closure(cat, "a.bundle") == set()
    assert TskxModule().bundle_closure_issues(cat, "a.bundle") == []

def test_bundle_closure_handles_chain_and_cycle():
    # 链 a->b->c 与环 c->a 都要能终止;环不得无限展开
    off_a, off_b = 0, len(key_str("a.bundle"))
    off_c = off_b + len(key_str("b.bundle"))
    off_asset = off_c + len(key_str("c.bundle"))
    raw = synthetic_catalog(
        keys=[("str", "a.bundle"), ("str", "b.bundle"), ("str", "c.bundle"), ("str", ASSET)],
        buckets={off_a: [0], off_b: [1], off_c: [2], off_asset: [3]},
        entries=[(0, 0, 1, 0, 0, 0, 0),      # a -> b
                 (0, 0, 2, 0, 0, 1, 0),      # b -> c
                 (0, 0, 0, 0, 0, 2, 0),      # c -> a(环)
                 (0, 1, 0, 0, 0, 3, 0)],     # 资源条目 -> a
        providers=["AssetBundleProvider", "BundledAssetProvider"])
    cat = Catalog(raw, "main")
    assert TskxModule().bundle_closure(cat, "a.bundle") == {"b.bundle", "c.bundle"}   # 链走到底,环终止
    assert TskxModule().bundle_closure_issues(cat, "a.bundle") == []

def test_plan_entry_carries_closure_issues_and_becomes_not_playable():
    # 闭包被截断 -> 该条目不可播(complete=False),而不是"没有额外依赖"
    plan = TskxModule().plan_for_keys(_cat_with_bundle_dep(), [ASSET], max_depth=0)
    e = plan.entries[0]
    assert e.closure_issues == ["truncated:a.bundle"]
    assert [r.name for r in e.bundle_refs] == ["a.bundle"]     # 截断时只拿到主 bundle

def test_plan_for_keys_source_bundles_include_closure():
    plan = TskxModule().plan_for_keys(_cat_with_bundle_dep(), [ASSET])
    assert sorted(r.name for r in plan.entries[0].bundle_refs) == ["a.bundle", "b.bundle"]
    assert plan.entries[0].depends_on == []          # bundle 依赖不得混进 depends_on

def test_key_to_bundle_still_returns_only_the_primary_bundle():
    # 闭包是"下载范围"的概念,不得改写"主 bundle"的解析口径
    assert _cat_with_bundle_dep().key_to_bundle() == {ASSET: "a.bundle"}

def test_build_download_manifest_has_spec_fields_and_classification():
    snapshot = {"main_bytes": b"main", "sound_bytes": b"sound",
                "hash_text": "deadbeef", "urls": {"main": CDN + MAIN_NAME}, "sizes": {"main": 4}}
    plan = TskxModule().plan_dependencies(_cat())
    doc = TskxModule().build_download_manifest(snapshot, plan)
    assert doc["schema"] == 1 and doc["game"] == "tskx"
    assert doc["rules_version"] == TskxModule.MANIFEST_RULES_VERSION
    assert doc["source_asset_version"] == TskxModule().asset_version(b"main", b"sound")
    assert doc["catalog_hash"] == "deadbeef"
    assert doc["unitResourceIds"] == ["1001001"]
    entry = doc["entries"][0]
    for field in ("key", "kind", "section", "group", "role", "tags",
                  "bundle_refs", "depends_on"):          # §7.1 必填 + 分类字段
        assert field in entry, field
    assert entry["bundle_refs"][0]["name"] == "a.bundle"


def test_module_viewer_ext_uses_v2_content_sections_and_role_source():
    """模块入口应暴露新版本素材分区和 asset-id 角色声明。"""
    entries = [
        {
            "key": "Assets/Adventure/ImportChara/1001001.chapter.asset",
            "kind": "story",
            "tags": [],
        },
        {
            "key": "Assets/AssetBundles/Sprites/Chara/Thumb_001/a/"
            "chara_1001001_1_1.png",
            "kind": "icon",
            "tags": [],
        },
    ]
    doc = TskxModule().build_viewer_ext(entries)
    assert doc["version"] == 2
    assert {section["id"] for section in doc["librarySections"]} >= {
        "story", "chara", "picturebook", "cutin", "anim", "bg", "icon", "voice",
        "bgm", "se", "ui", "font", "other",
    }
    assert doc["roles"]["source"] == "asset-id"
    assert doc["roles"]["items"][0]["id"] == "1001001"

def test_cache_gated_parse_real_catalogs(cache_root):
    main = cache_root / "catalog" / "catalog_0.0.0.json"
    sound = cache_root / "catalog" / "catalog_sound.bundle"
    if not main.is_file() or not sound.is_file():
        pytest.skip("未缓存完整双清单")
    assert len(TskxModule().parse_catalogs(main.read_bytes(), sound.read_bytes()).keys) > 100000

def test_bundle_closure_issues_empty_on_real_catalogs(cache_root):
    # 真实数据护栏(第 7.2 版):真实 bundle 自身条目恒为 col2 = -1,
    # 必须全部视为"无额外依赖"。曾经把它当"解析失败" -> 大批 unresolved
    # -> 全部条目 complete=false -> 整个代际不可播。
    main = cache_root / "catalog" / "catalog_0.0.0.json"
    sound = cache_root / "catalog" / "catalog_sound.bundle"
    if not main.is_file() or not sound.is_file():
        pytest.skip("未缓存完整双清单")
    m = TskxModule()
    cat = m.parse_catalogs(main.read_bytes(), sound.read_bytes())
    names = sorted({v for _off, kind, v in cat.keys
                    if kind == "str" and isinstance(v, str) and v.endswith(".bundle")})
    assert len(names) > 1000                      # 真实清单里应有上万个 bundle 名
    bad = {n: m.bundle_closure_issues(cat, n) for n in names}
    bad = {n: v for n, v in bad.items() if v}
    assert bad == {}, list(bad.items())[:5]       # 全部应为 []:真实数据无 bundle->bundle 依赖
