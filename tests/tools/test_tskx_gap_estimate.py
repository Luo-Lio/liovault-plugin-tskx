"""缺口体积估算:分类、抽样、本地大小优先与 HEAD 外推。

测试不联网:所有 HEAD 都由假 opener 应答,其它输入写在 ``tmp_path`` 里。
"""

from __future__ import annotations

import json
import threading

import pytest

from tools import import_offline as offline
from tools import tskx_gap_estimate as gap


STORY_VOICE = "Assets/AssetBundles/Sound/Voice/ImportChara/{unit}/{name}.ogg"
BOOK_VOICE = "Assets/AssetBundles/Sound/Voice/{unit}/{voice}.ogg"
CUTIN = "Assets/AssetBundles/Cutin/{unit}/HighQuality/general/{name}.png"
ANIM = "Assets/AssetBundles/Anim/tf_{unit}/{name}.anim"


def _entry(key, *, kind, group, bundles=()):
    """构造一条下载清单条目；bundle 是一串 (名字, URL) 或只有名字。"""
    refs = []
    for bundle in bundles:
        if isinstance(bundle, tuple):
            name, url = bundle
        else:
            name, url = bundle, f"https://cdn.example/{bundle}"
        refs.append({"name": name, "url": url, "bytes": 0, "sha256": ""})
    return {"key": key, "kind": kind, "group": group, "bundle_refs": refs}


class FakeResponse:
    """urllib 响应的最小替身。"""

    def __init__(self, status, headers):
        self.status = status
        self.headers = headers
        self.closed = False

    def getcode(self):
        return self.status

    def close(self):
        self.closed = True


class FakeOpener:
    """按 URL 应答的假 opener，同时记录请求方法与地址。"""

    def __init__(self, responses=None):
        self.responses = responses or {}
        self.requests = []
        self.methods = []
        self._lock = threading.Lock()

    def __call__(self, request, timeout):
        url = request.full_url
        with self._lock:
            self.requests.append(url)
            self.methods.append(request.get_method())
        answer = self.responses.get(url)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, tuple):
            status, headers = answer
            return FakeResponse(status, headers)
        if answer is None:
            return FakeResponse(200, {"Content-Length": "0"})
        return FakeResponse(200, {"Content-Length": str(answer)})


def _estimate(entries, *, cache_dir=None, sizes=None, sample_size=30, opener=None, seed=7):
    """用统一参数调用 estimate_category，减少各测试的样板。"""
    return gap.estimate_category(
        "voice",
        entries_total=len(entries),
        missing_entries=entries,
        cache_dir=cache_dir,
        announced=gap.announced_sizes(entries),
        sizes=sizes,
        sample_size=sample_size,
        seed=seed,
        opener=opener,
        timeout=5.0,
        workers=3,
    )


def test_category_regexes_stay_in_sync_with_import_offline():
    """分类正则必须与 import_offline 同一份，避免两套口径漂移。"""
    assert gap._STORY_VOICE_RE.pattern == offline._VOICE_ROLE_RE.pattern
    assert gap._BOOK_VOICE_RE.pattern == offline._BOOK_VOICE_ROLE_RE.pattern


def test_categorize_separates_four_categories_and_drops_unknown_units():
    """四类各归各位；图鉴语音优先，未知单位与未知语音 ID 都不计入。"""
    entries = [
        _entry(STORY_VOICE.format(unit="1001001", name="a001"), kind="voice", group="a001"),
        _entry(
            BOOK_VOICE.format(unit="1001001", voice="vo_c1001001_0001"),
            kind="voice",
            group="vo_c1001001_0001",
        ),
        _entry(
            BOOK_VOICE.format(unit="1001001", voice="vo_unknown_0001"),
            kind="voice",
            group="vo_unknown_0001",
        ),
        _entry(STORY_VOICE.format(unit="9999999", name="a002"), kind="voice", group="a002"),
        _entry(CUTIN.format(unit="1001001", name="c1"), kind="cutin", group="1001001"),
        _entry(
            "Assets/AssetBundles/Cutin/1001001/LowQuality/general/c2.png",
            kind="cutin",
            group="1001001",
        ),
        _entry(ANIM.format(unit="1001001", name="a1"), kind="anim", group="tf_1001001"),
        _entry(ANIM.format(unit="9999999", name="a2"), kind="anim", group="tf_9999999"),
        _entry("Assets/AssetBundles/Chara/ch_1001001/x.png", kind="chara", group="ch_1001001"),
        _entry("", kind="voice", group=""),
    ]

    categories = gap.categorize_entries(
        entries, unit_ids={"1001001"}, book_voice_ids={"vo_c1001001_0001"}
    )

    assert [entry["key"] for entry in categories["voice"]] == [
        STORY_VOICE.format(unit="1001001", name="a001")
    ]
    assert [entry["key"] for entry in categories["bookVoice"]] == [
        BOOK_VOICE.format(unit="1001001", voice="vo_c1001001_0001")
    ]
    assert [entry["key"] for entry in categories["cutin"]] == [
        CUTIN.format(unit="1001001", name="c1")
    ]
    assert [entry["key"] for entry in categories["anim"]] == [
        ANIM.format(unit="1001001", name="a1")
    ]


