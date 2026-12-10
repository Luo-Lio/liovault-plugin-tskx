"""离线导入:图鉴语音与剧情语音分开统计,采集范围同时给出两类前缀。"""

import json
import base64
import pytest

from core.library import schema
from core.library.writer import GenerationWriter
from tools import import_offline as import_offline_module
from tools.import_offline import (
    _add_downloadable_story_placeholders,
    _book_totals,
    _chapter_asset_refs,
    _coverage,
    _fill_unit_voices,
    _group_characters,
    _infer_missing_camp,
    _lister_units,
    _load_story,
    _merge_catalog_story,
    _merge_lister_meta,
    _program_episodes,
    _character_id_for,
    _voice_suffix_names,
    _write_bgm_prefixes,
    _write_ids,
    _write_story_groups,
)


def _write(path, document):
    """把 JSON 文档写到临时路径。"""
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")


def _entry(key, *, kind="voice", complete=True, bundle="bundle", group=None):
    """构造一条下载清单条目。"""
    return {
        "key": key,
        "kind": kind,
        "group": group or key.rsplit("/", 1)[-1].rsplit(".", 1)[0],
        "bundle_refs": [{"name": bundle, "url": "u", "bytes": 0, "sha256": ""}],
        "complete": complete,
    }


def _store_record(api, doc, status=200):
    key = import_offline_module._RESP_KEY
    data = bytes(b ^ key[i % len(key)] for i, b in enumerate(json.dumps(doc).encode()))
    return {"api": api, "status": status, "bodyB64": base64.b64encode(data).decode()}


def test_offline_store_uses_latest_success_per_api_and_skips_unrelated_bodies(tmp_path):
    store = tmp_path / "store.jsonl"
    rows = [_store_record("PictureBookList", {"v": 1}), _store_record("UnitList", {"v": 2}),
            {"api": "Other", "status": 200, "bodyB64": "!" * 20000},
            _store_record("PictureBookList", {"v": 3}), _store_record("UnitList", {}, 503)]
    store.write_text("\n".join(json.dumps(r) for r in rows))
    assert import_offline_module._read_store(store, {"PictureBookList", "UnitList"}) == {
        "PictureBookList": {"v": 3}, "UnitList": {"v": 2}}
    with store.open("a") as f:
        f.write('\n{"api":"UnitList","status":200,"bodyB64":"!!!"}\n')
    with pytest.raises(ValueError, match="UnitList"):
        import_offline_module._read_store(store, {"UnitList"})


def test_catalog_discovery_requires_exact_asset_and_does_not_guess_names(tmp_path):
    path = tmp_path / "download.json"
    _write(path, {"entries": [
        _entry("Assets/Adventure/MainScenario/1234001.chapter.asset", kind="story", group="1234001"),
        _entry("Assets/Adventure/ImportChara/123402.chapter.asset", kind="story", group="123402"),
        _entry("Assets/Adventure/ImportChara/1234003.chapter.asset", kind="story", group="1234003"),
    ]})
    _write(tmp_path / "1234003.json", {"instructions": [{"op": "text", "args": ["路人", "正文"]}]})
    rows = import_offline_module._catalog_new_units([], path, tmp_path)
    assert {r["unitId"] for r in rows} == {123402, 1234003}
    assert all(not r["characterName"] and not r["unitName"] for r in rows)


def test_offline_client_only_rows_are_identity_evidence_not_new_name_sources(tmp_path, monkeypatch):
    offline = tmp_path / "offline"
    plugin = offline / "BepInEx/plugins/OfflineSnapshot"
    plugin.mkdir(parents=True)
    responses = [
        _store_record("PictureBookList", {"result": {"unit_book_list": [{"unit_list": [
            {"unit_id": 1256001, "character_name": "册", "unit_name": "已有称号"}]}]}}),
        _store_record("UnitList", {"result": {"unit_list": [{"unit_id": 1256002, "character_id": 256,
                                                            "unit_name": "不可新增"}]}}),
    ]
    (plugin / "store.jsonl").write_text("\n".join(map(json.dumps, responses)))
    for name, master in (("main", {"parts": []}), ("event", {"events": []}), ("chara", {})):
        _write(plugin / f"{name}_story_master.json", master)
    lister = tmp_path / "latest.json"
    _write(lister, {"unit_list": [{"unit_id": 1256003, "unit_name": "不可新增"}]})
    library = tmp_path / "lib"
    writer = GenerationWriter(library, "tskx", "g0001")
    writer.write_index(schema.SourceRef("v1", "flat-source"), [])
    writer.publish()
    manifest = tmp_path / "download.json"
    ids = [str(i) for i in range(1256001, 1256006)]
    _write(manifest, {"game": "tskx", "schema": 1, "catalog_hash": "hash",
                      "source_asset_version": "1"*64 + "-" + "2"*64, "unitResourceIds": ids,
                      "entries": [_entry("Assets/Adventure/ImportChara/1256004.chapter.asset", kind="story", group=ids[3])]})
    monkeypatch.setattr("sys.argv", ["import_offline.py", "--offline-root", str(offline), "--unit-lister", str(lister),
                                     "--library-root", str(library), "--download-index", str(manifest), "--out", str(tmp_path / 'out')])
    assert import_offline_module.main() == 0
    derived = library / "tskx/derived"
    book = json.loads((derived / "book.json").read_bytes())
    units = {str(r["unitId"]): r for r in book["units"]}
    assert set(units) == set(ids[:4])
    assert units[ids[0]]["unitName"] == "已有称号"
    assert all(not units[uid]["unitName"] for uid in ids[1:4])
    assert book["source"]["qualifiedUnitIds"] == ids[:4]
    chapters = json.loads((derived / "story.json").read_bytes())["chapters"]
    assert [(r["chapterAsset"], r["catalogOnly"]) for r in chapters] == [(ids[3], True)]

    # 之前的已识别别名即使本地没下剧本也不能回到册中。新图鉴证据下次导入才生效。
    story = json.loads((derived / "story.json").read_bytes())
    story["aliases"] = {ids[3]: ids[1]}
    _write(derived / "story.json", story)
    with (plugin / "store.jsonl").open("a") as log:
        log.write("\n" + json.dumps(_store_record("PictureBookList", {"result": {"unit_book_list": [
            {"unit_list": [{"unit_id": int(ids[4])}]}]}})))
    assert import_offline_module.main() == 0
    book = json.loads((derived / "book.json").read_bytes())
    assert book["source"]["qualifiedUnitIds"] == [ids[1], ids[2], ids[4]]
    from games.tskx.module import TskxModule
    module = TskxModule().build_collect_module(index_path=manifest, cache_dir=tmp_path, cdn="")
    rebuilt = json.loads(module.build_derived(None, derived.parent)["book.json"])
    assert rebuilt["source"]["qualifiedUnitIds"] == book["source"]["qualifiedUnitIds"]
    manifest.unlink()
    assert import_offline_module.main() == 0
    book = json.loads((derived / "book.json").read_bytes())
    assert "officialUnitIds" not in book["source"]
    assert {r["unitId"] for r in book["units"]} == {int(ids[i]) for i in (1, 2, 4)}
    assert json.loads((derived / "coverage.json").read_bytes())["download"]["available"] is False


