"""独立写入工具在活树库上的二次发布回归。"""

import json
from types import SimpleNamespace

import pytest

from core.library import manifest, schema
from core.library.layout import active_index_path
from core.library.locks import game_collection_lock
from core.library.writer import GenerationWriter
from tools import add_native_ui, add_story


def _entry(key, file, *, kind="other", group="test", tags=None):
    """创建引用单个文件的完整索引条目。"""
    return schema.IndexEntry(
        key, kind, group, tags or [], [file], [], [], True, {}
    )


def _flat_library_with_story(root):
    """用现有 writer 建立含旧剧情与目录的活树基线。"""
    writer = GenerationWriter(root, "tskx", "g0001")
    shared = writer.add_file("bg", "texture", "shared.bin", b"unchanged asset")
    chapter = writer.add_file("story", "text", "1001001.chapter.asset", b"chapter source")
    story = writer.stage_derived(
        "story/1001001.json", b'{"revision":0,"instructions":[]}\n', "text"
    )
    catalog = writer.stage_derived(
        "story/catalog.json", b'{"schema":1,"entries":[]}\n', "text"
    )
    entries = [
        _entry("Assets/Background/shared.bin", shared, kind="bg"),
        _entry("Assets/Story/1001001.chapter.asset", chapter, kind="story"),
        _entry("story/1001001.json", story, tags=["story-program"]),
        _entry("story/catalog.json", catalog, tags=["story-catalog"]),
    ]
    index = writer.write_index(schema.SourceRef("v1", "catalog-hash"), entries)
    assert writer.verify_staging().ok
    writer.publish()
    return root, shared.path, index


def _reject_add_raw(_self, *_args, **_kwargs):
    """活树独立写入不应整代复制并重新 add_raw。"""
    raise AssertionError("独立写入工具不得通过 add_raw 复制既有文件")


def test_add_story_reuses_existing_index_and_replaces_story_on_second_run(
    tmp_path, monkeypatch
):
    """两次增补只发布新索引，不复制素材，并替换同路径剧本。"""
    root, asset_relpath, original_index = _flat_library_with_story(tmp_path / "library")
    programs = iter(
        [
            {"revision": 1, "instructions": []},
            {"revision": 2, "instructions": []},
        ]
    )
    monkeypatch.setattr(
        add_story, "compile_one", lambda *_args: (next(programs), "")
    )
    monkeypatch.setattr(GenerationWriter, "add_raw", _reject_add_raw)
    asset_path = root / "tskx" / asset_relpath
    asset_stat = asset_path.stat()

    for _ in range(2):
        assert add_story.main(
            ["--library-root", str(root), "--chapter", "1001001"]
        ) == 0

    current = manifest.read_manifest(root).games[0]
    assert current.path == "tskx"
    assert current.index == "tskx/index/g0003.json"
    assert current.generation == "g0003"
    assert active_index_path(root, "tskx").is_file()
    assert asset_path.read_bytes() == b"unchanged asset"
    assert asset_path.stat().st_mtime_ns == asset_stat.st_mtime_ns
    assert not (root / "generations").exists()
    assert (root / "tskx" / "index" / f"{original_index.generation}.json").is_file()
    assert json.loads((root / "tskx" / "story" / "1001001.json").read_bytes())[
        "revision"
    ] == 2
    assert not (root / "tskx" / ".next").exists()


def test_add_native_ui_reuses_existing_index_on_second_run(tmp_path, monkeypatch):
    """两次写入原生 UI 后清单仍指向活树和最新版本化索引。"""
    root, asset_relpath, original_index = _flat_library_with_story(tmp_path / "library")
    documents = iter([{"revision": 1}, {"revision": 2}])
    monkeypatch.setattr(
        add_native_ui,
        "MODULE",
        SimpleNamespace(native_ui=lambda: next(documents), native_ui_assets=lambda: []),
    )
    monkeypatch.setattr(GenerationWriter, "add_raw", _reject_add_raw)
    asset_path = root / "tskx" / asset_relpath
    asset_stat = asset_path.stat()

    for _ in range(2):
        assert add_native_ui.main(
            ["--library-root", str(root), "--client", str(tmp_path / "client")]
        ) == 0

    current = manifest.read_manifest(root).games[0]
    assert current.path == "tskx"
    assert current.index == "tskx/index/g0003.json"
    assert current.generation == "g0003"
    assert active_index_path(root, "tskx").is_file()
    assert asset_path.read_bytes() == b"unchanged asset"
    assert asset_path.stat().st_mtime_ns == asset_stat.st_mtime_ns
    assert not (root / "generations").exists()
    assert (root / "tskx" / "index" / f"{original_index.generation}.json").is_file()
    assert json.loads((root / "tskx" / "native-ui" / "tskx.json").read_bytes())[
        "revision"
    ] == 2
    assert not (root / "tskx" / ".next").exists()


@pytest.mark.parametrize("tool", ["story", "native-ui"])
def test_independent_writer_aborts_uncommitted_derived_files(
    tmp_path, monkeypatch, tool
):
    """发布前失败时两个工具都清理本次 .next 暂存。"""
    root, _asset_relpath, _index = _flat_library_with_story(tmp_path / "library")

    def fail_publish(_self):
        raise RuntimeError("publish failed")

    monkeypatch.setattr(GenerationWriter, "publish", fail_publish)
    if tool == "story":
        monkeypatch.setattr(add_story, "compile_one", lambda *_args: ({"instructions": []}, ""))
        run = lambda: add_story.main(
            ["--library-root", str(root), "--chapter", "1001001"]
        )
    else:
        monkeypatch.setattr(
            add_native_ui,
            "MODULE",
            SimpleNamespace(native_ui=lambda: {"revision": 1}, native_ui_assets=lambda: []),
        )
        run = lambda: add_native_ui.main(
            ["--library-root", str(root), "--client", str(tmp_path / "client")]
        )

    with pytest.raises(RuntimeError, match="publish failed"):
        run()

    assert not (root / "tskx" / ".next").exists()


@pytest.mark.parametrize("tool", ["story", "native-ui"])
def test_independent_writer_respects_active_collection_lock(
    tmp_path, monkeypatch, capsys, tool
):
    """已有采集持锁时，独立写入工具不改动游戏树。"""
    root, _asset_relpath, _index = _flat_library_with_story(tmp_path / "library")
    if tool == "story":
        monkeypatch.setattr(
            add_story,
            "compile_one",
            lambda *_args: (_ for _ in ()).throw(AssertionError("不应开始编译")),
        )
        run = lambda: add_story.main(
            ["--library-root", str(root), "--chapter", "1001001"]
        )
    else:
        monkeypatch.setattr(
            add_native_ui,
            "MODULE",
            SimpleNamespace(native_ui=lambda: {"revision": 1}, native_ui_assets=lambda: []),
        )
        run = lambda: add_native_ui.main(
            ["--library-root", str(root), "--client", str(tmp_path / "client")]
        )

    with game_collection_lock(root, "tskx"):
        assert run() == 1

    assert "已有任务在跑" in capsys.readouterr().err
    assert manifest.read_manifest(root).games[0].generation == "g0001"
    assert not (root / "tskx" / ".next").exists()
