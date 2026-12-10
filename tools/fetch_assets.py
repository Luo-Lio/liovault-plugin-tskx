#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSKX:按需取包 + 解包出图。

读 `data/index/tskx/tskx.json`,按组或段挑资源 -> 下载 bundle(带缓存与校验)->
UnityPy 解包 -> 导出到 `data/library/<段>/<组>/`,并把每个导出文件的
size / CRC32 记进 `data/index/tskx/tskx.assets.json`。

那个 sidecar 是"**按本地实际文件判定已下载**"的依据:清单里有不算数,
文件在且 size/CRC 对得上才算。

用法:
    python tools/fetch_assets.py --group st_1001001 ch_0000000
    python tools/fetch_assets.py --section stills --limit 5
    python tools/fetch_assets.py --sizes --limit 200   # HEAD 取 bundle 体积
    python tools/fetch_assets.py --verify              # 核对已导出文件

依赖:Python 3 标准库 + UnityPy(含 Pillow,用于 Texture2D -> PNG)。
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import struct
import sys
import urllib.error
import urllib.request
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
from workspace_paths import main_root  # noqa: E402

ROOT = str(main_root(REPO_ROOT).parent)

CDN = "https://dz87n5pasv7ep.cloudfront.net/assetbundle-win/game/"
MAGIC = b"UnityFS\x00"

INDEX = os.path.join(ROOT, "data", "index", "tskx", "tskx.json")
ASSETS = os.path.join(ROOT, "data", "index", "tskx", "tskx.assets.json")
SIZES = os.path.join(ROOT, "data", "index", "tskx", "tskx.sizes.json")
BUNDLE_CACHE = os.path.join(ROOT, "data", "cache", "tskx", "bundle")
LIBRARY = os.path.join(ROOT, "data", "library")

# 能导出的角色 -> 导出方式(其余角色是 Unity 内部对象,不落地)。
EXPORTABLE = {"texture", "atlas", "skel", "audio", "text"}


def no_proxy_opener():
    """返回直连(不使用系统代理)的 opener。"""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def declared_size(raw):
    """读 UnityFS 头里声明的文件总长(UnityFS 是大端)。"""
    if len(raw) < 16 or raw[:8] != MAGIC:
        return None
    o = 8 + 4                                   # 跳过签名与 version
    for _ in range(2):                          # unityVersion / unityRevision
        end = raw.find(b"\x00", o)
        if end < 0:
            return None
        o = end + 1
    if o + 8 > len(raw):
        return None
    return struct.unpack_from(">q", raw, o)[0]


def bundle_file(bundle_hash):
    """索引里的 bundle 名已带 '.bundle';统一成裸哈希,便于拼 URL 与缓存名。"""
    return bundle_hash[:-len(".bundle")] if bundle_hash.endswith(".bundle") else bundle_hash