def test_bundle_universe_dedupes_and_keeps_first_nonempty_url():
    """同一包只算一次；先遇到空 URL 时保留后出现的真实 URL。"""
    entries = [
        _entry("k1", kind="voice", group="g", bundles=[("a.bundle", ""), ("b.bundle", "u-b")]),
        _entry("k2", kind="voice", group="g", bundles=[("a.bundle", "u-a"), ("b.bundle", "u-b2")]),
        _entry("k3", kind="voice", group="g", bundles=[]),
        _entry("k4", kind="voice", group="g", bundles=[("", "u-empty")]),
    ]

    bundles = gap.bundle_universe(entries)

    assert bundles == {"a.bundle": "u-a", "b.bundle": "u-b"}


def test_local_size_priority_cache_download_list_snapshot(tmp_path):
    """缓存文件优先，其次下载清单的非零字节，最后体积快照；布尔值不算字节。"""
    cache = tmp_path / "bundle"
    cache.mkdir()
    (cache / "cached.bundle").write_bytes(b"0123456789")

    assert gap.local_size(
        "cached.bundle",
        cache_dir=cache,
        announced={"cached.bundle": 77},
        sizes={"cached.bundle": 99},
    ) == (10, "cache")
    assert gap.local_size(
        "listed.bundle",
        cache_dir=cache,
        announced={"listed.bundle": 77},
        sizes={"listed.bundle": 99},
    ) == (77, "download-index")
    assert gap.local_size(
        "snapshot.bundle", cache_dir=cache, sizes={"snapshot.bundle": 99}
    ) == (99, "sizes-file")
    assert gap.local_size(
        "absent.bundle", cache_dir=cache, sizes={"absent.bundle": True}
    ) is None
    assert gap.local_size(
        "absent.bundle", cache_dir=None, announced={"absent.bundle": 0}, sizes=None
    ) is None
    assert gap.local_size("absent.bundle", cache_dir=None, sizes=None) is None


def test_stratum_of_uses_high_two_bits_and_falls_back_to_other():
    """首字符高 2 位分 4 层；大写与随机命名都能落层。"""
    assert [gap.stratum_of(name) for name in ("0aaa", "3aaa", "4aaa", "7aaa")] == [
        "0",
        "0",
        "1",
        "1",
    ]
    assert [gap.stratum_of(name) for name in ("8aaa", "baaa", "caaa", "faaa")] == [
        "2",
        "2",
        "3",
        "3",
    ]
    assert gap.stratum_of("CAAA") == "3"
    assert gap.stratum_of("zebra") == "other"
    assert gap.stratum_of("") == "other"


def test_allocate_samples_matches_size_and_gives_each_stratum_one():
    """样本数等于请求值，层数允许时每层至少 1 个。"""
    allocation = gap.allocate_samples({"0": 10, "1": 5, "2": 0}, 8)

    assert sum(allocation.values()) == 8
    assert allocation["0"] >= 1 and allocation["1"] >= 1
    assert "2" not in allocation


