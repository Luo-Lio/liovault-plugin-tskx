"""TSKX 原生 UI 导出:把客户端里的 Adv 消息窗读成可渲染的规格。

数据来源是客户端的 ``twinkle_starknightsX_Data/resources.assets``(Unity 序列化文件,
带数千个 RectTransform 与数百个 Sprite)。本模块只读,不写游戏目录。

输出的规格由两部分组成:

- ``document``:纯数据(画布尺寸、节点树、每个节点的父局部矩形与枢轴、精灵名与九宫格
  边界)。字段按"父节点局部坐标、左下原点"记录,与 UGUI 的 RectTransform 同义,
  渲染层不需要再做坐标翻转。
- ``assets``:规格引用到的图集 PNG 字节,由调用方落进库的 ``native-ui/<name>/``。

客户端里 MonoBehaviour 的类型树被裁掉了(IL2CPP 发布构建),所以组件识别走两条路:
优先按 ``m_Script`` 解析到 MonoScript 类名,失败则在组件原始字节里找指向 Sprite 的
PPtr。后者只用于取证,不猜语义。
"""

from __future__ import annotations

import io
import struct
from pathlib import Path
from typing import Any

#: 规格名,同时作为库内 ``native-ui/<name>.json`` 的目录名。
SPEC_NAME = "tskx"

#: Canvas 逻辑尺寸。序列化里 UI 根 RectTransform 是 0×0 且 scale 0,真实尺寸由 Canvas 决定。
#: 取 1280×720 的取证依据:① 库内背景的原始尺寸基本都是 1280×720;② ``message_bg`` 精灵
#: 为 1280×254,节点按横向拉伸铺满,只有画布宽 1280 时才是 1:1 像素映射;③ 同一套素材的
#: 同类作品把剧情画布定为 1280×720。早期写死 1920×960 是笔误,会让消息窗只占 29% 高度。
CANVAS = {"width": 1280, "height": 720}

#: 客户端序列化文件相对游戏根的位置。
DATA_SUBPATH = Path("twinkle_starknightsX_Data")

#: 规格根节点名。它下面的子树才是整套 Adv 界面。
ROOT_NAME = "UI"

#: 判断两个节点边缘"严丝合缝"的容差(画布单位)。浮点坐标来自整流后的预制件尺寸,
#: 同一个接缝两边的计算值可能差一点点,不设容差就漏判。
JOIN_EPSILON = 0.01

#: 镜像半图与左邻共用接缝时向内叠的宽度(画布单位)。半个单位足以盖住分数缩放下的
#: 亚像素缝,又不会让接缝处的镜像内容明显错位。
JOIN_OVERLAP = 0.5

#: 按钮节点路径到「开启态」精灵名。原版在运行时换图,序列化里只留了默认的 ``_off``,
#: 这三张开启态图单独存在 ``resources.assets`` 里,必须显式补进规格。
BUTTON_STATES = {
    "MessageWindowManager/ButtonArea/AutoButton": "btn_adv_auto_on",
    "MessageWindowManager/ButtonArea/SpeedButton": "btn_adv_speed_on",
    "MessageWindowManager/ButtonArea/MenuButton": "btn_adv_menu_close",
}

#: 不挂在 Adv 界面节点上、但播放层会用的精灵。消息窗之外的设置/语音控件要用它们,
#: 先把图导出来,避免下一轮再改一次导出器。
EXTRA_SPRITES = (
    "btn_adv_voice",
    "btn_adv_voice_on",
    "btn_adv_mute",
    "btn_adv_reset",
    "title_skipcomp",
)


def vec(value: Any) -> tuple[float, float]:
    """把 Unity 向量转成二元组。

    Args:
        value: UnityPy 的 Vector2f,或可迭代的两元素序列。

    Returns:
        tuple[float, float]: ``(x, y)``;``value`` 为 ``None`` 时返回 ``(0.0, 0.0)``。

    复杂度:
        时间/空间 O(1)。
    """
    if value is None:
        return (0.0, 0.0)
    if hasattr(value, "x"):
        return (float(value.x), float(value.y))
    return (float(value[0]), float(value[1]))


