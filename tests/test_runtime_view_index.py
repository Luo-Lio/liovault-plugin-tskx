"""运行时观看层文档：直接接收 IndexEntry，不再逐条 asdict。"""

from __future__ import annotations

from core.library import schema
from tskx.view_index import _slim_entry, build_docs


def _entry() -> schema.IndexEntry:
    """构造一条带完整索引字段的条目，模拟插件 build_derived 的入参。"""
    return schema.IndexEntry(
        "Assets/Res/chara.png",
        "chara",
        "ch_1",
        ["tag"],
        [schema.LibraryFile("assets/chara/ab/chara.png", "texture", 10, "a" * 64)],
        [{"name": "a.bundle", "sha256": "b" * 64}],
        ["other/key.png"],
        True,
        {},
    )


def test_slim_entry_accepts_index_entry_objects():
    """运行时瘦身直接读属性，字段裁剪与映射入参一致。"""
    assert _slim_entry(_entry()) == {
        "key": "Assets/Res/chara.png",
        "kind": "chara",
        "group": "ch_1",
        "tags": ["tag"],
        "files": [{"role": "texture", "path": "assets/chara/ab/chara.png"}],
    }


def test_build_docs_accepts_index_entry_objects():
    """build_docs 接收数据类列表，不再要求调用方先转字典。"""
    docs = build_docs(
        {"schema": 1, "entries": [_entry()]},
        game="tskx",
        generation="g0001",
        asset_version="v1",
    )
    assert docs["index"]["generation"] == "g0001"
    assert docs["index"]["entries"] == [
        {
            "key": "Assets/Res/chara.png",
            "kind": "chara",
            "group": "ch_1",
            "tags": ["tag"],
            "files": [{"role": "texture", "path": "assets/chara/ab/chara.png"}],
        }
    ]