def test_allocate_samples_boundaries():
    """0 样本返回全零；负数报错；超过总量时全取；样本少于层数时只取大层。"""
    assert gap.allocate_samples({"0": 3}, 0) == {"0": 0}
    with pytest.raises(ValueError):
        gap.allocate_samples({"0": 3}, -1)
    assert gap.allocate_samples({"0": 3, "1": 2}, 10) == {"0": 3, "1": 2}
    assert gap.allocate_samples({"0": 1, "1": 9}, 1) == {"0": 0, "1": 1}


def test_estimate_uses_cache_and_snapshot_without_any_request(tmp_path):
    """有真实大小的包直接计入，不抽样、不发请求。"""
    cache = tmp_path / "bundle"
    cache.mkdir()
    (cache / "0aaa.bundle").write_bytes(b"x" * 5)
    entries = [
        _entry("k1", kind="voice", group="g", bundles=["0aaa.bundle"]),
        _entry("k2", kind="voice", group="g", bundles=["4bbb.bundle"]),
    ]
    opener = FakeOpener()

    result = _estimate(
        entries, cache_dir=cache, sizes={"4bbb.bundle": 7}, opener=opener
    )

    assert result["estimateBytes"] == 12
    assert result["knownBundles"] == 2
    assert result["sampledBundles"] == 0
    assert result["unresolvedBundles"] == 0
    assert result["allBundlesDirectlyMeasured"] is True
    assert result["interval95"] is None
    assert opener.requests == []


def test_download_list_bytes_skip_head():
    """下载清单声明了非零字节时直接用，不再抽样或请求。"""
    entries = [
        {
            "key": "k1",
            "kind": "voice",
            "group": "g",
            "bundle_refs": [
                {"name": "0a.bundle", "url": "https://cdn.example/0a.bundle", "bytes": 123}
            ],
        }
    ]
    opener = FakeOpener()

    result = _estimate(entries, opener=opener)

    assert result["estimateBytes"] == 123
    assert result["knownSources"] == {"download-index": 1}
    assert result["sampledBundles"] == 0
    assert opener.requests == []


def test_announced_sizes_ignores_zero_negative_and_bool():
    """清单里 0、负数与布尔值都不算官方大小。"""
    entries = [
        {
            "key": "k",
            "bundle_refs": [
                {"name": "a.bundle", "bytes": 0},
                {"name": "b.bundle", "bytes": -1},
                {"name": "c.bundle", "bytes": True},
                {"name": "d.bundle", "bytes": 42},
                {"name": "", "bytes": 9},
                {"bytes": 9},
            ],
        },
        {"key": "k2"},
    ]

    assert gap.announced_sizes(entries) == {"d.bundle": 42}


def test_head_census_yields_exact_total_and_only_head_requests():
    """样本覆盖全部包时，总量就是 HEAD 字节之和。"""
    names = ["0aaa.bundle", "4bbb.bundle", "8ccc.bundle", "cddd.bundle"]
    entries = [
        _entry(f"k{index}", kind="voice", group="g", bundles=[name])
        for index, name in enumerate(names)
    ]
    opener = FakeOpener(
        {f"https://cdn.example/{name}": size for name, size in zip(names, (100, 200, 300, 400))}
    )

    result = _estimate(entries, sample_size=4, opener=opener)

    assert result["estimateBytes"] == 1000
    assert result["interval95"] == [1000, 1000]
    assert result["sampledBundles"] == 4
    assert result["measuredSamples"] == 4
    assert result["allBundlesDirectlyMeasured"] is True
    assert opener.requests and all(method == "HEAD" for method in opener.methods)


def test_head_sampling_extrapolates_by_stratum():
    """每层抽 2 个、包大小一致时，外推总量等于总包数乘单包大小。"""
    names = [f"{prefix}{index:03d}.bundle" for prefix in "048c" for index in range(10)]
    entries = [
        _entry(f"k{index}", kind="voice", group="g", bundles=[name])
        for index, name in enumerate(names)
    ]
    opener = FakeOpener({f"https://cdn.example/{name}": 1000 for name in names})

    result = _estimate(entries, sample_size=8, opener=opener)

    assert result["bundles"] == 40
    assert result["sampledBundles"] == 8
    assert result["estimateBytes"] == 40000
    assert result["interval95"] == [40000, 40000]
    assert len(opener.requests) == 8