def quat_mirror_x(value: Any) -> bool:
    """判断局部旋转是否为「绕 Y 轴 180°」,也就是 UGUI 里用旋转做的水平镜像。

    Args:
        value: UnityPy 的 ``m_LocalRotation``(四元数)或四元素序列;``None`` 视为不镜像。

    Returns:
        bool: 是镜像时为 True。

    复杂度:
        时间/空间 O(1)。
    """
    if value is None:
        return False
    if hasattr(value, "w"):
        x, y, z, w = float(value.x), float(value.y), float(value.z), float(value.w)
    else:
        x, y, z, w = (float(value[0]), float(value[1]), float(value[2]), float(value[3]))
    # (0, ±1, 0, 0) 才是严格的绕 Y 轴 180°;带 x/z 分量的组合旋转不当作纯镜像,免得画错。
    return abs(y) > 0.5 and abs(x) < 0.5 and abs(z) < 0.5 and abs(w) < 0.5


def layout_rect(
    pos: tuple[float, float],
    size: tuple[float, float],
    anchor_min: tuple[float, float],
    anchor_max: tuple[float, float],
    pivot: tuple[float, float],
    parent: tuple[float, float],
) -> tuple[float, float, float, float]:
    """按 UGUI 规则算出节点在父节点局部坐标系里的矩形(左下原点)。

    宽度取"锚点跨距 × 父宽 + sizeDelta",位置取"锚点参考点 + anchoredPosition − 枢轴 × 尺寸"。

    Args:
        pos: ``m_AnchoredPosition``。
        size: ``m_SizeDelta``。
        anchor_min: 左下锚点(0..1)。
        anchor_max: 右上锚点(0..1)。
        pivot: 枢轴(0..1)。
        parent: 父节点尺寸 ``(宽, 高)``。

    Returns:
        tuple[float, float, float, float]: ``(左, 下, 宽, 高)``,单位与父节点一致。

    复杂度:
        时间/空间 O(1)。

    Example:
        >>> layout_rect((0, 0), (0, 283), (0, 0.5), (1, 0.5), (0.5, 0.5), (1920, 960))
        (0.0, 338.5, 1920.0, 283.0)
    """
    span_x = parent[0] * (anchor_max[0] - anchor_min[0])
    span_y = parent[1] * (anchor_max[1] - anchor_min[1])
    width = span_x + size[0]
    height = span_y + size[1]
    ref_x = parent[0] * anchor_min[0] + span_x * pivot[0]
    ref_y = parent[1] * anchor_min[1] + span_y * pivot[1]
    left = ref_x + pos[0] - pivot[0] * width
    bottom = ref_y + pos[1] - pivot[1] * height
    return (round(left, 2), round(bottom, 2), round(width, 2), round(height, 2))