def test_catalog_only_chapter_uses_existing_program_episodes_and_r18_tail(tmp_path):
    """已有编译程序时，catalog-only 章节必须恢复完整普通集与 R18 追加集。"""
    offline_plugin = tmp_path / "offline"
    offline_plugin.mkdir()
    for name, document in (
        ("main_story_master.json", {"parts": []}),
        ("event_story_master.json", {"events": []}),
        ("chara_story_master.json", {}),
    ):
        _write(offline_plugin / name, document)

    story_dir = tmp_path / "story"
    story_dir.mkdir()
    instructions = []
    for index in range(1, 5):
        instructions.extend([
            {"op": "sprite", "args": ["", "", "title", "", "", "", "", "", "", "", "", "", f"第{index}話,第{index}集"]},
            {"op": "text", "args": ["キャラ", "本文"]},
            {"op": "endscenario", "args": []},
        ])
    instructions.extend([
        {"op": "text", "args": ["キャラ", "R18后半"]},
        {"op": "endscenario", "args": []},
    ])
    _write(story_dir / "1124003.json", {"instructions": instructions})
    _write(story_dir / "catalog.json", {"entries": [{"chapter": "1124003", "title": "路上での出会い"}]})

    story = _load_story(offline_plugin, story_dir)
    chapters = [chapter for chapter in story["chapters"] if chapter["chapterAsset"] == "1124003"]

    assert len(chapters) == 1
    chapter = chapters[0]
    assert chapter["libraryOnly"] is True
    assert chapter["playable"] is True
    assert chapter["episodeCount"] == 5
    assert [episode["scenarioNo"] for episode in chapter["episodes"]] == ["第1話", "第2話", "第3話", "第4話", "第♥話"]
    assert chapter["episodes"][-1]["r18"] is True
    assert chapter["episodes"][-1]["id"] == "1124003:r18"
    # 章节键就是单位号；观看层按 characterId 找角色剧情，缺了会显示没有剧情。
    assert chapter["characterId"] == "1124003"
    assert chapter["characterName"] == "キャラ"
    assert chapter["assets"]["cutin"] == ["1124003"]
    assert chapter["assets"]["still"] == ["st_1124003"]
    assert [item["characterId"] for item in story["chara"]["characters"]] == ["1124003"]
    assert story["chara"]["characters"][0]["episodeCount"] == 5


def test_catalog_only_six_digit_chapter_stays_event(tmp_path):
    """角色章只认 7 位单位号；6 位号段仍是活动章，不能挂角色 ID。"""
    offline_plugin = tmp_path / "offline"
    offline_plugin.mkdir()
    for name, document in (
        ("main_story_master.json", {"parts": []}),
        ("event_story_master.json", {"events": []}),
        ("chara_story_master.json", {}),
    ):
        _write(offline_plugin / name, document)

    story_dir = tmp_path / "story"
    story_dir.mkdir()
    _write(story_dir / "103402.json", {"instructions": [
        {"op": "sprite", "args": ["", "", "title", "", "", "", "", "", "", "", "", "", "第1話,出会い"]},
        {"op": "text", "args": ["キャラ", "本文"]},
        {"op": "endscenario", "args": []},
    ]})
    _write(story_dir / "catalog.json", {"entries": [{"chapter": "103402", "title": "出会い"}]})

    story = _load_story(offline_plugin, story_dir)
    chapter = next(item for item in story["chapters"] if item["chapterAsset"] == "103402")

    assert chapter["area"] == "event"
    assert "characterId" not in chapter
    assert {episode["kind"] for episode in chapter["episodes"]} == {"event"}
    assert story["chara"]["characters"] == []


def test_catalog_only_duplicate_chara_program_is_recorded_as_alias(tmp_path):
    """与现有角色主表集序列及角色名相同的 catalog-only 章不重复归入活动。"""
    offline_plugin = tmp_path / "offline"
    offline_plugin.mkdir()
    titles = ["満腹フードファイト", "世界征服プランニング", "アツアツのカレーパン", "絶対しもべ宣言！"]
    chara_episodes = [
        {"scenario_no": f"第{index}話", "scenario_name": title, "is_r": 0}
        for index, title in enumerate(titles, start=1)
    ]
    chara_episodes.append({"scenario_no": "第♥話", "scenario_name": "", "is_r": 1})
    for name, document in (
        ("main_story_master.json", {"parts": []}),
        ("event_story_master.json", {"events": []}),
        ("chara_story_master.json", {"1034002": chara_episodes}),
    ):
        _write(offline_plugin / name, document)

    story_dir = tmp_path / "story"
    story_dir.mkdir()
    instructions = []
    fullwidth_digits = "０１２３４５６７８９"
    for index, title in enumerate(titles, start=1):
        instructions.extend([
            {"op": "sprite", "args": ["", "", "title", "", "", "", "", "", "", "", "", "", f"第{fullwidth_digits[index]}話,{title}"]},
            {"op": "text", "args": ["カティア", "本文"]},
            {"op": "endscenario", "args": []},
        ])
    instructions.extend([
        {"op": "text", "args": ["カティア", "R18后半"]},
        {"op": "endscenario", "args": []},
    ])
    _write(story_dir / "1034002.json", {"instructions": instructions})
    _write(story_dir / "103402.json", {"instructions": instructions})
    _write(story_dir / "catalog.json", {"entries": [
        {"chapter": "1034002", "title": "カティア", "speakers": {"カティア": 10}},
        {"chapter": "103402", "title": "満腹フードファイト", "speakers": {"カティア": 10}},
    ]})

    story = _load_story(offline_plugin, story_dir)

    assert len(story["chapters"]) == 1
    assert story["chapters"][0]["area"] == "chara"
    assert story["chapters"][0]["chapterAsset"] == "1034002"
    assert story["chapters"][0]["episodeCount"] == 5
    assert not any(chapter["chapterAsset"] == "103402" for chapter in story["chapters"])
    assert [character["characterId"] for character in story["chara"]["characters"]] == ["1034002"]
    assert "103402" not in story["libraryOnly"]
    assert story["aliases"] == {"103402": "1034002"}


def test_merge_catalog_story_replaces_placeholder_without_duplicates(tmp_path):
    """清单发现的新单位替换 catalog-only 章与角色条目；老角色原样保留。"""
    story = {
        "chapters": [
            {"area": "chara", "characterId": "1124003", "chapterAsset": "1124003",
             "libraryOnly": True, "episodeCount": 5, "episodes": [], "playable": True},
            {"area": "chara", "characterId": "1001001", "chapterAsset": "1001001",
             "episodeCount": 2, "episodes": [], "playable": True},
        ],
        "chara": {"characters": [
            {"characterId": "1124003", "chapterAsset": "1124003", "episodeCount": 5},
            {"characterId": "1001001", "chapterAsset": "1001001", "episodeCount": 2},
        ]},
        "libraryOnly": ["1124003"],
    }
    episodes = [{"id": "1124003:第1話", "kind": "chara"}]
    units = [{"unitId": 1124003, "characterName": "ラクシャ", "_episodes": episodes}]

    _merge_catalog_story(story, units, tmp_path)

    assert [chapter["chapterAsset"] for chapter in story["chapters"]] == ["1001001", "1124003"]
    assert [character["characterId"] for character in story["chara"]["characters"]] == [
        "1001001", "1124003",
    ]
    added = story["chara"]["characters"][1]
    assert added["characterName"] == "ラクシャ"
    assert added["episodeCount"] == 1
    assert added["playable"] is True
    assert story["libraryOnly"] == []
    assert "_episodes" not in units[0]