def test_same_seed_draws_the_same_sample():
    """相同种子重复运行抽到同一批包，方便复核。"""
    names = [f"{prefix}{index:03d}.bundle" for prefix in "048c" for index in range(5)]
    entries = [
        _entry(f"k{index}", kind="voice", group="g", bundles=[name])
        for index, name in enumerate(names)
    ]
    first = _estimate(entries, sample_size=8, opener=FakeOpener(), seed=11)
    second = _estimate(entries, sample_size=8, opener=FakeOpener(), seed=11)

    assert [row["name"] for row in first["sample"]] == [
        row["name"] for row in second["sample"]
    ]


def test_partial_head_failure_is_reported_and_scaled_by_successes():
    """层内部分失败时用成功样本的均值外推，失败如实记录。"""
    names = ["0a.bundle", "0b.bundle", "0c.bundle", "0d.bundle"]
    entries = [
        _entry(f"k{index}", kind="voice", group="g", bundles=[name])
        for index, name in enumerate(names)
    ]
    opener = FakeOpener(
        {
            "https://cdn.example/0a.bundle": 100,
            "https://cdn.example/0b.bundle": 200,
            "https://cdn.example/0c.bundle": 300,
            "https://cdn.example/0d.bundle": (404, {}),
        }
    )

    result = _estimate(entries, sample_size=4, opener=opener)

    assert result["headFailures"] == 1
    assert result["allBundlesDirectlyMeasured"] is False
    assert result["estimateCoversAllBundles"] is True
    assert result["estimateBytes"] == 800
    assert result["failures"][0]["name"] == "0d.bundle"
    assert "status-404" in result["failures"][0]["error"]


def test_stratum_without_samples_falls_back_to_pooled_mean():
    """样本少于层数时，未抽到的层用全类样本均值外推，并标记 fallback。"""
    entries = [
        _entry(
            f"k{index}",
            kind="voice",
            group="g",
            bundles=[f"0{index:02d}.bundle"],
        )
        for index in range(10)
    ] + [_entry("k10", kind="voice", group="g", bundles=["4a.bundle"])]
    opener = FakeOpener(
        {f"https://cdn.example/0{index:02d}.bundle": 500 for index in range(10)}
        | {"https://cdn.example/4a.bundle": 1500}
    )

    result = _estimate(entries, sample_size=1, opener=opener)

    assert result["headFailures"] == 0
    assert result["fallbackStrata"] == 1
    assert result["sampledBundles"] == 1
    assert result["estimateBytes"] == 5500
    assert result["allBundlesDirectlyMeasured"] is False
    assert [row["fallback"] for row in result["strata"] if row["stratum"] == "1"] == [True]


def test_all_samples_failing_leaves_bundles_unresolved():
    """样本全部取不到时不猜体积，包记为未解析。"""
    entries = [
        _entry("k1", kind="voice", group="g", bundles=["0a.bundle"]),
        _entry("k2", kind="voice", group="g", bundles=["0b.bundle"]),
    ]
    opener = FakeOpener(
        {
            "https://cdn.example/0a.bundle": (403, {}),
            "https://cdn.example/0b.bundle": (403, {}),
        }
    )

    result = _estimate(entries, sample_size=2, opener=opener)

    assert result["estimateBytes"] == 0
    assert result["unresolvedBundles"] == 2
    assert result["interval95"] is None
    assert result["allBundlesDirectlyMeasured"] is False
    assert result["estimateCoversAllBundles"] is False
    assert {row["error"] for row in result["failures"]} == {"HeadSizeError: status-403"}


def test_no_network_marks_samples_without_calling_an_opener():
    """--no-network 时样本仍列出，但只记 no-network，不发请求。"""
    entries = [
        _entry("k1", kind="voice", group="g", bundles=["0a.bundle"]),
        _entry("k2", kind="voice", group="g", bundles=["4b.bundle"]),
    ]

    result = _estimate(entries, sample_size=2, opener=None)

    assert result["sampledBundles"] == 2
    assert result["estimateBytes"] == 0
    assert result["unresolvedBundles"] == 2
    assert {row["error"] for row in result["failures"]} == {"no-network"}


