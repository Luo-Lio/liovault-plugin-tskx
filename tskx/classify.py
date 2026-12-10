# -*- coding: utf-8 -*-
"""TSKX 资源键分类器。

``KIND_PREFIX_RULES`` 是内容维度分类的唯一规则来源。规则按具体程度排列，
分类时先命中更长、更具体的路径前缀，再尝试段级兜底。``SECTION_KIND`` 和
``SUB_KIND`` 只从这张规则表派生，供尚未迁移的调用方读取。
"""

from __future__ import annotations

from fnmatch import fnmatchcase
from typing import Any

# 不采集的段:调试/测试残留,以及 spine-unity 引擎运行时(不是游戏素材)。
SKIP_SECTIONS = {"Debug", "Test", "Spine", "Shaders"}

# 游戏原生界面贴图:商店、横幅、扭蛋、登录奖励等。查看器自绘界面，不复用这些
# 贴图，完整更新跳过它们，避免上万个只有游戏菜单才用到的小包。不能按
# ``kind=ui`` 一刀切:Adventure 特效与 Prefab 同样是 ``ui``，剧情播放需要。
SKIP_PREFIXES = (
    "Assets/AssetBundles/Sprites/Shop/",
    "Assets/AssetBundles/Sprites/Banner/",
    "Assets/AssetBundles/Sprites/Recommend/",
    "Assets/AssetBundles/Sprites/Gacha/",
    "Assets/AssetBundles/Sprites/LoginBonus/",
    "Assets/AssetBundles/Sprites/StartupNotification/",
    "Assets/AssetBundles/Sprites/EventQuest/",
    "Assets/AssetBundles/Sprites/WorldRaidEvent/",
    "Assets/AssetBundles/Sprites/SubTutorial/",
    "Assets/AssetBundles/Sprites/SpecialSite/",
    "Assets/AssetBundles/Sprites/MiniGame/",
    "Assets/AssetBundles/Sprites/Campaign/",
    "Assets/AssetBundles/Sprites/UI/",
    "Assets/AssetBundles/Sprites/Quest/",
    "Assets/AssetBundles/Sprites/Theme/",
    "Assets/AssetBundles/Sprites/Story/",
    "Assets/AssetBundles/Sprites/Common/",
    "Assets/AssetBundles/Sprites/Tutorial/",
    "Assets/AssetBundles/Sprites/Home/",
    "Assets/AssetBundles/Sprites/HomeShade/",
    "Assets/AssetBundles/Sprites/Mission/",
)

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
    (".otf", "font"),
    (".ttf", "font"),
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