def test_merge_catalog_story_skips_unrepresented_unit_without_program(tmp_path):
    """没有本地剧情程序且没有旧占位章的单位不新增空角色章节。"""
    story = {"chapters": [], "chara": {"characters": []}, "libraryOnly": []}
    units = [{"unitId": 1069003, "characterName": "", "_episodes": []}]

    _merge_catalog_story(story, units, tmp_path)

    assert story["chapters"] == []
    assert story["chara"]["characters"] == []
    assert story["libraryOnly"] == []
    assert "_episodes" not in units[0]


def test_merge_catalog_story_drops_stale_catalog_only_placeholder(tmp_path):
    """清单单位重跑时先清掉上一轮的 catalogOnly 占位，避免重复章。"""
    story = {
        "chapters": [{
            "area": "chara", "characterId": "1069003", "chapterAsset": "1069003",
            "catalogOnly": True, "episodeCount": 0, "episodes": [], "playable": False,
        }],
        "chara": {"characters": [{"characterId": "1069003", "chapterAsset": "1069003"}]},
        "libraryOnly": [],
    }
    units = [{"unitId": 1069003, "characterName": "セシア《前夜》", "_episodes": []}]

    _merge_catalog_story(story, units, tmp_path)

    assert story["chapters"] == []
    assert story["chara"]["characters"] == []


def test_add_downloadable_story_placeholders_even_without_outfit_title(tmp_path):
    """合格单位有同号官方章包却没有下载时，称号空缺不应挡住章节入口。"""
    download_index = tmp_path / "download.json"
    _write(download_index, {"entries": [
        _entry("Assets/Adventure/ImportChara/1069003.chapter.asset",
               kind="story", group="1069003"),
        _entry("Assets/Adventure/ImportChara/1114002.chapter.asset",
               kind="story", group="1114002"),
        _entry("Assets/Adventure/ImportChara/1001001.chapter.asset",
               kind="story", group="1001001"),
    ]})
    story = {"chapters": [{
        "area": "chara", "characterId": "1001001", "chapterAsset": "1001001",
        "episodes": [{"id": "1001001:1"}],
    }], "chara": {"characters": [{"characterId": "1001001", "chapterAsset": "1001001"}]}}
    units = [
        {"unitId": 1069003, "characterName": "セシア《前夜》", "unitName": "夜明けにみるユメ"},
        {"unitId": 1114002, "characterName": "ルヴィネ", "unitName": ""},
        {"unitId": 1001001, "characterName": "フィオナ", "unitName": "フィオナ"},
    ]

    added = _add_downloadable_story_placeholders(story, units, download_index, tmp_path)

    assert added == ["1069003", "1114002"]
    chapter = next(row for row in story["chapters"] if row["chapterAsset"] == "1069003")
    assert chapter["catalogOnly"] is True
    assert chapter["playable"] is False
    assert chapter["episodeCount"] == 0
    assert chapter["assets"]["cutin"] == ["1069003"]
    assert chapter["assets"]["still"] == ["st_1069003"]
    assert len(story["chapters"]) == 3
    assert _add_downloadable_story_placeholders(
        story, units, download_index, tmp_path
    ) == []


def test_program_without_trailing_text_does_not_invent_r18_episode(tmp_path):
    """普通多集程序在每集 endscenario 后都有文本,不能误判为 R18 追加集。"""
    story_dir = tmp_path / "story"
    story_dir.mkdir()
    instructions = []
    for index in range(1, 3):
        instructions.extend([
            {"op": "sprite", "args": ["", "", "title", "", "", "", "", "", "", "", "", "", f"第{index}話,第{index}集"]},
            {"op": "text", "args": ["キャラ", "本文"]},
            {"op": "endscenario", "args": []},
        ])
    _write(story_dir / "1124003.json", {"instructions": instructions})

    episodes, _ = _program_episodes(story_dir, "1124003")

    assert len(episodes) == 2
    assert [episode["scenarioNo"] for episode in episodes] == ["第1話", "第2話"]
    assert not any(episode["r18"] for episode in episodes)


def test_voice_coverage_separates_book_and_story_voice(tmp_path):
    """图鉴语音只统计 book 里的官方 ID;剧情语音仍按 ImportChara 统计。"""
    book = {
        "units": [
            {
                "unitId": 1001001,
                "characterId": 1001001,
                "characterName": "フィオナ",
                "unitName": "流星の姫君",
                "voices": [
                    {"id": "vo_c1001001_0001", "name": "あいさつ"},
                    {"id": "vo_c1001001_0002", "name": "自己紹介"},
                ],
            }
        ]
    }
    story = {"chapters": []}
    library_index = tmp_path / "index.json"
    download_index = tmp_path / "download.json"
    story_dir = tmp_path / "story"
    story_dir.mkdir()

    official_ready = "Assets/AssetBundles/Sound/Voice/1001001/vo_c1001001_0001.ogg"
    official_missing = "Assets/AssetBundles/Sound/Voice/1001001/vo_c1001001_0002.ogg"
    story_ready = "Assets/AssetBundles/Sound/Voice/ImportChara/1001001/a001_002_0277.ogg"
    unrelated_official = "Assets/AssetBundles/Sound/Voice/1001001/vo_z1001001_0001.ogg"
    _write(library_index, {"entries": [
        _entry(official_ready),
        _entry(story_ready),
    ]})
    _write(download_index, {"entries": [
        _entry(official_ready),
        _entry(official_missing),
        _entry(unrelated_official),
        _entry(story_ready),
    ]})

    coverage = _coverage(book, story, library_index, download_index, story_dir)

    assert coverage["categories"]["bookVoice"] == {
        "units": 1,
        "unitsWithMissing": 1,
        "entries": 2,
        "present": 1,
        "complete": 1,
        "missing": 1,
        "missingBundles": 1,
    }
    assert coverage["categories"]["voice"] == {
        "units": 1,
        "unitsWithMissing": 0,
        "entries": 1,
        "present": 1,
        "complete": 1,
        "missing": 0,
        "missingBundles": 0,
    }
    assert coverage["units"][0]["bookVoice"]["entries"] == 2
    assert coverage["units"][0]["voice"]["entries"] == 1