def test_bundle_without_url_is_recorded_without_a_request():
    """缺 URL 的包记为 no-url，不拿空地址去请求。"""
    entries = [_entry("k1", kind="voice", group="g", bundles=[("0a.bundle", "")])]
    opener = FakeOpener()

    result = _estimate(entries, sample_size=1, opener=opener)

    assert result["failures"] == [
        {"name": "0a.bundle", "url": "", "error": "no-url"}
    ]
    assert result["unresolvedBundles"] == 1
    assert opener.requests == []


def test_zero_sample_size_reports_unresolved_unknowns(tmp_path):
    """样本数为 0 时只汇总本地已知大小，其余记为未解析。"""
    cache = tmp_path / "bundle"
    cache.mkdir()
    (cache / "0aaa.bundle").write_bytes(b"x" * 4)
    entries = [
        _entry("k1", kind="voice", group="g", bundles=["0aaa.bundle"]),
        _entry("k2", kind="voice", group="g", bundles=["4bbb.bundle"]),
    ]

    result = _estimate(entries, cache_dir=cache, sample_size=0, opener=FakeOpener())

    assert result["estimateBytes"] == 4
    assert result["sampledBundles"] == 0
    assert result["unresolvedBundles"] == 1
    assert result["allBundlesDirectlyMeasured"] is False


def test_empty_category_has_no_estimate_and_no_requests():
    """没有缺失条目时不报错、不请求、总量为 0。"""
    opener = FakeOpener()

    result = _estimate([], opener=opener)

    assert result["bundles"] == 0
    assert result["missingEntries"] == 0
    assert result["estimateBytes"] == 0
    assert result["interval95"] is None
    assert result["allBundlesDirectlyMeasured"] is True
    assert opener.requests == []


def test_interval_brackets_estimate_for_varied_sizes():
    """包大小差异大时区间仍有下界且包住点估计。"""
    names = [f"{prefix}{index:03d}.bundle" for prefix in "048c" for index in range(15)]
    sizes = {name: 100 + 37 * index for index, name in enumerate(names)}
    entries = [
        _entry(f"k{index}", kind="voice", group="g", bundles=[name])
        for index, name in enumerate(names)
    ]
    opener = FakeOpener({f"https://cdn.example/{name}": size for name, size in sizes.items()})

    result = _estimate(entries, sample_size=16, opener=opener)

    low, high = result["interval95"]
    assert low <= result["estimateBytes"] <= high
    assert low >= 0
    assert result["crudeUpperBytes"] >= result["estimateBytes"]


def test_library_projection_uses_actual_exported_bytes():
    """落盘投影用已入库条目的真实导出字节；没有样本时不猜。"""
    entries = [
        _entry("k1", kind="voice", group="g", bundles=["0a.bundle"]),
        _entry("k2", kind="voice", group="g", bundles=["0b.bundle"]),
    ]
    library = {
        "k1": {"files": [{"bytes": 100}, {"bytes": 50}]},
        "k2": {"files": [{"bytes": 150}]},
    }

    assert gap._library_projection(entries, library, 3) == {
        "presentEntries": 2,
        "exportedBytes": 300,
        "averageBytesPerEntry": 150,
        "missingEntries": 3,
        "projectedBytes": 450,
    }
    empty = gap._library_projection([], {}, 5)
    assert empty["presentEntries"] == 0
    assert empty["averageBytesPerEntry"] is None
    assert empty["projectedBytes"] is None


