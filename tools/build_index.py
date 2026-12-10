#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSKX:catalog -> 索引。

自包含实现。**刻意不引用旧的解析代码** —— 旧实现会在当前 catalog 上静默少读条目；
本文件按当前 catalog 契约解析。具体模块边界见 ``docs/technical/architecture.md``。

流程:匿名拉两个清单 -> 解析 -> 分类归组 -> 写 data/index/tskx/tskx.json

用法:
    python tools/build_index.py              # 构建索引
    python tools/build_index.py --samples    # 只打印形态样本,不写文件
    python tools/build_index.py --selfcheck  # 端到端自检(下载包并解包核对)

依赖:Python 3 标准库 + UnityPy(只为从 catalog_sound.bundle 里取出内嵌清单)。
"""
from __future__ import annotations

import argparse
import base64
import collections
import json
import os
import struct
import sys
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
from workspace_paths import main_root  # noqa: E402

ROOT = str(main_root(REPO_ROOT).parent)

CDN = "https://dz87n5pasv7ep.cloudfront.net/assetbundle-win/game/"
CATALOG_MAIN = "catalog_0.0.0.json"
CATALOG_SOUND = "catalog_sound.bundle"
CATALOG_HASH = "catalog_0.0.0.hash"

CACHE_DIR = os.path.join(ROOT, "data", "cache", "tskx", "catalog")
INDEX_DIR = os.path.join(ROOT, "data", "index", "tskx")

# 自检用的已知真实键:只写"包里应该有什么",不写死期望的 bundle 哈希。
SELFCHECK_KEYS = [
    "Assets/AssetBundles/Stills/st_1001001/st_1001001.png",
    "Assets/AssetBundles/Characters/HighQuality/adult/ch_0000000/ch_0000000_c.png",
    "Assets/AssetBundles/Adventure/BackGrounds/HighQuality/bg_adv_001_1.png",
]

# 参考量级(实测)。仅作提示,不作断言 —— 游戏更新会让它漂移。
REFERENCE = {"keys": 538656, "bundles": 31089}

# 不采集的段:调试/测试残留,以及 spine-unity 引擎运行时(不是游戏素材)。
SKIP_SECTIONS = {"Debug", "Test", "Spine"}

# 段 -> 资源类别。
SECTION_KIND = {
    "Sound": "voice",
    "Characters": "spine",
    "Stills": "spine",
    "Sisters": "spine",
    "Cutin": "cutin",
    "Spines": "cutin",
    "GachaCharaAnim": "spine",
    "Sprites": "ui",
    "Adventure": "bg",
    "Quest": "bg",
    "Battle": "ui",
    "Prefabs": "ui",
    "Prefab": "ui",
    "WorldRaid": "ui",
    "CharactersSD": "spine",
    "Popuplarity": "ui",
    "IconFrame": "ui",
    "Effects": "ui",
    "Background": "bg",
    "Shaders": "ui",
    "Home": "ui",
    "Battle_New": "ui",
    "SeasonPass": "ui",
    "Video": "video",
    "Fonts": "font",
    "ScriptableObjects": "data",
}

# 文件名后缀 -> 资源角色。
ROLE_RULES = [
    (".atlas.txt", "atlas"),
    (".skel.bytes", "skel"),
    ("_Atlas.asset", "atlas-asset"),
    ("_Material.mat", "material"),
    (".png", "texture"),
    (".jpg", "texture"),
    (".ogg", "audio"),
    (".m4a", "audio"),
    (".wav", "audio"),
    (".mp4", "video"),
    (".prefab", "prefab"),
    (".mat", "material"),
    (".asset", "data"),
    (".bytes", "bytes"),
    (".txt", "text"),
    (".csv", "text"),
    (".json", "text"),
]

# 组名要剥掉的角色后缀(让同一套素材的多个文件归到同一组)。
ROLE_SUFFIXES = ("_Atlas", "_Material")

# (段, 子段) -> 资源类别。段级默认不够用时用这张表覆盖。
SUB_KIND = {
    ("Sound", "Voice"): "voice",
    ("Sound", "BgVoice"): "voice",
    ("Sound", "Bgm"): "voice",
    ("Sound", "Se"): "voice",
    ("Sound", "BgSe"): "voice",
    ("Characters", "AdjustData"): "spine",
    ("Sprites", "Chara"): "icon",
    ("Sprites", "PictureBook"): "ui",
    ("Adventure", "BackGrounds"): "bg",
    ("Adventure", "Textures"): "bg",
    ("Adventure", "Spine"): "spine",
    ("Adventure", "Effects"): "ui",
    ("Adventure", "Prefab"): "ui",
    ("Quest", "FinisBg"): "bg",
    ("Quest", "Bg"): "bg",
    ("Quest", "PresentEvent"): "bg",
    ("Quest", "SisterExpedition"): "bg",
    ("Quest", "FinisSpine"): "spine",
    ("GachaCharaAnim", "HighQuality"): "spine",
    ("GachaCharaAnim", "LowQuality"): "spine",
    ("GachaCharaAnim", "Cutin"): "ui",          # 抽卡 cut-in 序列帧,不是 spine
}


# ---------------------------------------------------------------------------
# 取源
# ---------------------------------------------------------------------------
def no_proxy_opener():
    """返回直连(不使用系统代理)的 opener。"""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def fetch(url, cache_name=None, timeout=300):
    """下载 url;给了 cache_name 就先看本地缓存,拿到后写缓存。"""
    if cache_name:
        cached = os.path.join(CACHE_DIR, cache_name)
        if os.path.exists(cached) and os.path.getsize(cached) > 0:
            with open(cached, "rb") as f:
                return f.read()
    opener = no_proxy_opener()
    with opener.open(urllib.request.Request(url), timeout=timeout) as resp:
        data = resp.read()
    if cache_name:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(os.path.join(CACHE_DIR, cache_name), "wb") as f:
            f.write(data)
    return data


def catalog_json_from_bundle(raw):
    """从 catalog_sound.bundle(UnityFS)里取出内嵌的清单 JSON 字节。"""
    import UnityPy

    env = UnityPy.load(raw)
    best = None
    for obj in env.objects:
        if obj.type.name != "TextAsset":
            continue
        d = obj.read()
        body = getattr(d, "m_Script", None) or getattr(d, "script", None)
        if isinstance(body, str):
            body = body.encode("utf-8")
        if body and b"m_KeyDataString" in body and (best is None or len(body) > len(best)):
            best = body
    if best is None:
        raise RuntimeError("catalog_sound.bundle 里没有找到内嵌清单")
    return best


# ---------------------------------------------------------------------------
# 解析:按当前 catalog 的 bucket 编码读取索引。
# ---------------------------------------------------------------------------
def parse_buckets(buf):
    """[int32 count] 后每桶 [int32 keyId][int32 cnt][int32 entryId*cnt]。

    返回 {keyId(字节偏移): [entryId, ...]}。
    """
    n = struct.unpack_from("<i", buf, 0)[0]
    o, buckets = 4, {}
    for _ in range(n):
        key_id, cnt = struct.unpack_from("<ii", buf, o)
        o += 8
        eids = struct.unpack_from("<%di" % cnt, buf, o)
        o += 4 * cnt
        buckets.setdefault(key_id, []).extend(eids)
    return buckets


def build_key_table(key_data, offsets):
    """按 bucket 的 keyId(字节偏移)重建全量键表。

    为什么不能靠猜长度遍历:键表里混着**裸 int 键**,猜长度的写法会在裸键区
    提前停下,漏掉它们并让后面全体序号错位 —— 这就是旧口径少读 12 万键的原因。

    返回列表,每项 (offset, kind, value);kind 为 'str' 或 'int'。
    """
    keys = []
    for o in offsets:
        if o < 0 or o >= len(key_data):
            keys.append((o, "bad", None))
            continue
        tag = key_data[o]
        if tag in (0, 1):
            ln = struct.unpack_from("<i", key_data, o + 1)[0]
            payload = key_data[o + 5:o + 5 + ln]
            try:
                text = payload.decode("utf-8" if tag == 0 else "utf-16-le")
            except UnicodeDecodeError:
                text = payload.decode("utf-8", errors="replace")
            keys.append((o, "str", text))
        else:
            keys.append((o, "int", struct.unpack_from("<i", key_data, o)[0]))
    return keys


class Catalog:
    """一个已解析的 Addressables 清单。"""

    def __init__(self, raw_json, label):
        data = json.loads(raw_json.decode("utf-8"))
        self.label = label
        self.providers = [p.rsplit(".", 1)[-1] for p in data.get("m_ProviderIds", [])]
        self.internal_ids = data.get("m_InternalIds", [])
        self.prefixes = data.get("m_InternalIdPrefixes", [])
        tabs = {k: base64.b64decode(data[k])
                for k in ("m_KeyDataString", "m_BucketDataString", "m_EntryDataString")}
        self.buckets = parse_buckets(tabs["m_BucketDataString"])
        self.keys = build_key_table(tabs["m_KeyDataString"], sorted(self.buckets))
        self.entry_data = tabs["m_EntryDataString"]
        self.entry_count = struct.unpack_from("<i", self.entry_data, 0)[0]
        # provider 下标**按名字查** —— 主清单与声音清单的顺序是相反的。
        self.asset_provider = (self.providers.index("BundledAssetProvider")
                               if "BundledAssetProvider" in self.providers else 1)
        self.bundle_provider = (self.providers.index("AssetBundleProvider")
                                if "AssetBundleProvider" in self.providers else 0)

    def entry(self, idx):
        """取第 idx 条条目的 7 个 int32。"""
        return struct.unpack_from("<7i", self.entry_data, 4 + 28 * idx)

    def key_to_bundle(self):
        """键 -> '<32hex>.bundle'。

        规则:取该键条目的 col2(**全量键序号**):
          · 该键是 '.bundle' 字符串 -> 就是它;
          · 该键是裸 int 键 -> 落到该键自己的 bucket,找 AssetBundleProvider
            条目,取其 primaryKey(col5)。
        """
        key_ord = {off: val for off, _, val in self.keys}
        pk_to_entries = collections.defaultdict(list)
        for e in range(self.entry_count):
            c = self.entry(e)
            if (c[1] == self.asset_provider and 0 <= c[5] < len(self.keys)
                    and self.keys[c[5]][1] == "str"):
                pk_to_entries[c[5]].append(e)

        def bundle_of_ordinal(ordinal):
            if not 0 <= ordinal < len(self.keys):
                return None
            off, kind, val = self.keys[ordinal]
            if kind == "str" and val.endswith(".bundle"):
                return val
            for e in self.buckets.get(off, ()):
                c = self.entry(e)
                if (c[1] == self.bundle_provider and 0 <= c[5] < len(self.keys)
                        and self.keys[c[5]][1] == "str"):
                    return self.keys[c[5]][2]
            return None

        out = {}
        for key_id, entry_ids in self.buckets.items():
            key = key_ord.get(key_id)
            if not isinstance(key, str):
                continue
            for e in entry_ids:
                c = self.entry(e)
                if c[1] != self.asset_provider:
                    continue
                bundle = bundle_of_ordinal(c[2])
                if bundle:
                    out[key] = bundle
                    break
        return out


# ---------------------------------------------------------------------------
# 分类归组
# ---------------------------------------------------------------------------
def role_of(name):
    """由文件名后缀判断资源角色。"""
    for suffix, role in ROLE_RULES:
        if name.endswith(suffix):
            return role
    return "other"


def base_name(stem):
    """剥掉角色后缀,得到资源本名(让 atlas / 贴图 / 材质归到同一组)。"""
    for suffix in ROLE_SUFFIXES:
        if stem.endswith(suffix):
            return stem[:-len(suffix)]
    return stem


def group_of(section, rest, name):
    """组 id:同一套素材的多个文件归到同一组。

    优先用「文件所在目录」—— 当目录名是文件名的前缀时,说明该目录就是这个
    资源自己的目录(`.../ch_0000000/ch_0000000_c.png`);否则退回到文件名去掉
    角色后缀(`Quest/Bg/quest_chapter_bg_0001.png`)。
    """
    stem = name.split(".")[0]
    if section == "Fonts":
        # 字体 SDF 分页材质名末尾带 6 位色值,去掉后与字体本体同组
        tail = stem[-6:]
        if len(stem) > 7 and stem[-7] == " " and all(c in "0123456789abcdefABCDEF" for c in tail):
            return stem[:-7]
    folder = rest[-2] if len(rest) > 1 else ""
    if folder:
        probe = folder[:-len("_png")] if folder.endswith("_png") else folder
        if probe and stem.startswith(probe):
            return folder
    if section == "Cutin":
        # Cutin/Characters/<质量>/<成人层>/<角色 id>/<文件>:组取角色 id
        return rest[3] if len(rest) > 3 else base_name(stem)
    if section == "Sound":
        # BGM 成对出现(_intro/_loop),归到同一首
        for tail in ("_intro", "_loop"):
            if stem.endswith(tail):
                return stem[:-len(tail)]
    return base_name(stem)


def classify(key):
    """资源键 -> {kind, section, group, role};返回 None 表示不采集。

    键有两种前缀形态:`Assets/AssetBundles/<段>/...` 与 `Assets/<段>/...`。
    不以 `Assets/` 开头的都是别名键(32hex 包别名等),不是资源。
    """
    if not key.startswith("Assets/"):
        return None
    parts = key.split("/")
    if len(parts) > 2 and parts[1] == "AssetBundles":
        section, rest = parts[2], parts[3:]
    else:
        section, rest = parts[1], parts[2:]
    if section in SKIP_SECTIONS:
        return None
    if section == "Sound" and rest and rest[0] == "Debug":
        return None
    name = rest[-1] if rest else parts[-1]
    sub = rest[0] if rest else ""
    role = role_of(name)
    kind = SUB_KIND.get((section, sub), SECTION_KIND.get(section, "ui"))
    if role == "video":
        kind = "video"
    elif name.endswith(".chapter.asset") or name.endswith(".book.asset"):
        kind = "story"
    return {"kind": kind, "section": section.lower(),
            "group": group_of(section, rest, name), "role": role}


# ---------------------------------------------------------------------------
# 命令
# ---------------------------------------------------------------------------
def load_catalogs():
    """拉取(或读缓存)并解析两个清单,返回 (main, sound)。"""
    main_json = fetch(CDN + CATALOG_MAIN, CATALOG_MAIN)
    sound_raw = fetch(CDN + CATALOG_SOUND, CATALOG_SOUND)
    return Catalog(main_json, "main"), Catalog(catalog_json_from_bundle(sound_raw), "sound")


def merged_key_to_bundle(main, sound):
    """两个清单的键 -> bundle 合并(主清单优先)。"""
    merged = {}
    for cat in (sound, main):
        merged.update(cat.key_to_bundle())
    return merged


def cmd_samples(main, sound):
    """打印各段的键形态样本(调 classify 用)。"""
    by_sec = collections.defaultdict(list)
    for key in merged_key_to_bundle(main, sound):
        by_sec[(classify(key) or {}).get("section", "<跳过>")].append(key)
    for sec in sorted(by_sec, key=lambda s: -len(by_sec[s])):
        keys = by_sec[sec]
        print("\n%s  %d 键" % (sec, len(keys)))
        for key in keys[:4]:
            print("   %s\n      -> %s" % (key, classify(key)))
        kinds = collections.Counter((classify(k) or {}).get("kind") for k in keys)
        print("   kind 分布:", dict(kinds))


def cmd_build(main, sound):
    """构建索引并落盘。"""
    merged = merged_key_to_bundle(main, sound)
    entries, skipped, by_section = [], 0, collections.Counter()
    for key, bundle in merged.items():
        info = classify(key)
        if info is None:
            skipped += 1
            continue
        by_section[info["section"]] += 1
        entries.append({"key": key, "bundle": bundle, **info})
    entries.sort(key=lambda e: (e["kind"], e["section"], e["group"], e["key"]))
    doc = {
        "schema": 1,
        "game": "tskx",
        "catalog": {
            "main": {"url": CDN + CATALOG_MAIN, "keys": len(main.keys)},
            "sound": {"url": CDN + CATALOG_SOUND, "keys": len(sound.keys)},
        },
        "counts": {
            "resolved_keys": len(merged),
            "entries": len(entries),
            "skipped": skipped,
            "bundles": len({e["bundle"] for e in entries}),
        },
        "sections": dict(by_section.most_common()),
        "entries": entries,
    }
    os.makedirs(INDEX_DIR, exist_ok=True)
    out = os.path.join(INDEX_DIR, "tskx.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    print("清单:main %d 键 / sound %d 键" % (len(main.keys), len(sound.keys)))
    print("解析出资源键 %d;写入条目 %d(跳过 %d);bundle %d"
          % (len(merged), len(entries), skipped, doc["counts"]["bundles"]))
    print("段分布:", dict(by_section.most_common(12)))
    print("写出 %s  (%.1f MB)" % (out, os.path.getsize(out) / 1048576))
    drift = []
    if abs(len(merged) - REFERENCE["keys"]) > REFERENCE["keys"] * 0.01:
        drift.append("键数 %d vs 参考 %d" % (len(merged), REFERENCE["keys"]))
    if abs(doc["counts"]["bundles"] - REFERENCE["bundles"]) > REFERENCE["bundles"] * 0.01:
        drift.append("bundle %d vs 参考 %d" % (doc["counts"]["bundles"], REFERENCE["bundles"]))
    print("参考量级核对:", "偏离 —— " + ";".join(drift) if drift else "一致(±1% 内)")
    return doc


def cmd_selfcheck(main, sound):
    """端到端自检:已知真实键 -> bundle -> 下载 -> 解包,核对包内确有其物。"""
    merged = merged_key_to_bundle(main, sound)
    opener = no_proxy_opener()
    failures = 0
    for key in SELFCHECK_KEYS:
        bundle = merged.get(key)
        stem = os.path.basename(key).split(".")[0]
        if not bundle:
            print("x %s:解不出 bundle" % key)
            failures += 1
            continue
        try:
            with opener.open(urllib.request.Request(CDN + bundle), timeout=240) as resp:
                raw = resp.read()
        except Exception as exc:                       # noqa: BLE001 - 自检要报出原因
            print("x %s:下载失败 %s" % (key, exc))
            failures += 1
            continue
        import UnityPy

        env = UnityPy.load(raw)
        found = []
        for obj in env.objects:
            try:
                d = obj.read()
            except Exception:                          # noqa: BLE001 - 个别对象读不了不影响判定
                continue
            name = getattr(d, "m_Name", "") or ""
            if name and name in stem:
                size = ""
                if obj.type.name == "Texture2D":
                    size = " %dx%d" % (d.m_Width, d.m_Height)
                found.append("%s(%s)%s" % (name, obj.type.name, size))
        if found:
            print("ok %s -> %s -> 包内 %s" % (key, bundle, found))
        else:
            print("x  %s -> %s:包内没有 %r" % (key, bundle, stem))
            failures += 1
    print("\n自检结果:%d/%d 通过" % (len(SELFCHECK_KEYS) - failures, len(SELFCHECK_KEYS)))
    return 1 if failures else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="TSKX catalog -> 索引")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--samples", action="store_true", help="只打印形态样本,不写文件")
    g.add_argument("--selfcheck", action="store_true", help="端到端自检")
    args = ap.parse_args(argv)

    main_cat, sound_cat = load_catalogs()
    print("清单已就绪:main %d 键 / sound %d 键" % (len(main_cat.keys), len(sound_cat.keys)))
    if args.samples:
        cmd_samples(main_cat, sound_cat)
        return 0
    if args.selfcheck:
        return cmd_selfcheck(main_cat, sound_cat)
    cmd_build(main_cat, sound_cat)
    return 0


if __name__ == "__main__":
    sys.exit(main())