def test_write_ids_emits_both_voice_prefix_sets(tmp_path):
    """采集范围文件同时包含剧情语音与图鉴语音前缀。"""
    book = {"units": [{"unitId": 1001001}, {"unitId": 1002001}]}

    _write_ids(tmp_path, book)

    story_prefixes = (tmp_path / "prefix-voice.txt").read_text(encoding="utf-8")
    book_prefixes = (tmp_path / "prefix-book-voice.txt").read_text(encoding="utf-8")
    assert "Assets/AssetBundles/Sound/Voice/ImportChara/1001001/" in story_prefixes
    assert "Assets/AssetBundles/Sound/Voice/ImportChara/1002001/" in story_prefixes
    assert "Assets/AssetBundles/Sound/Voice/1001001/" in book_prefixes
    assert "Assets/AssetBundles/Sound/Voice/1002001/" in book_prefixes
    assert "ImportChara" not in book_prefixes


def _bgm_entry(stem):
    """构造一条 BGM 下载清单条目。"""
    return _entry(f"Assets/AssetBundles/Sound/Bgm/{stem}.ogg", kind="bgm")


def _write_story_dir(path, scripts):
    """把 ``{脚本名: 指令列表}`` 写成剧情脚本目录。"""
    path.mkdir(exist_ok=True)
    for name, instructions in scripts.items():
        _write(path / name, {"instructions": instructions})


def test_anim_coverage_counts_only_high_quality_general(tmp_path):
    """演出覆盖率只统计页面实际加载的 HighQuality/general 层。"""
    book = {"units": [{"unitId": 1001001, "characterId": 1, "characterName": "x", "unitName": "y"}]}
    story = {"chapters": []}
    library_index = tmp_path / "index.json"
    download_index = tmp_path / "download.json"
    story_dir = tmp_path / "story"
    story_dir.mkdir()
    hq = "Assets/AssetBundles/GachaCharaAnim/tf_1001001/HighQuality/general/a.skel.bytes"
    hq_adult = "Assets/AssetBundles/GachaCharaAnim/tf_1001001/HighQuality/adult/a.skel.bytes"
    lq = "Assets/AssetBundles/GachaCharaAnim/tf_1001001/LowQuality/general/a.skel.bytes"
    _write(library_index, {"entries": []})
    _write(download_index, {"entries": [
        _entry(hq, kind="anim", group="tf_1001001"),
        _entry(hq_adult, kind="anim", group="tf_1001001"),
        _entry(lq, kind="anim", group="tf_1001001"),
    ]})

    coverage = _coverage(book, story, library_index, download_index, story_dir)

    assert coverage["categories"]["anim"]["entries"] == 1
    assert coverage["units"][0]["anim"]["entries"] == 1


def test_chapter_asset_refs_normalizes_effect_instances(tmp_path):
    """章节素材把 AE 实例名归一成骨架组，避免下载清单 0 命中。"""
    story_dir = tmp_path / "story"
    story_dir.mkdir()
    _write(story_dir / "1067002.json", {"instructions": [
        {"op": "sprite", "args": ["AE_0181_1", "", "EffectF", "-555", "173", "", "", "AE_0181", "", "Keep"]},
        {"op": "sprite", "args": ["AE_0181_2", "", "EffectF", "-431", "173", "", "", "AE_0181", "", "Keep"]},
        {"op": "sprite", "args": ["AE_0141", "", "Wipe", "0", "0", "", "", "AE_0141", "", "Delete"]},
        {"op": "bg", "args": ["bg_adv_001_1"]},
        {"op": "se", "args": ["SE_2006"]},
        {"op": "text", "args": ["1067002", "", "a001_002_0277"]},
        {"op": "bgvoice", "args": ["b001_002_0068"]},
    ]})

    assert _chapter_asset_refs(story_dir, "1067002") == {
        "bg": ["bg_adv_001_1"],
        "se": ["SE_2006"],
        "ui": ["AE_0141", "AE_0181"],
        "voice": ["a001_002_0277"],
        "bgvoice": ["b001_002_0068"],
    }
    assert _chapter_asset_refs(story_dir, "MISSING") == {}


def test_write_story_groups_dedupes_and_sorts(tmp_path):
    """章节素材组去重后按名排序,共享组只出现一次。"""
    story = {"chapters": [
        {"assets": {"bg": ["bg_adv_001_1", "EM_001"], "cutin": ["1001001"]}},
        {"assets": {"bg": ["EM_001"], "still": ["st_1001001"]}},
    ]}

    written = _write_story_groups(tmp_path, story)

    assert written == 4
    assert (tmp_path / "ids-story.txt").read_text(encoding="utf-8").split() == [
        "1001001", "EM_001", "bg_adv_001_1", "st_1001001",
    ]


def test_write_story_groups_empty_and_junk(tmp_path):
    """没有章节或只有空值时写空文件,采集端据此跳过这一轮。"""
    assert _write_story_groups(tmp_path, {"chapters": []}) == 0
    assert (tmp_path / "ids-story.txt").read_text(encoding="utf-8") == ""
    assert _write_story_groups(tmp_path, {"chapters": [{"assets": {"bg": [""]}}]}) == 0
    assert _write_story_groups(tmp_path, {"chapters": [{"assets": None}]}) == 0
    assert (tmp_path / "ids-story.txt").read_text(encoding="utf-8") == ""


def test_write_bgm_prefixes_covers_intro_and_loop(tmp_path):
    """剧本曲名要同时带出 intro 与 loop 两条资源。"""
    story_dir = tmp_path / "story"
    _write_story_dir(story_dir, {
        "1.json": [{"op": "bgm", "args": ["BGM_A001"]}, {"op": "text", "args": ["x"]}],
    })
    download_index = tmp_path / "download.json"
    _write(download_index, {"entries": [
        _bgm_entry("BGM_A001_intro"),
        _bgm_entry("BGM_A001_loop"),
        _bgm_entry("BGM_A002_loop"),
    ]})

    names, keys, unmatched = _write_bgm_prefixes(tmp_path, story_dir, download_index)

    body = (tmp_path / "prefix-bgm.txt").read_text(encoding="utf-8")
    assert (names, keys, unmatched) == (1, 2, [])
    assert body.split() == [
        "Assets/AssetBundles/Sound/Bgm/BGM_A001_intro",
        "Assets/AssetBundles/Sound/Bgm/BGM_A001_loop",
    ]


def test_write_bgm_prefixes_takes_single_variant(tmp_path):
    """只有 loop 一条时不能因为缺 intro 而整曲漏收。"""
    story_dir = tmp_path / "story"
    _write_story_dir(story_dir, {"1.json": [{"op": "bgm", "args": ["BGM_B009"]}]})
    download_index = tmp_path / "download.json"
    _write(download_index, {"entries": [_bgm_entry("BGM_B009_loop")]})

    names, keys, unmatched = _write_bgm_prefixes(tmp_path, story_dir, download_index)

    assert (names, keys, unmatched) == (1, 1, [])
    assert (tmp_path / "prefix-bgm.txt").read_text(encoding="utf-8").split() == [
        "Assets/AssetBundles/Sound/Bgm/BGM_B009_loop",
    ]


