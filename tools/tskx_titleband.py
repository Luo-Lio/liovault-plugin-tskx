"""把客户端里的剧情标题卡(TitleBand 预制件)导出成可渲染的派生规格。

为什么单独一个工具:标题卡不在 ``resources.assets`` 的 Adv 界面里,而是官方 CDN 上的
``Assets/AssetBundles/Adventure/Prefab/TitleBand/TitleBand.prefab``。剧本每集开头用
``Sprite Title ... <第Ｎ話>,<副标题>,<B|P>`` 这一行给出文案,原版据此显示章节标题卡。

产物落在稳定的派生区 ``derived/<game>/titleband/``(不是不可变代际):标题卡只是
播放层的一层覆盖物,规格与图集都是可重算的派生数据,不值得为它复制整个代际。

用法::

    python tools/tskx_titleband.py --library-root data/library-root
    python tools/tskx_titleband.py --library-root data/library-root --bundle <本地包路径>

退出码:0 成功;1 找不到预制件包(未采集);2 校验失败。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import MAIN_ROOT as _MAIN_ROOT  # noqa: E402,F401

from games.tskx.nativeui import (  # noqa: E402
    CANVAS, _build_node, _safe_name, _sprite_border, _sprite_png, _sprite_size,
    quat_mirror_x,
)

#: 预制件所在包的键(官方索引里的 bundle 名)。
BUNDLE_NAME = "96b524f0b8ba3640f23594f115dd17df.bundle"

#: 预制件根节点名。
ROOT_NAME = "TitleBand"

#: 两种配色变体:剧本第三列写 ``P`` 用粉色套,其余用蓝色套。
VARIANTS = ("B", "P")

#: 上/下两行文本的节点名(按变体)。
LABEL_NODES = {"B": "title_font_B", "P": "title_font_P"}
TITLE_NODES = {"B": "title_font_2", "P": "title_font_2_P"}

#: 字体磅值取自预制件的 TextMeshPro 组件。
LABEL_SIZE = 40.0
TITLE_SIZE = 44.0

#: 文本颜色取自预制件(m_Color),按变体区分蓝/粉。
LABEL_COLORS = {"B": "#385483", "P": "#a23455"}


def parse_title(text: str) -> dict[str, str] | None:
    """把剧本 Title 行的文案拆成标题、副标题与配色变体。

    Args:
        text: ``Sprite`` 指令 Text 列的原始值,形如 ``第１話,フィオナ会長の弱点？,P``。

    Returns:
        dict | None: ``{label, title, variant}``;整行空白时返回 ``None``(不画标题卡)。

    复杂度:
        时间/空间 O(文案长度)。
    """
    raw = (text or "").strip()
    if not raw:
        return None
    parts = [item.strip() for item in raw.split(",")]
    label = parts[0] if parts else ""
    title = parts[1] if len(parts) > 1 else ""
    variant = parts[2].upper() if len(parts) > 2 else "B"
    if variant not in VARIANTS:
        variant = "B"
    # 集数标签是主行;缺了它就不是标题卡(现有标题卡都带标签)。
    if not label:
        return None
    return {"label": label, "title": title, "variant": variant}


def extract(bundle: Path) -> dict[str, Any]:
    """从预制件包里导出标题卡规格与图集。

    Args:
        bundle: 已下载的 ``TitleBand`` 资源包。

    Returns:
        dict: ``{document, assets}``;document 形如原生 UI 规格,assets 为
        ``(文件名, PNG 字节, 角色)`` 列表。

    Raises:
        ImportError: 环境里没有 UnityPy。
        ValueError: 包里没有标题卡预制件(不静默产出空规格)。

    复杂度:
        时间 O(包内对象数 + 图集像素),空间 O(节点数 + 图集字节)。
    """
    import UnityPy

    env = UnityPy.load(str(bundle))
    objects = {obj.path_id: obj for obj in env.objects}
    game_objects: dict[int, dict[str, Any]] = {}
    rects: dict[int, dict[str, Any]] = {}
    sprite_ids: dict[int, Any] = {}
    plain_transforms: list[int] = []
    for pid, obj in objects.items():
        kind = obj.type.name
        if kind == "Sprite":
            sprite_ids[pid] = obj
        elif kind == "GameObject":
            data = obj.read()
            game_objects[pid] = {
                "name": data.m_Name,
                "active": bool(data.m_IsActive),
                "comps": [pair.component.m_PathID for pair in data.m_Component if pair.component],
            }
        elif kind in ("RectTransform", "Transform"):
            data = obj.read()
            is_rect = kind == "RectTransform"
            if not is_rect:
                plain_transforms.append(pid)
            rects[pid] = {
                "go": data.m_GameObject.m_PathID,
                "father": data.m_Father.m_PathID if data.m_Father else 0,
                "children": [child.m_PathID for child in data.m_Children],
                "pos": (
                    float(data.m_AnchoredPosition.x if is_rect else data.m_LocalPosition.x),
                    float(data.m_AnchoredPosition.y if is_rect else data.m_LocalPosition.y),
                ),
                "size": (float(data.m_SizeDelta.x), float(data.m_SizeDelta.y)) if is_rect else (0.0, 0.0),
                # 纯 Transform 没有锚点:Unity 里它的原点落在父 RectTransform 的枢轴上。
                # 原来按 (0,0) 当左锚点处理,标题文字会被整体推到左边半屏之外。
                "amin": (float(data.m_AnchorMin.x), float(data.m_AnchorMin.y)) if is_rect else (0.5, 0.5),
                "amax": (float(data.m_AnchorMax.x), float(data.m_AnchorMax.y)) if is_rect else (0.5, 0.5),
                "pivot": (float(data.m_Pivot.x), float(data.m_Pivot.y)) if is_rect else (0.5, 0.5),
                "scale": (float(data.m_LocalScale.x), float(data.m_LocalScale.y), float(data.m_LocalScale.z)),
                # 标题卡右半是同一张半图绕 Y 轴转 180° 摆出来的,漏掉就会左右各留一道边框。
                "mirror": quat_mirror_x(data.m_LocalRotation),
            }
    # 第二遍:纯 Transform 的锚点跟随父 RectTransform 的枢轴(父若不是 RectTransform 就用中心)。
    for pid in plain_transforms:
        pivot = rects.get(rects[pid]["father"], {}).get("pivot", (0.5, 0.5))
        rects[pid]["amin"] = (float(pivot[0]), float(pivot[1]))
        rects[pid]["amax"] = (float(pivot[0]), float(pivot[1]))
    roots = [pid for pid, rect in rects.items() if rect["father"] not in rects]
    target = next(
        (pid for pid in roots if game_objects.get(rects[pid]["go"], {}).get("name") == ROOT_NAME),
        None,
    )
    if target is None:
        raise ValueError(f"包内没有 {ROOT_NAME} 预制件: {bundle}")

    used: dict[int, str] = {}
    root = _build_node(
        target, rects, game_objects, objects, sprite_ids, used,
        (float(CANVAS["width"]), float(CANVAS["height"])), True,
    )
    sprites: dict[str, dict[str, Any]] = {}
    assets: list[tuple[str, bytes, str]] = []
    for sprite_id, name in sorted(used.items(), key=lambda item: item[1]):
        sprite = sprite_ids[sprite_id]
        png = _sprite_png(sprite)
        if png is None:
            continue
        file_name = _safe_name(name)
        if name in sprites:
            continue
        width, height = _sprite_size(sprite)
        # 规格里按**精灵名**索引:节点记的是 sprite 名,文件名只在取图时用。
        sprites[name] = {
            "file": file_name,
            "border": _sprite_border(sprite),
            "width": width,
            "height": height,
        }
        assets.append((file_name, png, "texture"))
    document = {
        "schema": 1,
        "id": "tskx-title-band",
        "version": 1,
        "game": "tskx",
        "canvas": dict(CANVAS),
        "source": f"{bundle.name}:{ROOT_NAME}.prefab",
        "texts": {
            "label": LABEL_NODES,
            "title": TITLE_NODES,
            "labelSize": LABEL_SIZE,
            "titleSize": TITLE_SIZE,
            "colors": LABEL_COLORS,
        },
        "sprites": sprites,
        "root": root,
    }
    return {"document": document, "assets": assets}


def write(document: dict[str, Any], assets: list[tuple[str, bytes, str]], out_dir: Path) -> int:
    """把规格与图集写进派生目录。

    Args:
        document: 规格文档。
        assets: ``(文件名, PNG 字节, 角色)``。
        out_dir: 输出目录(``derived/<game>/titleband``)。

    Returns:
        int: 写出的文件数。

    复杂度:
        时间 O(总字节数),空间 O(单文件字节数)。
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, payload, _role in assets:
        (out_dir / name).write_bytes(payload)
    (out_dir / "spec.json").write_text(
        json.dumps(document, ensure_ascii=False, indent=1) + "\n", encoding="utf-8",
    )
    return len(assets) + 1