# 内容维度规则。分类器按路径段数和前缀长度从长到短遍历这张表；同一段的
# 专用目录必须先于段级兜底，否则例如 Sprites/PictureBook 会被 Sprites 规则吞掉。
_KIND_PREFIX_RULES = (
    # 剧情。
    ("Assets/Adventure/MainScenario/", "story"),
    ("Assets/Adventure/ImportChara/", "story"),
    ("Assets/Adventure/*EventScenario/", "story"),
    ("Assets/Adventure/Chapters/", "story"),
    ("Assets/Adventure/Master*", "story"),
    ("Assets/Adventure/BackGrounds/", "bg"),
    ("Assets/Adventure/Textures/", "bg"),
    ("Assets/Adventure/Effects/", "ui"),
    ("Assets/Adventure/Prefab/", "ui"),
    ("Assets/Adventure/Spine/", "ui"),
    # 更具体的目录覆盖段级内容。
    ("Assets/AssetBundles/Sprites/PictureBook/", "picturebook"),
    ("Assets/AssetBundles/Battle/BG/", "bg"),
    ("Assets/AssetBundles/Battle/", "ui"),
    ("Assets/AssetBundles/Quest/FinisSpine/", "ui"),
    ("Assets/AssetBundles/Quest/Bg/", "bg"),
    ("Assets/AssetBundles/Quest/FinisBg/", "bg"),
    ("Assets/AssetBundles/Quest/SisterExpedition/", "bg"),
    ("Assets/AssetBundles/Quest/PresentEvent/", "bg"),
    ("Assets/AssetBundles/Adventure/BackGrounds/", "bg"),
    ("Assets/AssetBundles/Adventure/Textures/", "bg"),
    ("Assets/AssetBundles/Adventure/Effects/", "ui"),
    ("Assets/AssetBundles/Adventure/Prefab/", "ui"),
    ("Assets/AssetBundles/Adventure/Spine/", "ui"),
    ("Assets/AssetBundles/Sound/Voice/", "voice"),
    ("Assets/AssetBundles/Sound/BgVoice/", "voice"),
    ("Assets/AssetBundles/Sound/Bgm/", "bgm"),
    ("Assets/AssetBundles/Sound/Se/", "se"),
    ("Assets/AssetBundles/Sound/BgSe/", "se"),
    ("Assets/AssetBundles/Sprites/Bg/", "bg"),
    ("Assets/AssetBundles/Sprites/Chara/", "icon"),
    ("Assets/AssetBundles/Sprites/Item/", "icon"),
    ("Assets/AssetBundles/Sprites/Equip/", "icon"),
    ("Assets/AssetBundles/Sprites/Skill/", "icon"),
    ("Assets/AssetBundles/Sprites/Trophy/", "icon"),
    ("Assets/AssetBundles/Sprites/Stamp/", "icon"),
    ("Assets/AssetBundles/Sprites/Icon/", "icon"),
    ("Assets/AssetBundles/IconFrame/", "icon"),
    ("Assets/AssetBundles/Characters/", "chara"),
    ("Assets/AssetBundles/Stills/", "chara"),
    ("Assets/AssetBundles/Sisters/", "chara"),
    ("Assets/AssetBundles/CharactersSD/", "chara"),
    ("Assets/AssetBundles/Cutin/", "cutin"),
    ("Assets/AssetBundles/Spines/", "cutin"),
    ("Assets/AssetBundles/GachaCharaAnim/", "anim"),
    ("Assets/AssetBundles/Background/", "bg"),
    # 文档逐项列出的界面目录。
    ("Assets/AssetBundles/Sprites/Shop/", "ui"),
    ("Assets/AssetBundles/Sprites/Banner/", "ui"),
    ("Assets/AssetBundles/Sprites/Recommend/", "ui"),
    ("Assets/AssetBundles/Sprites/Gacha/", "ui"),
    ("Assets/AssetBundles/Sprites/LoginBonus/", "ui"),
    ("Assets/AssetBundles/Sprites/StartupNotification/", "ui"),
    ("Assets/AssetBundles/Sprites/EventQuest/", "ui"),
    ("Assets/AssetBundles/Sprites/WorldRaidEvent/", "ui"),
    ("Assets/AssetBundles/Sprites/SubTutorial/", "ui"),
    ("Assets/AssetBundles/Sprites/SpecialSite/", "ui"),
    ("Assets/AssetBundles/Sprites/MiniGame/", "ui"),
    ("Assets/AssetBundles/Sprites/Campaign/", "ui"),
    ("Assets/AssetBundles/Sprites/UI/", "ui"),
    ("Assets/AssetBundles/Sprites/Quest/", "ui"),
    ("Assets/AssetBundles/Sprites/Theme/", "ui"),
    ("Assets/AssetBundles/Sprites/Story/", "ui"),
    # 当前清单中的其它已知界面目录，仍按内容维度归入界面。
    ("Assets/AssetBundles/Sprites/Common/", "ui"),
    ("Assets/AssetBundles/Sprites/Tutorial/", "ui"),
    ("Assets/AssetBundles/Sprites/Home/", "ui"),
    ("Assets/AssetBundles/Sprites/HomeShade/", "ui"),
    ("Assets/AssetBundles/Sprites/Mission/", "ui"),
    ("Assets/AssetBundles/Sprites/", "ui"),
    ("Assets/AssetBundles/Prefabs/", "ui"),
    ("Assets/AssetBundles/Prefab/", "ui"),
    ("Assets/AssetBundles/Popuplarity/", "ui"),
    ("Assets/AssetBundles/Home/", "ui"),
    ("Assets/AssetBundles/Effects/", "ui"),
    ("Assets/AssetBundles/Shaders/", "ui"),
    ("Assets/AssetBundles/SeasonPass/", "ui"),
    ("Assets/AssetBundles/WorldRaid/", "ui"),
    ("Assets/AssetBundles/Battle_New/", "ui"),
    ("Assets/AssetBundles/Video/", "anim"),
    ("Assets/Effects/", "ui"),
    ("Assets/Prefabs/", "ui"),
    ("Assets/Prefab/", "ui"),
    ("Assets/Popuplarity/", "ui"),
    ("Assets/Home/", "ui"),
    ("Assets/SeasonPass/", "ui"),
    ("Assets/WorldRaid/", "ui"),
    ("Assets/Battle_New/", "ui"),
    ("Assets/Sprites/", "ui"),
    ("Assets/Shaders/", "ui"),
    ("Assets/ScriptableObjects/", "ui"),
    ("Assets/Video/", "anim"),
    ("Assets/Fonts/", "font"),
)