def test_write_bgm_prefixes_matches_exact_stem_only(tmp_path):
    """``BGM_A001`` 不能顺带命中 ``BGM_A0010``。"""
    story_dir = tmp_path / "story"
    _write_story_dir(story_dir, {"1.json": [{"op": "bgm", "args": ["BGM_A001"]}]})
    download_index = tmp_path / "download.json"
    _write(download_index, {"entries": [
        _bgm_entry("BGM_A001_loop"),
        _bgm_entry("BGM_A0010_loop"),
    ]})

    _, keys, _ = _write_bgm_prefixes(tmp_path, story_dir, download_index)

    assert keys == 1
    assert "BGM_A0010" not in (tmp_path / "prefix-bgm.txt").read_text(encoding="utf-8")


def test_write_bgm_prefixes_reports_unknown_names(tmp_path):
    """清单里没有的曲名要报出来,不能静默变成空范围。"""
    story_dir = tmp_path / "story"
    _write_story_dir(story_dir, {"1.json": [{"op": "bgm", "args": ["BGM_ZZZZ"]}]})
    download_index = tmp_path / "download.json"
    _write(download_index, {"entries": [_bgm_entry("BGM_A001_loop")]})

    names, keys, unmatched = _write_bgm_prefixes(tmp_path, story_dir, download_index)

    assert (names, keys, unmatched) == (1, 0, ["BGM_ZZZZ"])
    assert (tmp_path / "prefix-bgm.txt").read_text(encoding="utf-8") == ""


def test_write_bgm_prefixes_empty_scope_and_bad_files(tmp_path):
    """没有脚本、空曲名、坏 JSON 都产出空文件而不是报错。"""
    story_dir = tmp_path / "story"
    _write_story_dir(story_dir, {
        "1.json": [{"op": "bgm", "args": [""]}, {"op": "stopbgm", "args": []}],
        "2.json": [{"op": "bgm"}],
    })
    (story_dir / "broken.json").write_text("{not json", encoding="utf-8")
    download_index = tmp_path / "download.json"
    _write(download_index, {"entries": [_bgm_entry("BGM_A001_loop")]})

    names, keys, unmatched = _write_bgm_prefixes(tmp_path, story_dir, download_index)

    assert (names, keys, unmatched) == (0, 0, [])
    assert (tmp_path / "prefix-bgm.txt").read_text(encoding="utf-8") == ""


def test_write_bgm_prefixes_dedupes_across_scripts(tmp_path):
    """同一曲名在多个章节出现只写一条。"""
    story_dir = tmp_path / "story"
    _write_story_dir(story_dir, {
        "1.json": [{"op": "bgm", "args": ["BGM_A001"]}],
        "2.json": [{"op": "bgm", "args": ["BGM_A001", "ignored"]}],
    })
    download_index = tmp_path / "download.json"
    _write(download_index, {"entries": [_bgm_entry("BGM_A001_loop")]})

    names, keys, _ = _write_bgm_prefixes(tmp_path, story_dir, download_index)

    assert (names, keys) == (1, 1)


def test_lister_units_reads_dump_and_ignores_broken_input(tmp_path):
    """持有单位表读出单位号索引;缺文件、坏 JSON、没有 unit_list 一律返回空表。"""
    path = tmp_path / "latest.json"
    _write(path, {"unit_list": [
        {"unit_id": 1037004, "camp": 1, "role": 5},
        {"unit_id": "1001001", "camp": 1, "role": 1},
        {"camp": 1},
        "junk",
    ]})

    units = _lister_units(path)

    assert sorted(units) == [1001001, 1037004]
    assert units[1001001]["camp"] == 1

    assert _lister_units(tmp_path / "missing.json") == {}
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    assert _lister_units(tmp_path / "broken.json") == {}
    _write(tmp_path / "nohits.json", {"units": []})
    assert _lister_units(tmp_path / "nohits.json") == {}
    _write(path, {"unit_list": [{"unit_id": True}, {"unit_id": 1.4}, {"unit_id": "bad"}, {"unit_id": "00001"}, {"unit_id": 42}]})
    assert list(_lister_units(path)) == [42]


def test_merge_lister_meta_fills_only_missing_fields():
    """图鉴已有的字段不动;只给图鉴未收录的单位补阵营/定位/名字。"""
    units = [
        {
            "unitId": 1001001, "characterId": 1, "illustId": 1001001,
            "camp": 1, "role": 1, "characterName": "フィオナ",
            "characterNameKana": "フィオナ", "fullName": "星見フィオナ",
            "unitName": "流星の姫君", "rarity": 3, "maxRarity": 5,
            "attrType": 1, "affiliation": 1, "affiliationList": [1],
            "constellation": 1, "schoolYear": 1, "club": "生徒会",
            "cv": "公式 CV", "birthday": "1月1日", "guardianStar": "公式星",
            "committee": "委員会", "hobby": "趣味", "profile": "公式简介",
        },
        {"unitId": 1037004, "camp": 0, "role": 0, "characterName": "", "fullName": "",
         "characterId": None, "illustId": 1037004, "rarity": 0, "maxRarity": 0,
         "attrType": 0, "affiliation": 0, "affiliationList": [], "constellation": None,
         "schoolYear": None, "club": None, "cv": "", "birthday": "", "guardianStar": "",
         "committee": "", "hobby": "", "profile": "", "unitName": ""},
        {"unitId": 1124003, "camp": 0, "role": 0, "characterName": "ラクシャ"},
    ]
    lister = {
        1001001: {
            "character_name": "别名", "camp": 3, "role": 5,
            "character_name_kana": "别名", "full_name": "別名",
            "unit_name": "别名", "unit_illust_id": 1001001,
            "rarity": 4, "max_rarity": 4, "attr_type": 4,
            "affiliation": 4, "affiliation_list": [4], "constellation": 4,
            "school_year": 4, "club": "别名社团", "cv": "别名 CV",
            "birthday": "2月2日", "guardian_star": "别名星",
            "committee": "别名委员会", "hobby": "别名兴趣", "profile": "别名简介",
        },
        1037004: {
            "character_id": 37, "character_name": "サラン《暴食》", "character_name_kana": "サラン",
            "full_name": "桜十路<style=p37>さくらじゅうじ</style>サラン《暴食》",
            "unit_name": "甘い幸せの魔将", "camp": 1, "role": 5, "rarity": 3, "max_rarity": 5,
            "attr_type": 5, "affiliation": 2, "affiliation_list": [2], "constellation": 2,
            "school_year": 2, "club": "", "cv": "春乃いろは", "birthday": "4月27日",
            "guardian_star": "ミラ", "committee": "給食委員会", "hobby": "お菓子作り",
            "profile": "本文", "unit_illust_id": 1037004,
        },
    }

    filled = _merge_lister_meta(units, lister)

    assert filled == [1037004]
    assert units[0]["camp"] == 1 and units[0]["characterName"] == "フィオナ"
    assert units[1]["camp"] == 1 and units[1]["role"] == 5
    assert units[1]["characterName"] == "サラン《暴食》"
    assert units[1]["fullName"] == "桜十路さくらじゅうじサラン《暴食》"
    assert units[1]["characterId"] == 37
    assert units[1]["affiliationList"] == [2]
    # 不在导出表里的单位原样保留。
    assert units[2] == {"unitId": 1124003, "camp": 0, "role": 0, "characterName": "ラクシャ"}
    assert _merge_lister_meta(units, {}) == []