def main(argv: list[str] | None = None) -> int:
    """命令行入口。

    Args:
        argv: 参数列表;``None`` 时取 ``sys.argv[1:]``。

    Returns:
        int: 0 成功、1 找不到包、2 校验失败。

    复杂度:
        时间 O(包内对象数 + 图集像素)。
    """
    parser = argparse.ArgumentParser(description="导出 TSKX 剧情标题卡规格")
    parser.add_argument("--library-root", default="data/library-root", help="库根目录")
    parser.add_argument("--game", default="tskx", help="游戏 id")
    parser.add_argument("--bundle", default="", help="预制件包路径(默认取缓存目录)")
    args = parser.parse_args(argv)

    root = Path(args.library_root)
    bundle = Path(args.bundle) if args.bundle else root.parent / "cache" / args.game / "bundle" / BUNDLE_NAME
    if not bundle.is_file():
        print(f"找不到标题卡资源包: {bundle}", file=sys.stderr)
        return 1
    try:
        result = extract(bundle)
    except (ImportError, ValueError) as error:
        print(f"导出失败: {error}", file=sys.stderr)
        return 2
    document = result["document"]
    if not document["sprites"]:
        print("标题卡没有任何贴图,拒绝写出空规格", file=sys.stderr)
        return 2
    out_dir = root / "derived" / args.game / "titleband"
    count = write(document, result["assets"], out_dir)
    print(f"已写出 {count} 个文件到 {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
