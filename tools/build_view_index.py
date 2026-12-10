#!/usr/bin/env python3
"""把版本化索引拆成观看层按需加载的文档。

采集侧把索引按 ``kind`` 拆成 ``<game>/view/*.json``(见 :mod:`core.library.view_index`),
播放页通过同源 API 获取那份分片。本工具产出供 TSKX 主页使用的三文档格式
(``index`` / ``bookvoices`` / ``audio``),写到当前游戏目录的 ``derived/view/``。
服务端通过 ``/lib/derived/<game>/view/`` 暴露稳定地址。

注意:`<game>/view/` 是**采集分片目录**(``view/index.json`` 是分片清单),
本工具的精简索引必须写 ``<game>/derived/view/``;两者同名不同目录,写错会覆盖
采集器维护的分片清单,观看层只能退回完整索引。

当前索引是采集侧的完整账本:星骑士这一代有十几万条、上百 MB,
其中大部分是语音条目,每条还带 ``source_bundles``、``sha256`` 这类只用于核对的
字段。观看层首屏要用的是图标、立绘、剧情章节、背景音效,却被迫先解析整份账本,
低配机上要十几秒。

这里按"什么时候要"拆成三份,都写在当前游戏目录的 ``derived/view/`` 下:

- ``index.json``:非语音条目(图标、立绘、过场、演出、剧情、背景、音效);
- ``bookvoices.json``:图鉴语音(``Sound/Voice/<单位>/``),角色详情要;
- ``audio.json``:全部语音的「文件主干名 → 落盘路径」,开始播放才要。

拆出来的条目只保留观看层真正读的字段(``key`` / ``kind`` / ``group`` /
``tags`` / ``files[].role`` / ``files[].path``),索引与资产一个字都不改。
文档带索引版本号,观看层拿它对不上就退回完整索引,不会把旧拆分当新索引用。

用法::

    python LioVault/tools/build_view_index.py --library-root data/library-root
    python LioVault/tools/build_view_index.py --game tskx --generation g0051
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import MAIN_ROOT as _MAIN_ROOT  # noqa: E402,F401

from core.jsonutil import compact_json_bytes  # noqa: E402

from core.library.manifest import MANIFEST_NAME, read_manifest  # noqa: E402
from core.library.layout import active_game_root, active_index_path  # noqa: E402

SCHEMA = 1

#: 观看层读取的条目字段;其余字段(sha256、source_bundles 等)只服务核对。
KEPT_ENTRY_FIELDS = ("key", "kind", "group")
KEPT_FILE_FIELDS = ("role", "path")

#: 音频扩展名:同一主干名可能换封装(``.ogg`` → ``.m4a``),按实际落盘路径取。
AUDIO_EXT = re.compile(r"\.(?:ogg|mp3|wav|m4a)$", re.IGNORECASE)

#: 图鉴语音在索引里的位置:``Sound/Voice/<单位号>/<语音 ID>``。
BOOK_VOICE = re.compile(r"/(?:Sound/Voice)/(\d+)/[^/]+$")


class ViewIndexError(ValueError):
    """拆分过程中发现的不可用输入(路径不安全、结构不符)。"""


def _safe_rel(path: Any, where: str) -> str:
    """校验文件路径是安全的相对 POSIX 路径。

    Args:
        path: 索引里的 ``files[].path``。
        where: 报错时用来定位的条目键。

    Returns:
        str: 原样返回的路径。

    Raises:
        ViewIndexError: 不是字符串、含反斜杠/冒号,或含 ``.``/``..`` 段。

    复杂度:
        时间 O(路径长度),空间 O(段数)。
    """
    if not isinstance(path, str) or not path:
        raise ViewIndexError(f"{where}: files[].path 必须是非空字符串")
    segments = path.split("/")
    if "\\" in path or ":" in path or any(part in ("", ".", "..") for part in segments):
        raise ViewIndexError(f"{where}: files[].path 不是安全的相对路径: {path}")
    return path


def slim_entry(entry: Mapping[str, Any]) -> dict[str, Any]:
    """把一条索引条目裁成观看层读取字段。

    Args:
        entry: 代际索引里的一条条目。

    Returns:
        dict: ``key`` / ``kind`` / ``group`` / ``tags`` / ``files``(只含 role 与 path)。

    Raises:
        ViewIndexError: 缺 ``key``/``kind``,或文件路径不安全。

    复杂度:
        时间 O(文件数),空间同阶。
    """
    key = entry.get("key")
    kind = entry.get("kind")
    if not isinstance(key, str) or not key:
        raise ViewIndexError(f"索引条目缺 key: {entry!r}")
    if not isinstance(kind, str) or not kind:
        raise ViewIndexError(f"{key}: 索引条目缺 kind")
    files = []
    for item in entry.get("files") or []:
        if not isinstance(item, Mapping):
            raise ViewIndexError(f"{key}: files[] 必须是对象")
        files.append(
            {
                "role": str(item.get("role") or ""),
                "path": _safe_rel(item.get("path"), key),
            }
        )
    return {
        "key": key,
        "kind": kind,
        "group": str(entry.get("group") or ""),
        "tags": [str(tag) for tag in (entry.get("tags") or [])],
        "files": files,
    }


def audio_track(entry: Mapping[str, Any]) -> tuple[str, str] | None:
    """取一条语音条目的「主干名 + 落盘路径」。

    播放层按剧本里的语音名(如 ``a001_002_0277``)找文件,主干名就是去掉扩展名
    的文件名;落盘路径可能是重编码后的 ``.m4a``,所以路径单独记。

    Args:
        entry: 已裁过的条目(至少有 key 与 files)。

    Returns:
        tuple[str, str] | None: ``(主干名, 路径)``;没有音频文件时返回 ``None``。

    复杂度:
        时间 O(文件数),空间 O(1)。
    """
    for item in entry.get("files") or []:
        path = item["path"]
        if not AUDIO_EXT.search(path):
            continue
        name = path.rsplit("/", 1)[-1]
        return (name[: name.rfind(".")], path)
    return None


def split_entries(
    entries: Iterable[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """把索引条目分成「观看层首屏要的」与「语音」两类。

    Args:
        entries: 代际索引的 ``entries``。

    Returns:
        tuple: ``(非语音条目, 语音条目)``,顺序沿用索引顺序。

    Raises:
        ViewIndexError: 任一条目结构不符;``key`` 重复。

    复杂度:
        时间 O(条目数),空间同阶。
    """
    visual: list[dict[str, Any]] = []
    voices: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in entries:
        if not isinstance(raw, Mapping):
            raise ViewIndexError("entries[] 必须是对象")
        entry = slim_entry(raw)
        if entry["key"] in seen:
            raise ViewIndexError(f"索引里出现重复 key: {entry['key']}")
        seen.add(entry["key"])
        (voices if entry["kind"] == "voice" else visual).append(entry)
    return visual, voices


def book_voices(voices: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, str]]:
    """按单位收集图鉴语音(``Sound/Voice/<单位号>/<语音 ID>``)。

    Args:
        voices: 语音条目。

    Returns:
        dict: ``{单位号: {语音 ID: 落盘路径}}``;单位号按数值、语音 ID 按字典序。

    复杂度:
        时间 O(语音数),空间同阶。
    """
    grouped: dict[str, dict[str, str]] = {}
    for entry in voices:
        match = BOOK_VOICE.search(entry["key"])
        if not match:
            continue
        unit, voice_id = match.group(1), entry["key"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
        track = audio_track(entry)
        if not track:
            continue
        grouped.setdefault(unit, {})[voice_id] = track[1]
    ordered = {unit: dict(sorted(grouped[unit].items())) for unit in sorted(grouped, key=int)}
    return ordered


def story_voice_names(voices: Sequence[Mapping[str, Any]]) -> list[str]:
    """列出剧情语音名，供详情页判断章节语音是否已经入库。

    图鉴语音在 ``bookvoices.json`` 里按单位登记；这里只收剧情程序会引用的
    其余音轨(``ImportChara`` / 主线 / 活动 / ``BgVoice``)。条目没下载时会
    从索引里消失，页面据此把章节判成缺语音，而不是误报「已下载」。

    Args:
        voices: 语音条目。

    Returns:
        list[str]: 去重排序后的文件名主干。

    复杂度:
        时间 O(语音数 log 语音数)，空间同阶。
    """
    names = {
        entry["key"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
        for entry in voices
        if not BOOK_VOICE.search(entry["key"])
    }
    return sorted(name for name in names if name)


def audio_tracks(voices: Sequence[Mapping[str, Any]]) -> list[list[str]]:
    """把语音条目压成「主干名 → 路径」的二元组表。

    Args:
        voices: 语音条目。

    Returns:
        list: 按主干名排序的 ``[[主干名, 路径], ...]``;同名只留第一条。

    复杂度:
        时间 O(语音数 log 语音数),空间同阶。
    """
    found: dict[str, str] = {}
    for entry in voices:
        track = audio_track(entry)
        if not track:
            continue
        name, path = track
        found.setdefault(name, path)
    return [[name, found[name]] for name in sorted(found)]


def build_docs(
    index: Mapping[str, Any],
    game: str,
    generation: str,
    asset_version: str = "",
) -> dict[str, dict[str, Any]]:
    """由一份完整代际索引生成三份观看层文档。

    Args:
        index: 代际索引文档(含 ``entries``)。
        game: 游戏 id,例如 ``tskx``。
        generation: 代际号,例如 ``g0051``。
        asset_version: 源资源版本;没有就给空串。

    Returns:
        dict: ``{"index": ..., "bookvoices": ..., "audio": ...}`` 三份文档。

    Raises:
        ViewIndexError: ``entries`` 不是数组或结构不符。

    复杂度:
        时间 O(条目数),空间同阶。
    """
    entries = index.get("entries")
    if index.get("schema") != SCHEMA:
        raise ViewIndexError(f"index.schema 不兼容: {index.get('schema')}")
    if not isinstance(entries, list):
        raise ViewIndexError("index.entries 必须是数组")
    visual, voices = split_entries(entries)
    base = {"schema": SCHEMA, "game": game, "generation": generation}
    if asset_version:
        base["source_asset_version"] = asset_version
    tracks = audio_tracks(voices)
    story_names = story_voice_names(voices)
    return {
        "index": {
            **base,
            "counts": {
                "entries": len(entries),
                "viewEntries": len(visual),
                "voiceEntries": len(voices),
                "audioTracks": len(tracks),
                "storyVoiceNames": len(story_names),
            },
            # 页面按音频解析表查语音，不再需要这份主干名清单；只保留计数。
            "entries": visual,
        },
        "bookvoices": {**base, "units": book_voices(voices)},
        "audio": {**base, "tracks": tracks},
    }


def _json_bytes(doc: Mapping[str, Any]) -> bytes:
    """按观看层的读法序列化:紧凑、保留中文、键序稳定。

    Args:
        doc: 待写文档。

    Returns:
        bytes: UTF-8 编码的 JSON 正文。

    复杂度:
        时间 O(正文大小),空间同阶。
    """
    return compact_json_bytes(doc, newline=False)


def write_docs(out_dir: Path, docs: Mapping[str, Mapping[str, Any]]) -> list[Path]:
    """把三份文档写到输出目录(覆盖同名文件)。

    Args:
         out_dir: 输出目录,例如 ``generations/tskx/g0051/derived/view``。
        docs: :func:`build_docs` 的结果。

    Returns:
        list[Path]: 写出的文件路径,按 ``index`` / ``bookvoices`` / ``audio`` 顺序。

    复杂度:
        时间 O(总正文大小),空间同阶。
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name in ("index", "bookvoices", "audio"):
        path = out_dir / f"{name}.json"
        payload = _json_bytes(docs[name])
        path.write_bytes(payload)
        written.append(path)
    return written