def fetch_bundle(bundle_hash, timeout=300):
    """下载 bundle(命中缓存直接读),返回原始字节。"""
    name = bundle_file(bundle_hash)
    path = os.path.join(BUNDLE_CACHE, name + ".bundle")
    if os.path.exists(path) and os.path.getsize(path) > 0:
        with open(path, "rb") as f:
            return f.read()
    url = CDN + name + ".bundle"
    opener = no_proxy_opener()
    try:
        with opener.open(urllib.request.Request(url), timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        raise RuntimeError("HTTP %s: %s" % (exc.code, url)) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError("网络失败: %s (%s)" % (url, exc.reason)) from exc
    os.makedirs(BUNDLE_CACHE, exist_ok=True)
    with open(path, "wb") as f:
        f.write(raw)
    return raw


def check_bundle(raw, bundle_hash):
    """下载校验:魔数 + 头部声明长度 == 实际字节数。返回 (ok, 说明)。"""
    if raw[:8] != MAGIC:
        return False, "魔数不是 UnityFS(%r)" % raw[:8]
    size = declared_size(raw)
    if size is None:
        return False, "头部读不出声明长度"
    if size != len(raw):
        return False, "声明长度 %d != 实际 %d(包被截断?)" % (size, len(raw))
    return True, "ok"


def crc32_of(path):
    """算文件的 CRC32 与字节数。"""
    crc, size = 0, 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            crc = zlib.crc32(chunk, crc)
            size += len(chunk)
    return size, crc & 0xFFFFFFFF


def text_bytes(asset):
    """TextAsset -> bytes(文本与二进制都要原样落地)。"""
    body = getattr(asset, "m_Script", None)
    if body is None:
        body = getattr(asset, "script", None)
    if isinstance(body, str):
        return body.encode("utf-8", errors="surrogateescape")
    return body or b""


def looks_text(data):
    """内容是不是可读文本(用来区分 spine 的 atlas 与 skel)。"""
    try:
        data.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def library_rel(key, section):
    """资源键 -> 库内相对路径。

    镜像游戏自身的目录结构(`Assets/AssetBundles/<段>/<其余>` 或
    `Assets/<段>/<其余>`)。**不能用「段 + 组 + 文件名」**:同一资源的高清/低清
    版本文件名相同,会互相覆盖(实测踩过)。
    """
    parts = key.split("/")
    rest = parts[3:] if len(parts) > 2 and parts[1] == "AssetBundles" else parts[2:]
    return "/".join([section] + rest)


def export_bundle(bundle_hash, entries, manifest):
    """下载并解包一个 bundle,导出其中被索引声明的资源。

    返回 (导出条数, 跳过条数)。
    """
    import UnityPy

    raw = fetch_bundle(bundle_hash)
    ok, why = check_bundle(raw, bundle_hash)
    if not ok:
        raise RuntimeError("bundle %s 校验失败:%s" % (bundle_hash, why))

    env = UnityPy.load(raw)
    textures, texts, clips = {}, [], {}
    for obj in env.objects:
        kind = obj.type.name
        if kind not in ("Texture2D", "TextAsset", "AudioClip"):
            continue
        try:
            asset = obj.read()
        except Exception:                          # noqa: BLE001 - 个别对象读不了就跳过
            continue
        name = getattr(asset, "m_Name", "") or ""
        if kind == "Texture2D":
            textures[name] = asset
        elif kind == "AudioClip":
            clips[name] = asset
        else:
            texts.append((name, asset))

    done = skipped = 0
    for entry in entries:
        role, key = entry["role"], entry["key"]
        if role not in EXPORTABLE:
            skipped += 1
            continue
        filename = key.rsplit("/", 1)[-1]
        stem = filename.split(".")[0]
        rel = library_rel(key, entry["section"])
        out_dir = os.path.join(LIBRARY, os.path.dirname(rel))
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, filename)
        try:
            if role == "texture":
                asset = textures.get(stem)
                if asset is None:
                    skipped += 1
                    continue
                asset.image.save(out_path)
            elif role == "audio":
                asset = clips.get(stem)
                if asset is None:
                    skipped += 1
                    continue
                samples = asset.samples or {}
                if not samples:
                    skipped += 1
                    continue
                out_path = os.path.join(out_dir, next(iter(samples)))
                with open(out_path, "wb") as f:
                    f.write(next(iter(samples.values())))
            else:                                   # atlas / skel / text
                want_binary = role == "skel"
                asset = None
                for name, cand in texts:
                    body = text_bytes(cand)
                    if not body or looks_text(body) == want_binary:
                        continue
                    if name == stem or name.startswith(stem):
                        asset = cand
                        break
                if asset is None:
                    skipped += 1
                    continue
                with open(out_path, "wb") as f:
                    f.write(text_bytes(asset))
        except Exception as exc:                    # noqa: BLE001 - 导出失败要报出来
            print("   ! 导出失败 %s:%s" % (key, exc))
            skipped += 1
            continue
        size, crc = crc32_of(out_path)
        manifest[key] = {"file": os.path.relpath(out_path, ROOT).replace("\\", "/"),
                         "size": size, "crc": crc, "bundle": bundle_hash}
        done += 1
    return done, skipped


def load_index():
    """读索引(54 MB,一次读入)。"""
    with open(INDEX, encoding="utf-8") as f:
        return json.load(f)


def load_manifest():
    """读已导出清单;没有就返回空结构。"""
    if os.path.exists(ASSETS):
        with open(ASSETS, encoding="utf-8") as f:
            return json.load(f)
    return {"schema": 1, "game": "tskx", "assets": {}}


