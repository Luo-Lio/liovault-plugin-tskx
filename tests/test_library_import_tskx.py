"""TSKX 资源包扫描、选择与派生重建（自有插件仓版本）。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from core.library import schema
from core.library.manifest import read_manifest
from core.library.schema import IndexEntry
from games.tskx.import_package import merge_story
from games.tskx.module import MODULE
from tools.library_import import run_import_task, scan_package


TSKX_SOURCE = {"asset_version": "tskx-1", "catalog_hash": "b" * 64}
UNIT1 = 1001001
UNIT2 = 1002002
MAIN_CHAPTER = "MainScenario0001"
EVENT_CHAPTER = "StoryEventScenario0001"
CHARA_CHAPTER = "1001001"


def _json(path: Path, document: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")


def _entry(
    key: str,
    kind: str,
    group: str,
    path: str,
    content: bytes,
    *,
    role: str,
    tags: list[str] | None = None,
) -> dict:
    digest = hashlib.sha256(content).hexdigest()
    return {
        "key": key,
        "kind": kind,
        "group": group,
        "tags": list(tags or []),
        "files": [{"path": path, "role": role, "bytes": len(content), "sha256": digest}],
        "source_bundles": [],
        "depends_on": [],
        "complete": True,
        "ext": {},
        "closure_issues": [],
    }


def _write_asset(root: Path, relative: str, content: bytes) -> None:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)


def _package(tmp_path: Path, game: str, source: dict, entries: list[dict], derived: dict[str, dict]) -> Path:
    root = tmp_path / f"{game}-package"
    root.mkdir(parents=True)
    _json(root / "index" / "g0001.json", {
        "schema": schema.SCHEMA,
        "game": game,
        "generation": "g0001",
        "source": source,
        "entries": entries,
    })
    for relative, document in derived.items():
        _json(root / relative, document)
    return root


def _run_import(library: Path, payload: dict, *, on_progress=None, should_cancel=None) -> str:
    return run_import_task(
        library_root=library,
        payload=payload,
        module=MODULE,
        on_progress=on_progress,
        should_cancel=should_cancel,
    )


def _payload(game: str, package: Path, selection: dict) -> dict:
    return {
        "action": "import",
        "game": game,
        "package_path": str(package),
        "import_selection": selection,
        "delete_package": False,
    }


def _tskx_package(tmp_path: Path, *, include_main: bool = True) -> Path:
    root = tmp_path / "tskx-package"
    root.mkdir(parents=True)
    entries: list[dict] = []

    def add(
        key: str,
        kind: str,
        group: str,
        relative: str,
        content: bytes,
        role: str = "texture",
        tags: list[str] | None = None,
    ) -> str:
        _write_asset(root, relative, content)
        entries.append(_entry(key, kind, group, relative, content, role=role, tags=tags))
        return relative

    sprite1 = add(
        f"Assets/AssetBundles/Characters/HighQuality/ch_{UNIT1}/ch_{UNIT1}.png",
        "chara", f"ch_{UNIT1}", f"assets/chara/aaaa/ch_{UNIT1}.png", b"sprite-1",
    )
    icon1 = add(
        f"Assets/AssetBundles/Sprites/Chara/Thumb_003/chara_{UNIT1}_2_1.png",
        "icon", f"chara_{UNIT1}_2_1", f"assets/icon/bbbb/chara_{UNIT1}_2_1.png", b"icon-1",
    )
    voice1 = add(
        f"Assets/AssetBundles/Sound/Voice/{UNIT1}/vo_c{UNIT1}_0001.ogg",
        "voice", str(UNIT1), f"assets/voice/cccc/vo_c{UNIT1}_0001.m4a", b"voice-1", role="audio",
    )
    add(
        f"Assets/AssetBundles/Characters/HighQuality/ch_{UNIT2}/ch_{UNIT2}.png",
        "chara", f"ch_{UNIT2}", f"assets/chara/dddd/ch_{UNIT2}.png", b"sprite-2",
    )
    add(
        f"Assets/AssetBundles/Sprites/Chara/Thumb_003/chara_{UNIT2}_2_1.png",
        "icon", f"chara_{UNIT2}_2_1", f"assets/icon/eeee/chara_{UNIT2}_2_1.png", b"icon-2",
    )
    add(
        f"Assets/AssetBundles/Sound/Voice/{UNIT2}/vo_c{UNIT2}_0001.ogg",
        "voice", str(UNIT2), f"assets/voice/ffff/vo_c{UNIT2}_0001.m4a", b"voice-2", role="audio",
    )

    asset_files: dict[str, str] = {}
    for group, content in (
        ("BG1", b"bg"), ("UI1", b"ui"), ("CUT1", b"cutin"), ("ST1", b"still"),
    ):
        kind = "chara" if group == "ST1" else ("ui" if group == "UI1" else ("cutin" if group == "CUT1" else "bg"))
        asset_files[group] = add(
            f"Assets/AssetBundles/Story/{kind}/{group}.png",
            kind, group, f"assets/{kind}/1111/{group}.png", content,
        )

    for chapter in (MAIN_CHAPTER, EVENT_CHAPTER, CHARA_CHAPTER):
        relative = f"assets/story/2222/{chapter}.chapter.asset"
        _write_asset(root, relative, chapter.encode())
        entries.append({
            **_entry(
                f"Assets/Adventure/{chapter}.chapter.asset",
                "story", chapter, relative, chapter.encode(), role="text",
            ),
            "files": [],
            "complete": False,
        })
        add(
            f"story/{chapter}.json", "other", "story", f"story/{chapter}.json",
            chapter.encode(), role="text", tags=["story-program"],
        )
    add(
        "story/catalog.json", "other", "story", "story/catalog.json",
        b"catalog", role="text", tags=["story-catalog"],
    )
    add(
        "native-ui/tskx.json", "other", "native-ui", "native-ui/tskx.json",
        b"native-ui", role="text", tags=["native-ui"],
    )

    _write_asset(root, "derived/titleband/bg.png", b"title-bg")
    _json(root / "derived" / "titleband" / "spec.json", {
        "schema": 1,
        "id": "tskx-title-band",
        "version": 1,
        "game": "tskx",
        "canvas": {"width": 1280, "height": 720},
        "source": "TitleBand.prefab",
        "texts": {},
        "sprites": {"bg": {"file": "bg.png"}},
    })

    def chapter(area: str, chapter_asset: str, **extra) -> dict:
        return {
            "area": area,
            "chapterAsset": chapter_asset,
            "chapterName": chapter_asset,
            "title": chapter_asset,
            "playable": True,
            "assets": {"bg": ["BG1"], "se": [], "ui": ["UI1"], "cutin": ["CUT1"], "still": ["ST1"]},
            "episodeCount": 1,
            "episodes": [{
                "id": f"{chapter_asset}:0001",
                "kind": area,
                "chapterAsset": chapter_asset,
                "label": "0001",
                "title": "第1話",
                "r18": False,
                "playable": True,
            }],
            **extra,
        }

    main = chapter("main", MAIN_CHAPTER, partNumber=1, chapterNo=1, chapterName="1章")
    event = chapter(
        "event", EVENT_CHAPTER, eventId=200046, eventName="活动一",
        bannerId="1", partNumber=None, chapterNo=None,
    )
    chara = chapter(
        "chara", CHARA_CHAPTER, characterId=str(UNIT1), characterName="单位一",
        debut={"partNumber": 1, "chapterNo": 1, "chapterAsset": MAIN_CHAPTER, "chapterName": "1章"},
    )
    flat = [main, event, chara] if include_main else [event, chara]

    _json(root / "derived" / "book.json", {
        "schema": 1,
        "source": {"kind": "offline-picture-book", "game": "tskx", "appVersion": "1", "assetHash": "1"},
        "counts": {"units": 2, "characters": 2, "names": 2, "voices": 2},
        "camps": [],
        "characters": [
            {"characterId": 1, "name": "单位一", "names": ["单位一"], "unitIds": [UNIT1], "unitCount": 1},
            {"characterId": 2, "name": "单位二", "names": ["单位二"], "unitIds": [UNIT2], "unitCount": 1},
        ],
        "units": [
            {
                "unitId": UNIT1, "characterId": 1, "characterName": "单位一",
                "fullName": "单位一 全名", "unitName": "型番一",
                "voices": [{"name": "标题", "id": f"vo_c{UNIT1}_0001", "unlock": 1, "condition": None}],
            },
            {
                "unitId": UNIT2, "characterId": 2, "characterName": "单位二",
                "fullName": "单位二 全名", "unitName": "型番二",
                "voices": [{"name": "标题", "id": f"vo_c{UNIT2}_0001", "unlock": 1, "condition": None}],
            },
        ],
    })
    _json(root / "derived" / "story.json", {
        "schema": 1,
        "source": {"kind": "offline-story-master", "game": "tskx"},
        "counts": {
            "mainEpisodes": 1 if include_main else 0,
            "eventEpisodes": 1,
            "charaEpisodes": 1,
            "episodes": len(flat),
            "chapters": len(flat),
            "playableChapters": len(flat),
            "playableEpisodes": len(flat),
            "libraryOnlyChapters": 0,
        },
        "main": {"parts": [{"partNumber": 1, "chapters": [main]}] if include_main else []},
        "event": {"events": [{
            "eventId": 200046, "eventName": "活动一", "bannerId": "1",
            "episodeCount": 1, "playable": True, "episodes": [event["episodes"][0]],
        }]},
        "chara": {"characters": [chara]},
        "chapters": flat,
        "episodes": [row["episodes"][0] for row in flat],
        "libraryOnly": [],
    })

    _json(root / "index" / "g0001.json", {
        "schema": schema.SCHEMA,
        "game": "tskx",
        "generation": "g0001",
        "source": TSKX_SOURCE,
        "entries": entries,
    })
    return root


def test_tskx_scan_lists_units_and_story_groups(tmp_path):
    package = _tskx_package(tmp_path)

    document = scan_package(tmp_path / "library", "tskx", str(package), module=MODULE)

    assert document["game"] == "tskx"
    assert document["catalog"]["characters"] == 2
    characters = {item["id"]: item for item in document["characters"]}
    assert characters[str(UNIT1)]["categories"] == ["sprites", "voice", "story"]
    assert characters[str(UNIT1)]["stories"] == 1
    assert characters[str(UNIT2)]["categories"] == ["sprites", "voice"]
    groups = {item["id"]: item for item in document["storyGroups"]}
    assert groups["main"]["count"] == 1
    assert groups["main"]["unit"] == "章"
    assert groups["event"]["count"] == 1
    assert document["ui"] is False


def test_tskx_import_publishes_book_story_and_view_documents(tmp_path):
    package = _tskx_package(tmp_path)
    library = tmp_path / "library"

    generation = _run_import(library, _payload("tskx", package, {
        "characters": [{"id": str(UNIT1), "categories": ["sprites", "voice", "story"]}],
        "story_groups": ["main", "event"],
        "ui": False,
    }))

    active = next(item for item in read_manifest(library).games if item.id == "tskx")
    assert active.generation == generation
    index = json.loads((library / "tskx" / "index" / f"{generation}.json").read_text(encoding="utf-8"))
    keys = {entry["key"] for entry in index["entries"]}
    assert f"Assets/AssetBundles/Characters/HighQuality/ch_{UNIT1}/ch_{UNIT1}.png" in keys
    assert f"Assets/AssetBundles/Sound/Voice/{UNIT1}/vo_c{UNIT1}_0001.ogg" in keys
    assert "Assets/AssetBundles/Story/bg/BG1.png" in keys
    assert "Assets/AssetBundles/Story/chara/ST1.png" in keys
    assert f"story/{CHARA_CHAPTER}.json" in keys
    assert f"story/{MAIN_CHAPTER}.json" in keys
    assert "story/catalog.json" in keys
    assert "native-ui/tskx.json" in keys
    assert f"Assets/AssetBundles/Characters/HighQuality/ch_{UNIT2}/ch_{UNIT2}.png" not in keys

    book = json.loads((library / "tskx" / "derived" / "book.json").read_text(encoding="utf-8"))
    assert [unit["unitId"] for unit in book["units"]] == [UNIT1]
    assert [row["characterId"] for row in book["characters"]] == [1]
    assert book["generation"] == generation

    story = json.loads((library / "tskx" / "derived" / "story.json").read_text(encoding="utf-8"))
    assert story["counts"]["chapters"] == 3
    assert story["counts"]["mainEpisodes"] == 1
    assert story["counts"]["eventEpisodes"] == 1
    assert story["counts"]["charaEpisodes"] == 1
    assert [part["partNumber"] for part in story["main"]["parts"]] == [1]
    assert [event["eventId"] for event in story["event"]["events"]] == [200046]
    assert [row["characterId"] for row in story["chara"]["characters"]] == [str(UNIT1)]

    assert (library / "tskx" / "derived" / "titleband" / "spec.json").is_file()
    assert (library / "tskx" / "derived" / "titleband" / "bg.png").is_file()
    coverage = json.loads((library / "tskx" / "derived" / "coverage.json").read_text(encoding="utf-8"))
    assert coverage["schema"] == 1
    assert coverage["library"]["entries"] == len(index["entries"])
    unit_coverage = next(row for row in coverage["units"] if row["unitId"] == str(UNIT1))
    assert unit_coverage["voice"]["entries"] == 1
    assert unit_coverage["story"]["program"] is True
    assert coverage["categories"]["voice"]["present"] == 1
    view = json.loads((library / "tskx" / "derived" / "view" / "index.json").read_text(encoding="utf-8"))
    assert view["generation"] == generation
    assert isinstance(view["entries"], list)
    voices = json.loads((library / "tskx" / "derived" / "view" / "bookvoices.json").read_text(encoding="utf-8"))
    assert str(UNIT1) in voices["units"]


def test_tskx_import_keeps_empty_main_when_package_has_no_main(tmp_path):
    package = _tskx_package(tmp_path, include_main=False)
    library = tmp_path / "library"

    _run_import(library, _payload("tskx", package, {
        "characters": [],
        "story_groups": ["event"],
        "ui": False,
    }))

    story = json.loads((library / "tskx" / "derived" / "story.json").read_text(encoding="utf-8"))
    assert story["main"]["parts"] == []
    assert story["counts"]["mainEpisodes"] == 0
    assert story["counts"]["eventEpisodes"] == 1
    # 没有选择角色剧情:角色章节在包内存在但未导入,目录里也不该出现。
    assert story["chara"]["characters"] == []


def test_tskx_import_marks_missing_chapter_assets_as_warning(tmp_path):
    package = _tskx_package(tmp_path)
    index_path = package / "index" / "g0001.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    index["entries"] = [
        entry for entry in index["entries"]
        if entry["key"] != "Assets/AssetBundles/Story/chara/ST1.png"
    ]
    _json(index_path, index)
    warnings: list = []

    _run_import(
        library := tmp_path / "library",
        _payload("tskx", package, {
            "characters": [{"id": str(UNIT1), "categories": ["story"]}],
            "story_groups": [],
            "ui": False,
        }),
        on_progress=lambda event: warnings.append(event.message),
    )

    assert any("ST1" in message for message in warnings)
    assert (library / "tskx" / "index").is_dir()


def test_tskx_merge_story_backfills_chara_still_from_index():
    """资源包没写 still 时，按已下载的 st_<单位号> 组补回 R18 封面来源。"""
    entries = [
        IndexEntry.from_dict(_entry(
            f"Assets/Adventure/ImportChara/{UNIT1}.chapter.asset",
            "story", str(UNIT1), f"assets/story/{UNIT1}.chapter.asset", b"story", role="text",
        )),
        IndexEntry.from_dict(_entry(
            f"Assets/AssetBundles/Stills/st_{UNIT1}/st_{UNIT1}.png",
            "chara", f"st_{UNIT1}", f"assets/chara/{UNIT1}/st_{UNIT1}.png", b"still", role="texture",
        )),
    ]
    chapter = {
        "area": "chara",
        "chapterAsset": str(UNIT1),
        "characterId": str(UNIT1),
        "characterName": "单位一",
        "playable": True,
        "assets": {"bg": []},
        "episodes": [{"id": f"{UNIT1}:0001", "playable": True}],
    }

    story = merge_story({"chapters": [chapter]}, None, entries)

    assert story["chapters"][0]["assets"]["still"] == [f"st_{UNIT1}"]
    assert story["chara"]["characters"][0]["assets"]["still"] == [f"st_{UNIT1}"]