def _active_game(manifest: Any, game: str) -> Any:
    """从库指针里取指定游戏的激活条目。

    Args:
        manifest: :func:`core.library.manifest.read_manifest` 的结果。
        game: 游戏 id。

    Returns:
        object: 带 ``generation`` / ``path`` 的条目。

    Raises:
        ViewIndexError: 库里没有该游戏,或条目缺字段。

    复杂度:
        时间 O(游戏数),空间 O(1)。
    """
    for item in getattr(manifest, "games", ()) or ():
        if item.id != game:
            continue
        if not getattr(item, "path", "") or not getattr(item, "generation", ""):
            raise ViewIndexError(f"库指针里 {game} 缺 path/generation")
        return item
    raise ViewIndexError(f"库指针里没有游戏 {game}")


def main(argv: Sequence[str] | None = None) -> int:
    """命令行入口。

    Args:
        argv: 参数列表;``None`` 取 ``sys.argv``。

    Returns:
        int: 0 成功;2 输入不可用(已把原因写到 stderr)。

    复杂度:
        时间 O(索引大小),空间同阶。
    """
    parser = argparse.ArgumentParser(description="把代际索引拆成观看层按需加载的文档")
    parser.add_argument("--library-root", type=Path, default=Path("data/library-root"))
    parser.add_argument("--game", default="tskx")
    parser.add_argument("--out", type=Path, default=None, help="默认更新当前游戏的观看层派生索引")
    args = parser.parse_args(argv)

    library_root: Path = args.library_root
    try:
        manifest = read_manifest(library_root)
        if manifest is None:
            raise ViewIndexError(f"{library_root / MANIFEST_NAME} 不存在(空库)")
        entry = _active_game(manifest, args.game)
        generation = entry.generation
        game_root = active_game_root(library_root, args.game, manifest=manifest)
        index_path = active_index_path(library_root, args.game, manifest=manifest)
        if not index_path.is_file():
            raise ViewIndexError("找不到当前游戏索引")
        index = json.loads(index_path.read_text(encoding="utf-8"))
        docs = build_docs(
            index,
            game=args.game,
            generation=generation,
            asset_version=str(getattr(entry, "source_asset_version", "") or ""),
        )
        default_out_dir = game_root / "derived" / "view"
        out_dir = args.out or default_out_dir
        written = write_docs(out_dir, docs)
    except ViewIndexError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    except (OSError, json.JSONDecodeError) as exc:
        print(f"错误: 读写观看层索引失败: {type(exc).__name__}", file=sys.stderr)
        return 2

    counts = docs["index"]["counts"]
    print(f"游戏: {args.game}")
    print(f"条目: {counts['entries']} → 观看层 {counts['viewEntries']} + 语音 {counts['voiceEntries']}")
    print(f"音频: {counts['audioTracks']} 条主干名;图鉴语音单位: {len(docs['bookvoices']['units'])}")
    for path in written:
        print(f"已更新: derived/{args.game}/view/{path.name} ({path.stat().st_size} 字节)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