def _write_json(path, document):
    """把 JSON 写到测试路径。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")


def test_main_writes_report_from_local_sizes_only(tmp_path):
    """命令行入口能串起清单、图鉴、索引与本地大小，并写出 JSON 报告。"""
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "0aaa.bundle").write_bytes(b"x" * 100)
    (cache / "4bbb.bundle").write_bytes(b"x" * 200)
    (cache / "8ccc.bundle").write_bytes(b"x" * 300)

    present_key = STORY_VOICE.format(unit="1001001", name="a002")
    download = {
        "entries": [
            _entry(STORY_VOICE.format(unit="1001001", name="a001"), kind="voice", group="a001", bundles=["0aaa.bundle"]),
            _entry(present_key, kind="voice", group="a002", bundles=["0ffe.bundle"]),
            _entry(
                BOOK_VOICE.format(unit="1001001", voice="vo_c1001001_0001"),
                kind="voice",
                group="vo_c1001001_0001",
                bundles=["4bbb.bundle"],
            ),
            _entry(CUTIN.format(unit="1001001", name="c1"), kind="cutin", group="1001001", bundles=["8ccc.bundle"]),
            _entry(ANIM.format(unit="1001001", name="a1"), kind="anim", group="tf_1001001", bundles=["cddd.bundle"]),
        ]
    }
    book = {
        "units": [
            {
                "unitId": 1001001,
                "voices": [{"id": "vo_c1001001_0001", "name": "あいさつ"}],
            }
        ]
    }
    book_path = tmp_path / "book.json"
    download_path = tmp_path / "download.json"
    library_index = tmp_path / "library" / "tskx" / "index" / "g0001.json"
    sizes_path = tmp_path / "sizes.json"
    coverage_path = tmp_path / "coverage.json"
    out_path = tmp_path / "reports" / "gap.json"

    _write_json(book_path, book)
    _write_json(download_path, download)
    _write_json(
        library_index,
        {"entries": [{"key": present_key, "files": [{"path": "assets/voice/x.ogg", "bytes": 500}]}]},
    )
    _write_json(
        tmp_path / "library" / "manifest.json",
        {
            "schema": 1,
            "tool_version": "test",
            "generated_at": "2026-11-07T00:00:00Z",
            "games": [{
                "id": "tskx",
                "generation": "g0001",
                "path": "tskx",
                "index": "tskx/index/g0001.json",
                "source_asset_version": "v1",
                "entry_count": 1,
                "complete": True,
            }],
        },
    )
    _write_json(sizes_path, {"sizes": {"cddd.bundle": 400}})
    _write_json(
        coverage_path,
        {
            "download": {"entries": 5},
            "categories": {
                "voice": {"entries": 2, "missing": 1, "missingBundles": 1},
                "bookVoice": {"entries": 1, "missing": 1, "missingBundles": 1},
                "cutin": {"entries": 1, "missing": 1, "missingBundles": 1},
                "anim": {"entries": 1, "missing": 1, "missingBundles": 1},
            },
        },
    )

    exit_code = gap.main(
        [
            "--download-index", str(download_path),
            "--library-root", str(tmp_path / "library"),
            "--generation", "g0001",
            "--book", str(book_path),
            "--cache-dir", str(cache),
            "--sizes", str(sizes_path),
            "--coverage", str(coverage_path),
            "--sample-size", "5",
            "--no-network",
            "--out", str(out_path),
        ]
    )

    assert exit_code == 0
    report = json.loads(out_path.read_text(encoding="utf-8"))
    assert report["schema"] == 1
    assert report["universe"]["downloadEntries"] == 5
    assert report["categories"]["voice"]["missingEntries"] == 1
    assert report["categories"]["bookVoice"]["missingEntries"] == 1
    assert report["categories"]["cutin"]["missingEntries"] == 1
    assert report["categories"]["anim"]["missingEntries"] == 1
    assert report["categories"]["voice"]["estimateBytes"] == 100
    assert report["categories"]["anim"]["estimateBytes"] == 400
    assert report["categories"]["voice"]["libraryProjection"] == {
        "presentEntries": 1,
        "exportedBytes": 500,
        "averageBytesPerEntry": 500,
        "missingEntries": 1,
        "projectedBytes": 500,
    }
    assert report["totals"]["estimatedBytes"] == 100 + 200 + 300 + 400
    assert report["reference"]["categories"]["voice"]["missingBundles"] == 1
    assert report["categories"]["voice"]["interval95"] is None


def test_generation_index_uses_manifest_versioned_index(tmp_path):
    """默认索引定位按清单的活树版本化路径解析。"""
    index_path = tmp_path / "tskx" / "index" / "g0007.json"
    _write_json(index_path, {"entries": []})
    _write_json(
        tmp_path / "manifest.json",
        {
            "schema": 1,
            "tool_version": "test",
            "generated_at": "2026-11-07T00:00:00Z",
            "games": [{
                "id": "tskx",
                "generation": "g0007",
                "path": "tskx",
                "index": "tskx/index/g0007.json",
                "source_asset_version": "v1",
                "entry_count": 0,
                "complete": False,
            }],
        },
    )

    assert gap._generation_index(tmp_path, None, "tskx") == index_path
