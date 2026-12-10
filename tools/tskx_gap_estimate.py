#!/usr/bin/env python3
"""估算 TSKX 四类素材缺口的 bundle 体积。

只读工具：读下载清单、当前代际索引、本地 bundle 缓存与体积快照，对清单里
没有真实大小时的 bundle 发 HEAD（只取响应头，不下载正文），再按前缀分层
抽样外推总量。不登录、不写库、不调用采集流程。

分类口径与 ``tools/import_offline.py`` 的 ``_coverage`` 一致：

- 剧情语音：``Sound/Voice/ImportChara/<单位>/`` 下的语音；
- 图鉴语音：``Sound/Voice/<单位>/vo_*.ogg`` 且语音 ID 在 ``book.json`` 里；
- 过场：``cutin`` 段、组名是单位 ID、路径含 ``/HighQuality/general/``；
- 演出：``anim`` 段、组名是 ``tf_<单位 ID>``。

四类都只统计 ``book.json`` 里的单位，与 ``coverage.json`` 可对比。

体积来源的优先级：本地缓存文件的实际大小 → 下载清单里非零的 ``bytes`` →
``tskx.sizes.json`` 快照 → HEAD ``Content-Length``。抽样只覆盖没有真实
大小的包；有真实大小的包不抽样，直接计入已知字节。

用法::

    python LioVault/tools/tskx_gap_estimate.py
    python LioVault/tools/tskx_gap_estimate.py --sample-size 30 --seed 20261101
    python LioVault/tools/tskx_gap_estimate.py --no-network

``--no-network`` 只汇总本地已知大小，其余包记为未解析，不发任何请求。
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import MAIN_ROOT as _MAIN_ROOT  # noqa: E402,F401

from tools import import_offline as _offline  # noqa: E402
from core.library.layout import active_index_path  # noqa: E402

#: 四类的固定顺序；报告与 JSON 都按这个顺序输出。
CATEGORY_ORDER = ("voice", "bookVoice", "cutin", "anim")

CATEGORY_LABELS = {
    "voice": "剧情语音",
    "bookVoice": "图鉴语音",
    "cutin": "过场",
    "anim": "演出",
}

#: 分类正则直接复用 import_offline，避免两套口径漂移。
_STORY_VOICE_RE = _offline._VOICE_ROLE_RE
_BOOK_VOICE_RE = _offline._BOOK_VOICE_ROLE_RE

USER_AGENT = "LioVault-tskx-gap-estimate/1.0 (read-only HEAD)"

#: 正态近似 95% 区间的系数。
_Z95 = 1.959963984540054

#: bundle 名是 16 进制摘要时，按首字符高 2 位分 4 层。
_STRATUM_DIGITS = "0123456789abcdef"

Opener = Callable[[urllib.request.Request, float], Any]


class HeadSizeError(RuntimeError):
    """HEAD 取不到可信大小时抛出的错误，消息里带可读原因。"""


def _open_url(request: urllib.request.Request, timeout: float) -> Any:
    """默认 opener：只负责发请求，方法由调用方固定为 HEAD。"""
    return urllib.request.urlopen(request, timeout=timeout)


def head_size(url: str, *, opener: Opener | None = None, timeout: float = 20.0) -> int:
    """用 HEAD 取一个 URL 的 ``Content-Length``。

    Args:
        url: 官方 CDN 上的 bundle 地址。
        opener: 可替换的请求函数，测试里传假 opener，避免联网。
        timeout: 单次请求超时秒数。

    Returns:
        int: 响应头里的字节数。

    Raises:
        HeadSizeError: URL 为空、状态不是 200、缺少或无法解析
            ``Content-Length``。错误只描述原因，不重试。
    """
    if not url:
        raise HeadSizeError("no-url")
    request = urllib.request.Request(
        url, method="HEAD", headers={"User-Agent": USER_AGENT}
    )
    open_call = opener or _open_url
    response = open_call(request, timeout)
    try:
        status = getattr(response, "status", None)
        if status is None:
            status = response.getcode()
        if status != 200:
            raise HeadSizeError(f"status-{status}")
        headers = getattr(response, "headers", None)
        raw_length = headers.get("Content-Length") if headers is not None else None
        if raw_length is None:
            raise HeadSizeError("no-content-length")
        try:
            length = int(raw_length)
        except (TypeError, ValueError) as exc:
            raise HeadSizeError("bad-content-length") from exc
        if length < 0:
            raise HeadSizeError("negative-content-length")
        return length
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            close()


def categorize_entries(
    entries: Sequence[Mapping[str, Any]],
    *,
    unit_ids: set[str],
    book_voice_ids: set[str],
) -> dict[str, list[Mapping[str, Any]]]:
    """按 ``import_offline._coverage`` 的口径把下载条目分到四类。

    图鉴语音优先判定：``Sound/Voice/<单位>/vo_*.ogg`` 且语音 ID 在
    ``book.json`` 里才算图鉴语音；其余 ``ImportChara`` 路径算剧情语音。
    两条路径都不命中（例如图鉴里没有的语音 ID）就不计入任何一类，与
    ``_coverage`` 的行为一致。

    Args:
        entries: 下载清单的 ``entries``。
        unit_ids: ``book.json`` 里的单位 ID 字符串集合。
        book_voice_ids: ``book.json`` 里出现过的语音 ID 集合。

    Returns:
        dict[str, list]: 四个类别键到条目的映射；顺序保持下载清单原序。
    """
    categories: dict[str, list[Mapping[str, Any]]] = {key: [] for key in CATEGORY_ORDER}
    for entry in entries:
        kind = str(entry.get("kind") or "")
        key = str(entry.get("key") or "")
        group = str(entry.get("group") or "")
        if kind == "voice":
            book_match = _BOOK_VOICE_RE.search(key)
            if (
                book_match
                and book_match.group("unit") in unit_ids
                and book_match.group("voice") in book_voice_ids
            ):
                categories["bookVoice"].append(entry)
                continue
            story_match = _STORY_VOICE_RE.search(key)
            if story_match and story_match.group(1) in unit_ids:
                categories["voice"].append(entry)
        elif kind == "cutin":
            if group in unit_ids and "/HighQuality/general/" in key:
                categories["cutin"].append(entry)
        elif kind == "anim":
            if group.startswith("tf_") and group[3:] in unit_ids:
                categories["anim"].append(entry)
    return categories


def bundle_universe(
    entries: Sequence[Mapping[str, Any]],
) -> dict[str, str]:
    """取一组条目的 bundle → URL 映射。

    同一个包在一类里只记一次；URL 取第一个非空值，缺失时保留空串，
    后续 HEAD 阶段会记为 ``no-url``。

    Args:
        entries: 某一类的下载条目。

    Returns:
        dict[str, str]: bundle 名到 URL 的映射。
    """
    bundles: dict[str, str] = {}
    for entry in entries:
        for ref in entry.get("bundle_refs") or []:
            name = str(ref.get("name") or "")
            if not name:
                continue
            url = str(ref.get("url") or "")
            if name not in bundles or (not bundles[name] and url):
                bundles[name] = url
    return bundles


def announced_sizes(
    entries: Sequence[Mapping[str, Any]],
) -> dict[str, int]:
    """取下载清单里声明的非零 bundle 字节数。

    当前清单的 ``bundle_refs[].bytes`` 全为 0，函数返回空表；一旦清单带上
    官方大小，这些包就不用再抽样。

    Args:
        entries: 下载清单的 ``entries``。

    Returns:
        dict[str, int]: bundle 名到字节数的映射，只收正值。
    """
    announced: dict[str, int] = {}
    for entry in entries:
        for ref in entry.get("bundle_refs") or []:
            name = str(ref.get("name") or "")
            value = ref.get("bytes")
            if name and isinstance(value, int) and not isinstance(value, bool) and value > 0:
                announced[name] = value
    return announced


def local_size(
    name: str,
    *,
    cache_dir: Path | None,
    announced: Mapping[str, int] | None = None,
    sizes: Mapping[str, int] | None = None,
) -> tuple[int, str] | None:
    """取一个 bundle 的本地已知大小。

    优先级：缓存文件（实际占用）→ 下载清单里非零的 ``bytes`` →
    体积快照 ``tskx.sizes.json``。当前下载清单的 ``bytes`` 全是 0，
    这一层是给清单以后带上官方大小时留的入口。

    Args:
        name: bundle 文件名。
        cache_dir: 本地缓存目录，可为 None。
        announced: 下载清单里声明的字节数，可为 None。
        sizes: 体积快照映射，可为 None。

    Returns:
        tuple[int, str] | None: ``(字节数, 来源)``；三个来源都没有时 None。
    """
    if cache_dir is not None:
        path = Path(cache_dir) / name
        if path.is_file():
            return path.stat().st_size, "cache"
    if announced:
        value = announced.get(name)
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return value, "download-index"
    if sizes:
        value = sizes.get(name)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value, "sizes-file"
    return None


def stratum_of(name: str) -> str:
    """按 bundle 名首字符的高 2 位给出分层键。

    名字是 16 进制摘要时得到 ``0``–``3`` 四层；不以 16 进制字符开头的
    名字归 ``other``，保证不会因为命名异常丢掉样本。

    Args:
        name: bundle 文件名。

    Returns:
        str: 分层键。
    """
    first = name[:1].lower()
    if first and first in _STRATUM_DIGITS:
        return str(int(first, 16) >> 2)
    return "other"


def allocate_samples(
    strata_counts: Mapping[str, int], sample_size: int
) -> dict[str, int]:
    """按各层包数比例分配样本，每层至少 1 个（样本够分时）。

    用 D'Hondt 式逐轮分配，避免浮点配额余数带来的不确定；层内包数
    少于分配数时按包数封顶。

    Args:
        strata_counts: 分层键到该层包数的映射。
        sample_size: 本类总样本数，必须是非负整数。

    Returns:
        dict[str, int]: 分层键到样本数的映射，含所有非空层（可能为 0）。

    Raises:
        ValueError: ``sample_size`` 为负数。
    """
    if sample_size < 0:
        raise ValueError("sample_size 不能为负数")
    nonempty = {key: int(value) for key, value in strata_counts.items() if value > 0}
    allocation = {key: 0 for key in nonempty}
    total = sum(nonempty.values())
    if total == 0 or sample_size == 0 or not nonempty:
        return allocation
    if sample_size >= total:
        return dict(nonempty)
    if sample_size < len(nonempty):
        # 样本比层数还少：优先给包数最多的层，每层 1 个。
        chosen = sorted(nonempty, key=lambda key: (-nonempty[key], key))[:sample_size]
        for key in chosen:
            allocation[key] = 1
        return allocation
    for key in nonempty:
        allocation[key] = 1
    remaining = sample_size - len(nonempty)
    while remaining > 0:
        candidates = [key for key in nonempty if allocation[key] < nonempty[key]]
        if not candidates:
            break
        # 目标比例：已分配越少、层越大，下一轮越优先；同分按层键定序。
        pick = max(
            candidates,
            key=lambda key: (nonempty[key] / (allocation[key] + 1), key),
        )
        allocation[pick] += 1
        remaining -= 1
    return allocation


def _variance(values: Sequence[int]) -> float | None:
    """样本方差（ddof=1）；少于两个值时返回 None。"""
    if len(values) < 2:
        return None
    mean = statistics.fmean(values)
    return sum((value - mean) ** 2 for value in values) / (len(values) - 1)


def _draw(
    names: Sequence[str], count: int, *, seed: int, category: str, stratum: str
) -> list[str]:
    """从一个已排序的层里按固定种子抽 ``count`` 个包名。

    种子带上类别与层键，单层抽取互不影响；相同参数重复运行得到同一批样本。
    """
    ordered = sorted(names)
    if count >= len(ordered):
        return ordered
    rng = random.Random(f"{seed}:{category}:{stratum}")
    return sorted(rng.sample(ordered, count))


def estimate_category(
    category: str,
    *,
    entries_total: int,
    missing_entries: Sequence[Mapping[str, Any]],
    cache_dir: Path | None,
    announced: Mapping[str, int] | None = None,
    sizes: Mapping[str, int] | None = None,
    sample_size: int,
    seed: int,
    opener: Opener | None,
    timeout: float,
    workers: int,
) -> dict[str, Any]:
    """估算一类缺口的 bundle 总体积。

    有本地真实大小的包直接计入；其余按前缀分层抽样，对样本包发 HEAD，
    每层用样本均值乘以该层包数外推。层内全部取不到时退到全类均值；
    全类都没有可用样本时这些包记为未解析，不猜数。

    Args:
        category: 类别键，用于抽样种子与输出。
        entries_total: 该类在下载清单里的条目总数（含已入库）。
        missing_entries: 该类中 key 不在当前代际索引里的条目。
        cache_dir: 本地 bundle 缓存目录。
        announced: 下载清单声明的字节数，可为空。
        sizes: 体积快照映射。
        sample_size: 本类抽样包数上限。
        seed: 抽样随机种子。
        opener: HEAD 请求函数；None 表示不联网。
        timeout: 单次 HEAD 超时秒数。
        workers: 并发 HEAD 数。

    Returns:
        dict[str, Any]: 可直接序列化的统计结果。
    """
    universe = bundle_universe(missing_entries)
    known: dict[str, tuple[int, str]] = {}
    unknown: list[str] = []
    for name in sorted(universe):
        found = local_size(
            name, cache_dir=cache_dir, announced=announced, sizes=sizes
        )
        if found is None:
            unknown.append(name)
        else:
            known[name] = found

    strata: dict[str, list[str]] = {}
    for name in unknown:
        strata.setdefault(stratum_of(name), []).append(name)

    allocation = allocate_samples(
        {key: len(names) for key, names in strata.items()}, sample_size
    )

    sampled: dict[str, dict[str, Any]] = {}
    for stratum_key in sorted(strata):
        chosen = _draw(
            strata[stratum_key],
            allocation.get(stratum_key, 0),
            seed=seed,
            category=category,
            stratum=stratum_key,
        )
        for name in chosen:
            sampled[name] = {
                "name": name,
                "stratum": stratum_key,
                "url": universe.get(name, ""),
                "bytes": None,
                "source": "head",
                "error": "",
            }

    pending = [name for name in sampled if sampled[name]["url"]]
    for name in sampled:
        if not sampled[name]["url"]:
            sampled[name]["error"] = "no-url"

    if opener is None:
        for name in pending:
            sampled[name]["error"] = "no-network"
    elif pending:

        def _head(name: str) -> tuple[str, int | None, str]:
            """对单个包发 HEAD，把失败原因带回主线程。"""
            try:
                return name, head_size(
                    sampled[name]["url"], opener=opener, timeout=timeout
                ), ""
            except Exception as exc:  # 网络失败种类多，统一记录原因，不中断整类
                return name, None, f"{type(exc).__name__}: {exc}"

        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            for name, length, error in pool.map(_head, pending):
                sampled[name]["bytes"] = length
                sampled[name]["error"] = error

    rows = [sampled[name] for name in sorted(sampled)]
    successful = [row["bytes"] for row in rows if row["bytes"] is not None]
    pooled_mean = statistics.fmean(successful) if successful else None
    pooled_variance = _variance(successful)

    known_bytes = sum(size for size, _ in known.values())
    estimated_unknown = 0.0
    total_variance = 0.0
    unresolved = 0
    fallback_strata = 0
    stratum_rows: list[dict[str, Any]] = []
    for stratum_key in sorted(strata):
        names = strata[stratum_key]
        rows_in_stratum = [row for row in rows if row["stratum"] == stratum_key]
        values = [row["bytes"] for row in rows_in_stratum if row["bytes"] is not None]
        estimates = None
        if values and pooled_mean is not None:
            mean = statistics.fmean(values)
            variance = _variance(values)
            if variance is None:
                # 单样本层没有层内方差，用全类方差兜底，宁可放宽区间。
                variance = pooled_variance or 0.0
            estimates = len(names) * mean
            attempts = len(rows_in_stratum)
            if attempts:
                total_variance += (
                    len(names) ** 2
                    * (1 - attempts / len(names))
                    * variance
                    / attempts
                )
        elif pooled_mean is not None:
            # 该层没有可用样本（样本数不足或全部失败）：用全类均值外推。
            mean = pooled_mean
            variance = pooled_variance or 0.0
            estimates = len(names) * mean
            fallback_strata += 1
        else:
            mean = None
            variance = None
        if estimates is None:
            unresolved += len(names)
        else:
            estimated_unknown += estimates
        stratum_rows.append(
            {
                "stratum": stratum_key,
                "bundles": len(names),
                "sampled": len(rows_in_stratum),
                "measured": len(values),
                "meanBytes": None if mean is None else int(round(mean)),
                "estimateBytes": None if estimates is None else int(round(estimates)),
                "fallback": bool(values == [] and pooled_mean is not None),
            }
        )

    estimate_bytes = known_bytes + estimated_unknown
    interval = None
    if pooled_variance is not None:
        half_width = _Z95 * (total_variance ** 0.5)
        interval = [
            max(known_bytes, int(round(estimate_bytes - half_width))),
            int(round(estimate_bytes + half_width)),
        ]
    crude_upper = None
    if successful:
        crude_upper = known_bytes + len(unknown) * max(successful)

    failures = [
        {
            "name": row["name"],
            "url": row["url"],
            "error": row["error"],
        }
        for row in rows
        if row["bytes"] is None
    ]
    measured_unknown = len([row for row in rows if row["bytes"] is not None])
    known_sources: dict[str, int] = {}
    for _, source in known.values():
        known_sources[source] = known_sources.get(source, 0) + 1

    return {
        "name": category,
        "label": CATEGORY_LABELS[category],
        "entries": entries_total,
        "missingEntries": len(missing_entries),
        "bundles": len(universe),
        "knownBundles": len(known),
        "knownSources": known_sources,
        "knownBytes": known_bytes,
        "sampledBundles": len(rows),
        "measuredSamples": measured_unknown,
        "headFailures": len(failures),
        "unresolvedBundles": unresolved,
        "fallbackStrata": fallback_strata,
        "estimateBytes": int(round(estimate_bytes)),
        "standardErrorBytes": int(round(total_variance ** 0.5)),
        "interval95": interval,
        "crudeUpperBytes": crude_upper,
        "allBundlesDirectlyMeasured": unresolved == 0 and measured_unknown == len(unknown),
        "estimateCoversAllBundles": unresolved == 0,
        "strata": stratum_rows,
        "sample": rows,
        "failures": failures,
    }


def _read_json(path: Path, *, label: str) -> Any:
    """读 UTF-8 JSON；缺文件时给出可定位的错误。"""
    if not path.is_file():
        raise FileNotFoundError(f"缺少{label}: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _load_entries(path: Path, *, label: str) -> list[dict[str, Any]]:
    """读一份带 ``entries`` 的清单。"""
    document = _read_json(path, label=label)
    entries = document.get("entries") if isinstance(document, dict) else None
    if not isinstance(entries, list):
        raise ValueError(f"{label}没有 entries: {path}")
    return entries


def _load_book(path: Path) -> tuple[set[str], set[str]]:
    """从 ``book.json`` 取单位 ID 与语音 ID 集合。"""
    document = _read_json(path, label="图鉴")
    units = document.get("units") if isinstance(document, dict) else None
    if not isinstance(units, list):
        raise ValueError(f"图鉴没有 units: {path}")
    unit_ids = {str(unit.get("unitId")) for unit in units if unit.get("unitId")}
    book_voice_ids = {
        str(voice.get("id") or "")
        for unit in units
        for voice in unit.get("voices", [])
    }
    book_voice_ids.discard("")
    return unit_ids, book_voice_ids


def _generation_index(library_root: Path, generation: str | None, game: str) -> Path:
    """解析当前索引；显式版本优先查活树保留索引，旧库沿用代际目录。"""
    if generation:
        manifest_path = library_root / "manifest.json"
        if manifest_path.is_file():
            try:
                manifest = _read_json(manifest_path, label="库清单")
            except (OSError, ValueError):
                manifest = None
            games = manifest.get("games") if isinstance(manifest, dict) else None
            row = next((item for item in games or [] if item.get("id") == game), None)
            if isinstance(row, dict) and row.get("index"):
                if row.get("generation") == generation:
                    return active_index_path(library_root, game)
                # 活树保留历史版本索引供回滚，按显式版本号定位旧索引文件。
                return library_root / game / "index" / f"{generation}.json"
        return library_root / "generations" / game / generation / "index.json"
    manifest_path = library_root / "manifest.json"
    manifest = _read_json(manifest_path, label="库清单")
    games = manifest.get("games") if isinstance(manifest, dict) else None
    row = next((item for item in games or [] if item.get("id") == game), None)
    if row is None or not row.get("generation"):
        raise ValueError(f"库清单里没有已激活的 {game} 代际: {manifest_path}")
    return active_index_path(library_root, game)


def _gib(value: int) -> str:
    """把字节数换算成 GiB，报告与终端都保留两位小数。"""
    return f"{value / (1024 ** 3):.2f} GiB"


def _library_projection(
    entries: Sequence[Mapping[str, Any]],
    library_by_key: Mapping[str, Mapping[str, Any]],
    missing_entries: int,
) -> dict[str, Any]:
    """按已入库条目的实际导出字节数，投影缺失条目入库后的体积。

    这是给"值不值得下"用的落盘参考，不是下载体积：导出格式与当前代际
    相同（语音是 PCM WAV）时，平均字节数 × 缺失条目数。只作为参考，
    与 bundle 体积估算分开报告。

    Args:
        entries: 该类在下载清单里的全部条目。
        library_by_key: 当前代际索引的 key → 条目映射。
        missing_entries: 该类缺失条目数。

    Returns:
        dict[str, Any]: 已入库条目数、导出字节、单条均值与投影。
    """
    present = [entry for entry in entries if str(entry.get("key") or "") in library_by_key]
    exported_bytes = sum(
        int(file.get("bytes") or 0)
        for entry in present
        for file in (library_by_key[str(entry["key"])].get("files") or [])
    )
    average = exported_bytes / len(present) if present else None
    return {
        "presentEntries": len(present),
        "exportedBytes": exported_bytes,
        "averageBytesPerEntry": None if average is None else int(round(average)),
        "missingEntries": missing_entries,
        "projectedBytes": None if average is None else int(round(average * missing_entries)),
    }


def build_report(
    *,
    download_index: Path,
    library_index: Path,
    book_path: Path,
    cache_dir: Path,
    sizes_path: Path,
    coverage_path: Path | None,
    sample_size: int,
    seed: int,
    opener: Opener | None,
    timeout: float,
    workers: int,
) -> dict[str, Any]:
    """汇总四类缺口，生成机器可读报告。

    Returns:
        dict[str, Any]: 带方法说明、分类明细与合计的报告文档。
    """
    entries = _load_entries(download_index, label="下载清单")
    library_entries = _load_entries(library_index, label="代际索引")
    library_by_key = {
        str(entry.get("key") or ""): entry for entry in library_entries
    }
    library_keys = set(library_by_key)
    unit_ids, book_voice_ids = _load_book(book_path)
    sizes_document = (
        _read_json(sizes_path, label="体积快照") if sizes_path.is_file() else {}
    )
    sizes = sizes_document.get("sizes") if isinstance(sizes_document, dict) else {}
    if not isinstance(sizes, dict):
        sizes = {}
    announced = announced_sizes(entries)

    categories = categorize_entries(
        entries, unit_ids=unit_ids, book_voice_ids=book_voice_ids
    )
    results: dict[str, Any] = {}
    missing_by_category: dict[str, list[Mapping[str, Any]]] = {}
    for category in CATEGORY_ORDER:
        category_entries = categories[category]
        missing = [
            entry for entry in category_entries if str(entry.get("key") or "") not in library_keys
        ]
        missing_by_category[category] = missing
        results[category] = estimate_category(
            category,
            entries_total=len(category_entries),
            missing_entries=missing,
            cache_dir=cache_dir,
            announced=announced,
            sizes=sizes,
            sample_size=sample_size,
            seed=seed,
            opener=opener,
            timeout=timeout,
            workers=workers,
        )
        results[category]["libraryProjection"] = _library_projection(
            category_entries, library_by_key, len(missing)
        )

    reference: dict[str, Any] | None = None
    if coverage_path is not None and coverage_path.is_file():
        coverage = _read_json(coverage_path, label="缺口报告")
        rows = {}
        for category in CATEGORY_ORDER:
            row = (coverage.get("categories") or {}).get(category) or {}
            rows[category] = {
                "entries": row.get("entries"),
                "missing": row.get("missing"),
                "missingBundles": row.get("missingBundles"),
            }
        reference = {
            "path": str(coverage_path),
            "downloadEntries": (coverage.get("download") or {}).get("entries"),
            "categories": rows,
        }

    all_bundles: set[str] = set()
    for category in CATEGORY_ORDER:
        all_bundles.update(bundle_universe(missing_by_category[category]))
    total_estimate = sum(results[category]["estimateBytes"] for category in CATEGORY_ORDER)
    total_variance = sum(
        results[category]["standardErrorBytes"] ** 2 for category in CATEGORY_ORDER
    )
    total_error = total_variance ** 0.5
    total_bundles = sum(results[category]["bundles"] for category in CATEGORY_ORDER)
    total_missing = sum(
        results[category]["missingEntries"] for category in CATEGORY_ORDER
    )
    projected_exported = sum(
        results[category]["libraryProjection"]["projectedBytes"] or 0
        for category in CATEGORY_ORDER
    )

    return {
        "schema": 1,
        "game": "tskx",
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "inputs": {
            "downloadIndex": str(download_index),
            "libraryIndex": str(library_index),
            "book": str(book_path),
            "cacheDir": str(cache_dir),
            "sizes": str(sizes_path),
            "coverage": str(coverage_path) if coverage_path else None,
        },
        "universe": {
            "downloadEntries": len(entries),
            "units": len(unit_ids),
            "libraryEntries": len(library_entries),
        },
        "method": {
            "missingDefinition": "下载条目 key 不在当前代际索引里",
            "sizeSources": ["cache", "download-index", "sizes-file", "head"],
            "sampleSize": sample_size,
            "seed": seed,
            "stratification": "bundle 名首字符（16 进制）的高 2 位分 4 层，非 16 进制归 other",
            "allocation": "按层内包数比例分配，层数允许时每层至少 1 个",
            "extrapolation": "层内样本均值 × 该层包数，加本地已知字节；层内无可用样本时用全类均值",
            "interval": "层内样本方差（单样本层用全类方差兜底）的 95% 正态近似；合计区间按各类独立方差平方和合成",
            "assumptions": [
                "样本包能代表同层未抽样包的大小分布",
                "HEAD 的 Content-Length 就是实际下载字节数",
                "下载清单的非零 bytes 与缓存、快照都对应同一 bundle 内容（版本可能有差异）",
                "落盘投影沿用已入库条目的导出格式与平均大小，不假设重新编码",
            ],
        },
        "totals": {
            "entries": total_missing,
            "bundles": total_bundles,
            "unionBundles": len(all_bundles),
            "estimatedBytes": total_estimate,
            "estimatedGiB": round(total_estimate / (1024 ** 3), 3),
            "standardErrorBytes": int(round(total_error)),
            "projectedExportedBytes": projected_exported,
            "projectedExportedGiB": round(projected_exported / (1024 ** 3), 3),
            "interval95": [
                max(0, int(round(total_estimate - _Z95 * total_error))),
                int(round(total_estimate + _Z95 * total_error)),
            ],
        },
        "categories": results,
        "reference": reference,
    }


def _print_summary(report: Mapping[str, Any]) -> None:
    """打印人读摘要，数字与 JSON 一致。"""
    print(
        f"下载清单 {report['universe']['downloadEntries']} 条 / "
        f"单位 {report['universe']['units']} / 索引 {report['universe']['libraryEntries']} 条"
    )
    for category in CATEGORY_ORDER:
        row = report["categories"][category]
        interval = row["interval95"]
        interval_text = (
            f"，95% 区间 {_gib(interval[0])}–{_gib(interval[1])}" if interval else ""
        )
        print(
            f"{row['label']}: 缺失条目 {row['missingEntries']}，"
            f"包 {row['bundles']}（已知 {row['knownBundles']} / 抽样 {row['sampledBundles']} / "
            f"未解析 {row['unresolvedBundles']}），"
            f"估算 {_gib(row['estimateBytes'])}{interval_text}"
        )
    totals = report["totals"]
    print(
        f"合计: 条目 {totals['entries']}，包 {totals['bundles']}"
        f"（去重 {totals['unionBundles']}），估算 {_gib(totals['estimatedBytes'])}"
        f"（95% 区间 {_gib(totals['interval95'][0])}–{_gib(totals['interval95'][1])}）"
    )
    print(f"落盘投影（沿用现有导出格式）: {_gib(totals['projectedExportedBytes'])}")


def main(argv: Sequence[str] | None = None) -> int:
    """命令行入口。

    Returns:
        int: 0 表示报告已生成；参数或输入不满足时由 argparse 报错退出。
    """
    repo_root = _MAIN_ROOT.parent
    parser = argparse.ArgumentParser(description="估算 TSKX 四类素材缺口的 bundle 体积")
    parser.add_argument(
        "--download-index",
        type=Path,
        default=repo_root / "data" / "index" / "tskx" / "tskx.download.json",
        help="全量下载清单",
    )
    parser.add_argument(
        "--library-root",
        type=Path,
        default=repo_root / "data" / "library-root",
        help="资源库根，用于找当前代际索引",
    )
    parser.add_argument(
        "--generation", default="", help="显式指定代际；默认读 manifest"
    )
    parser.add_argument(
        "--book",
        type=Path,
        default=repo_root / "data" / "derived" / "tskx" / "book.json",
        help="图鉴 book.json",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=repo_root / "data" / "cache" / "tskx" / "bundle",
        help="本地 bundle 缓存目录",
    )
    parser.add_argument(
        "--sizes",
        type=Path,
        default=repo_root / "data" / "index" / "tskx" / "tskx.sizes.json",
        help="早期体积快照，可选",
    )
    parser.add_argument(
        "--coverage",
        type=Path,
        default=repo_root / "data" / "derived" / "tskx" / "coverage.json",
        help="现有缺口报告，用于对照，可选",
    )
    parser.add_argument("--sample-size", type=int, default=30, help="每类抽样包数")
    parser.add_argument("--seed", type=int, default=20261101, help="抽样随机种子")
    parser.add_argument("--timeout", type=float, default=20.0, help="单次 HEAD 超时秒数")
    parser.add_argument("--workers", type=int, default=4, help="并发 HEAD 数")
    parser.add_argument(
        "--out",
        type=Path,
        default=repo_root / "data" / "reports" / "tskx" / "gap-estimate.json",
        help="机器可读结果路径",
    )
    parser.add_argument(
        "--no-network", action="store_true", help="不发 HEAD，只汇总本地已知大小"
    )
    args = parser.parse_args(argv)

    if args.sample_size < 0:
        parser.error("--sample-size 不能为负数")
    if args.workers < 1:
        parser.error("--workers 至少为 1")

    library_index = _generation_index(
        args.library_root, args.generation or None, "tskx"
    )
    if not library_index.is_file():
        parser.error(f"当前代际索引不存在: {library_index}")

    report = build_report(
        download_index=args.download_index,
        library_index=library_index,
        book_path=args.book,
        cache_dir=args.cache_dir,
        sizes_path=args.sizes,
        coverage_path=args.coverage,
        sample_size=args.sample_size,
        seed=args.seed,
        opener=None if args.no_network else _open_url,
        timeout=args.timeout,
        workers=args.workers,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _print_summary(report)
    print(f"结果: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