def save_manifest(manifest):
    """写回已导出清单。"""
    os.makedirs(os.path.dirname(ASSETS), exist_ok=True)
    with open(ASSETS, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def pick_entries(index, groups=None, section=None, limit=None):
    """按组名或段挑条目,返回 {bundle: [entry, ...]}。"""
    chosen = []
    if groups:
        wanted = set(groups)
        chosen = [e for e in index["entries"] if e["group"] in wanted]
    elif section:
        chosen = [e for e in index["entries"] if e["section"] == section]
        if limit:
            # 取样只挑"真能导出东西"的组:段里靠前的组可能只有 prefab / material
            # 这类不可落地角色,直接拿前 N 组会挑到空样本(实测 quest 前 3 组全空)。
            usable, keep = [], set()
            for e in chosen:
                if e["role"] not in EXPORTABLE:
                    continue
                if e["group"] not in keep:
                    keep.add(e["group"])
                    usable.append(e["group"])
                if len(usable) >= limit:
                    break
            chosen = [e for e in chosen if e["group"] in keep]
    by_bundle = collections.defaultdict(list)
    for e in chosen:
        by_bundle[e["bundle"]].append(e)
    return chosen, by_bundle


def cmd_fetch(index, groups, section, limit):
    """取包 + 解包 + 记录。"""
    chosen, by_bundle = pick_entries(index, groups, section, limit)
    if not chosen:
        if groups:
            print("没挑到条目:组名不在索引里?%s" % " ".join(groups))
        elif section:
            known = {e["section"] for e in index["entries"]}
            if section not in known:
                print("没挑到条目:段名 %r 不在索引里" % section)
            else:
                print("没挑到条目:%s 段没有可导出的资源(只有 prefab / shader 之类)" % section)
        return 1
    print("挑中 %d 条 / %d 个 bundle" % (len(chosen), len(by_bundle)))
    manifest = load_manifest()
    total_done = total_skip = 0
    for i, (bundle, entries) in enumerate(sorted(by_bundle.items()), 1):
        try:
            done, skip = export_bundle(bundle, entries, manifest["assets"])
        except RuntimeError as exc:
            print(" [%d/%d] %s: %s" % (i, len(by_bundle), bundle, exc))
            continue
        total_done += done
        total_skip += skip
        print(" [%d/%d] %s -> 导出 %d 跳过 %d" % (i, len(by_bundle), bundle, done, skip))
    save_manifest(manifest)
    print("\n合计:导出 %d 个文件 / 跳过 %d;清单 %s(共 %d 项)"
          % (total_done, total_skip, ASSETS, len(manifest["assets"])))
    return 0


def cmd_sizes(index, limit):
    """HEAD 全量 bundle 取体积(可续跑),写 tskx.sizes.json。"""
    bundles = sorted({e["bundle"] for e in index["entries"]})
    known = {}
    if os.path.exists(SIZES):
        with open(SIZES, encoding="utf-8") as f:
            known = json.load(f).get("sizes", {})
    todo = [b for b in bundles if b not in known]
    if limit:
        todo = todo[:limit]
    print("bundle 共 %d 个;已有体积 %d 个;本次查 %d 个" % (len(bundles), len(known), len(todo)))
    opener = no_proxy_opener()
    for i, bundle in enumerate(todo, 1):
        try:
            req = urllib.request.Request(CDN + bundle, method="HEAD")
            with opener.open(req, timeout=60) as resp:
                known[bundle] = int(resp.headers.get("Content-Length") or 0)
        except Exception as exc:                    # noqa: BLE001 - 逐个报错不中断
            print("   ! %s: %s" % (bundle, exc))
        if i % 50 == 0 or i == len(todo):
            print("   进度 %d/%d" % (i, len(todo)))
    os.makedirs(os.path.dirname(SIZES), exist_ok=True)
    with open(SIZES, "w", encoding="utf-8") as f:
        json.dump({"schema": 1, "game": "tskx", "sizes": known}, f,
                  ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    total = sum(known.values())
    print("已记 %d 个 bundle,合计 %.2f GB -> %s" % (len(known), total / 1073741824, SIZES))
    return 0


def cmd_verify():
    """核对已导出文件:文件在、size 与 CRC32 对得上才算已下载。"""
    manifest = load_manifest()
    assets = manifest["assets"]
    if not assets:
        print("清单为空,先跑一次取包")
        return 1
    bad = 0
    for key, rec in sorted(assets.items()):
        path = os.path.join(ROOT, rec["file"])
        if not os.path.exists(path):
            print("x 缺文件 %s" % rec["file"])
            bad += 1
            continue
        size, crc = crc32_of(path)
        if size != rec["size"] or crc != rec["crc"]:
            print("x 内容不符 %s(size %d/%d crc %d/%d)"
                  % (rec["file"], size, rec["size"], crc, rec["crc"]))
            bad += 1
    print("核对 %d 项:%d 通过,%d 失败" % (len(assets), len(assets) - bad, bad))
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="TSKX 取包 + 解包出图")
    ap.add_argument("--group", nargs="*", help="按组名取(可多个)")
    ap.add_argument("--section", help="按段取")
    ap.add_argument("--limit", type=int, help="配合 --section 限制组数,或限制 --sizes 个数")
    ap.add_argument("--sizes", action="store_true", help="HEAD 取 bundle 体积")
    ap.add_argument("--verify", action="store_true", help="核对已导出文件")
    args = ap.parse_args(argv)

    if args.verify:
        return cmd_verify()
    index = load_index()
    if args.sizes:
        return cmd_sizes(index, args.limit)
    if not args.group and not args.section:
        ap.error("要 --group / --section / --sizes / --verify 之一")
    return cmd_fetch(index, args.group, args.section, args.limit)


if __name__ == "__main__":
    sys.exit(main())
