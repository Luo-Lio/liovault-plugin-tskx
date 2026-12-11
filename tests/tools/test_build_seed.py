"""TSKX 内置目录快照构建的纯合成测试。"""

from __future__ import annotations

import gzip
import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from build_seed import (  # noqa: E402
    BuildSeedError, _select_icons, build_seed, enrich_story_assets, transform_story,
)


def _write_json(path: Path, document) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")


def _index_entry(key: str, kind: str, path: str | None = None) -> dict:
    files = []
    if path is not None:
        raw = b"icon-bytes"
        files.append({
            "path": path,
            "role": "texture",
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        })
    return {
        "key": key,
        "kind": kind,
        "group": "",
        "tags": [],
        "source_bundles": [],
        "depends_on": [],
        "complete": bool(files),
        "ext": {},
        "files": files,
    }


def _library(tmp_path: Path) -> tuple[Path, Path, Path]:
    root = tmp_path / "library-root"
    game_root = root / "tskx"
    source = {"asset_version": "v1", "catalog_hash": "catalog-hash"}
    icon_paths = {
        "best": "assets/icon/best.png",
        "fallback": "assets/icon/fallback.png",
    }
    entries = [
        _index_entry(
            "Assets/AssetBundles/Sprites/Chara/Thumb_001/chara_1001001_2_1.png",
            "icon", icon_paths["fallback"],
        ),
        _index_entry(
            "Assets/AssetBundles/Sprites/Chara/Thumb_005/L/chara_1001001_2_1.png",
            "icon", icon_paths["best"],
        ),
        _index_entry("Assets/Adventure/MainScenario/MainScenario0001.chapter.asset", "story"),
        _index_entry("Assets/AssetBundles/Sound/Voice/1001001/voice.ogg", "voice"),
        _index_entry("story/catalog.json", "story", "story/catalog.json"),
    ]
    index = {"schema": 1, "game": "tskx", "generation": "g0001", "source": source, "entries": entries}
    _write_json(root / "manifest.json", {
        "schema": 1,
        "games": [{"id": "tskx", "generation": "g0001", "index": "tskx/index/g0001.json"}],
    })
    _write_json(game_root / "index/g0001.json", index)
    _write_json(game_root / "derived/book.json", {
        "schema": 1, "source": {"game": "tskx"},
        "units": [{"unitId": 1001001}],
    })
    story = {
        "schema": 1,
        "counts": {},
        "libraryOnly": ["LocalChapter"],
        "chapters": [
            {"chapterAsset": "MainScenario0001", "area": "main", "title": "真实主线", "playable": True,
             "episodes": [{"chapterAsset": "MainScenario0001", "title": "第一话", "playable": True}]},
            {"chapterAsset": "LocalChapter", "area": "main", "title": "本地章", "playable": True, "episodes": []},
        ],
        "main": {"parts": [{"partNumber": 1, "chapters": [
            {"chapterAsset": "MainScenario0001", "title": "真实主线", "playable": True,
             "episodes": [{"chapterAsset": "MainScenario0001", "playable": True}]},
            {"chapterAsset": "LocalChapter", "title": "本地章", "playable": True, "episodes": []},
        ]}]},
        "event": {"events": [{"chapterAsset": "LocalChapter", "episodes": [
            {"chapterAsset": "LocalChapter", "playable": True},
        ]}]},
        "chara": {"characters": [{"characterId": "1001001", "chapterAsset": "1001001",
                                     "playable": True, "episodes": [
            {"chapterAsset": "1001001", "playable": True},
        ]}]},
        "episodes": [
            {"chapterAsset": "MainScenario0001", "playable": True},
            {"chapterAsset": "LocalChapter", "playable": True},
        ],
    }
    _write_json(game_root / "derived/story.json", story)
    _write_json(game_root / "derived/coverage.json", {
        "schema": 1, "library": {}, "download": {},
        "categories": {
            name: {"units": 1, "unitsWithMissing": 0, "entries": 3, "present": 3,
                  "complete": 2, "missing": 0, "missingBundles": 0}
            for name in ("chara", "voice", "bookVoice", "cutin", "anim")
        } | {"story": {"units": 1, "playable": 1, "episodes": 1}},
        "units": [],
    })
    _write_json(game_root / "derived/view/availability.json", {
        "schema": 1, "game": "tskx", "source": {"generation": "", "asset_version": "old", "catalog_hash": "old"},
        "units": {"1001001": {"story": True}},
    })
    _write_json(game_root / "derived/chara-table.json", {
        "schema": 1, "game": "tskx", "source": {}, "count": 0, "characters": [],
    })
    story_catalog = b'{"schema":1,"entries":[]}'
    (game_root / "story").mkdir(parents=True, exist_ok=True)
    (game_root / "story" / "catalog.json").write_bytes(story_catalog)
    index["entries"][-1]["files"][0]["bytes"] = len(story_catalog)
    index["entries"][-1]["files"][0]["sha256"] = hashlib.sha256(story_catalog).hexdigest()
    native_document = b'{"schema":1,"nodes":[]}'
    native_texture = b"native-png"
    (game_root / "native-ui" / "tskx").mkdir(parents=True)
    (game_root / "native-ui" / "tskx.json").write_bytes(native_document)
    (game_root / "native-ui" / "tskx" / "button.png").write_bytes(native_texture)
    index["entries"].append({
        "key": "native-ui/tskx.json",
        "kind": "other",
        "group": "native-ui",
        "tags": ["native-ui"],
        "source_bundles": [],
        "depends_on": [],
        "complete": True,
        "ext": {},
        "files": [
            {
                "path": "native-ui/tskx.json",
                "role": "text",
                "bytes": len(native_document),
                "sha256": hashlib.sha256(native_document).hexdigest(),
            },
            {
                "path": "native-ui/tskx/button.png",
                "role": "texture",
                "bytes": len(native_texture),
                "sha256": hashlib.sha256(native_texture).hexdigest(),
            },
        ],
    })
    _write_json(game_root / "index/g0001.json", index)
    for relative in icon_paths.values():
        path = game_root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"icon-bytes")
    download = tmp_path / "download.json"
    _write_json(download, {"schema": 1, "game": "tskx", "source_asset_version": "v1", "entries": [{"key": "x"}]})
    return root, download, tmp_path / "seed"


