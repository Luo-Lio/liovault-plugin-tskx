"""本地库查询在活树布局下的索引读取测试。"""

import json

from tools.client_lookup import load_library_index


def test_load_library_index_reads_manifest_versioned_index(tmp_path):
    """查询工具按清单 index 字段读取版本化索引。"""
    library = tmp_path / "library"
    index_path = library / "tskx" / "index" / "g0004.json"
    index_path.parent.mkdir(parents=True)
    index_path.write_text(
        json.dumps({"entries": [{"key": "Assets/Chara/unit.png", "files": []}]}),
        encoding="utf-8",
    )
    (library / "manifest.json").write_text(
        json.dumps({
            "schema": 1,
            "tool_version": "test",
            "generated_at": "2026-11-07T00:00:00Z",
            "games": [{
                "id": "tskx",
                "generation": "g0004",
                "path": "tskx",
                "index": "tskx/index/g0004.json",
                "source_asset_version": "v1",
                "entry_count": 1,
                "complete": True,
            }],
        }),
        encoding="utf-8",
    )

    assert list(load_library_index(library)) == ["Assets/Chara/unit.png"]