# 规则表固定按静态前缀长度降序排列，调用方可直接检查表的顺序。
KIND_PREFIX_RULES = tuple(
    sorted(_KIND_PREFIX_RULES, key=lambda item: len(item[0].replace("*", "")), reverse=True)
)


def _rule_section(prefix: str) -> str:
    """从规则前缀提取兼容导出的段名。"""
    parts = prefix.rstrip("/").split("/")
    if len(parts) >= 3 and parts[1] == "AssetBundles":
        return parts[2]
    return parts[1] if len(parts) >= 2 else ""


def _rule_subsection(prefix: str) -> str | None:
    """从规则前缀提取第一个子段，无法提取时返回 ``None``。"""
    parts = prefix.rstrip("/").split("/")
    offset = 3 if len(parts) >= 3 and parts[1] == "AssetBundles" else 2
    return parts[offset] if len(parts) > offset and "*" not in parts[offset] else None


# 规则前缀在模块加载时拆好，分类时不再对 23 万条键逐条重复拆分同一批字符串。
_KIND_RULE_PARTS = tuple(
    (tuple(prefix.rstrip("/").split("/")), kind)
    for prefix, kind in KIND_PREFIX_RULES
)


def _kind_for_parts(parts: list[str]) -> str | None:
    """按最长路径前缀查找内容 kind。"""
    for prefix_parts, kind in _KIND_RULE_PARTS:
        if len(parts) < len(prefix_parts):
            continue
        if all(
            fnmatchcase(actual, expected) if "*" in expected else actual == expected
            for actual, expected in zip(parts, prefix_parts)
        ):
            return kind
    return None


def _legacy_rule_views() -> tuple[dict[str, str], dict[tuple[str, str], str]]:
    """从内容规则派生旧导出名，供 ``module.py`` 的兼容查询使用。

    一个段可能含有多个内容 kind。此时段级值只能表示「未命中更具体规则时
    fail-closed」的 ``other``；具体分类全部来自前缀表和派生的子段视图。
    """
    sub_kinds: dict[tuple[str, str], set[str]] = {}
    sections: set[str] = set()
    for prefix, kind in KIND_PREFIX_RULES:
        section = _rule_section(prefix)
        if not section:
            continue
        sections.add(section)
        subsection = _rule_subsection(prefix)
        if subsection is not None:
            sub_kinds.setdefault((section, subsection), set()).add(kind)
    # 先取每个段的最长无子段规则作为旧段级默认值。混合段(例如 Sound、
    # Sprites)仍由更具体的 SUB_KIND 视图或下面的前缀匹配决定。
    section_view = {section: "other" for section in sections}
    for prefix, kind in KIND_PREFIX_RULES:
        section = _rule_section(prefix)
        if section and _rule_subsection(prefix) is None:
            section_view[section] = kind
    sub_view = {
        key: next(iter(kinds)) if len(kinds) == 1 else "other"
        for key, kinds in sub_kinds.items()
    }
    return section_view, sub_view


# 兼容 ``games.tskx.module`` 的导入和 known_sections()；分类本身不读取这两张表。
SECTION_KIND, SUB_KIND = _legacy_rule_views()

# 改动③:剧情目录(子段名)。``*EventScenario`` 由 :func:`is_scenario_dir` 前缀外推。
SCENARIO_DIRS = frozenset({"MainScenario", "ImportChara"})
SCENARIO_DIR_SUFFIX = "EventScenario"


