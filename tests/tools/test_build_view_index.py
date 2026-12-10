"""观看层拆分工具的用例:字段裁剪、语音分组、幂等与拒绝坏输入。"""

from __future__ import annotations

import json
from pathlib import Path

from core.library import schema
from core.library.writer import GenerationWriter
from tools.build_view_index import (
    ViewIndexError,
    audio_tracks,
    book_voices,
    build_docs,
    main,
    slim_entry,
)


def _entry(key: str, kind: str, group: str = "", files: list[dict] | None = None, tags: list[str] | None = None) -> dict:
    """构造一条代际索引条目(带观看层不用的重字段)。"""
    return {
        "key": key,
        "kind": kind,
        "group": group,
        "tags": tags or [],
        "files": files or [{"path": "assets/x/a.png", "role": "texture", "bytes": 10, "sha256": "a" * 64}],
        "source_bundles": [{"name": "b.bundle", "sha256": "b" * 64}],
        "depends_on": [],
        "complete": True,
        "ext": {},
        "closure_issues": [],
    }


def _voice(key: str, path: str) -> dict:
    """构造一条语音条目(路径按实际落盘位置给)。"""
    return _entry(key, "voice", group=key.rsplit("/", 1)[-1].rsplit(".", 1)[0],
                  files=[{"path": path, "role": "audio", "bytes": 1, "sha256": "c" * 64}])


def _index(entries: list[dict]) -> dict:
    """包成一份带 schema 的索引文档。"""
    return {"schema": 1, "game": "tskx", "generation": "g0001", "entries": entries}


def test_slim_entry_keeps_only_viewer_fields():
    """条目只留 key/kind/group/tags 与文件的 role/path。"""
    slim = slim_entry(_entry("Assets/A/b.png", "chara", "ch_1"))
    assert set(slim) == {"key", "kind", "group", "tags", "files"}
    assert slim["files"] == [{"role": "texture", "path": "assets/x/a.png"}]


def test_slim_entry_rejects_unsafe_or_missing_paths():
    """穿越路径、缺 key/kind 都显式报错,不猜。"""
    for path in ("../x.png", "a/../../x.png", "C:/x.png", "a\\b.png", ""):
        try:
            slim_entry(_entry("Assets/A/b.png", "chara", files=[{"path": path, "role": "texture"}]))
        except ViewIndexError:
            continue
        raise AssertionError(f"未拒绝不安全路径: {path!r}")

    for broken in ({"kind": "chara"}, {"key": "Assets/A/b.png"}, {"key": "Assets/A/b.png", "kind": ""}):
        try:
            slim_entry(broken)
        except ViewIndexError:
            continue
        raise AssertionError(f"未拒绝坏条目: {broken!r}")


def test_split_keeps_voice_out_of_view_index_and_counts():
    """语音单独的文档,非语音进观看层索引;总数留在 counts 里。"""
    docs = build_docs(
        _index([
            _entry("Assets/Chara/ch_1.png", "chara", "ch_1"),
            _entry("Assets/Story/main/0001.json", "story", "0001", tags=["story-program"]),
            _voice("Assets/AssetBundles/Sound/Voice/1001001/vo_c1001001_0001.ogg",
                   "assets/voice/1/vo_c1001001_0001.m4a"),
            _voice("Assets/AssetBundles/Sound/Voice/ImportChara/1001001/a001_002_0277.ogg",
                   "assets/voice/2/a001_002_0277.ogg"),
        ]),
        game="tskx",
        generation="g0001",
        asset_version="v1",
    )
    kinds = [entry["kind"] for entry in docs["index"]["entries"]]
    assert kinds == ["chara", "story"]
    assert docs["index"]["counts"] == {
        "entries": 4, "viewEntries": 2, "voiceEntries": 2, "audioTracks": 2,
        "storyVoiceNames": 1,
    }
    # 图鉴语音已经按单位登记；剧情语音只保留计数，不再重复列出十几万条主干名。
    assert "storyVoiceNames" not in docs["index"]
    assert docs["index"]["generation"] == "g0001"
    assert docs["index"]["source_asset_version"] == "v1"
    # 语音文档不重复 key/tags 这些观看层用不到的字段。
    assert docs["audio"]["tracks"] == [
        ["a001_002_0277", "assets/voice/2/a001_002_0277.ogg"],
        ["vo_c1001001_0001", "assets/voice/1/vo_c1001001_0001.m4a"],
    ]


def test_book_voices_group_by_unit_and_skip_other_voices():
    """图鉴语音按单位分组;剧情语音与背景语音不混进来。"""
    voices = [
        slim_entry(_voice("Assets/AssetBundles/Sound/Voice/1001002/vo_c1001002_0002.ogg", "assets/v/1.ogg")),
        slim_entry(_voice("Assets/AssetBundles/Sound/Voice/1001001/vo_c1001001_0001.ogg", "assets/v/2.m4a")),
        slim_entry(_voice("Assets/AssetBundles/Sound/Voice/ImportChara/1001001/a001.ogg", "assets/v/3.ogg")),
        slim_entry(_voice("Assets/AssetBundles/Sound/BgVoice/b001_002_0068.ogg", "assets/v/4.ogg")),
    ]
    grouped = book_voices(voices)
    assert list(grouped) == ["1001001", "1001002"]
    assert grouped["1001001"] == {"vo_c1001001_0001": "assets/v/2.m4a"}
    assert grouped["1001002"] == {"vo_c1001002_0002": "assets/v/1.ogg"}