def test_merge_lister_meta_fills_official_details_when_core_fields_exist():
    """基础图鉴字段齐全时仍从官方 UnitLister 补生日、守护星与 CV。"""
    units = [{
        "unitId": 1001001, "characterId": 1, "illustId": 1001001,
        "camp": 1, "role": 1, "characterName": "フィオナ",
        "characterNameKana": "フィオナ", "fullName": "星見フィオナ",
        "unitName": "流星の姫君", "rarity": 3, "maxRarity": 5,
        "attrType": 1, "affiliation": 1, "affiliationList": [1],
        "constellation": 1, "schoolYear": 1, "club": "生徒会",
        "cv": "", "birthday": "", "guardianStar": "",
        "committee": "委員会", "hobby": "趣味", "profile": "公式简介",
    }]
    lister = {1001001: {
        "camp": 1, "role": 1, "character_id": 1,
        "character_name": "フィオナ", "character_name_kana": "フィオナ",
        "full_name": "星見フィオナ", "unit_name": "流星の姫君",
        "unit_illust_id": 1001001, "rarity": 3, "max_rarity": 5,
        "attr_type": 1, "affiliation": 1, "affiliation_list": [1],
        "constellation": 1, "school_year": 1, "club": "生徒会",
        "cv": "公式 CV", "birthday": "1月1日", "guardian_star": "公式星",
        "committee": "委員会", "hobby": "趣味", "profile": "公式简介",
    }}

    filled = _merge_lister_meta(units, lister)

    assert filled == [1001001]
    assert units[0]["birthday"] == "1月1日"
    assert units[0]["guardianStar"] == "公式星"
    assert units[0]["cv"] == "公式 CV"


def test_voice_suffix_names_drops_conflicting_and_empty_names():
    """同名后缀才能复用;名字有分歧或为空的后缀一律不采用。"""
    units = [
        {"unitId": 1001001, "voices": [
            {"id": "vo_c1001001_0001", "name": "タイトルコール"},
            {"id": "vo_c1001001_0002", "name": "自己紹介"},
            {"id": "vo_c1001001_0099", "name": ""},
        ]},
        {"unitId": 1002001, "voices": [
            {"id": "vo_c1002001_0001", "name": "タイトルコール"},
            {"id": "vo_c1002001_0002", "name": "别称"},
            {"id": "vo_c1002001_0099", "name": "空名之外"},
        ]},
    ]

    names, order = _voice_suffix_names(units)

    assert names == {"0001": "タイトルコール", "0099": "空名之外"}
    assert order == ["0001", "0099"]
    assert _voice_suffix_names([]) == ({}, [])


def test_fill_unit_voices_rebuilds_missing_lists_in_canonical_order(tmp_path):
    """缺语音清单与有空占位的单位按官方声音合并,顺序跟图鉴一致,未映射后缀跳过。"""
    units = [
        {"unitId": 1001001, "voices": [
            {"id": "vo_c1001001_0002", "name": "自己紹介"},
            {"id": "vo_c1001001_0001", "name": "タイトルコール"},
        ]},
        {"unitId": 1037004, "voices": []},
        {"unitId": 1038004, "voices": [{"id": "", "name": "", "condition": "解放条件"}]},
        {"unitId": 1124003, "voices": []},
        {"unitId": 1145001, "voices": []},
    ]
    download_index = tmp_path / "download.json"
    _write(download_index, {"entries": [
        _entry("Assets/AssetBundles/Sound/Voice/1037004/vo_c1037004_0003.ogg"),
        _entry("Assets/AssetBundles/Sound/Voice/1037004/vo_c1037004_0001.ogg"),
        _entry("Assets/AssetBundles/Sound/Voice/1037004/vo_c1037004_0002.ogg"),
        _entry("Assets/AssetBundles/Sound/Voice/ImportChara/1037004/x.ogg"),
        _entry("Assets/AssetBundles/Sound/Voice/1038004/vo_c1038004_0002.ogg"),
        _entry("Assets/AssetBundles/Sound/Voice/1124003/vo_c1124003_0003.ogg"),
    ]})

    filled = _fill_unit_voices(units, download_index)

    assert filled == [1037004, 1038004]
    assert [voice["id"] for voice in units[1]["voices"]] == [
        "vo_c1037004_0002", "vo_c1037004_0001",
    ]
    assert units[1]["voices"][0] == {
        "name": "自己紹介", "id": "vo_c1037004_0002", "unlock": 1, "condition": None,
    }
    # 已有语音清单的单位不动。
    assert units[0]["voices"][0]["id"] == "vo_c1001001_0002"
    # 只有未映射后缀时保持空,不硬凑标题。
    assert units[3]["voices"] == []
    # 清单里没有该单位的文件也不动。
    assert units[4]["voices"] == []
    # 缺清单文件时安静返回。
    assert _fill_unit_voices(units, tmp_path / "missing.json") == []


def test_book_totals_and_group_characters_cover_empty_and_unassigned():
    """统计与角色归组覆盖空册、没有角色 ID 的单位和重复角色。"""
    counts, camps = _book_totals([], [])
    assert counts == {"units": 0, "characters": 0, "names": 0, "voices": 0}
    assert camps == []

    units = [
        {"unitId": 1001001, "characterId": 1, "characterName": "フィオナ", "camp": 1,
         "campName": "人族", "voices": [{"id": "a"}]},
        {"unitId": 1001005, "characterId": 1, "characterName": "フィオナ《魔王》", "camp": 3,
         "campName": "", "voices": []},
        {"unitId": 1034003, "characterId": None, "characterName": "", "camp": 0,
         "campName": "", "voices": [{"id": "b"}, {"id": "c"}]},
    ]

    characters = _group_characters(units)
    counts, camps = _book_totals(units, characters)

    assert len(characters) == 1
    assert characters[0]["unitIds"] == [1001001, 1001005]
    assert characters[0]["names"] == ["フィオナ", "フィオナ《魔王》"]
    assert counts == {"units": 3, "characters": 1, "names": 2, "voices": 3}
    assert camps == [
        {"id": 0, "name": "", "unitCount": 1},
        {"id": 1, "name": "人族", "unitCount": 1},
        {"id": 3, "name": "", "unitCount": 1},
    ]


def test_character_id_for_maps_seven_and_eight_digit_segments():
    """7 位号取第 3–5 位,8 位特殊号段取前 3 位,认不出的号段返回 None。"""
    assert _character_id_for(1001001) == 1
    assert _character_id_for(1124003) == 124
    assert _character_id_for(600102) == 6
    assert _character_id_for(12345678) == 123
    assert _character_id_for(999) is None


