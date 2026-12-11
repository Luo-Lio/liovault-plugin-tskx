# -*- coding: utf-8 -*-
"""TSKX 更新后的图鉴派生：只把真实单位写进角色目录。"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.library.schema import IndexEntry, LibraryFile
from games.tskx.import_package import merge_book, merge_story
from games.tskx.module import TskxModule
from games.tskx.unit_evidence import character_art_units, qualified_rows


def _icon(unit_id: str, thumb: str = "Thumb_001") -> IndexEntry:
    """构造一条头像索引条目；``merge_book`` 只需要 key/kind/group。"""
    return IndexEntry(
        key=f"Assets/AssetBundles/Sprites/Chara/{thumb}/chara_{unit_id}_2_1.png",
        kind="icon",
        group=f"chara_{unit_id}_2_1",
        tags=[],
        files=[],
        source_bundles=[],
        depends_on=[],
        complete=True,
        ext={},
    )


def _book() -> dict:
    """角色 69 已有两套服装的图鉴底稿。"""
    return {
        "schema": 1,
        "source": {"game": "tskx"},
        "camps": [{"id": 1, "name": "人間"}],
        "units": [
            {
                "unitId": 1069001, "illustId": 1069001, "characterId": 69,
                "characterName": "セシア", "fullName": "セシア",
                "unitName": "万成の幼天使", "rarity": 3, "camp": 1,
                "voices": [], "isGet": True,
            },
            {
                "unitId": 1069002, "illustId": 1069002, "characterId": 69,
                "characterName": "セシア", "fullName": "セシア",
                "unitName": "二代目・三太九郎", "rarity": 3, "camp": 1,
                "voices": [], "isGet": True,
            },
        ],
        "characters": [{
            "characterId": 69,
            "name": "セシア",
            "names": ["セシア"],
            "unitIds": [1069001, 1069002],
            "unitCount": 2,
        }],
    }


def _story_entry(chapter_asset: str) -> IndexEntry:
    return IndexEntry(
        key=f"Assets/AssetBundles/Story/{chapter_asset}.asset",
        kind="story",
        group=chapter_asset,
        tags=[],
        files=[],
        source_bundles=[],
        depends_on=[],
        complete=True,
        ext={},
    )


def _chapter_entry(chapter_asset: str, bundle: str) -> IndexEntry:
    return IndexEntry(
        key=f"Assets/Adventure/ImportChara/{chapter_asset}.chapter.asset",
        kind="story",
        group=chapter_asset,
        tags=[],
        files=[LibraryFile(f"assets/{chapter_asset}.asset", "text", 1, "0" * 64)],
        source_bundles=[{"name": bundle, "sha256": "1" * 64}],
        depends_on=[],
        complete=True,
        ext={},
    )


def _still(unit_id: str) -> IndexEntry:
    return IndexEntry(
        key=f"Assets/AssetBundles/Stills/st_{unit_id}/st_{unit_id}.png",
        kind="chara",
        group=f"st_{unit_id}",
        tags=[],
        files=[],
        source_bundles=[],
        depends_on=[],
        complete=True,
        ext={},
    )


def _sd(unit_id: str, *, sprites: bool = False) -> IndexEntry:
    if sprites:
        key = f"Assets/AssetBundles/Sprites/Chara/Thumb_001/sd_{unit_id}_1_1.png"
        kind, group = "icon", f"sd_{unit_id}_1_1"
    else:
        key = f"Assets/AssetBundles/CharactersSD/sd_{unit_id}/sd_{unit_id}.png"
        kind, group = "chara", f"sd_{unit_id}"
    return IndexEntry(
        key=key,
        kind=kind,
        group=group,
        tags=[],
        files=[],
        source_bundles=[],
        depends_on=[],
        complete=True,
        ext={},
    )


def _portrait(unit_id: str) -> IndexEntry:
    return IndexEntry(
        key=f"Assets/AssetBundles/Characters/HighQuality/general/ch_{unit_id}/ch_{unit_id}.png",
        kind="chara",
        group=f"ch_{unit_id}",
        tags=[],
        files=[],
        source_bundles=[],
        depends_on=[],
        complete=True,
        ext={},
    )


def _cutin(unit_id: str) -> IndexEntry:
    return IndexEntry(
        key=f"Assets/AssetBundles/Cutin/Characters/HighQuality/general/{unit_id}/bc_{unit_id}.png",
        kind="cutin",
        group=f"bc_{unit_id}",
        tags=[],
        files=[],
        source_bundles=[],
        depends_on=[],
        complete=True,
        ext={},
    )


def _program_entry(chapter_asset: str, bundle: str) -> IndexEntry:
    return IndexEntry(
        key=f"story/{chapter_asset}.json",
        kind="other",
        group="story",
        tags=["story-program"],
        files=[LibraryFile(f"story/{chapter_asset}.json", "text", 1, "2" * 64)],
        source_bundles=[{"name": bundle, "sha256": "a" * 64}],
        depends_on=[],
        complete=True,
        ext={"chapter": chapter_asset, "commands": 2},
    )


def _story_chapter(episodes: list[dict]) -> dict:
    return {
        "area": "main",
        "partNumber": 1,
        "chapterNo": 1,
        "chapterAsset": "MainScenario0001",
        "title": "プロローグ",
        "playable": True,
        "episodes": episodes,
    }


def _index(entries: list[IndexEntry]) -> SimpleNamespace:
    """构造 ``build_derived`` 需要的代际索引形态。"""
    return SimpleNamespace(
        schema=1,
        game="tskx",
        generation="g0001",
        source=SimpleNamespace(asset_version="v1"),
        entries=entries,
    )


def _complete_download_manifest(**overrides) -> dict:
    """构造满足 TSKX 官方完整快照契约的下载清单。"""
    manifest = {
        "schema": 1,
        "game": "tskx",
        "source_asset_version": "a" * 64 + "-" + "b" * 64,
        "catalog_hash": "official",
        "unitResourceIds": ["1001001"],
        "entries": [{
            "key": "Assets/Adventure/ImportChara/1001001.chapter.asset",
            "kind": "story",
            "group": "1001001",
        }],
    }
    manifest.update(overrides)
    return manifest


def test_program_episodes_splits_activity_without_title_card_by_ending():
    program = {"instructions": [
        {"op": "label", "args": ["story000101"], "line": 1},
        {"op": "text", "args": ["", "活动剧情第一集"], "line": 2},
        {"op": "endscenario", "args": [], "line": 3},
        {"op": "label", "args": ["story000102"], "line": 4},
        {"op": "text", "args": ["", "活动剧情第二集"], "line": 5},
        {"op": "endscenario", "args": [], "line": 6},
    ]}

    episodes = TskxModule._program_episodes(
        "StoryEventScenario0042", "event", program, event_id=200042
    )

    assert [episode["id"] for episode in episodes] == [
        "StoryEventScenario0042:1", "StoryEventScenario0042:2",
    ]
    assert [episode["scenarioNo"] for episode in episodes] == ["第1話", "第2話"]
    assert all(episode["eventId"] == 200042 for episode in episodes)
    assert all(episode["playable"] is True for episode in episodes)


def test_program_episodes_merges_cleanup_only_duplicate_ending():
    program = {"instructions": [
        {"op": "text", "args": ["", "第一集"], "line": 1},
        {"op": "endscenario", "args": [], "line": 2},
        {"op": "fadeout", "args": [], "line": 3},
        {"op": "wait", "args": [0.5], "line": 4},
        {"op": "endscenario", "args": [], "line": 5},
        {"op": "text", "args": ["", "第二集"], "line": 6},
        {"op": "endscenario", "args": [], "line": 7},
    ]}

    episodes = TskxModule._program_episodes(
        "StoryEventScenario0042", "event", program, event_id=200042
    )

    assert len(episodes) == 2


def test_program_episodes_keeps_unknown_activity_as_single_resource():
    program = {"instructions": [
        {"op": "text", "args": ["", "活动剧情正文"], "line": 1},
        {"op": "endscenario", "args": [], "line": 2},
        {"op": "text", "args": ["", "另一段"], "line": 3},
        {"op": "endscenario", "args": [], "line": 4},
    ]}

    episodes = TskxModule._program_episodes("StoryEventScenario0042", "event", program)

    assert len(episodes) == 1
    assert episodes[0]["id"] == "StoryEventScenario0042:1"
    assert episodes[0]["scenarioNo"] == "第1話"


def test_program_episodes_keeps_title_card_episode_without_synthetic_duplicate():
    program = {"instructions": [
        {"op": "sprite", "args": [
            "Title", "", "title", "", "", "", "", "", "", "", "", "",
            "第１話,活动标题,P", "", "", "",
        ], "line": 1},
        {"op": "text", "args": ["", "活动剧情正文"], "line": 2},
        {"op": "endscenario", "args": [], "line": 3},
    ]}

    episodes = TskxModule._program_episodes("StoryEventScenario0042", "event", program)

    assert len(episodes) == 1
    assert episodes[0]["id"] == "StoryEventScenario0042:第１話"
    assert episodes[0]["title"] == "活动标题"


def test_program_episodes_does_not_synthesize_for_non_text_performance():
    program = {"instructions": [
        {"op": "sprite", "args": ["effect"], "line": 1},
        {"op": "endscenario", "args": [], "line": 2},
    ]}

    assert TskxModule._program_episodes("SubjugationEventScenario0041", "event", program) == []


@pytest.mark.parametrize("evidence", ["character-chapter", "character-art"])
def test_fill_character_chapter_units_takes_speaker_and_manifest_voices(evidence: str):
    """章证据或美术证据的新单位都从清单补语音，并在可用时补说话人名。"""
    module = TskxModule(
        official_unit_ids=["1048004"],
        download_manifest={
            "entries": [
                {"kind": "voice", "group": "vo_c1048004_0001",
                 "key": "Assets/AssetBundles/Sound/Voice/1048004/vo_c1048004_0001.ogg"},
                {"kind": "voice", "group": "a0484_042_000350",
                 "key": "Assets/AssetBundles/Sound/Voice/ImportChara/1048004/a0484_042_000350.ogg"},
            ],
        },
        update_task=True,
    )
    module._update_story_rows = [{
        "area": "chara", "chapterAsset": "1048004",
        "speakers": {"マハムート": 256, "クロト": 28},
    }]
    units = {"1048004": {
        "unitId": 1048004, "characterName": "", "voices": [],
        "unitEvidence": evidence,
    }}
    module._fill_character_chapter_units(units)
    unit = units["1048004"]
    assert unit["characterName"] == "マハムート"
    assert unit["characterId"] == 48
    assert [voice["id"] for voice in unit["voices"]] == ["vo_c1048004_0001"]
    assert unit["voices"][0]["name"] == "未命名语音（0001）"


def test_fill_character_chapter_units_reuses_suffix_names_and_skips_story_voices():
    """新单位按后缀复用旧图鉴名，只保留 vo_c，剧情语音和文件名不混进列表。"""
    module = TskxModule(
        official_unit_ids=["1090001", "1090003"],
        download_manifest={"entries": [
            {"kind": "voice", "group": "vo_c1090003_0001",
             "key": "Assets/AssetBundles/Sound/Voice/1090003/vo_c1090003_0001.ogg"},
            {"kind": "voice", "group": "vo_c1090003_0003",
             "key": "Assets/AssetBundles/Sound/Voice/1090003/vo_c1090003_0003.ogg"},
            {"kind": "voice", "group": "vo_h1090003_0001",
             "key": "Assets/AssetBundles/Sound/Voice/1090003/vo_h1090003_0001.ogg"},
            {"kind": "voice", "group": "vo_z1090003_0001",
             "key": "Assets/AssetBundles/Sound/Voice/1090003/vo_z1090003_0001.ogg"},
        ]},
    )
    units = {
        "1090001": {
            "unitId": 1090001, "characterId": 90, "characterName": "メイプル",
            "unitEvidence": "picture-book",
            "voices": [{"id": "vo_c1090001_0001", "name": "タイトルコール"}],
        },
        "1090003": {
            "unitId": 1090003, "characterId": None, "characterName": "",
            "unitEvidence": "character-chapter",
            "voices": [
                {"id": "vo_c1090003_0001", "name": "vo_c1090003_0001"},
                {"id": "vo_h1090003_0001", "name": "vo_h1090003_0001"},
                {"id": "vo_z1090003_0001", "name": "vo_z1090003_0001"},
            ],
        },
    }

    module._fill_character_chapter_units(units)

    unit = units["1090003"]
    assert unit["characterId"] == 90
    assert [voice["id"] for voice in unit["voices"]] == [
        "vo_c1090003_0001", "vo_c1090003_0003",
    ]
    assert [voice["name"] for voice in unit["voices"]] == [
        "タイトルコール", "未命名语音（0003）",
    ]


def test_merge_book_folds_character_chapter_unit_by_derived_character_id():
    """只有角色章佐证的新服装也按单位号并入同一角色组。"""
    book = {
        "schema": 1,
        "source": {"game": "tskx", "officialUnitIds": ["1090001", "1090003"]},
        "camps": [],
        "units": [{
            "unitId": 1090001, "illustId": 1090001, "characterId": 90,
            "characterName": "メイプル", "unitName": "自称・妹魔王",
            "isGet": True, "voices": [],
        }],
        "characters": [],
    }
    entries = [_icon("1090001"), _chapter_entry("1090003", "bundle-1090003")]

    merged = merge_book(book, None, entries)

    units = {str(row["unitId"]): row for row in merged["units"]}
    assert units["1090003"]["characterId"] == 90
    assert merged["characters"] == [{
        "characterId": 90, "name": "メイプル", "names": ["メイプル"],
        "unitIds": [1090001, 1090003], "unitCount": 2,
    }]


def test_merge_book_normalizes_package_voice_names_and_drops_story_voices():
    """旧资源包里的原始语音名按后缀补齐，vo_h/vo_z 不进入图鉴列表。"""
    book = {
        "schema": 1,
        "source": {"game": "tskx", "officialUnitIds": ["1090001", "1090003"]},
        "camps": [],
        "units": [
            {
                "unitId": 1090001, "illustId": 1090001, "characterId": 90,
                "characterName": "メイプル", "unitName": "自称・妹魔王",
                "isGet": True,
                "voices": [{
                    "id": "vo_c1090001_0001", "name": "タイトルコール",
                    "unlock": 1, "condition": None,
                }],
            },
            {
                "unitId": 1090003, "illustId": 1090003, "characterId": None,
                "characterName": "", "unitEvidence": "character-chapter",
                "voices": [
                    {"id": "vo_c1090003_0001", "name": "vo_c1090003_0001",
                     "unlock": 1, "condition": None},
                    {"id": "vo_c1090003_0003", "name": "vo_c1090003_0003",
                     "unlock": 2, "condition": "親愛度Lvを2にする"},
                    {"id": "vo_h1090003_0001", "name": "vo_h1090003_0001",
                     "unlock": 1, "condition": None},
                ],
            },
        ],
        "characters": [],
    }
    entries = [_icon("1090001"), _chapter_entry("1090003", "bundle-1090003")]

    merged = merge_book(book, None, entries)

    unit = {str(row["unitId"]): row for row in merged["units"]}["1090003"]
    assert unit["characterId"] == 90
    assert [voice["id"] for voice in unit["voices"]] == [
        "vo_c1090003_0001", "vo_c1090003_0003",
    ]
    assert [voice["name"] for voice in unit["voices"]] == [
        "タイトルコール", "未命名语音（0003）",
    ]
    assert unit["voices"][1]["condition"] == "親愛度Lvを2にする"


def test_fill_character_chapter_units_uses_catalog_speakers_when_rows_omit_them():
    """更新行只保留程序与状态，说话人要从章节目录的统计表补名。"""
    module = TskxModule(
        official_unit_ids=["1048004"],
        download_manifest={"entries": []},
        update_task=True,
    )
    module._update_story_rows = [{
        "area": "chara", "chapterAsset": "1048004", "title": "マムと恋人のクリスマス",
    }]
    module._chapter_speakers = {"1048004": {"マハムート": 256, "クロト": 28}}
    units = {"1048004": {
        "unitId": 1048004, "characterName": "", "voices": [],
        "unitEvidence": "character-chapter",
    }}

    module._fill_character_chapter_units(units)

    assert units["1048004"]["characterName"] == "マハムート"


def test_character_art_units_requires_single_avatar_and_still_or_sd():
    avatar_and_still = _icon("1001001")
    still = _still("1001001")
    avatar_and_sd = {
        "kind": "icon",
        "key": "Assets/AssetBundles/Sprites/Chara/Thumb_001/chara_1001002_2_1.png",
    }
    sd = {
        "kind": "icon",
        "key": "Assets/AssetBundles/Sprites/Chara/Thumb_001/sd_1001002_1_1.png",
    }
    entries = [
        avatar_and_still, still, avatar_and_sd, sd,
        _icon("1001003"),
        _icon("1001004"), _portrait("1001004"),
        _icon("1001005"), _cutin("1001005"),
        _icon("1001006", thumb="Thumb_006"), _still("1001006"),
        _icon("12345678"), _still("12345678"),
        _icon("123456"), _still("123456"),
    ]

    assert character_art_units(entries) == {"1001001", "1001002", "12345678"}


def test_character_art_units_accepts_thumb_006_for_official_unit():
    """Thumb_006 头像只对官方单位表内的单位生效，杂兵仍被排除。"""
    entries = [_icon("1004001", thumb="Thumb_006"), _still("1004001")]

    assert character_art_units(entries) == set()
    assert character_art_units(entries, official={"1004001"}) == {"1004001"}
    assert character_art_units(entries, official={"1001001"}) == set()


def test_build_derived_adds_official_complete_art_without_download(tmp_path: Path):
    """官方清单里有完整角色美术、本代尚未下载时，角色目录也要建卡。"""
    manifest = _complete_download_manifest(
        unitResourceIds=["1004001"],
        entries=[
            {
                "key": "Assets/AssetBundles/Sprites/Chara/Thumb_006/"
                       "chara_1004001_2_1.png",
                "kind": "icon",
                "group": "chara_1004001_2_1",
            },
            {
                "key": "Assets/AssetBundles/Stills/st_1004001/st_1004001.png",
                "kind": "chara",
                "group": "st_1004001",
            },
        ],
    )
    module = TskxModule(
        download_manifest=manifest,
        official_unit_ids=["1004001"],
    )

    payloads = module.build_derived(_index([]), tmp_path)

    book = json.loads(payloads["book.json"].decode("utf-8"))
    row = next(row for row in book["units"] if str(row["unitId"]) == "1004001")
    assert row["unitEvidence"] == "character-art"
    assert row["_catalog_discovered"] is True


def test_character_art_discovers_units_in_qualification_and_package_merge():
    unit_id = "1004001"
    entries = [_icon(unit_id), _still(unit_id)]
    book = {
        "schema": 1,
        "source": {
            "game": "tskx",
            "officialUnitIds": [unit_id],
            "qualifiedUnitIds": [],
        },
        "units": [],
        "characters": [],
        "camps": [],
    }

    rows = qualified_rows(
        book, {unit_id}, set(), {}, character_art=character_art_units(entries),
        discover=True,
    )
    merged = merge_book(book, None, entries)

    assert rows[unit_id]["unitEvidence"] == "character-art"
    assert rows[unit_id]["_catalog_discovered"] is True
    assert merged["units"][0]["unitEvidence"] == "character-art"
    assert merged["source"]["qualifiedUnitIds"] == [unit_id]


def test_character_art_does_not_promote_measured_enemy_and_special_ids():
    excluded = ["1900001", "2001001", "1001999", "1006900"]
    unit_id = "1006001"
    entries = [_icon(uid) for uid in excluded + [unit_id]]
    entries.extend([
        _portrait("1900001"), _cutin("2001001"),
        _portrait("1006900"), _cutin("1006900"), _sd(unit_id),
    ])
    book = {
        "schema": 1,
        "source": {
            "game": "tskx",
            "officialUnitIds": excluded + [unit_id],
            "qualifiedUnitIds": [],
        },
        "units": [],
        "characters": [],
        "camps": [],
    }

    merged = merge_book(book, None, entries)

    assert {str(row["unitId"]) for row in merged["units"]} == {unit_id}
    assert merged["units"][0]["unitEvidence"] == "character-art"


def test_character_art_keeps_community_alias_and_official_coverage_exclusions():
    roster_id, not_catalog_id, alias_id, unlisted_id = (
        "7000001", "7000002", "7000003", "7000005",
    )
    ids = [roster_id, not_catalog_id, alias_id]
    entries = [
        entry
        for uid in [*ids, unlisted_id]
        for entry in (_icon(uid), _still(uid))
    ]
    book = {
        "schema": 1,
        "source": {
            "game": "tskx",
            "officialUnitIds": ids,
            "qualifiedUnitIds": [],
        },
        "units": [
            {"unitId": int(roster_id), "_roster_discovered": True, "characterName": "社区名"},
            {"unitId": int(not_catalog_id), "implementationStatus": "not_in_catalog"},
        ],
        "characters": [],
        "camps": [],
    }

    merged = merge_book(book, None, entries, aliases={alias_id: "7000004"})

    assert merged["units"] == []


def test_merge_book_ignores_icon_only_units():
    """索引里只有头像、图鉴没有记录的编号不补成新单位。"""
    entries = [_icon("1069001"), _icon("1069002"), _icon("1069003")]

    merged = merge_book(_book(), _book(), entries)

    units = {str(row["unitId"]) for row in merged["units"]}
    assert units == {"1069001", "1069002"}
    character = next(row for row in merged["characters"] if row["characterId"] == 69)
    assert character["unitIds"] == [1069001, 1069002]
    assert character["unitCount"] == 2
    assert merged["counts"]["units"] == 2


def test_refresh_separates_resource_coverage_from_unit_evidence(tmp_path):
    derived = tmp_path / "derived"
    derived.mkdir()
    book = _book()
    book["units"].extend([
        {"unitId": 1069003, "_catalog_discovered": True, "unitName": "旧称号",
         "voices": [{"id": "vo_c1069003_0001"}]},
        {"unitId": 1069004, "_roster_discovered": True, "unitName": "社区名称"},
        {"unitId": 112203, "_catalog_discovered": True, "characterName": "旧显示名"},
    ])
    (derived / "book.json").write_text(json.dumps(book), encoding="utf-8")
    (derived / "story.json").write_text(json.dumps({"aliases": {"112202": "1069001"}}))
    resources = ["112202", "112203", "1069001", "1069003", "1069004"]
    manifest = _complete_download_manifest(unitResourceIds=resources, entries=[
        {"kind": "story", "group": i, "key": f"Assets/Adventure/ImportChara/{i}.chapter.asset"}
        for i in ("112202", "112203", "1069001")
    ] + [{"kind": "story", "group": "1069003", "key": "Assets/Adventure/Other/1069003.chapter.asset"}])
    module = TskxModule(official_unit_ids=resources, download_manifest=manifest, update_task=True)
    # The previous index contains a stale real chapter. Only the current manifest proves it now.
    index = _index([_icon("1069004"), _chapter_entry("1069003", "stale.bundle")])
    artifacts = module.build_generation_artifacts(index, tmp_path)
    docs = module.build_derived(index, tmp_path)
    merged = json.loads(docs["book.json"])
    rows = {row["unitId"]: row for row in merged["units"]}
    assert set(rows) == {112203, 1069001}
    assert merged["source"]["officialUnitIds"] == resources
    assert merged["source"]["qualifiedUnitIds"] == ["112203", "1069001"]
    assert rows[112203]["characterName"] == "旧显示名"
    assert not rows[112203].get("unitName")
    story = json.loads(docs["story.json"])
    assert story["aliases"] == {"112202": "1069001"}
    assert {c["chapterAsset"] for c in story["chara"]["characters"]} == {"112203", "1069001"}
    assert json.loads(docs["view/index.json"])["counts"]["entries"] == 2
    assert {r["chapter"] for r in json.loads(artifacts["story/catalog.json"]["data"])["entries"]} == {"112203", "1069001"}
    assert "未下载剧情章节 2 章" in module.completion_message()


def test_rebuilding_groups_does_not_keep_removed_roster_names(tmp_path):
    derived = tmp_path / 'derived'
    derived.mkdir()
    book = _book()
    book['units'][1]['_roster_discovered'] = True
    book['characters'][0].update(name='被排除的社区名字', names=['セシア', '被排除的社区名字'])
    (derived / 'book.json').write_text(json.dumps(book))
    built = TskxModule(official_unit_ids=['1069001', '1069002']).build_derived(_index([]), tmp_path)
    chars = json.loads(built['book.json'])['characters']
    assert [(c['unitIds'], c['name'], c['names']) for c in chars] == [([1069001], 'セシア', ['セシア'])]


def test_merge_book_requires_independent_evidence_for_old_catalog_discovery():
    """早期清单标记、旧名字及文件语音列表都不足以证明单位。"""
    catalog_unit = {
        "unitId": 1069003,
        "characterId": 69,
        "characterName": "セシア《前夜》",
        "unitName": "夜明けにみるユメ",
        "voices": [{"id": "vo_c1069003_0001", "name": "タイトルコール"}],
        "_catalog_discovered": True,
    }

    merged = merge_book({"units": [catalog_unit]}, None, [])

    assert merged["units"] == []
    proven = merge_book({"units": [{**catalog_unit, "unitEvidence": "character-chapter"}]}, None, [])
    assert [row["unitId"] for row in proven["units"]] == [1069003]


def test_merge_book_drops_nameless_index_placeholder():
    """同角色下没有称号、语音与上架日期的占位行不再进总览。"""
    placeholder = {
        "unitId": 1114002,
        "characterId": 114,
        "characterName": "ルヴィネ",
        "unitName": "",
        "rarity": 0,
        "maxRarity": 0,
        "voices": [],
        "isGet": False,
    }
    named = {
        "unitId": 1114001,
        "characterId": 114,
        "characterName": "ルヴィネ",
        "unitName": "新たなる女神の器",
        "rarity": 3,
        "maxRarity": 3,
        "voices": [],
        "isGet": True,
    }

    merged = merge_book(
        {"units": [named, placeholder]}, None,
        [_icon("1114001"), _icon("1114002")],
    )

    assert [row["unitId"] for row in merged["units"]] == [1114001]
    character = next(row for row in merged["characters"] if row["characterId"] == 114)
    assert character["unitIds"] == [1114001]


def test_merge_book_skips_enemy_and_special_icons():
    """敌人、NPC 与特效头像混在同一批头像里时不造单位记录。"""
    entries = [
        _icon("1069001"), _icon("1069002"),
        _icon("1900001"), _icon("2001001"), _icon("1001999"), _icon("1006900"),
    ]

    merged = merge_book(_book(), _book(), entries)

    assert {str(row["unitId"]) for row in merged["units"]} == {"1069001", "1069002"}


def test_merge_book_drops_roster_unit_without_official_coverage():
    """没有官方名单或官方索引证据时，名册单位不进入角色目录。"""
    roster_unit = {
        "unitId": 600102,
        "characterId": 6,
        "characterName": "クロト《厄災》",
        "unitName": "最後の魔王",
        "_roster_discovered": True,
    }

    merged = merge_book({"units": [roster_unit]}, None, [])

    assert merged["units"] == []


def test_merge_story_preserves_duplicate_episode_ids_in_package():
    """同一章中包内合法重复的集 ID 在包与自身合并时不应折叠。"""
    duplicate_episodes = [
        {"id": "MainScenario0001:battle", "kind": "main", "title": "前半战斗"},
        {"id": "MainScenario0001:battle", "kind": "main", "title": "后半战斗"},
    ]
    story = {"chapters": [_story_chapter(duplicate_episodes)]}

    merged = merge_story(story, story, [_story_entry("MainScenario0001")])

    chapter = merged["chapters"][0]
    assert [episode["id"] for episode in chapter["episodes"]] == [
        "MainScenario0001:battle", "MainScenario0001:battle",
    ]
    assert [episode["title"] for episode in chapter["episodes"]] == ["前半战斗", "后半战斗"]


def test_merge_story_prefers_package_episode_on_local_id_collision():
    """包与本地同 ID 时只保留包内集，本地字段不覆盖包内数据。"""
    package = {"chapters": [_story_chapter([
        {"id": "MainScenario0001:1", "kind": "main", "title": "包内标题"},
    ])]}
    local = {"chapters": [_story_chapter([
        {"id": "MainScenario0001:1", "kind": "main", "title": "本地标题"},
    ])]}

    merged = merge_story(package, local, [_story_entry("MainScenario0001")])

    assert merged["chapters"][0]["episodes"] == [
        {"id": "MainScenario0001:1", "kind": "main", "title": "包内标题"},
    ]


def test_merge_story_event_row_carries_assets_and_parts():
    """活动行要带素材组；同一活动有多个章包时按 parts 分别保留。"""
    package = {"chapters": [
        {
            "area": "event", "eventId": 7, "eventName": "测试活动",
            "chapterAsset": "EventA", "title": "前篇", "playable": True,
            "assets": {"bg": ["bg_a"], "bgm": ["BGM_A013"]},
            "episodes": [{"chapterAsset": "EventA", "playable": True}],
        },
        {
            "area": "event", "eventId": 7, "eventName": "测试活动",
            "chapterAsset": "EventB", "title": "后篇", "playable": True,
            "assets": {"bg": ["bg_b"], "se": ["SE_B"]},
            "episodes": [{"chapterAsset": "EventB", "playable": True}],
        },
    ]}

    merged = merge_story(package, None, [_story_entry("EventA"), _story_entry("EventB")])

    event = merged["event"]["events"][0]
    assert [part["asset"] for part in event["parts"]] == ["EventA", "EventB"]
    assert event["assets"] == {
        "bg": ["bg_a", "bg_b"], "bgm": ["BGM_A013"], "se": ["SE_B"],
    }
    assert event["parts"][0]["assets"] == {"bg": ["bg_a"], "bgm": ["BGM_A013"]}
    assert event["parts"][1]["assets"] == {"bg": ["bg_b"], "se": ["SE_B"]}


def test_merge_story_keeps_catalog_only_chapter_without_index():
    """清单里有章包、还没下载的占位章不能被按索引裁剪掉。"""
    chapter = {
        "area": "chara",
        "characterId": "1069003",
        "characterName": "セシア《前夜》",
        "chapterAsset": "1069003",
        "title": "セシア《前夜》",
        "playable": False,
        "catalogOnly": True,
        "episodes": [],
    }

    merged = merge_story({"chapters": [chapter]}, None, [])

    assert [row["chapterAsset"] for row in merged["chapters"]] == ["1069003"]
    assert merged["chapters"][0]["catalogOnly"] is True
    assert [row["chapterAsset"] for row in merged["chara"]["characters"]] == ["1069003"]


def test_merge_story_drops_regular_chapter_missing_from_index():
    """普通章节没有章包条目时仍按索引裁掉，避免留下过期的可播放记录。"""
    chapter = {
        "area": "chara",
        "characterId": "1069003",
        "chapterAsset": "1069003",
        "title": "セシア《前夜》",
        "playable": False,
        "episodes": [],
    }

    merged = merge_story({"chapters": [chapter]}, None, [])

    assert merged["chapters"] == []
    assert merged["chara"]["characters"] == []


def test_build_derived_rewrites_book_from_current_index(tmp_path: Path):
    """更新事务的派生阶段会重建 book/story，并同代发布观看层文档。"""
    derived = tmp_path / "derived"
    derived.mkdir()
    (derived / "book.json").write_text(
        json.dumps(_book(), ensure_ascii=False), encoding="utf-8")
    index = _index([_icon("1069001"), _icon("1069002"), _icon("1069003")])

    payloads = TskxModule().build_derived(index, tmp_path)

    book = json.loads(payloads["book.json"].decode("utf-8"))
    assert not any(str(row["unitId"]) == "1069003" for row in book["units"])
    story = json.loads(payloads["story.json"].decode("utf-8"))
    assert story["chapters"] == []
    view = json.loads(payloads["view/index.json"].decode("utf-8"))
    assert view["generation"] == "g0001"
    assert view["counts"]["entries"] == 3
    assert set(payloads) == {
        "book.json", "story.json",
        "view/index.json", "view/bookvoices.json", "view/audio.json",
    }


@pytest.mark.parametrize("visuals_present", [False, True])
def test_build_derived_merges_manifest_voices_cleans_defaults_and_builds_availability(
    tmp_path: Path, visuals_present: bool,
):
    derived = tmp_path / "derived"
    derived.mkdir()
    (derived / "book.json").write_text(json.dumps(_book(), ensure_ascii=False), encoding="utf-8")
    chara_assets = {
        "still": ["st_1069001"],
        "cutin": ["1069001"],
        "voice": ["voice-old", "main-a", "voice-old"],
    }
    event_assets = {"voice": ["voice-before"]}
    (derived / "story.json").write_text(json.dumps({
        "schema": 1,
        "source": {},
        "chapters": [
            {
                "area": "chara", "chapterAsset": "1069001", "characterId": "1069001",
                "characterName": "セシア", "assets": chara_assets, "episodes": [],
            },
            {
                "area": "event", "chapterAsset": "StoryEventScenario0042",
                "assets": event_assets, "episodes": [],
            },
            {
                "area": "event", "chapterAsset": "MainScenario0001",
                "assets": {}, "episodes": [],
            },
            {
                "area": "event", "chapterAsset": "SubjugationEventScenario0041",
                "assets": {}, "episodes": [],
            },
        ],
    }, ensure_ascii=False), encoding="utf-8")

    manifest_entries = [
        {"kind": "story", "key": "Assets/Adventure/ImportChara/1069001.chapter.asset", "group": "1069001"},
        {"kind": "story", "key": "Assets/Adventure/StoryEventScenario/StoryEventScenario0042.chapter.asset", "group": "StoryEventScenario0042"},
        {"kind": "story", "key": "Assets/Adventure/MainScenario/MainScenario0001.chapter.asset", "group": "MainScenario0001"},
        {"kind": "story", "key": "Assets/Adventure/SubjugationEventScenario/SubjugationEventScenario0041.chapter.asset", "group": "SubjugationEventScenario0041"},
        {"kind": "voice", "key": "Assets/AssetBundles/Sound/Voice/ImportChara/1069001/char-a.ogg"},
        {"kind": "voice", "key": "Assets/AssetBundles/Sound/Voice/StoryEvent/StoryEventScenario0042/event-c.ogg"},
        {"kind": "voice", "key": "Assets/AssetBundles/Sound/Voice/MainScenario/MainScenario0001/main-b.ogg"},
        {"kind": "voice", "key": "Assets/AssetBundles/Sound/Voice/SubjugationEvent/SubjugationEventScenario0041/sub-d.ogg"},
        {"kind": "chara", "key": "Assets/AssetBundles/Stills/st_1069001/st_1069001.png", "group": "st_1069001"},
        {"kind": "cutin", "key": "Assets/AssetBundles/Cutin/Characters/HighQuality/general/1069001/cutin.png", "group": "cutin"},
        {"kind": "chara", "key": "Assets/AssetBundles/Characters/HighQuality/general/ch_1001001/ch_1001001.png", "group": "ch_1001001"},
        {"kind": "cutin", "key": "Assets/AssetBundles/Cutin/Characters/HighQuality/general/1001001/bc_1001001.png", "group": "bc_1001001"},
        {"kind": "anim", "key": "Assets/AssetBundles/GachaCharaAnim/HighQuality/general/tf_1001001/tf_1001001.png", "group": "anim"},
        {"kind": "anim", "key": "Assets/AssetBundles/GachaCharaAnim/HighQuality/general/other.png", "group": "1001002"},
        {"kind": "voice", "key": "Assets/AssetBundles/Sound/Voice/1001001/vo_c1001001.ogg"},
        {"kind": "voice", "key": "Assets/AssetBundles/Sound/Voice/ImportChara/1001002/vo_c1001002.ogg"},
        {"kind": "story", "key": "Assets/Adventure/ImportChara/1001001.chapter.asset", "group": "1001001"},
    ]
    if not visuals_present:
        manifest_entries = [
            entry for entry in manifest_entries
            if not (entry.get("kind") == "chara" and entry.get("group") == "st_1069001")
            and not (entry.get("kind") == "cutin" and "1069001" in entry.get("key", ""))
        ]
    manifest = {
        "unitResourceIds": ["1001001", "1001002", "1069001", "1069002"],
        "source_asset_version": "manifest-version",
        "catalog_hash": "manifest-catalog",
        "entries": manifest_entries,
    }
    index_entries = [
        _story_entry("1069001"),
        _story_entry("StoryEventScenario0042"),
        _story_entry("MainScenario0001"),
        _story_entry("SubjugationEventScenario0041"),
    ]

    payloads = TskxModule(
        official_unit_ids=manifest["unitResourceIds"], download_manifest=manifest,
    ).build_derived(_index(index_entries), tmp_path)

    story = json.loads(payloads["story.json"].decode("utf-8"))
    chapters = {chapter["chapterAsset"]: chapter for chapter in story["chapters"]}
    assert chapters["1069001"]["assets"]["voice"] == [
        "voice-old", "main-a", "char-a",
    ]
    assert chapters["StoryEventScenario0042"]["assets"]["voice"] == [
        "voice-before", "event-c",
    ]
    assert chapters["MainScenario0001"]["assets"]["voice"] == ["main-b"]
    assert chapters["SubjugationEventScenario0041"]["assets"]["voice"] == ["sub-d"]
    if visuals_present:
        assert chapters["1069001"]["assets"]["still"] == ["st_1069001"]
        assert chapters["1069001"]["assets"]["cutin"] == ["1069001"]
    else:
        assert "still" not in chapters["1069001"]["assets"]
        assert "cutin" not in chapters["1069001"]["assets"]

    availability = json.loads(payloads["view/availability.json"].decode("utf-8"))
    assert availability == {
        "schema": 1,
        "game": "tskx",
        "source": {
            "generation": "g0001",
            "asset_version": "v1",
            "catalog_hash": "manifest-catalog",
        },
        "units": {
            "1001001": {"sprite": True, "cutin": True, "anim": True, "voice": True, "story": True},
            "1001002": {"sprite": False, "cutin": False, "anim": True, "voice": True, "story": False},
            "1069001": {"sprite": visuals_present, "cutin": visuals_present, "anim": False, "voice": True, "story": True},
            "1069002": {"sprite": False, "cutin": False, "anim": False, "voice": False, "story": False},
        },
    }


def test_build_derived_without_previous_book_has_no_index_placeholders(tmp_path: Path):
    """首次更新缺上一代图鉴时，不凭索引头像凭空造单位。"""
    index = _index([_icon("1069003")])

    payloads = TskxModule().build_derived(index, tmp_path)

    book = json.loads(payloads["book.json"].decode("utf-8"))
    assert book["units"] == []


def test_build_derived_discovers_character_art_and_fills_manifest_voices(tmp_path: Path):
    unit_id = "1006001"
    entries = [
        _icon(unit_id), _sd(unit_id),
        IndexEntry(
            key=f"Assets/AssetBundles/Sound/Voice/{unit_id}/vo_{unit_id}.ogg",
            kind="voice",
            group=f"vo_{unit_id}",
            tags=[],
            files=[],
            source_bundles=[],
            depends_on=[],
            complete=True,
            ext={},
        ),
    ]
    module = TskxModule(
        official_unit_ids=[unit_id],
        download_manifest={"entries": [
            {"kind": "voice", "group": f"vo_{unit_id}",
             "key": f"Assets/AssetBundles/Sound/Voice/{unit_id}/vo_{unit_id}.ogg"},
        ]},
    )

    payloads = module.build_derived(_index(entries), tmp_path)

    book = json.loads(payloads["book.json"].decode("utf-8"))
    assert book["units"][0]["unitEvidence"] == "character-art"
    assert [voice["id"] for voice in book["units"][0]["voices"]] == [f"vo_{unit_id}"]


def test_non_update_tskx_module_has_no_update_completion_message():
    """普通 TSKX 采集不应携带游戏更新任务摘要。"""
    assert TskxModule().completion_message() == ""


def test_build_derived_uses_only_official_units_and_drops_community_metadata(tmp_path: Path):
    """官方 ID 决定角色资格；不保留社区名册角色、称号或上架日期。"""
    derived = tmp_path / "derived"
    derived.mkdir()
    book = _book()
    book["units"][0]["release"] = {"date": "2026-01-01", "source": "wiki"}
    book["units"][0]["unitNameSource"] = "wiki"
    book["units"].append({
        "unitId": 600102,
        "characterId": 6,
        "characterName": "クロト《厄災》",
        "unitName": "最後の魔王",
        "_roster_discovered": True,
    })
    book["units"].append({
        "unitId": 1069003,
        "characterId": 69,
        "characterName": "社区角色名",
        "fullName": "社区角色名",
        "unitName": "社区服装名",
        "release": {"date": "2026-11-20", "source": "社区名册"},
        "_roster_discovered": True,
    })
    (derived / "book.json").write_text(json.dumps(book, ensure_ascii=False), encoding="utf-8")
    module = TskxModule(official_unit_ids=["1069001", "1069003"], download_manifest={
        "entries": [{"key": "Assets/Adventure/ImportChara/1069003.chapter.asset", "kind": "story"}]})

    payloads = module.build_derived(_index([]), tmp_path)

    merged = json.loads(payloads["book.json"].decode("utf-8"))
    units = {str(row["unitId"]): row for row in merged["units"]}
    assert set(units) == {"1069001", "1069003"}
    assert units["1069001"]["unitName"] == ""
    assert "release" not in units["1069001"]
    assert units["1069003"]["characterName"] == ""
    assert units["1069003"]["unitName"] == ""
    assert "release" not in units["1069003"]
    assert units["1069003"]["unitEvidence"] == "character-chapter"
    assert merged["source"]["officialUnitIds"] == ["1069001", "1069003"]


def test_build_derived_without_official_coverage_drops_roster_only_rows(tmp_path: Path):
    """没有完整名单时，不把明确来自社区名册的条目当作官方角色。"""
    derived = tmp_path / "derived"
    derived.mkdir()
    book = _book()
    book["source"]["officialUnitIds"] = ["600102"]
    book["units"].extend([
        {
            "unitId": 600102,
            "characterId": 6,
            "characterName": "社区角色",
            "unitName": "社区服装",
            "_roster_discovered": True,
        },
        {
            "unitId": 1004002,
            "characterId": 4,
            "characterName": "未知角色",
            "unitName": "未知服装",
            "implementationStatus": "not_in_catalog",
        },
    ])
    (derived / "book.json").write_text(json.dumps(book, ensure_ascii=False), encoding="utf-8")

    payloads = TskxModule().build_derived(
        _index([_icon("1069001"), _icon("1069002")]), tmp_path
    )

    merged = json.loads(payloads["book.json"].decode("utf-8"))
    assert {str(row["unitId"]) for row in merged["units"]} == {"1069001", "1069002"}
    assert "officialUnitIds" not in merged["source"]


def test_build_derived_without_official_coverage_clears_community_metadata(tmp_path: Path):
    """无完整名单时清除已知社区展示值和上架日期，但保留官方及未知旧称号。"""
    derived = tmp_path / "derived"
    derived.mkdir()
    book = _book()
    book["source"]["officialUnitIds"] = ["600102"]
    wiki_unit, official_unit = book["units"]
    wiki_unit.update({
        "unitName": "Wiki 称号",
        "unitNameSource": "wiki",
        "release": {"date": "2026-01-01", "source": "wiki"},
    })
    official_unit.update({
        "unitName": "官方称号",
        "unitNameSource": "official",
        "release": {"date": "2026-02-01", "source": "official"},
    })
    book["units"].extend([
        {
            "unitId": 1069003,
            "characterId": 69,
            "characterName": "セシア",
            "unitName": "标题文件称号",
            "unitNameSource": "unit-titles.json",
            "release": {"date": "2026-03-01", "source": "unit-titles.json"},
            "rarity": 0,
            "maxRarity": 0,
            "voices": [],
            "isGet": False,
        },
        {
            "unitId": 1069004,
            "characterId": 69,
            "characterName": "セシア",
            "unitName": "社区名册称号",
            "unitNameSource": "社区名册",
            "release": {"date": "2026-04-01", "source": "社区名册"},
            "rarity": 0,
            "maxRarity": 0,
            "voices": [],
            "isGet": False,
        },
        {
            "unitId": 1069005,
            "characterId": 69,
            "characterName": "セシア",
            "unitName": "未标记旧库称号",
            "release": {"date": "2026-05-01", "source": "unknown"},
            "rarity": 3,
        },
        {
            "unitId": 600102,
            "characterId": 6,
            "characterName": "社区角色",
            "unitName": "社区服装",
            "unitNameSource": "社区名册",
            "_roster_discovered": True,
        },
        {
            "unitId": 1004002,
            "characterId": 4,
            "characterName": "未入目录角色",
            "unitName": "未入目录服装",
            "implementationStatus": "not_in_catalog",
        },
    ])
    (derived / "book.json").write_text(json.dumps(book, ensure_ascii=False), encoding="utf-8")
    index = _index([
        _icon("1069001"), _icon("1069002"), _icon("1069003"),
        _icon("1069004"), _icon("1069005"),
    ])

    payloads = TskxModule().build_derived(index, tmp_path)

    merged = json.loads(payloads["book.json"].decode("utf-8"))
    units = {str(row["unitId"]): row for row in merged["units"]}
    assert set(units) == {"1069001", "1069002", "1069005"}
    assert units["1069001"]["unitName"] == ""
    assert "unitNameSource" not in units["1069001"]
    assert units["1069002"]["unitName"] == "官方称号"
    assert units["1069002"]["unitNameSource"] == "official"
    assert units["1069005"]["unitName"] == "未标记旧库称号"
    assert "unitNameSource" not in units["1069005"]
    assert all("release" not in row for row in units.values())
    assert "600102" not in units
    assert "1004002" not in units
    assert "officialUnitIds" not in merged["source"]


def test_build_update_artifacts_compiles_titles_and_marks_missing_chapters(
    tmp_path: Path, monkeypatch,
):
    """更新从缓存章包编译目录标题；缺少章包时保留不含资源 ID 的待补全章。"""
    import builtins

    from games.tskx import story_compiler as add_story

    cached_bundle = tmp_path / "cached.bundle"
    cached_bundle.write_bytes(b"bundle")
    keys = [
        "Assets/Adventure/ImportChara/1003001.chapter.asset",
        "Assets/Adventure/MainScenario/MainScenario0002.chapter.asset",
    ]
    manifest = {
        "schema": 1,
        "game": "tskx",
        "unitResourceIds": ["1003001"],
        "entries": [
            {"key": keys[0], "kind": "story", "group": "1003001",
             "bundle_refs": [{"name": "cached.bundle", "sha256": "1" * 64}]},
            {"key": keys[1], "kind": "story", "group": "MainScenario0002",
             "bundle_refs": [{"name": "not-downloaded.bundle", "sha256": "2" * 64}]},
        ],
    }
    instructions = [
        {"op": "sprite", "args": ["Title", "", "title", "", "", "", "", "", "", "", "", "", "第１話,新しい章,P", "", "", ""], "line": 1},
        {"op": "endscenario", "args": [""] * 16, "line": 2},
    ]
    monkeypatch.setattr(
        add_story, "compile_one",
        lambda bundle, chapter, key: ({"schema": 1, "game": "tskx", "key": key,
                                      "instructions": instructions}, "新しい章"),
    )
    module = TskxModule(
        download_manifest=manifest,
        bundle_cache_dir=tmp_path,
        update_task=True,
        official_unit_ids=["1003001"],
    )
    index = _index([_chapter_entry("1003001", "cached.bundle")])

    original_import = builtins.__import__

    def deny_add_story(name, *args, **kwargs):
        if name == "tools.add_story":
            raise AssertionError("插件运行时不能依赖 tools.add_story")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", deny_add_story)
    artifacts = module.build_generation_artifacts(index, tmp_path)
    monkeypatch.setattr(builtins, "__import__", original_import)
    payloads = module.build_derived(index, tmp_path)

    assert "story/1003001.json" in artifacts
    catalog = json.loads(artifacts["story/catalog.json"]["data"].decode("utf-8"))
    assert {row["chapter"]: row["title"] for row in catalog["entries"]} == {
        "1003001": "新しい章",
        "MainScenario0002": "未下载",
    }
    story = json.loads(payloads["story.json"].decode("utf-8"))
    chapters = {row["chapterAsset"]: row for row in story["chapters"]}
    assert chapters["1003001"]["title"] == "新しい章"
    assert chapters["1003001"]["titleSource"] == "official-bundle"
    assert chapters["1003001"]["episodes"][0]["title"] == "新しい章"
    assert chapters["MainScenario0002"]["title"] == "未下载"
    assert chapters["MainScenario0002"]["completionStatus"] == "download-pending"
    assert chapters["MainScenario0002"]["titleSource"] == "download-pending"
    catalog_rows = {row["chapter"]: row for row in catalog["entries"]}
    assert catalog_rows["MainScenario0002"]["completionStatus"] == "download-pending"
    assert catalog_rows["MainScenario0002"]["titleSource"] == "download-pending"
    assert catalog_rows["MainScenario0002"]["downloaded"] is False
    assert "MainScenario0002" != chapters["MainScenario0002"]["title"]
    assert module.completion_message().startswith("本次更新：")
    assert "新增角色 1 个" in module.completion_message()
    assert "未下载剧情章节 1 章" in module.completion_message()


def test_build_derived_keeps_previous_title_for_download_pending_chapter(tmp_path: Path):
    """未下载章沿用上一代真实标题，顶层与 main 嵌套副本保持一致。"""
    derived = tmp_path / "derived"
    derived.mkdir()
    old_chapter = {
        "area": "main",
        "partNumber": 1,
        "chapterNo": 2,
        "chapterAsset": "MainScenario0002",
        "title": "第二章真实标题",
        "chapterName": "第二章",
        "playable": True,
        "episodes": [],
    }
    (derived / "story.json").write_text(json.dumps({
        "schema": 1,
        "chapters": [old_chapter],
        "episodes": [],
        "libraryOnly": [],
        "main": {"parts": [{"partNumber": 1, "chapters": [dict(old_chapter)]}]},
        "event": {"events": []},
        "chara": {"characters": []},
    }, ensure_ascii=False), encoding="utf-8")
    manifest = {
        "schema": 1,
        "game": "tskx",
        "unitResourceIds": [],
        "entries": [{
            "key": "Assets/Adventure/MainScenario/MainScenario0002.chapter.asset",
            "kind": "story",
            "group": "MainScenario0002",
            "bundle_refs": [{"name": "missing.bundle", "sha256": "a" * 64}],
        }],
    }
    module = TskxModule(
        download_manifest=manifest,
        bundle_cache_dir=tmp_path,
        update_task=True,
        official_unit_ids=[],
    )
    artifacts = module.build_generation_artifacts(_index([]), tmp_path)
    payloads = module.build_derived(_index([]), tmp_path)

    catalog = json.loads(artifacts["story/catalog.json"]["data"].decode("utf-8"))
    assert {row["chapter"]: row["title"] for row in catalog["entries"]} == {
        "MainScenario0002": "第二章真实标题",
    }
    story = json.loads(payloads["story.json"])
    chapter = next(row for row in story["chapters"] if row["chapterAsset"] == "MainScenario0002")
    nested = story["main"]["parts"][0]["chapters"][0]
    assert chapter["title"] == "第二章真实标题"
    assert nested["title"] == "第二章真实标题"
    assert chapter["playable"] is False
    assert chapter["completionStatus"] == "download-pending"


def test_build_update_artifacts_marks_compile_failure_pending(tmp_path: Path, monkeypatch):
    """章包已下载但编译失败时保留待补全目录，不拿章节键作标题。"""
    from games.tskx import story_compiler as add_story

    (tmp_path / "cached.bundle").write_bytes(b"bundle")
    manifest = {
        "schema": 1,
        "game": "tskx",
        "unitResourceIds": ["1003001"],
        "entries": [{
            "key": "Assets/Adventure/ImportChara/1003001.chapter.asset",
            "kind": "story",
            "group": "1003001",
            "bundle_refs": [{"name": "cached.bundle", "sha256": "1" * 64}],
        }],
    }

    def fail_compile(*_args):
        raise RuntimeError("invalid chapter bundle")

    monkeypatch.setattr(add_story, "compile_one", fail_compile)
    module = TskxModule(
        download_manifest=manifest,
        bundle_cache_dir=tmp_path,
        update_task=True,
        official_unit_ids=["1003001"],
    )
    index = _index([_chapter_entry("1003001", "cached.bundle")])

    module.build_generation_artifacts(index, tmp_path)
    payloads = module.build_derived(index, tmp_path)

    story = json.loads(payloads["story.json"].decode("utf-8"))
    chapter = next(row for row in story["chapters"] if row["chapterAsset"] == "1003001")
    assert chapter["title"] == "待补全"
    assert chapter["completionStatus"] == "compile-pending"
    assert chapter["titleSource"] == "compile-pending"
    assert chapter["playable"] is False
    assert "已下载但待补全 1 章" in module.completion_message()


def test_build_update_artifacts_marks_missing_title_pending(tmp_path: Path, monkeypatch):
    """成功编译但没有官方标题时标记待补全，剧本程序仍进入代际产物。"""
    from games.tskx import story_compiler as add_story

    (tmp_path / "cached.bundle").write_bytes(b"bundle")
    manifest = {
        "schema": 1,
        "game": "tskx",
        "unitResourceIds": ["1003001"],
        "entries": [{
            "key": "Assets/Adventure/ImportChara/1003001.chapter.asset",
            "kind": "story",
            "group": "1003001",
            "bundle_refs": [{"name": "cached.bundle", "sha256": "1" * 64}],
        }],
    }
    program = {
        "schema": 1,
        "game": "tskx",
        "key": "Assets/Adventure/ImportChara/1003001.chapter.asset",
        "instructions": [{"op": "text", "args": ["剧情正文"], "line": 1}],
    }
    monkeypatch.setattr(add_story, "compile_one", lambda *_args: (program, ""))
    module = TskxModule(
        download_manifest=manifest,
        bundle_cache_dir=tmp_path,
        update_task=True,
        official_unit_ids=["1003001"],
    )

    artifacts = module.build_generation_artifacts(
        _index([_chapter_entry("1003001", "cached.bundle")]), tmp_path
    )

    catalog = json.loads(artifacts["story/catalog.json"]["data"].decode("utf-8"))
    assert "story/1003001.json" in artifacts
    assert catalog["entries"][0]["title"] == "待补全"
    assert catalog["entries"][0]["titleSource"] == "title-pending"
    assert catalog["entries"][0]["completionStatus"] == "title-pending"
    assert module._update_story_rows[0]["completionStatus"] == "title-pending"
    payloads = module.build_derived(_index([_chapter_entry("1003001", "cached.bundle")]), tmp_path)
    story = json.loads(payloads["story.json"].decode("utf-8"))
    chapter = next(row for row in story["chapters"] if row["chapterAsset"] == "1003001")
    assert chapter["completionStatus"] == "title-pending"
    assert chapter["titleSource"] == "title-pending"


def test_changed_official_bundle_is_reported_when_story_metadata_is_unchanged(
    tmp_path: Path, monkeypatch,
):
    """官方章包摘要变化即使标题和分集相同，也计入更新摘要。"""
    from games.tskx import story_compiler as add_story

    (tmp_path / "new.bundle").write_bytes(b"new bundle")
    previous_chapter = _chapter_entry("1003001", "old.bundle")
    previous_chapter.source_bundles[0]["sha256"] = "a" * 64
    previous_program = _program_entry("1003001", "old.bundle")
    previous_index = _index([previous_chapter, previous_program])

    program = {
        "schema": 1,
        "game": "tskx",
        "key": "Assets/Adventure/ImportChara/1003001.chapter.asset",
        "instructions": [
            {"op": "sprite", "args": [
                "Title", "", "title", "", "", "", "", "", "", "", "", "",
                "第１話,新しい章,P", "", "", "",
            ], "line": 1},
            {"op": "endscenario", "args": [""] * 16, "line": 2},
        ],
    }
    stored_program = tmp_path / "story" / "1003001.json"
    stored_program.parent.mkdir(parents=True)
    stored_program.write_text(json.dumps(program, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(add_story, "compile_one", lambda *_args: (program, "新しい章"))

    manifest = {
        "schema": 1,
        "game": "tskx",
        "unitResourceIds": ["1003001"],
        "entries": [{
            "key": "Assets/Adventure/ImportChara/1003001.chapter.asset",
            "kind": "story",
            "group": "1003001",
            "bundle_refs": [{"name": "new.bundle", "sha256": "b" * 64}],
        }],
    }
    module = TskxModule(
        download_manifest=manifest,
        bundle_cache_dir=tmp_path,
        update_task=True,
        official_unit_ids=["1003001"],
    )
    chapter_entry = _chapter_entry("1003001", "new.bundle")
    chapter_entry.source_bundles[0]["sha256"] = "b" * 64
    index = _index([chapter_entry, previous_program])

    module.build_generation_artifacts(index, tmp_path, previous_index=previous_index)
    story_path = tmp_path / "derived" / "story.json"
    story_path.parent.mkdir(parents=True)
    story_path.write_text(json.dumps({
        "schema": 1,
        "chapters": [{
            "area": "chara",
            "characterId": "1003001",
            "characterName": "新角色",
            "chapterAsset": "1003001",
            "title": "新しい章",
            "playable": True,
            "completionStatus": "compiled",
            "episodes": module._update_story_rows[0]["episodes"],
        }],
    }, ensure_ascii=False), encoding="utf-8")
    payloads = module.build_derived(index, tmp_path)

    row = module._update_story_rows[0]
    assert row["previousBundleSignature"] == (("old.bundle", "a" * 64),)
    assert row["bundleSignature"] == (("new.bundle", "b" * 64),)
    assert row["bundleChanged"] is True
    assert "剧情章节变化 1 章" in module.completion_message()
    story = json.loads(payloads["story.json"].decode("utf-8"))
    chapter = next(item for item in story["chapters"] if item["chapterAsset"] == "1003001")
    assert chapter["title"] == "新しい章"


def test_update_derived_drops_story_chapters_missing_from_full_manifest(tmp_path: Path):
    """旧索引遗留章节不再进入更新后的剧情派生，未下载的官方章仍保留占位。"""
    derived = tmp_path / "derived"
    derived.mkdir()
    stale_chapter = {
        "area": "chara",
        "characterId": "9999001",
        "characterName": "旧角色",
        "chapterAsset": "9999001",
        "title": "过期剧情",
        "playable": True,
        "episodes": [{
            "id": "9999001:第１話",
            "kind": "chara",
            "chapterAsset": "9999001",
            "scenarioNo": "第１話",
            "title": "旧的一集",
            "r18": False,
            "playable": True,
        }],
    }
    (derived / "story.json").write_text(json.dumps({
        "schema": 1,
        "chapters": [stale_chapter],
        "main": {"parts": []},
        "event": {"events": []},
        "chara": {"characters": [stale_chapter]},
    }, ensure_ascii=False), encoding="utf-8")
    manifest = {
        "schema": 1,
        "game": "tskx",
        "unitResourceIds": ["1003001"],
        "entries": [{
            "key": "Assets/Adventure/ImportChara/1003001.chapter.asset",
            "kind": "story",
            "group": "1003001",
            "bundle_refs": [{"name": "not-downloaded.bundle", "sha256": "b" * 64}],
        }],
    }
    stale_index_entry = _chapter_entry("9999001", "stale.bundle")
    index = _index([stale_index_entry])
    module = TskxModule(
        download_manifest=manifest,
        bundle_cache_dir=tmp_path,
        update_task=True,
        official_unit_ids=["1003001"],
    )

    module.build_generation_artifacts(index, tmp_path)
    payloads = module.build_derived(index, tmp_path)

    story = json.loads(payloads["story.json"].decode("utf-8"))
    assert [row["chapterAsset"] for row in story["chapters"]] == ["1003001"]
    assert story["chapters"][0]["catalogOnly"] is True
    assert index.entries == [stale_index_entry]


def test_update_download_promotes_catalog_only_chapter_to_playable(tmp_path: Path, monkeypatch):
    """官方占位章下载成功后清除 catalogOnly 并发布可播放章节。"""
    from games.tskx import story_compiler as add_story

    (tmp_path / "cached.bundle").write_bytes(b"bundle")
    old_chapter = {
        "area": "chara",
        "characterId": "1003001",
        "characterName": "新角色",
        "chapterAsset": "1003001",
        "title": "新しい章",
        "catalogOnly": True,
        "completionStatus": "download-pending",
        "playable": False,
        "episodes": [],
    }
    derived = tmp_path / "derived"
    derived.mkdir()
    (derived / "story.json").write_text(json.dumps({
        "schema": 1,
        "chapters": [old_chapter],
        "main": {"parts": []},
        "event": {"events": []},
        "chara": {"characters": []},
    }, ensure_ascii=False), encoding="utf-8")
    manifest = {
        "schema": 1,
        "game": "tskx",
        "unitResourceIds": ["1003001"],
        "entries": [{
            "key": "Assets/Adventure/ImportChara/1003001.chapter.asset",
            "kind": "story",
            "group": "1003001",
            "bundle_refs": [{"name": "cached.bundle", "sha256": "1" * 64}],
        }],
    }
    program = {
        "schema": 1,
        "game": "tskx",
        "key": "Assets/Adventure/ImportChara/1003001.chapter.asset",
        "instructions": [
            {"op": "sprite", "args": [
                "Title", "", "title", "", "", "", "", "", "", "", "", "",
                "第１話,新しい章,P", "", "", "",
            ], "line": 1},
            {"op": "endscenario", "args": [""] * 16, "line": 2},
        ],
    }
    monkeypatch.setattr(add_story, "compile_one", lambda *_args: (program, "新しい章"))
    module = TskxModule(
        download_manifest=manifest,
        bundle_cache_dir=tmp_path,
        update_task=True,
        official_unit_ids=["1003001"],
    )
    index = _index([_chapter_entry("1003001", "cached.bundle")])

    module.build_generation_artifacts(index, tmp_path)
    payloads = module.build_derived(index, tmp_path)

    story = json.loads(payloads["story.json"].decode("utf-8"))
    chapter = next(row for row in story["chapters"] if row["chapterAsset"] == "1003001")
    assert "catalogOnly" not in chapter
    assert chapter["completionStatus"] == "compiled"
    assert chapter["playable"] is True
    assert chapter["episodes"]


def test_update_compiles_chapter_from_cache_without_exported_files(tmp_path: Path, monkeypatch):
    """章节条目没有导出文件时，缓存里有章节包仍应编译并保留集数。"""
    from games.tskx import story_compiler as add_story

    (tmp_path / "cached.bundle").write_bytes(b"bundle")
    manifest = {
        "schema": 1,
        "game": "tskx",
        "unitResourceIds": ["1003001"],
        "entries": [{
            "key": "Assets/Adventure/ImportChara/1003001.chapter.asset",
            "kind": "story",
            "group": "1003001",
            "bundle_refs": [{"name": "cached.bundle", "sha256": "1" * 64}],
        }],
    }
    program = {
        "schema": 1,
        "game": "tskx",
        "key": "Assets/Adventure/ImportChara/1003001.chapter.asset",
        "instructions": [
            {"op": "sprite", "args": [
                "Title", "", "title", "", "", "", "", "", "", "", "", "",
                "第１話,新しい章,P", "", "", "",
            ], "line": 1},
            {"op": "endscenario", "args": [""] * 16, "line": 2},
        ],
    }
    monkeypatch.setattr(add_story, "compile_one", lambda *_args: (program, "新しい章"))
    module = TskxModule(
        download_manifest=manifest,
        bundle_cache_dir=tmp_path,
        update_task=True,
        official_unit_ids=["1003001"],
    )
    chapter_entry = IndexEntry(
        key="Assets/Adventure/ImportChara/1003001.chapter.asset",
        kind="story",
        group="1003001",
        tags=[],
        files=[],
        source_bundles=[{"name": "cached.bundle", "sha256": "1" * 64}],
        depends_on=[],
        complete=False,
        ext={},
    )

    module.build_generation_artifacts(_index([chapter_entry]), tmp_path)
    payloads = module.build_derived(_index([chapter_entry]), tmp_path)

    story = json.loads(payloads["story.json"].decode("utf-8"))
    chapter = next(row for row in story["chapters"] if row["chapterAsset"] == "1003001")
    assert chapter["completionStatus"] == "compiled"
    assert chapter["playable"] is True
    assert chapter["episodes"]


def test_scoped_download_compiles_cached_chapter_and_updates_story(
    tmp_path: Path, monkeypatch,
):
    """普通按角色下载没有更新标记，也要把缓存章节编译进目录与 story.json。"""
    from games.tskx import story_compiler as add_story

    (tmp_path / "cached.bundle").write_bytes(b"bundle")
    manifest = {
        "schema": 1,
        "game": "tskx",
        "unitResourceIds": ["1003001"],
        "entries": [{
            "key": "Assets/Adventure/ImportChara/1003001.chapter.asset",
            "kind": "story",
            "group": "1003001",
            "bundle_refs": [{"name": "cached.bundle", "sha256": "1" * 64}],
        }],
    }
    program = {
        "schema": 1,
        "game": "tskx",
        "key": "Assets/Adventure/ImportChara/1003001.chapter.asset",
        "instructions": [
            {"op": "sprite", "args": [
                "Title", "", "title", "", "", "", "", "", "", "", "", "",
                "第１話,新しい章,P", "", "", "",
            ], "line": 1},
            {"op": "endscenario", "args": [""] * 16, "line": 2},
        ],
    }
    monkeypatch.setattr(add_story, "compile_one", lambda *_args: (program, "新しい章"))
    module = TskxModule(
        download_manifest=manifest,
        bundle_cache_dir=tmp_path,
        official_unit_ids=["1003001"],
    )
    chapter_entry = IndexEntry(
        key="Assets/Adventure/ImportChara/1003001.chapter.asset",
        kind="story",
        group="1003001",
        tags=[],
        files=[],
        source_bundles=[{"name": "cached.bundle", "sha256": "1" * 64}],
        depends_on=[],
        complete=False,
        ext={},
    )
    index = _index([chapter_entry])

    artifacts = module.build_generation_artifacts(index, tmp_path)
    payloads = module.build_derived(index, tmp_path)

    assert "story/1003001.json" in artifacts
    assert "story-catalog" in module.generation_artifact_replace_tags
    story = json.loads(payloads["story.json"].decode("utf-8"))
    chapter = next(row for row in story["chapters"] if row["chapterAsset"] == "1003001")
    assert chapter["completionStatus"] == "compiled"
    assert chapter["playable"] is True
    assert chapter["episodes"]


def test_update_splits_activity_episodes_and_keeps_old_master_titles(
    tmp_path: Path, monkeypatch,
):
    """活动章没有标题卡时按结尾边界分集，并沿用旧主表的集标题与标签。"""
    from games.tskx import story_compiler as add_story

    key = "Assets/Adventure/StoryEventScenario/2000001.chapter.asset"
    (tmp_path / "cached.bundle").write_bytes(b"bundle")
    manifest = {
        "schema": 1,
        "game": "tskx",
        "unitResourceIds": [],
        "entries": [{
            "key": key,
            "kind": "story",
            "group": "2000001",
            "bundle_refs": [{"name": "cached.bundle", "sha256": "1" * 64}],
        }],
    }
    old_episodes = [
        {
            "id": f"2000001:第{number}話", "kind": "event", "chapterAsset": "2000001",
            "label": f"ev{number}", "advId": 10 + number, "scenarioNo": f"第{number}話",
            "title": f"第{number}集", "r18": False, "playable": True,
            "eventId": 200001, "eventName": "旧活动", "partNumber": None,
            "chapterNo": None, "chapterName": "",
        }
        for number in (1, 2)
    ]
    derived = tmp_path / "derived"
    derived.mkdir()
    (derived / "story.json").write_text(json.dumps({
        "schema": 1,
        "source": {},
        "chapters": [{
            "chapterAsset": "2000001", "area": "event", "eventId": 200001,
            "eventName": "旧活动", "title": "旧活动标题", "playable": True,
            "completionStatus": "compiled", "episodeCount": 2,
            "episodes": old_episodes, "assets": {},
        }],
        "episodes": [], "libraryOnly": [], "main": {"parts": []},
        "event": {"events": [{
            "eventId": 200001, "eventName": "旧活动", "title": "旧活动标题",
            "episodeCount": 2, "playable": True, "episodes": old_episodes,
        }]},
        "chara": {"characters": []},
    }, ensure_ascii=False), encoding="utf-8")
    program = {
        "schema": 1,
        "game": "tskx",
        "key": key,
        "instructions": [
            {"op": "text", "args": ["", "开场"], "line": 1},
            {"op": "endscenario", "args": [""] * 16, "line": 2},
            {"op": "text", "args": ["", "继续"], "line": 3},
            {"op": "endscenario", "args": [""] * 16, "line": 4},
        ],
    }
    monkeypatch.setattr(add_story, "compile_one", lambda *_args: (program, ""))
    module = TskxModule(
        download_manifest=manifest,
        bundle_cache_dir=tmp_path,
        update_task=True,
        official_unit_ids=[],
    )
    chapter_entry = IndexEntry(
        key=key, kind="story", group="2000001", tags=[], files=[],
        source_bundles=[{"name": "cached.bundle", "sha256": "1" * 64}],
        depends_on=[], complete=False, ext={},
    )

    module.build_generation_artifacts(_index([chapter_entry]), tmp_path)
    payloads = module.build_derived(_index([chapter_entry]), tmp_path)

    story = json.loads(payloads["story.json"].decode("utf-8"))
    chapter = next(row for row in story["chapters"] if row["chapterAsset"] == "2000001")
    assert [row["id"] for row in chapter["episodes"]] == ["2000001:1", "2000001:2"]
    assert [row["title"] for row in chapter["episodes"]] == ["第1集", "第2集"]
    assert [row["label"] for row in chapter["episodes"]] == ["ev1", "ev2"]
    assert [row["advId"] for row in chapter["episodes"]] == [11, 12]
    assert [row["eventId"] for row in chapter["episodes"]] == [200001, 200001]
    assert [row["eventName"] for row in chapter["episodes"]] == ["旧活动", "旧活动"]
    assert chapter["episodeCount"] == 2
    assert chapter["playable"] is True
    assert chapter["completionStatus"] == "title-pending"
    assert chapter["titleSource"] == "title-pending"
    assert chapter["title"] == "旧活动标题"
    assert story["event"]["events"][0]["episodeCount"] == 2
    assert story["event"]["events"][0]["playable"] is True


def test_update_keeps_main_episode_without_title_card_when_program_has_label(
    tmp_path: Path, monkeypatch,
):
    """主线缺标题卡的集只在当前程序仍有同 label 且后面有指令时补回。"""
    from games.tskx import story_compiler as add_story

    key = "Assets/Adventure/MainScenario/MainScenario0000.chapter.asset"
    (tmp_path / "cached.bundle").write_bytes(b"bundle")
    manifest = {
        "schema": 1,
        "game": "tskx",
        "unitResourceIds": [],
        "entries": [{
            "key": key,
            "kind": "story",
            "group": "MainScenario0000",
            "bundle_refs": [{"name": "cached.bundle", "sha256": "1" * 64}],
        }],
    }
    old_episodes = [
        {
            "id": "MainScenario0000:Main00001", "kind": "main",
            "chapterAsset": "MainScenario0000", "label": "Main00001",
            "advId": None, "scenarioNo": "第1話", "title": "プロローグ1",
            "r18": False, "playable": True, "eventId": None, "eventName": "",
            "partNumber": 0, "chapterNo": 0, "chapterName": "0章",
        },
        {
            "id": "MainScenario0000:Main00005", "kind": "main",
            "chapterAsset": "MainScenario0000", "label": "Main00005",
            "advId": None, "scenarioNo": "第2話", "title": "プロローグ2",
            "r18": False, "playable": True, "eventId": None, "eventName": "",
            "partNumber": 0, "chapterNo": 0, "chapterName": "0章",
        },
        {
            "id": "MainScenario0000:Main00006", "kind": "main",
            "chapterAsset": "MainScenario0000", "label": "Main00006",
            "advId": None, "scenarioNo": "第3話", "title": "プロローグ3",
            "r18": False, "playable": True, "eventId": None, "eventName": "",
            "partNumber": 0, "chapterNo": 0, "chapterName": "0章",
        },
        {
            "id": "MainScenario0000:battle", "kind": "main",
            "chapterAsset": "MainScenario0000", "label": "battle",
            "advId": None, "scenarioNo": "第4話", "title": "战斗占位",
            "r18": False, "playable": True, "eventId": None, "eventName": "",
            "partNumber": 0, "chapterNo": 0, "chapterName": "0章",
        },
    ]
    derived = tmp_path / "derived"
    derived.mkdir()
    (derived / "story.json").write_text(json.dumps({
        "schema": 1,
        "source": {},
        "chapters": [{
            "chapterAsset": "MainScenario0000", "area": "main",
            "partNumber": 0, "chapterNo": 0, "chapterName": "0章",
            "title": "0章", "playable": True, "completionStatus": "compiled",
            "episodeCount": 4, "episodes": old_episodes, "assets": {},
        }],
        "episodes": [], "libraryOnly": [], "main": {"parts": []},
        "event": {"events": []}, "chara": {"characters": []},
    }, ensure_ascii=False), encoding="utf-8")
    program = {
        "schema": 1,
        "game": "tskx",
        "key": key,
        "instructions": [
            instruction
            for number in range(1, 7)
            for instruction in (
                {"op": "label", "args": [f"main0000{number}"], "line": number},
                {"op": "text", "args": ["", f"第{number}段"], "line": number},
                {"op": "endscenario", "args": [""] * 16, "line": number},
            )
        ],
    }
    monkeypatch.setattr(add_story, "compile_one", lambda *_args: (program, ""))
    module = TskxModule(
        download_manifest=manifest,
        bundle_cache_dir=tmp_path,
        update_task=True,
        official_unit_ids=[],
    )
    chapter_entry = IndexEntry(
        key=key, kind="story", group="MainScenario0000", tags=[], files=[],
        source_bundles=[{"name": "cached.bundle", "sha256": "1" * 64}],
        depends_on=[], complete=False, ext={},
    )

    module.build_generation_artifacts(_index([chapter_entry]), tmp_path)
    payloads = module.build_derived(_index([chapter_entry]), tmp_path)

    story = json.loads(payloads["story.json"].decode("utf-8"))
    chapter = next(
        row for row in story["chapters"]
        if row["chapterAsset"] == "MainScenario0000"
    )
    assert [row["scenarioNo"] for row in chapter["episodes"]] == [
        "第1話", "第2話", "第3話",
    ]
    assert [row["title"] for row in chapter["episodes"]] == [
        "プロローグ1", "プロローグ2", "プロローグ3",
    ]
    assert [row["label"] for row in chapter["episodes"]] == [
        "Main00001", "main00002", "main00003",
    ]
    assert all(row["playable"] is True for row in chapter["episodes"])
    assert all(row["id"] != "MainScenario0000:battle" for row in chapter["episodes"])
    assert chapter["episodeCount"] == 3


def test_build_collect_module_binds_authoritative_manifest_and_cache(tmp_path: Path):
    """更新构造的 TSKX 模块持有完整官方名单与本次 bundle 缓存路径。"""
    from games.tskx.module import MODULE

    index_path = tmp_path / "tskx.download.json"
    index_path.write_text(json.dumps(_complete_download_manifest()), encoding="utf-8")

    module = MODULE.build_collect_module(
        index_path=index_path,
        cache_dir=tmp_path / "bundle-cache",
        cdn="https://cdn.invalid/",
        update_task=True,
    )

    assert module.official_unit_ids == ["1001001"]
    assert module.bundle_cache_dir == tmp_path / "bundle-cache"
    assert module.update_task is True


def test_build_collect_module_uses_ids_from_a_complete_snapshot_for_regular_collection(
    tmp_path: Path,
):
    """普通采集只有完整官方快照才能把名单作为当前资格。"""
    from games.tskx.module import MODULE

    index_path = tmp_path / "tskx.download.json"
    index_path.write_text(json.dumps(_complete_download_manifest()), encoding="utf-8")

    module = MODULE.build_collect_module(
        index_path=index_path,
        cache_dir=tmp_path / "bundle-cache",
        cdn="https://cdn.invalid/",
    )

    assert module.official_unit_ids == ["1001001"]


def test_build_collect_module_ignores_ids_without_source_identity_for_regular_collection(
    tmp_path: Path,
):
    """缺少官方来源身份时，普通采集不得信任孤立的 unitResourceIds。"""
    from games.tskx.module import MODULE

    manifest = _complete_download_manifest()
    manifest.pop("source_asset_version")
    index_path = tmp_path / "tskx.download.json"
    index_path.write_text(json.dumps(manifest), encoding="utf-8")

    module = MODULE.build_collect_module(
        index_path=index_path,
        cache_dir=tmp_path / "bundle-cache",
        cdn="https://cdn.invalid/",
    )

    assert module.official_unit_ids is None


@pytest.mark.parametrize("field", ["entries", "unitResourceIds"])
def test_build_collect_module_ignores_ids_when_coverage_list_is_missing(
    tmp_path: Path, field: str,
):
    """普通采集缺少任一覆盖数组时，不把孤立名单当作资格来源。"""
    from games.tskx.module import MODULE

    manifest = _complete_download_manifest()
    manifest.pop(field)
    index_path = tmp_path / "tskx.download.json"
    index_path.write_text(json.dumps(manifest), encoding="utf-8")

    module = MODULE.build_collect_module(
        index_path=index_path,
        cache_dir=tmp_path / "bundle-cache",
        cdn="https://cdn.invalid/",
    )

    assert module.official_unit_ids is None


def test_build_collect_module_ignores_ids_with_incomplete_entries_for_regular_collection(
    tmp_path: Path,
):
    """entries 有缺字段时，普通采集不得把名单当作完整 catalog 覆盖。"""
    from games.tskx.module import MODULE

    manifest = _complete_download_manifest(entries=[{
        "key": "Assets/Adventure/ImportChara/1001001.chapter.asset",
        "kind": "story",
    }])
    index_path = tmp_path / "tskx.download.json"
    index_path.write_text(json.dumps(manifest), encoding="utf-8")

    module = MODULE.build_collect_module(
        index_path=index_path,
        cache_dir=tmp_path / "bundle-cache",
        cdn="https://cdn.invalid/",
    )

    assert module.official_unit_ids is None


@pytest.mark.parametrize("ids", [["0"], ["1001001", "1001001"], [1001001]])
def test_build_collect_module_rejects_malformed_ids_array(tmp_path: Path, ids: list):
    """存在但格式非法的 unitResourceIds 数组必须明确拒绝。"""
    from games.tskx.module import MODULE

    index_path = tmp_path / "tskx.download.json"
    index_path.write_text(
        json.dumps(_complete_download_manifest(unitResourceIds=ids)), encoding="utf-8"
    )

    with pytest.raises(ValueError, match="unitResourceIds 无效"):
        MODULE.build_collect_module(
            index_path=index_path,
            cache_dir=tmp_path / "bundle-cache",
            cdn="https://cdn.invalid/",
        )


@pytest.mark.parametrize("update_task", [False, True])
def test_build_collect_module_accepts_empty_ids_from_a_complete_snapshot(
    tmp_path: Path, update_task: bool,
):
    """完整快照里的空 unitResourceIds 是有效名单，不等同于缺失覆盖。"""
    from games.tskx.module import MODULE

    index_path = tmp_path / "tskx.download.json"
    index_path.write_text(
        json.dumps(_complete_download_manifest(unitResourceIds=[])), encoding="utf-8"
    )

    module = MODULE.build_collect_module(
        index_path=index_path,
        cache_dir=tmp_path / "bundle-cache",
        cdn="https://cdn.invalid/",
        update_task=update_task,
    )

    assert module.official_unit_ids == []


@pytest.mark.parametrize("incomplete", ["source identity", "entries"])
def test_build_collect_module_rejects_incomplete_update_snapshot(
    tmp_path: Path, incomplete: str,
):
    """更新任务缺少来源身份或完整条目时必须拒绝整份快照。"""
    from games.tskx.module import MODULE

    manifest = _complete_download_manifest()
    if incomplete == "source identity":
        manifest.pop("source_asset_version")
    else:
        manifest["entries"] = [{
            "key": "Assets/Adventure/ImportChara/1001001.chapter.asset",
            "kind": "story",
        }]
    index_path = tmp_path / "tskx.download.json"
    index_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="TSKX 更新清单"):
        MODULE.build_collect_module(
            index_path=index_path,
            cache_dir=tmp_path / "bundle-cache",
            cdn="https://cdn.invalid/",
            update_task=True,
        )


def test_update_build_derived_creates_chara_table_from_candidate_bundle(
    tmp_path: Path, monkeypatch,
):
    """自动更新从候选索引绑定的缓存主表同代生成角色名映射。"""
    import hashlib

    from tools import tskx_chara_table

    bundle_data = b"candidate master bundle"
    bundle_path = tmp_path / "master.bundle"
    bundle_path.write_bytes(bundle_data)
    digest = hashlib.sha256(bundle_data).hexdigest()
    master = IndexEntry(
        key="Assets/Adventure/Master.chapter.asset",
        kind="story",
        group="master",
        tags=[],
        files=[LibraryFile("assets/master.asset", "text", 1, "0" * 64)],
        source_bundles=[{"name": "master.bundle", "sha256": digest}],
        depends_on=[],
        complete=True,
        ext={},
    )
    strings = [""] * 13
    strings[1] = "ロロット-水着"
    strings[10] = "Characters/ch_1107003/ch_1107003_m1_SkeletonData.asset"
    strings[12] = "Spine"
    monkeypatch.setattr(
        tskx_chara_table, "_chapter_tree",
        lambda path: {"settingList": [{"rows": [{"strings": strings}]}]},
    )

    derived = tmp_path / "derived"
    derived.mkdir()
    previous_book = _book()
    previous_book["source"].update({
        "officialUnitIds": ["1069001", "1069002"],
        "qualifiedUnitIds": ["1069001", "1069002"],
    })
    (derived / "book.json").write_text(
        json.dumps(previous_book, ensure_ascii=False), encoding="utf-8"
    )
    module = TskxModule(
        bundle_cache_dir=tmp_path,
        update_task=True,
        official_unit_ids=["1069001", "1069002", "1107003"],
        download_manifest={"entries": [{
            "kind": "story",
            "group": "1107003",
            "key": "Assets/Adventure/ImportChara/1107003.chapter.asset",
        }]},
    )

    payloads = module.build_derived(
        _index([master, _chapter_entry("1107003", "chara.bundle")]), tmp_path
    )

    table = json.loads(payloads["chara-table.json"].decode("utf-8"))
    assert table["schema"] == 1
    assert table["game"] == "tskx"
    assert table["source"] == {
        "asset": "Assets/Adventure/Master.chapter.asset",
        "bundle": "master.bundle",
        "sha256": digest,
        "sheet": "settingList[0]",
    }
    assert table["characters"] == [{
        "name": "ロロット-水着", "unit": "1107003", "variant": "m1",
    }]
    assert table["count"] == 1

    rebuilt_book = json.loads(payloads["book.json"].decode("utf-8"))
    rebuilt_units = {str(row["unitId"]): row for row in rebuilt_book["units"]}
    assert set(rebuilt_units) == {"1069001", "1069002", "1107003"}
    assert [rebuilt_units[key]["characterName"] for key in ("1069001", "1069002")] == ["セシア", "セシア"]
    assert rebuilt_units["1107003"]["characterName"] == "ロロット"
    assert [rebuilt_units[key]["unitName"] for key in ("1069001", "1069002")] == [
        "万成の幼天使", "二代目・三太九郎",
    ]
    assert rebuilt_book["source"]["officialUnitIds"] == ["1069001", "1069002", "1107003"]
    assert rebuilt_book["source"]["qualifiedUnitIds"] == ["1069001", "1069002", "1107003"]


@pytest.mark.parametrize("missing", ["master-key", "bundle-cache", "bundle-sha"])
def test_update_build_derived_preserves_chara_table_when_master_source_is_unavailable(
    tmp_path: Path, monkeypatch, missing: str,
):
    """缺主表键、缓存或索引哈希不符时不覆盖现有名表。"""
    import hashlib

    from tools import tskx_chara_table

    bundle_data = b"candidate master bundle"
    bundle_path = tmp_path / "master.bundle"
    expected = hashlib.sha256(bundle_data).hexdigest()
    if missing == "bundle-cache":
        entries = [IndexEntry(
            key="Assets/Adventure/Master.chapter.asset", kind="story", group="master",
            tags=[], files=[], source_bundles=[{"name": "master.bundle", "sha256": expected}],
            depends_on=[], complete=True, ext={},
        )]
    elif missing == "bundle-sha":
        bundle_path.write_bytes(b"different bundle")
        entries = [IndexEntry(
            key="Assets/Adventure/Master.chapter.asset", kind="story", group="master",
            tags=[], files=[], source_bundles=[{"name": "master.bundle", "sha256": expected}],
            depends_on=[], complete=True, ext={},
        )]
    else:
        entries = []
    monkeypatch.setattr(
        tskx_chara_table, "_chapter_tree",
        lambda _path: pytest.fail("不可用的候选主表不得进入解析器"),
    )
    table_path = tmp_path / "derived" / "chara-table.json"
    table_path.parent.mkdir(parents=True)
    existing = b'{"schema":1,"game":"tskx","characters":[]}'
    table_path.write_bytes(existing)

    module = TskxModule(
        bundle_cache_dir=tmp_path,
        update_task=True,
        official_unit_ids=[],
    )
    payloads = module.build_derived(_index(entries), tmp_path)

    assert "chara-table.json" not in payloads
    assert table_path.read_bytes() == existing


@pytest.mark.parametrize("tree", [
    {"settingList": [{}]},
    {"settingList": [{"rows": {}}]},
    {"settingList": [{"rows": []}]},
    {"settingList": [{"rows": [{"strings": []}]}]},
])
def test_update_build_derived_continues_when_master_rows_are_invalid(
    tmp_path: Path, monkeypatch, tree: dict,
):
    """有效缓存中的主表行缺失或解析为空时，保留其它派生结果继续发布。"""
    import hashlib

    from tools import tskx_chara_table

    bundle_data = b"candidate master bundle"
    (tmp_path / "master.bundle").write_bytes(bundle_data)
    master = IndexEntry(
        key="Assets/Adventure/Master.chapter.asset",
        kind="story",
        group="master",
        tags=[],
        files=[],
        source_bundles=[{
            "name": "master.bundle",
            "sha256": hashlib.sha256(bundle_data).hexdigest(),
        }],
        depends_on=[],
        complete=True,
        ext={},
    )
    monkeypatch.setattr(tskx_chara_table, "_chapter_tree", lambda _path: tree)
    module = TskxModule(
        bundle_cache_dir=tmp_path,
        update_task=True,
        official_unit_ids=[],
    )

    payloads = module.build_derived(_index([master]), tmp_path)

    assert "book.json" in payloads
    assert "story.json" in payloads
    assert "chara-table.json" not in payloads