def test_select_icons_uses_path_priority_and_errors_on_missing():
    index = {"entries": [
        _index_entry("x/Thumb_001/chara_1_2_1.png", "icon"),
        _index_entry("x/Thumb_005/L/chara_1_2_1.png", "icon"),
    ]}

    selected = _select_icons(index, [{"unitId": 1}])

    assert selected["1"]["key"] == "x/Thumb_005/L/chara_1_2_1.png"
    with pytest.raises(BuildSeedError, match="缺少.*头像"):
        _select_icons(index, [{"unitId": 2}])


def test_transform_story_removes_library_only_and_marks_all_pending():
    source = {
        "libraryOnly": ["LocalChapter"],
        "counts": {},
        "chapters": [
            {"chapterAsset": "Keep", "playable": True, "episodes": [{"chapterAsset": "Keep", "playable": True}]},
            {"chapterAsset": "LocalChapter", "playable": True, "episodes": []},
        ],
        "main": {"parts": [{"chapters": [
            {"chapterAsset": "Keep", "playable": True, "episodes": [{"chapterAsset": "Keep", "playable": True}]},
            {"chapterAsset": "LocalChapter", "playable": True, "episodes": []},
        ]}]},
        "event": {"events": [{"chapterAsset": "LocalChapter", "episodes": [{"chapterAsset": "LocalChapter"}]}]},
        "chara": {"characters": [{"chapterAsset": "Keep", "episodes": [{"chapterAsset": "Keep", "playable": True}]}]},
        "episodes": [{"chapterAsset": "Keep", "playable": True}, {"chapterAsset": "LocalChapter", "playable": True}],
    }

    result = transform_story(source)

    assert result["libraryOnly"] == []
    assert [row["chapterAsset"] for row in result["chapters"]] == ["Keep"]
    assert result["chapters"][0]["completionStatus"] == "download-pending"
    assert result["chapters"][0]["playable"] is False
    assert result["chapters"][0]["episodes"][0]["playable"] is False
    assert result["main"]["parts"][0]["chapters"][0]["completionStatus"] == "download-pending"
    assert result["event"]["events"] == []
    assert result["episodes"] == [{"chapterAsset": "Keep", "playable": False}]
    assert result["counts"]["playableChapters"] == result["counts"]["playableEpisodes"] == 0


def test_transform_story_keeps_catalog_only_official_chapters():
    """官方目录新增、离线主表未登记的章节要保留为待下载，而不是按本地章删掉。"""
    source = {
        "libraryOnly": [
            "MainScenario0006", "HomeEventScenario0001", "LocalChapter",
        ],
        "counts": {},
        "chapters": [
            {
                "chapterAsset": "MainScenario0006", "area": "main", "title": "官方主线",
                "playable": True,
                "episodes": [{"chapterAsset": "MainScenario0006", "playable": True}],
            },
            {
                "chapterAsset": "HomeEventScenario0001", "area": "event", "title": "官方活动",
                "playable": True,
                "episodes": [{"chapterAsset": "HomeEventScenario0001", "playable": True}],
            },
            {
                "chapterAsset": "LocalChapter", "area": "event", "title": "本地章",
                "playable": True,
                "episodes": [{"chapterAsset": "LocalChapter", "playable": True}],
            },
        ],
        "main": {"parts": []},
        "event": {"events": []},
        "chara": {"characters": []},
        "episodes": [
            {"chapterAsset": "MainScenario0006", "playable": True},
            {"chapterAsset": "HomeEventScenario0001", "playable": True},
            {"chapterAsset": "LocalChapter", "playable": True},
        ],
    }

    result = transform_story(
        source, {"MainScenario0006", "HomeEventScenario0001"}
    )

    assert [row["chapterAsset"] for row in result["chapters"]] == [
        "MainScenario0006", "HomeEventScenario0001",
    ]
    assert all(row["playable"] is False for row in result["chapters"])
    assert all(
        row["completionStatus"] == "download-pending"
        for row in result["chapters"]
    )
    assert result["libraryOnly"] == []
    # 官方主线章没有部号，放进「其他章节」，页面才看得到。
    extra = result["main"]["parts"][-1]
    assert extra["partNumber"] is None
    assert [row["chapterAsset"] for row in extra["chapters"]] == ["MainScenario0006"]
    assert [row["chapterAsset"] for row in result["episodes"]] == [
        "MainScenario0006", "HomeEventScenario0001",
    ]