def test_infer_missing_camp_requires_unique_sibling_camp():
    """同角色已知阵营唯一才推断;跨阵营变体与没有角色号的单位保持空缺。"""
    units = [
        {"unitId": 1038001, "characterId": 38, "camp": 2},
        {"unitId": 1038004, "characterId": 38, "camp": 0},
        {"unitId": 1001001, "characterId": 1, "camp": 1},
        {"unitId": 1001005, "characterId": 1, "camp": 3},
        {"unitId": 1001006, "characterId": 1, "camp": 0},
        {"unitId": 1034003, "characterId": None, "camp": 0},
    ]

    filled = _infer_missing_camp(units)

    assert filled == [1038004]
    assert units[1]["camp"] == 2
    # 同角色存在跨阵营变体时不猜。
    assert units[4]["camp"] == 0
    assert units[5]["camp"] == 0


def test_main_uses_versioned_index_and_story_under_game_tree(tmp_path, monkeypatch):
    """离线导入从游戏树索引与 story/ 读取当前数据。"""
    offline_root = tmp_path / "offline"
    plugin = offline_root / "BepInEx" / "plugins" / "OfflineSnapshot"
    plugin.mkdir(parents=True)
    community_roster = tmp_path / "data" / "cache" / "tskx" / "roster.json"
    community_roster.parent.mkdir(parents=True)
    _write(community_roster, {"units": [
        {"unitId": 1002003, "characterName": "社区名字", "unitName": "社区称号",
         "camp": 9, "role": 9, "release": "2026-01-01"},
        {"unitId": 1003002, "characterName": "社区新角色", "unitName": "社区称号",
         "release": "2026-01-02"},
        {"unitId": 600102, "characterName": "目录无资源", "unitName": "社区称号",
         "release": "2026-01-03"},
    ]})
    library = tmp_path / "library"
    library.mkdir()
    writer = GenerationWriter(library, "tskx", "g0001")
    index = writer.write_index(schema.SourceRef("v1", "flat-source"), [])
    assert writer.verify_staging().ok
    writer.publish()
    game_root = library / "tskx"
    (game_root / "story").mkdir()
    out_dir = tmp_path / "out"
    download_index = tmp_path / "download.json"
    source_asset_version = "a" * 64 + "-" + "b" * 64
    catalog_hash = "a6efbc1e3f706a0189633ed19b101743"
    _write(download_index, {
        "schema": 1,
        "game": "tskx",
        "source_asset_version": source_asset_version,
        "catalog_hash": catalog_hash,
        "unitResourceIds": ["1002003", "1003002"],
        "entries": [
            _entry(
                "Assets/AssetBundles/Characters/HighQuality/general/"
                "ch_1002003/ch_1002003_c.png",
                kind="chara",
                group="ch_1002003",
            ),
            _entry(
                "Assets/Adventure/ImportChara/custom-story.chapter.asset",
                kind="story",
                group="1003002",
            ),
        ],
    })

    observed = {}
    monkeypatch.setattr(import_offline_module, "_load_book", lambda _path: {
        "source": {
            "kind": "offline-picture-book",
            "game": "tskx",
            "assetHash": "retained",
            "officialUnitIds": ["1001001", "600102"],
        },
        "units": [
            {"unitId": 1001001, "characterId": 1, "characterName": "普通单位",
             "unitName": "普通称号", "camp": 1, "role": 1, "voices": []},
            {"unitId": 1002003, "characterId": 2, "characterName": "",
             "unitName": "", "camp": 0, "role": 0, "voices": []},
        ],
    })
    def catalog_new_units(_units, _download, story_dir):
        observed["catalog_story_dir"] = story_dir
        return []

    def load_story(_plugin, story_dir):
        observed["load_story_dir"] = story_dir
        return {"chapters": [], "episodes": [], "chara": {"characters": []}, "libraryOnly": []}

    monkeypatch.setattr(import_offline_module, "_catalog_new_units", catalog_new_units)
    monkeypatch.setattr(import_offline_module, "_lister_units", lambda _path: {})
    monkeypatch.setattr(import_offline_module, "_infer_missing_camp", lambda _units: [])
    monkeypatch.setattr(import_offline_module, "_fill_unit_voices", lambda _units, _path: [])
    monkeypatch.setattr(import_offline_module, "_group_characters", lambda _units: [])
    monkeypatch.setattr(
        import_offline_module,
        "_book_totals",
        lambda _units, _characters: ({"units": 0, "characters": 0, "names": 0}, []),
    )
    monkeypatch.setattr(import_offline_module, "_load_story", load_story)
    category = {"entries": 0, "present": 0, "missing": 0, "missingBundles": 0}
    monkeypatch.setattr(
        import_offline_module,
        "_coverage",
        lambda _book, _story, library_index, _download, story_dir: (
            observed.update(library_index=library_index, coverage_story_dir=story_dir)
            or {"categories": {name: dict(category) for name in ("chara", "voice", "bookVoice", "cutin", "anim")}}
        ),
    )
    monkeypatch.setattr(
        import_offline_module,
        "_write_summary",
        lambda out, _book, _story, _coverage: (out / "summary.md").write_text("test", encoding="utf-8"),
    )
    monkeypatch.setattr(import_offline_module, "_write_ids", lambda *_args: None)
    monkeypatch.setattr(import_offline_module, "_write_story_groups", lambda *_args: 0)
    monkeypatch.setattr(import_offline_module, "_write_bgm_prefixes", lambda *_args: (0, 0, []))
    monkeypatch.setattr(
        "sys.argv",
        [
            "import_offline.py",
            "--offline-root",
            str(offline_root),
            "--library-root",
            str(library),
            "--download-index",
            str(download_index),
            "--out",
            str(out_dir),
        ],
    )
    monkeypatch.chdir(tmp_path)

    assert import_offline_module.main() == 0

    assert observed["library_index"] == library / "tskx" / "index" / f"{index.generation}.json"
    assert observed["catalog_story_dir"] == game_root / "story"
    assert observed["load_story_dir"] == game_root / "story"
    assert observed["coverage_story_dir"] == game_root / "story"

    output_book = json.loads((out_dir / "book.json").read_text(encoding="utf-8"))
    units = {unit["unitId"]: unit for unit in output_book["units"]}
    assert list(units) == [1002003]
    assert output_book["source"] == {
        "kind": "offline-picture-book",
        "game": "tskx",
        "assetHash": "retained",
        "officialUnitIds": ["1002003", "1003002"],
        "qualifiedUnitIds": ["1002003"],
    }
    assert units[1002003]["characterName"] == ""
    assert units[1002003]["unitName"] == ""
    assert units[1002003]["camp"] == 0
    assert units[1002003]["role"] == 0
    assert "release" not in units[1002003]

    def rerun(download_path, book_units):
        monkeypatch.setattr(import_offline_module, "_load_book", lambda _path: {
            "source": {
                "kind": "offline-picture-book",
                "game": "tskx",
                "assetHash": "retained-on-rerun",
                "officialUnitIds": ["600102"],
            },
            "units": book_units,
        })
        monkeypatch.setattr(
            "sys.argv",
            [
                "import_offline.py",
                "--offline-root", str(offline_root),
                "--library-root", str(library),
                "--download-index", str(download_path),
                "--out", str(out_dir),
            ],
        )
        assert import_offline_module.main() == 0
        return json.loads((out_dir / "book.json").read_text(encoding="utf-8"))

    empty_book = rerun(download_index, [])
    assert empty_book["units"] == []
    assert empty_book["source"]["officialUnitIds"] == ["1002003", "1003002"]

    def catalog_candidate_units(_units, _download, story_dir):
        observed["catalog_candidate_returned"] = True
        observed["catalog_candidate_story_dir"] = story_dir
        return [{
            "unitId": 1003002,
            "characterId": None,
            "characterName": "清单候选角色",
            "unitName": "",
            "_episodes": [],
        }]

    for name, content in (
        ("missing", None),
        ("broken", "{not json"),
        ("empty", json.dumps({
            "schema": 1,
            "game": "tskx",
            "source_asset_version": source_asset_version,
            "catalog_hash": catalog_hash,
            "entries": [],
        })),
        ("missing-coverage", json.dumps({
            "schema": 1,
            "game": "tskx",
            "source_asset_version": source_asset_version,
            "catalog_hash": catalog_hash,
            "entries": [_entry("Assets/AssetBundles/Sound/Voice/600102/voice.ogg")],
        })),
        ("bad-coverage", json.dumps({
            "schema": 1,
            "game": "tskx",
            "source_asset_version": source_asset_version,
            "catalog_hash": catalog_hash,
            "unitResourceIds": [600102],
            "entries": [_entry("Assets/AssetBundles/Sound/Voice/600102/voice.ogg")],
        })),
        ("bad-game", json.dumps({
            "schema": 1,
            "game": "other",
            "source_asset_version": source_asset_version,
            "catalog_hash": catalog_hash,
            "unitResourceIds": [],
            "entries": [],
        })),
        ("bad-source", json.dumps({
            "schema": 1,
            "game": "tskx",
            "source_asset_version": "v1",
            "catalog_hash": catalog_hash,
            "unitResourceIds": [],
            "entries": [],
        })),
        ("bad-schema", json.dumps({
            "schema": 2,
            "game": "tskx",
            "source_asset_version": source_asset_version,
            "catalog_hash": catalog_hash,
            "unitResourceIds": [],
            "entries": [],
        })),
    ):
        unusable_index = tmp_path / f"{name}.download.json"
        if content is not None:
            unusable_index.write_text(content, encoding="utf-8")
        monkeypatch.setattr(
            import_offline_module,
            "_catalog_new_units",
            catalog_candidate_units if name == "missing-coverage" else catalog_new_units,
        )
        output = rerun(
            unusable_index,
            [{"unitId": 600102, "characterName": "离线图鉴记录", "unitName": "", "voices": []}],
        )
        assert output["source"] == {
            "kind": "offline-picture-book",
            "game": "tskx",
            "assetHash": "retained-on-rerun",
        }
        assert output["units"] == [
            {"unitId": 600102, "characterName": "离线图鉴记录", "unitName": "", "voices": []}
        ]
    assert observed["catalog_candidate_returned"] is True
    assert observed["catalog_candidate_story_dir"] == game_root / "story"

    empty_coverage_index = tmp_path / "empty-coverage.download.json"
    _write(empty_coverage_index, {
        "schema": 1,
        "game": "tskx",
        "source_asset_version": source_asset_version,
        "catalog_hash": catalog_hash,
        "unitResourceIds": [],
        "entries": [],
    })
    monkeypatch.setattr(
        import_offline_module, "_catalog_new_units", catalog_candidate_units
    )
    output = rerun(
        empty_coverage_index,
        [{"unitId": 600102, "characterName": "离线图鉴记录", "unitName": "", "voices": []}],
    )
    assert output["units"] == []
    assert output["source"]["officialUnitIds"] == []

    malformed_index = tmp_path / "malformed-entries.download.json"
    _write(malformed_index, {
        "schema": 1,
        "game": "tskx",
        "source_asset_version": source_asset_version,
        "catalog_hash": catalog_hash,
        "unitResourceIds": [],
        "entries": [None],
    })
    assert import_offline_module._official_unit_resource_ids(malformed_index) is None