def build_document(root: dict[str, Any], sprites: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """组装最终规格文档。

    Args:
        root: 已算好局部矩形的节点树(见 :func:`extract`)。
        sprites: 精灵名到 ``{file, border}`` 的映射。

    Returns:
        dict: ``{schema, game, canvas, source, sprites, root}``,可直接 JSON 落盘。

    复杂度:
        时间/空间 O(节点数)。
    """
    return {
        "schema": 1,
        "id": "tskx-native-ui",
        "version": 1,
        "game": SPEC_NAME,
        "canvas": dict(CANVAS),
        "source": "resources.assets",
        # 预置体里这些分组在运行时才 SetActive;静态渲染需要它们默认可见,否则舞台是空的。
        "defaults": {"forceActive": ["MessageWindowManager", "MessageWindow", "ButtonArea"]},
        "sprites": sprites,
        "root": root,
    }


def extract(game_root: str | Path) -> dict[str, Any] | None:
    """从客户端安装目录导出原生 UI 规格与图集。

    Args:
        game_root: 游戏根目录(含 ``twinkle_starknightsX_Data``)。

    Returns:
        dict | None: ``{name, document, assets}``;目录或资源文件不存在时返回 ``None``,
        由调用方决定是"跳过"还是报错。

    Raises:
        ImportError: 环境里没有 UnityPy(采集侧依赖,观看侧不需要)。

    复杂度:
        时间 O(序列化文件对象数),空间 O(节点数 + 图集字节数)。
    """
    import UnityPy  # 采集侧才需要,放在函数内避免观看层依赖

    data_dir = Path(game_root) / DATA_SUBPATH
    assets_file = data_dir / "resources.assets"
    if not assets_file.is_file():
        return None
    env = UnityPy.load(str(data_dir))
    serialized = next((f for k, f in env.files.items() if str(k).endswith("resources.assets")), None)
    if serialized is None:
        return None

    objects = serialized.objects
    sprite_ids = {pid: obj for pid, obj in objects.items() if obj.type.name == "Sprite"}
    game_objects: dict[int, dict[str, Any]] = {}
    rects: dict[int, dict[str, Any]] = {}
    for pid, obj in objects.items():
        if obj.type.name == "GameObject":
            data = obj.read()
            game_objects[pid] = {
                "name": data.m_Name,
                "active": bool(data.m_IsActive),
                "comps": [pair.component.m_PathID for pair in data.m_Component if pair.component],
            }
        elif obj.type.name == "RectTransform":
            data = obj.read()
            rects[pid] = {
                "go": data.m_GameObject.m_PathID,
                "father": data.m_Father.m_PathID if data.m_Father else 0,
                "children": [child.m_PathID for child in data.m_Children],
                "pos": vec(data.m_AnchoredPosition),
                "size": vec(data.m_SizeDelta),
                "amin": vec(data.m_AnchorMin),
                "amax": vec(data.m_AnchorMax),
                "pivot": vec(data.m_Pivot),
                "scale": vec(data.m_LocalScale),
                # 原版用「绕 Y 轴转 180°」做水平镜像(标题卡右半就是),不记下来会原样重贴一遍。
                "mirror": quat_mirror_x(data.m_LocalRotation),
            }

    roots = [pid for pid, rect in rects.items() if rect["father"] not in rects]
    target = next(
        (
            pid
            for pid in roots
            if game_objects.get(rects[pid]["go"], {}).get("name") == ROOT_NAME
            and _contains(pid, "MessageWindow", rects, game_objects)
        ),
        None,
    )
    if target is None:
        return None

    used: dict[int, str] = {}
    root_node = _build_node(target, rects, game_objects, objects, sprite_ids, used, CANVAS_TUPLE, True)
    sprite_index = _sprite_by_name(sprite_ids)
    _apply_button_states(root_node, sprite_index, used)
    _add_extra_sprites(sprite_index, used)

    assets: list[tuple[str, bytes, str]] = []
    sprites: dict[str, dict[str, Any]] = {}
    for sprite_id, name in used.items():
        png = _sprite_png(objects[sprite_id])
        if png is None:
            continue
        file_name = _safe_name(name)
        assets.append((file_name, png, "texture"))
        width, height = _sprite_size(objects[sprite_id])
        sprites[name] = {
            "file": file_name,
            "border": _sprite_border(objects[sprite_id]),
            "width": width,
            "height": height,
        }
    return {"name": SPEC_NAME, "document": build_document(root_node, sprites), "assets": assets}


CANVAS_TUPLE = (float(CANVAS["width"]), float(CANVAS["height"]))


def _sprite_by_name(sprite_ids: dict[int, Any]) -> dict[str, tuple[int, Any]]:
    """建立「精灵名 → (路径 ID, 精灵对象)」索引。

    序列化文件里的 Image 组件只给出 PPtr,规格要按名字引用精灵;导出器必须先把
    文件里所有 Sprite 读一遍,才能把「开启态」这类没有被节点直接引用的图补进来。

    Args:
        sprite_ids: Sprite 路径 ID 到对象的映射。

    Returns:
        dict[str, tuple[int, Any]]: 同名精灵只保留第一个,避免后出现的副本覆盖主图。

    复杂度:
        时间 O(精灵数),空间 O(精灵数)。
    """
    index: dict[str, tuple[int, Any]] = {}
    for path_id, obj in sprite_ids.items():
        try:
            name = obj.read().m_Name
        except Exception:  # noqa: BLE001 - 单张坏图不阻断整次导出
            continue
        index.setdefault(name, (path_id, obj))
    return index


def _find_node(node: dict[str, Any], path: str) -> dict[str, Any] | None:
    """按 ``A/B/C`` 路径在节点树里找节点。

    Args:
        node: 当前节点。
        path: 以规格根名为起点的路径;根名本身可省略。

    Returns:
        dict | None: 命中的节点;不存在时返回 ``None``。

    复杂度:
        时间 O(节点数),空间 O(递归深度)。
    """
    wanted = path.split("/")
    current = node
    for name in wanted:
        if current.get("name") != name:
            found = next(
                (child for child in current.get("children", []) if child.get("name") == name),
                None,
            )
            if found is None:
                return None
            current = found
    return current


def _apply_button_states(root: dict[str, Any], index: dict[str, tuple[int, Any]],
                         used: dict[int, str]) -> None:
    """给 AUTO / SPEED / MENU 三个按钮补 ``states``,并登记开启态精灵。

    ``states`` 是规格里的可选字段:``{off, on}`` 两个精灵名。前端据此预生成两层图,
    点击时只切显隐,不再改 ``background-image``,也不会把九宫格样式丢掉。

    Args:
        root: 规格根节点。
        index: 「精灵名 → (路径 ID, 对象)」索引。
        used: 输出参数,累加用到的精灵。

    Returns:
        None

    复杂度:
        时间 O(节点数),空间 O(1)。
    """
    for path, on_name in BUTTON_STATES.items():
        node = _find_node(root, path)
        off_name = node.get("sprite") if node else None
        hit = index.get(on_name)
        if not node or not off_name or hit is None:
            continue
        node["states"] = {"off": off_name, "on": on_name}
        used[hit[0]] = on_name


def _add_extra_sprites(index: dict[str, tuple[int, Any]], used: dict[int, str]) -> None:
    """把播放层要用、但没有被节点引用的精灵补进导出集合。

    Args:
        index: 「精灵名 → (路径 ID, 对象)」索引。
        used: 输出参数,累加用到的精灵。

    Returns:
        None

    复杂度:
        时间 O(附加精灵数),空间 O(1)。
    """
    for name in EXTRA_SPRITES:
        hit = index.get(name)
        if hit is not None:
            used[hit[0]] = name


def _contains(pid: int, needle: str, rects: dict[int, dict[str, Any]],
              game_objects: dict[int, dict[str, Any]], depth: int = 0) -> bool:
    """判断子树里是否出现指定名字的节点。

    Args:
        pid: 子树根的 RectTransform 标识。
        needle: 要找的名字片段(不区分大小写)。
        rects: RectTransform 表。
        game_objects: GameObject 表。
        depth: 递归深度,超过 16 层即放弃,避免坏数据造成死循环。

    Returns:
        bool: 命中为 ``True``。

    复杂度:
        时间 O(子树节点数),空间 O(递归深度)。
    """
    name = game_objects.get(rects[pid]["go"], {}).get("name", "")
    if needle.lower() in name.lower():
        return True
    if depth > 16:
        return False
    return any(
        _contains(child, needle, rects, game_objects, depth + 1)
        for child in rects[pid]["children"]
        if child in rects
    )


def _sprite_of(comps: list[int], objects: dict[int, Any], sprite_ids: dict[int, Any]) -> tuple[int, str] | None:
    """在组件的原始字节里找指向 Sprite 的 PPtr。

    序列化文件没有 MonoBehaviour 类型树,``m_Sprite`` 的偏移无法按字段名定位;
    这里按"``m_FileID=0`` 且 ``m_PathID`` 命中某张 Sprite"的 12 字节对齐扫描取证。
    只在 4 字节边界上扫,避免把浮点数误读成路径 ID 的概率被放大。

    Args:
        comps: 该 GameObject 的组件路径 ID 列表。
        objects: 当前序列化文件的对象表。
        sprite_ids: Sprite 路径 ID 到对象的映射。

    Returns:
        tuple[int, str] | None: ``(路径 ID, 精灵名)``;没有命中返回 ``None``。

    复杂度:
        时间 O(组件数 × 组件字节数),空间 O(1)。
    """
    for comp in comps:
        obj = objects.get(comp)
        if obj is None or obj.type.name != "MonoBehaviour":
            continue
        try:
            raw = obj.get_raw_data()
        except Exception:  # noqa: BLE001 - 单个坏对象不阻断整次导出
            continue
        for offset in range(16, len(raw) - 12, 4):
            file_id, path_id = struct.unpack_from("<iq", raw, offset)
            if file_id == 0 and path_id in sprite_ids:
                try:
                    return path_id, sprite_ids[path_id].read().m_Name
                except Exception:  # noqa: BLE001 - 同上
                    return path_id, ""
    return None


def _build_node(pid: int, rects: dict[int, dict[str, Any]], game_objects: dict[int, dict[str, Any]],
                objects: dict[int, Any], sprite_ids: dict[int, Any], used: dict[int, str],
                parent: tuple[float, float], is_root: bool = False) -> dict[str, Any]:
    """递归构造节点(父局部坐标、左下原点)。

    Args:
        pid: 当前 RectTransform 标识。
        rects: RectTransform 表。
        game_objects: GameObject 表。
        objects: 对象表。
        sprite_ids: Sprite 路径 ID 映射。
        used: 输出参数,累加"用到的精灵"。
        parent: 父节点尺寸。
        is_root: 是否为画布根节点。

    Returns:
        dict: 节点;含 ``x/y/w/h/pivot/scale/children``,有图时带 ``sprite``;
        镜像且与左邻共用接缝时带 ``mirrorX`` / ``overlapLeft``。

    复杂度:
        时间 O(子树节点数),空间同阶。
    """
    rect = rects[pid]
    go = game_objects.get(rect["go"], {"name": "?", "active": True, "comps": []})
    left, bottom, width, height = layout_rect(
        rect["pos"], rect["size"], rect["amin"], rect["amax"], rect["pivot"], parent
    )
    if is_root:
        width, height = parent
        left = bottom = 0.0
    node: dict[str, Any] = {
        "name": go["name"],
        "active": go["active"],
        "x": left,
        "y": bottom,
        "w": width,
        "h": height,
        "pivot": [round(rect["pivot"][0], 3), round(rect["pivot"][1], 3)],
        "scale": [1.0, 1.0] if is_root else [round(rect["scale"][0], 3), round(rect["scale"][1], 3)],
        "children": [],
    }
    # 只有真镜像的节点才写这个键:规格里绝大多数节点没有它,省得每份文件都多一堆 false。
    if rect.get("mirror"):
        node["mirrorX"] = True
    hit = _sprite_of(go["comps"], objects, sprite_ids)
    if hit and hit[1]:
        used[hit[0]] = hit[1]
        node["sprite"] = hit[1]
    for child in rect["children"]:
        if child in rects:
            node["children"].append(
                _build_node(child, rects, game_objects, objects, sprite_ids, used, (width, height))
            )
    _mark_overlap_left(node["children"])
    return node


def _mark_overlap_left(children: list[dict[str, Any]]) -> None:
    """给"镜像半图紧贴左邻右边缘"的节点标上向内叠的宽度。

    标题卡由两张同源半图拼成,右半是左半绕 Y 轴转 180° 摆出来的。两块的边界严丝合缝,
    但整棵 UI 树会被 ``scale(容宽 / 画布宽)`` 缩到非整数比例,两块的边缘各自取整后
    中间会露出约一个物理像素的底色(实测 964px 宽时是 RGB 207 的灰线)。
    让镜像那块向左叠半个画布单位即可盖住:接缝两侧本来就是同一张图的镜像内容,看不出变形。

    Args:
        children: 同一父节点下、已按层级顺序排好的子节点。

    Returns:
        None: 直接修改 ``children`` 中的节点。

    复杂度:
        时间 O(子节点数),空间 O(1)。
    """
    for prev, current in zip(children, children[1:]):
        if not current.get("mirrorX"):
            continue
        # 只看"左边缘正好落在左邻右边缘上"的情况;不贴边的镜像节点不该挪位置。
        if abs(prev["x"] + prev["w"] - current["x"]) > JOIN_EPSILON:
            continue
        current["overlapLeft"] = JOIN_OVERLAP


def _sprite_png(obj: Any) -> bytes | None:
    """把 Sprite 导出为 PNG 字节(按精灵矩形裁剪)。

    Args:
        obj: UnityPy 的 Sprite 对象。

    Returns:
        bytes | None: PNG 字节;导出失败返回 ``None``(调用方跳过该图,不静默当成空白)。

    复杂度:
        时间 O(精灵像素数),空间同阶。
    """
    try:
        image = obj.read().image
    except Exception:  # noqa: BLE001 - 单张图失败不影响其余
        return None
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _sprite_border(obj: Any) -> list[float]:
    """读取精灵的九宫格边界,顺序按 CSS ``border-image-slice`` 的 ``上 右 下 左``。

    Unity 的 ``m_Border`` 是 ``Vector4(x=左, y=下, z=右, w=上)``;这里直接转成 CSS 顺序,
    避免前端再做一次换位。注意 UnityPy 的 ``Sprite`` **没有** ``border`` 属性(早期版本误写
    成 ``obj.read().border``,异常被吞后所有边距都会静默变成 0),只能读 ``m_Border``。

    Args:
        obj: UnityPy 的 Sprite 对象。

    Returns:
        list[float]: ``[上, 右, 下, 左]``(像素);读不到时返回全零。

    复杂度:
        时间/空间 O(1)。
    """
    try:
        border = obj.read().m_Border
    except Exception:  # noqa: BLE001 - 边界不是必需字段
        return [0.0, 0.0, 0.0, 0.0]
    return [
        round(float(getattr(border, side, 0.0)), 2)
        for side in ("w", "z", "y", "x")
    ]


def _sprite_size(obj: Any) -> tuple[int, int]:
    """读取精灵的原始像素尺寸。

    九宫格切片只有在"节点尺寸 != 原图尺寸"时才看得出差别;前端要知道原图多大才能判断
    该不该拉伸中段,所以尺寸跟边距一起进规格。

    Args:
        obj: UnityPy 的 Sprite 对象。

    Returns:
        tuple[int, int]: ``(宽, 高)``;读不到时返回 ``(0, 0)``。

    复杂度:
        时间/空间 O(1)。
    """
    try:
        rect = obj.read().m_Rect
    except Exception:  # noqa: BLE001 - 尺寸缺失时退化为 0,由前端按普通拉伸处理
        return (0, 0)
    return (int(round(float(rect.width))), int(round(float(rect.height))))


def _safe_name(name: str) -> str:
    """把精灵名转成安全的库内文件名。

    Args:
        name: 精灵原名。

    Returns:
        str: 仅保留字母数字与 ``._-``,其余替换为 ``_``,并补 ``.png``。

    复杂度:
        时间/空间 O(len(name))。
    """
    stem = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in name) or "sprite"
    return stem if stem.lower().endswith(".png") else f"{stem}.png"
