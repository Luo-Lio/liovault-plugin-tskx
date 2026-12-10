"""TSKX 原生 UI 导出的纯函数用例(不加载 UnityPy,不需要客户端)。"""

from games.tskx import nativeui


def test_layout_rect_matches_ugui_rule():
    # 消息窗:横向拉伸、纵向固定 283,锚点 y=0.5、枢轴 0.5 → 底边 = 480 - 141.5。
    assert nativeui.layout_rect((0.0, 0.0), (0.0, 283.0), (0.0, 0.5), (1.0, 0.5), (0.5, 0.5), (1920.0, 960.0)) == (
        0.0, 338.5, 1920.0, 283.0,
    )


def test_layout_rect_uses_pivot_and_anchored_position():
    # 右上锚点、枢轴也在右上(1,1):anchoredPosition 是枢轴相对锚点的偏移,元素向左下展开。
    assert nativeui.layout_rect((-16.0, -8.0), (100.0, 50.0), (1.0, 1.0), (1.0, 1.0), (1.0, 1.0), (800.0, 600.0)) == (
        684.0, 542.0, 100.0, 50.0,
    )


def test_layout_rect_zero_parent_keeps_size():
    # 父节点为 0×0 时(预置体里的分组),子节点只剩 sizeDelta;这不是错误布局。
    assert nativeui.layout_rect((0.0, 0.0), (72.0, 72.0), (0.5, 0.5), (0.5, 0.5), (0.5, 0.5), (0.0, 0.0)) == (
        -36.0, -36.0, 72.0, 72.0,
    )


def test_quat_mirror_x_only_accepts_180_degrees_around_y():
    # 标题卡右半用的是 (0,-1,0,0);换成 +1 也是同一个镜像(四元数双重覆盖)。
    assert nativeui.quat_mirror_x((0.0, -1.0, 0.0, 0.0)) is True
    assert nativeui.quat_mirror_x((0.0, 1.0, 0.0, 0.0)) is True
    # 没有旋转、绕 Z 转 180°(上下颠倒)、绕 Y 转 90° 都不是水平镜像。
    assert nativeui.quat_mirror_x((0.0, 0.0, 0.0, 1.0)) is False
    assert nativeui.quat_mirror_x((0.0, 0.0, 1.0, 0.0)) is False
    assert nativeui.quat_mirror_x((0.0, 0.7071068, 0.0, 0.7071068)) is False
    assert nativeui.quat_mirror_x(None) is False


def test_build_node_marks_mirrored_nodes():
    """镜像节点要写上 mirrorX;普通节点不能凭空多出这个键。"""
    objects = {}
    sprite_ids = {}
    game_objects = {
        1: {"name": "Root", "active": True, "comps": []},
        2: {"name": "frameL", "active": True, "comps": []},
        3: {"name": "frameR", "active": True, "comps": []},
    }
    base = {
        "father": 1, "children": [], "pos": (0.0, 0.0), "size": (616.0, 256.0),
        "amin": (0.5, 0.5), "amax": (0.5, 0.5), "pivot": (0.5, 0.5), "scale": (1.0, 1.0, 1.0),
    }
    rects = {
        1: {**base, "go": 1, "father": 0, "children": [2, 3], "mirror": False},
        2: {**base, "go": 2, "mirror": False},
        3: {**base, "go": 3, "mirror": True},
    }
    node = nativeui._build_node(1, rects, game_objects, objects, sprite_ids, {}, (1280.0, 720.0))
    assert "mirrorX" not in node
    assert "mirrorX" not in node["children"][0]
    assert node["children"][1]["mirrorX"] is True


def test_mark_overlap_left_only_for_mirrored_halves_sharing_a_seam():
    """只有「镜像 + 左边缘正好贴在左邻右边缘」才叠边;其它情况一律不动。"""
    node = lambda x, w, **rest: {"name": "n", "x": x, "w": w, **rest}  # noqa: E731

    halves = [node(0.0, 616.0), node(616.0, 616.0, mirrorX=True)]
    nativeui._mark_overlap_left(halves)
    assert halves[1]["overlapLeft"] == nativeui.JOIN_OVERLAP
    assert "overlapLeft" not in halves[0]

    # 中间有缝(不是同一个接缝)、镜像但左边没有邻居、有邻居但不镜像:都不该叠。
    apart = [node(0.0, 600.0), node(616.0, 616.0, mirrorX=True)]
    nativeui._mark_overlap_left(apart)
    assert "overlapLeft" not in apart[1]

    alone = [node(0.0, 616.0, mirrorX=True)]
    nativeui._mark_overlap_left(alone)
    assert "overlapLeft" not in alone[0]

    plain = [node(0.0, 616.0), node(616.0, 616.0)]
    nativeui._mark_overlap_left(plain)
    assert "overlapLeft" not in plain[1]

    # 空列表不能抛错(没有子节点的叶子很常见)。
    nativeui._mark_overlap_left([])


