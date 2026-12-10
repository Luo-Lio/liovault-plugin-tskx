"""生成 TSKX 观看层需要的精简索引文档。

该模块是运行时实现，不能依赖开发仓 ``tools/build_view_index.py``；后者仍保留
作为独立 CLI 工具。
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Sequence

SCHEMA = 1
AUDIO_EXT = re.compile(r"\.(?:ogg|mp3|wav|m4a)$", re.IGNORECASE)
BOOK_VOICE = re.compile(r"/(?:Sound/Voice)/(\d+)/[^/]+$")


def _safe_rel(path: Any, where: str) -> str:
    if not isinstance(path, str) or not path:
        raise ValueError(f"{where}: files[].path 必须是非空字符串")
    segments = path.split("/")
    if "\\" in path or ":" in path or any(part in ("", ".", "..") for part in segments):
        raise ValueError(f"{where}: files[].path 不是安全的相对路径: {path}")
    return path


def _field(row: Any, name: str) -> Any:
    """读取条目字段；映射与索引数据类分别取 ``get`` 与属性。

    每代索引有二十多万条；逐条 ``to_dict`` 会递归 ``asdict``，纯转换就要数秒。
    模块直接传 ``IndexEntry`` 时走属性读取，避免这次深拷贝。
    """
    if isinstance(row, Mapping):
        return row.get(name)
    return getattr(row, name, None)


def _slim_entry(entry: Any) -> dict[str, Any]:
    key = _field(entry, "key")
    kind = _field(entry, "kind")
    if not isinstance(key, str) or not key:
        raise ValueError(f"索引条目缺 key: {entry!r}")
    if not isinstance(kind, str) or not kind:
        raise ValueError(f"{key}: 索引条目缺 kind")
    files = []
    for item in _field(entry, "files") or []:
        files.append({"role": str(_field(item, "role") or ""), "path": _safe_rel(_field(item, "path"), key)})
    return {
        "key": key,
        "kind": kind,
        "group": str(_field(entry, "group") or ""),
        "tags": [str(tag) for tag in (_field(entry, "tags") or [])],
        "files": files,
    }


def _audio_track(entry: Mapping[str, Any]) -> tuple[str, str] | None:
    for item in entry.get("files") or []:
        path = item["path"]
        if AUDIO_EXT.search(path):
            name = path.rsplit("/", 1)[-1]
            return name[: name.rfind(".")], path
    return None


def _split_entries(entries: Iterable[Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    visual: list[dict[str, Any]] = []
    voices: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in entries:
        entry = _slim_entry(raw)
        if entry["key"] in seen:
            raise ValueError(f"索引里出现重复 key: {entry['key']}")
        seen.add(entry["key"])
        (voices if entry["kind"] == "voice" else visual).append(entry)
    return visual, voices


def _book_voices(voices: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, str]]:
    grouped: dict[str, dict[str, str]] = {}
    for entry in voices:
        match = BOOK_VOICE.search(entry["key"])
        track = _audio_track(entry) if match else None
        if not match or not track:
            continue
        unit = match.group(1)
        voice_id = entry["key"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
        grouped.setdefault(unit, {})[voice_id] = track[1]
    return {unit: dict(sorted(grouped[unit].items())) for unit in sorted(grouped, key=int)}


def _story_voice_names(voices: Sequence[Mapping[str, Any]]) -> list[str]:
    names = {
        entry["key"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
        for entry in voices
        if not BOOK_VOICE.search(entry["key"])
    }
    return sorted(name for name in names if name)


def _audio_tracks(voices: Sequence[Mapping[str, Any]]) -> list[list[str]]:
    found: dict[str, str] = {}
    for entry in voices:
        track = _audio_track(entry)
        if track:
            found.setdefault(track[0], track[1])
    return [[name, found[name]] for name in sorted(found)]


def build_docs(
    index: Mapping[str, Any], game: str, generation: str, asset_version: str = ""
) -> dict[str, dict[str, Any]]:
    """由一份完整代际索引生成 index、bookvoices、audio 三份文档。"""
    if index.get("schema") != SCHEMA:
        raise ValueError(f"index.schema 不兼容: {index.get('schema')}")
    entries = index.get("entries")
    if not isinstance(entries, list):
        raise ValueError("index.entries 必须是数组")
    visual, voices = _split_entries(entries)
    base = {"schema": SCHEMA, "game": game, "generation": generation}
    if asset_version:
        base["source_asset_version"] = asset_version
    tracks = _audio_tracks(voices)
    story_names = _story_voice_names(voices)
    return {
        "index": {
            **base,
            "counts": {
                "entries": len(entries), "viewEntries": len(visual), "voiceEntries": len(voices),
                "audioTracks": len(tracks), "storyVoiceNames": len(story_names),
            },
            # 页面按音频解析表查语音，不再需要这份 13.5 万条的主干名清单；
            # 保留计数供诊断，索引体积因此减少约 2.6 MB。
            "entries": visual,
        },
        "bookvoices": {**base, "units": _book_voices(voices)},
        "audio": {**base, "tracks": tracks},
    }