def test_audio_tracks_use_stored_path_and_skip_non_audio():
    """主干名取文件名去掉扩展名,路径用真实落盘文件;没有音频文件的条目不记。"""
    voices = [
        slim_entry(_voice("Assets/AssetBundles/Sound/Voice/1001001/vo_c1001001_0001.ogg",
                          "assets/voice/9/vo_c1001001_0001.m4a")),
        slim_entry(_entry("Assets/AssetBundles/Sound/Voice/1001001/vo_c1001001_0002.ogg", "voice",
                          files=[{"path": "assets/voice/9/vo_c1001001_0002.atlas.txt", "role": "atlas"}])),
    ]
    assert audio_tracks(voices) == [["vo_c1001001_0001", "assets/voice/9/vo_c1001001_0001.m4a"]]


def _write_library(root: Path, entries: list[dict]) -> None:
    """写一个只含激活代际的最小库。"""
    gen = root / "generations" / "tskx" / "g0001"
    gen.mkdir(parents=True)
    (gen / "index.json").write_text(json.dumps(_index(entries), ensure_ascii=False), encoding="utf-8")
    (root / "manifest.json").write_text(json.dumps({
        "schema": 1,
        "tool_version": "test",
        "generated_at": "2026-11-03T00:00:00Z",
        "games": [{
            "id": "tskx",
            "generation": "g0001",
            "path": "generations/tskx/g0001",
            "source_asset_version": "v9",
            "entry_count": len(entries),
            "complete": True,
        }],
    }, ensure_ascii=False), encoding="utf-8")


def test_main_writes_three_docs_to_active_version_with_stable_output(tmp_path, capsys):
    """命令行把三份文档写进当前版本目录，对外只报告固定派生路径。"""
    _write_library(tmp_path, [
        _entry("Assets/Chara/ch_1.png", "chara", "ch_1"),
        _voice("Assets/AssetBundles/Sound/Voice/1001001/vo_c1001001_0001.ogg", "assets/voice/1/v.m4a"),
    ])
    out = tmp_path / "generations" / "tskx" / "g0001" / "derived" / "view"
    assert main(["--library-root", str(tmp_path)]) == 0
    assert "g0001" not in capsys.readouterr().out
    first = {path.name: path.read_bytes() for path in sorted(out.glob("*.json"))}
    assert sorted(first) == ["audio.json", "bookvoices.json", "index.json"]
    assert main(["--library-root", str(tmp_path)]) == 0
    assert "g0001" not in capsys.readouterr().out
    again = {path.name: path.read_bytes() for path in sorted(out.glob("*.json"))}
    assert first == again

    view = json.loads(first["index.json"])
    assert view["generation"] == "g0001"
    assert view["source_asset_version"] == "v9"
    assert [entry["kind"] for entry in view["entries"]] == ["chara"]
    assert json.loads(first["bookvoices.json"])["units"] == {"1001001": {"vo_c1001001_0001": "assets/voice/1/v.m4a"}}


def test_main_reads_versioned_index_and_defaults_output_to_derived_view(tmp_path):
    """活树清单使用版本化索引，精简索引落在游戏树的 derived/view/。

    `<game>/view/` 是采集器写观看分片的目录（`view/index.json` 是分片清单），
    精简索引不能写进去，否则会把分片清单覆盖掉。
    """
    writer = GenerationWriter(tmp_path, "tskx", "g0001")
    writer.write_index(schema.SourceRef("v1", "flat-source"), [])
    assert writer.verify_staging().ok
    writer.publish()

    assert main(["--library-root", str(tmp_path)]) == 0

    game_root = tmp_path / "tskx"
    assert sorted(path.name for path in (game_root / "derived" / "view").glob("*.json")) == [
        "audio.json",
        "bookvoices.json",
        "index.json",
    ]
    assert not (game_root / "view").exists()


def test_main_rejects_empty_library_and_missing_game(tmp_path):
    """空库与库里没有该游戏都返回 2,不写半份文档。"""
    assert main(["--library-root", str(tmp_path)]) == 2

    _write_library(tmp_path, [_entry("Assets/Chara/ch_1.png", "chara", "ch_1")])
    assert main(["--library-root", str(tmp_path), "--game", "dotabyss"]) == 2
    assert not (tmp_path / "derived" / "dotabyss").exists()


def test_main_rejects_index_with_duplicate_keys(tmp_path):
    """重复 key 直接报错:否则语音表会悄悄丢掉一条。"""
    entry = _entry("Assets/Chara/ch_1.png", "chara", "ch_1")
    _write_library(tmp_path, [entry, entry])
    assert main(["--library-root", str(tmp_path)]) == 2