def test_build_node_carries_overlap_for_abutting_mirrored_pair():
    """装配层面也要真的带上 overlapLeft:左右半图各 616 宽、紧贴在一起。"""
    game_objects = {
        1: {"name": "Root", "active": True, "comps": []},
        2: {"name": "frameL", "active": True, "comps": []},
        3: {"name": "frameR", "active": True, "comps": []},
    }
    base = {
        "father": 1, "children": [], "size": (616.0, 256.0),
        "amin": (0.5, 0.5), "amax": (0.5, 0.5), "pivot": (0.5, 0.5), "scale": (1.0, 1.0, 1.0),
    }
    rects = {
        1: {**base, "go": 1, "father": 0, "children": [2, 3], "mirror": False,
            "pos": (0.0, 0.0), "size": (1232.0, 256.0)},
        2: {**base, "go": 2, "mirror": False, "pos": (-308.0, 0.0)},
        3: {**base, "go": 3, "mirror": True, "pos": (308.0, 0.0)},
    }
    node = nativeui._build_node(1, rects, game_objects, {}, {}, {}, (1280.0, 720.0))
    left, right = node["children"]
    assert (left["x"], left["w"]) == (0.0, 616.0)
    assert (right["x"], right["w"]) == (616.0, 616.0)
    assert right["mirrorX"] is True
    assert right["overlapLeft"] == nativeui.JOIN_OVERLAP
    assert "overlapLeft" not in left


def test_build_document_carries_identity_and_canvas():
    root = {"name": "UI", "active": True, "x": 0.0, "y": 0.0, "w": 1280.0, "h": 720.0,
            "pivot": [0.5, 0.5], "scale": [1.0, 1.0], "children": []}
    doc = nativeui.build_document(root, {})
    assert (doc["schema"], doc["id"], doc["version"], doc["game"]) == (1, "tskx-native-ui", 1, "tskx")
    assert doc["canvas"] == {"width": 1280, "height": 720}
    assert doc["root"] is root


def test_sprite_border_reads_unicode_vector_in_css_order():
    # Unity 的 m_Border 是 (x=左, y=下, z=右, w=上),规格里必须换位成 CSS 的 上右下左。
    class FakeVector:
        x, y, z, w = 157.0, 0.0, 157.0, 0.0

    class FakeSprite:
        m_Border = FakeVector()

    class FakeObject:
        def read(self):
            return FakeSprite()

    assert nativeui._sprite_border(FakeObject()) == [0.0, 157.0, 0.0, 157.0]


def test_sprite_border_returns_zeros_when_field_missing():
    # 读不到边距时返回全零(整幅拉伸),不能抛错阻断整次导出。
    class FakeObject:
        def read(self):
            raise AttributeError("no m_Border")

    assert nativeui._sprite_border(FakeObject()) == [0.0, 0.0, 0.0, 0.0]


def test_safe_name_keeps_extension_and_replaces_separators():
    assert nativeui._safe_name("message_bg") == "message_bg.png"
    assert nativeui._safe_name("a b/c") == "a_b_c.png"
    assert nativeui._safe_name("already.png") == "already.png"
    # 空名也要产出合法文件名,不能返回 ".png" 这种隐藏文件。
    assert nativeui._safe_name("") == "sprite.png"


def _button_tree():
    """搭一棵只含 AUTO 按钮的最小树,供开关态用例复用。"""
    return {
        "name": "UI",
        "children": [{
            "name": "MessageWindowManager",
            "children": [{
                "name": "ButtonArea",
                "children": [{
                    "name": "AutoButton",
                    "sprite": "btn_adv_auto_off",
                    "children": [],
                }],
            }],
        }],
    }


def test_apply_button_states_adds_on_sprite_and_registers_it():
    root = _button_tree()
    used = {}
    nativeui._apply_button_states(
        root, {"btn_adv_auto_on": (7, object())}, used,
    )
    auto = root["children"][0]["children"][0]["children"][0]
    assert auto["states"] == {"off": "btn_adv_auto_off", "on": "btn_adv_auto_on"}
    assert used == {7: "btn_adv_auto_on"}


def test_apply_button_states_skips_missing_on_sprite():
    # 客户端版本没带开启态图时保持原样,不能写出引用不存在精灵的 states。
    root = _button_tree()
    used = {}
    nativeui._apply_button_states(root, {}, used)
    assert "states" not in root["children"][0]["children"][0]["children"][0]
    assert used == {}


def test_add_extra_sprites_registers_known_names_only():
    used = {}
    nativeui._add_extra_sprites(
        {"btn_adv_voice": (3, object()), "btn_adv_reset": (5, object())}, used,
    )
    assert used == {3: "btn_adv_voice", 5: "btn_adv_reset"}