def test_enrich_story_assets_fills_bgm_stills_sprites_and_event_parts(tmp_path: Path):
    story_root = tmp_path / "story"
    _write_json(tmp_path / "derived" / "chara-table.json", {"characters": [
        {"name": "ロロット-水着", "unit": "1107003", "variant": "m1"},
    ]})
    _write_json(story_root / "MainScenario0001.json", {"instructions": [
        {"op": "bg", "args": ["bg_001"]},
        {"op": "bgm", "args": ["BGM_A013"]},
        {"op": "sprite", "args": ["STILL_031"]},
        {"op": "sprite", "args": ["ch_1001001_b"]},
        {"op": "bgevent", "args": ["st_1001001"]},
        {"op": "text", "args": ["", "", "a001_002_0001"]},
        {"op": "text", "args": ["ロロット-水着", "", "vo_1107003_01", "", "Chara1"]},
        {"op": "text", "args": ["ロロット-水着", "", "", "", ""]},
    ]})
    _write_json(story_root / "MainScenario0002.json", {"instructions": [
        {"op": "se", "args": ["SE_0011"]},
    ]})
    _write_json(story_root / "1001001.json", {"instructions": [
        {"op": "bg", "args": ["bg_chara"]},
    ]})
    story = {
        "chapters": [
            {"chapterAsset": "MainScenario0001", "area": "main", "assets": {"bg": ["bg_old"]}},
            {"chapterAsset": "MainScenario0002", "area": "main", "assets": {}},
            {"chapterAsset": "1001001", "area": "chara", "characterId": "1001001", "assets": {}},
        ],
        "main": {"parts": [{"chapters": [{"chapterAsset": "MainScenario0001"}]}]},
        "event": {"events": [{
            "chapterAsset": "MainScenario0001",
            "episodes": [{"chapterAsset": "MainScenario0001"}, {"chapterAsset": "MainScenario0002"}],
        }]},
        "chara": {"characters": [{"chapterAsset": "1001001", "characterId": "1001001"}]},
    }

    enrich_story_assets(story, story_root)

    chapter = story["chapters"][0]
    assert chapter["assets"] == {
        "bg": ["bg_001", "bg_old"],
        "bgm": ["BGM_A013"],
        "still": ["still_031"],
        "chara": ["ch_1001001", "ch_1107003", "st_1001001"],
        "voice": ["a001_002_0001", "vo_1107003_01"],
    }
    assert story["main"]["parts"][0]["chapters"][0]["assets"] == chapter["assets"]
    event = story["event"]["events"][0]
    assert [part["asset"] for part in event["parts"]] == ["MainScenario0001", "MainScenario0002"]
    assert event["assets"]["bgm"] == ["BGM_A013"]
    assert event["assets"]["se"] == ["SE_0011"]
    chara = story["chara"]["characters"][0]
    assert chara["assets"] == {
        "bg": ["bg_chara"], "cutin": ["1001001"], "still": ["st_1001001"],
    }


def test_build_seed_writes_slim_index_views_coverage_and_gzip(tmp_path: Path):
    root, download, out = _library(tmp_path)

    descriptor = build_seed(root, download, out)
    index = json.loads((out / "index.json").read_text(encoding="utf-8"))
    coverage = json.loads((out / "derived/coverage.json").read_text(encoding="utf-8"))
    availability = json.loads((out / "derived/view/availability.json").read_text(encoding="utf-8"))
    view_index = json.loads((out / "derived/view/index.json").read_text(encoding="utf-8"))
    gz_path = out / descriptor["download"]["path"]

    assert len(index["entries"]) == 6
    assert [len(row["files"]) for row in index["entries"]] == [0, 1, 0, 0, 1, 2]
    assert view_index["generation"] == "g0001"
    assert availability["source"] == {
        "generation": "g0001", "asset_version": "v1", "catalog_hash": "catalog-hash",
    }
    assert coverage["library"] == {"entries": 6, "complete": 0}
    assert "E:\\" not in json.dumps(coverage)
    assert json.loads(gzip.decompress(gz_path.read_bytes()))["game"] == "tskx"
    assert descriptor["entry_count"] == 6
    assert (out / "story" / "catalog.json").read_bytes() == b'{"schema":1,"entries":[]}'
    assert (out / "native-ui" / "tskx.json").read_bytes() == b'{"schema":1,"nodes":[]}'
    assert (out / "native-ui" / "tskx" / "button.png").read_bytes() == b"native-png"