def test_fill_unit_voices_appends_missing_entries_to_existing_lists(tmp_path):
    """已有语音的单位也要补上官方新增条目,重复后缀不重复添加。"""
    units = [
        {"unitId": 1001001, "voices": [
            {"id": "vo_c1001001_0001", "name": "タイトルコール"},
        ]},
        {"unitId": 1002001, "voices": [{"id": "vo_c1002001_0001", "name": "タイトルコール"}]},
        {"unitId": 1003001, "voices": [
            {"id": "vo_c1003001_0001", "name": "タイトルコール"},
            {"id": "vo_c1003001_0002", "name": "自己紹介"},
        ]},
    ]
    download_index = tmp_path / "download.json"
    _write(download_index, {"entries": [
        _entry("Assets/AssetBundles/Sound/Voice/1001001/vo_c1001001_0001.ogg"),
        _entry("Assets/AssetBundles/Sound/Voice/1001001/vo_c1001001_0002.ogg"),
    ]})

    filled = _fill_unit_voices(units, download_index)

    assert filled == [1001001]
    assert [voice["id"] for voice in units[0]["voices"]] == [
        "vo_c1001001_0001", "vo_c1001001_0002",
    ]
    assert units[0]["voices"][1]["name"] == "自己紹介"
    assert _fill_unit_voices([], download_index) == []


def test_fill_unit_voices_prunes_unofficial_ids_and_preserves_placeholders(tmp_path):
    """按单位官方文件清理过期 ID，保留占位，并补入清单新增条目。"""
    units = [
        {"unitId": 1001001, "voices": [
            {"id": "vo_c1001001_0001", "name": "タイトルコール"},
            {"id": "vo_c1001001_0900", "name": "旧语音"},
            {"id": "", "name": "", "condition": "解放条件"},
            {"id": "invalid-id", "name": "未知占位"},
        ]},
        {"unitId": 1002001, "voices": [
            {"id": "vo_c1002001_0001", "name": "タイトルコール"},
            {"id": "vo_c1002001_0002", "name": "自己紹介"},
        ]},
    ]
    download_index = tmp_path / "download.json"
    _write(download_index, {"entries": [
        _entry("Assets/AssetBundles/Sound/Voice/1001001/vo_c1001001_0001.ogg"),
        _entry("Assets/AssetBundles/Sound/Voice/1001001/vo_c1001001_0002.ogg"),
    ]})

    changed = _fill_unit_voices(units, download_index)

    assert changed == [1001001]
    assert [voice["id"] for voice in units[0]["voices"]] == [
        "vo_c1001001_0001", "", "invalid-id", "vo_c1001001_0002",
    ]
    assert units[0]["voices"][-1] == {
        "name": "自己紹介", "id": "vo_c1001001_0002", "unlock": 1, "condition": None,
    }
    unchanged = json.loads(json.dumps(units))
    assert _fill_unit_voices(units, tmp_path / "missing.json") == []
    assert units == unchanged