def role_of(name: str) -> str:
    """由文件名后缀判断资源角色。

    Args:
        name: 文件名(含扩展名)。

    Returns:
        str: 命中的角色(``ROLE_RULES`` 中的值);都不命中时为 ``"other"``。

    复杂度:
        时间 O(规则数 × 后缀长度),空间 O(1)。
    """
    for suffix, role in ROLE_RULES:
        if name.endswith(suffix):
            return role
    return "other"


def base_name(stem: str) -> str:
    """剥掉角色后缀,得到资源本名(让 atlas / 贴图 / 材质归到同一组)。

    Args:
        stem: 文件名去掉首个 ``"."`` 后的部分。

    Returns:
        str: 去掉 ``_Atlas`` / ``_Material`` 后缀的本名(无后缀则原样返回)。

    复杂度:
        时间 O(后缀数 × 长度),空间 O(1)。
    """
    for suffix in ROLE_SUFFIXES:
        if stem.endswith(suffix):
            return stem[:-len(suffix)]
    return stem


def group_of(section: str, rest: list[str], name: str) -> str:
    """组 id:同一套素材的多个文件归到同一组。

    优先用「文件所在目录」—— 当目录名是文件名的前缀时,说明该目录就是这个
    资源自己的目录(``.../ch_0000000/ch_0000000_c.png``);否则退回到文件名去掉
    角色后缀(``Quest/Bg/quest_chapter_bg_0001.png``)。

    Args:
        section: 段名(原始大小写,如 ``"Stills"``)。
        rest: 段之后的路径分段(最后一项是文件名)。
        name: 文件名(含扩展名)。

    Returns:
        str: 组 id。

    复杂度:
        时间 O(文件名长度 + 后缀数),空间 O(1)。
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


def is_scenario_dir(sub: str) -> bool:
    """判断子段名是否属于**剧情目录**(改动③的作用范围)。

    Args:
        sub: 段之后的第一个路径分段(``Adventure/`` 下的子目录名)。

    Returns:
        bool: ``MainScenario`` / ``ImportChara`` / ``*EventScenario`` 为 ``True``。

    复杂度:
        时间/空间 O(1)。
    """
    return sub in SCENARIO_DIRS or sub.endswith(SCENARIO_DIR_SUFFIX)


def classify(key: str) -> dict[str, Any] | None:
    """资源键 -> ``{kind, section, group, role, tags}``;返回 ``None`` 表示不采集。

    键有两种前缀形态:``Assets/AssetBundles/<段>/...`` 与 ``Assets/<段>/...``。
    不以 ``Assets/`` 开头的都是别名键(32hex 包别名等),不是资源。

    Args:
        key: Addressables 的 location key(如
            ``Assets/AssetBundles/Stills/st_1001001/st_1001001.png``)。

    Returns:
        dict | None: 分类结果;``kind`` 取 ``story/chara/picturebook/cutin/anim/bg/icon/
        voice/bgm/se/ui/font/other``,``section`` 为归一化(小写)段名,``tags`` 记录未识别段名。
        ``None`` 表示该键不采集(非 ``Assets/`` 前缀的别名键、``SKIP_SECTIONS`` 段、
        ``Sound/Debug`` 子段、空串)。

    复杂度:
        时间 O(路径分段数 + 文件名长度 × 规则数),空间 O(路径分段数)。
    """
    if not key.startswith("Assets/"):
        return None
    parts = key.split("/")
    if len(parts) < 3:
        return None
    if len(parts) > 2 and parts[1] == "AssetBundles":
        section, rest = parts[2], parts[3:]
    else:
        section, rest = parts[1], parts[2:]
    if section in SKIP_SECTIONS:
        return None
    if key.startswith(SKIP_PREFIXES):
        return None
    if section == "Sound" and rest and rest[0] == "Debug":
        return None
    name = rest[-1] if rest else parts[-1]
    sub = rest[0] if rest else ""
    role = role_of(name)
    tags: list[str] = []
    kind = _kind_for_parts(parts)
    # 未命中规则时保守归 other，并保留段名供覆盖报告定位。
    if kind is None:
        kind = "other"
        tags.append(section.lower())
    group = group_of(section, rest, name)
    # 改动③:剧情目录按章节 stem 分组(旧实现把同目录所有章节塌成一个组)。
    if section == "Adventure" and is_scenario_dir(sub):
        group = name.split(".")[0]
    return {"kind": kind, "section": section.lower(), "group": group, "role": role, "tags": tags}
