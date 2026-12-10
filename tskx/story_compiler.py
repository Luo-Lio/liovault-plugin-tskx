"""TSKX 章节 bundle 到 StoryProgram 的插件运行时编译逻辑。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .module import MODULE, StoryAsset


def extract_title(program: dict[str, Any]) -> str:
    """提取 Title 卡中人类可读的标题，不用话数或资源键代替。"""
    for instruction in program.get("instructions") or []:
        if instruction.get("op") != "sprite":
            continue
        args = instruction.get("args") or []
        if not args or args[0] != "Title":
            continue
        text = args[12] if len(args) > 12 else ""
        if not isinstance(text, str):
            text = str(text)
        parts = [part.strip() for part in text.split(",")]
        if len(parts) > 1 and parts[1] and parts[1] not in {"P", "p"}:
            return parts[1]
    return ""


def extract_speakers(program: dict[str, Any]) -> dict[str, int]:
    """按台词统计说话人，去除服装后缀并按次数、名称排序。"""
    counts: dict[str, int] = {}
    for instruction in program.get("instructions") or []:
        if instruction.get("op") != "text":
            continue
        args = instruction.get("args") or []
        raw = args[0] if args else ""
        if not isinstance(raw, str):
            continue
        name = raw.split("-")[0].strip()
        if name:
            counts[name] = counts.get(name, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def _load_book(bundle: Path, chapter: str) -> dict[str, Any]:
    """从 bundle 解析章节引用的 book 类型树。"""
    import UnityPy

    if not bundle.is_file():
        raise FileNotFoundError(f"缓存里没有 bundle: {bundle}")
    env = UnityPy.load(str(bundle))
    by_path = {obj.path_id: obj for obj in env.objects}
    chapter_tree = None
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        tree = obj.read_typetree()
        if tree.get("m_Name") == f"{chapter}.chapter":
            chapter_tree = tree
            break
    if chapter_tree is None:
        raise LookupError(f"bundle 内没有 {chapter}.chapter")
    data_list = chapter_tree.get("dataList") or []
    if not data_list:
        raise LookupError(f"{chapter}.chapter 的 dataList 为空")
    book_obj = by_path.get(data_list[0]["m_PathID"])
    if book_obj is None:
        raise LookupError(f"dataList 指向的对象不存在: {data_list[0]['m_PathID']}")
    return book_obj.read_typetree()


def compile_one(bundle: Path, chapter: str, key: str) -> tuple[dict[str, Any], str]:
    """编译单章并返回程序及其标题。UnityPy 延迟导入以保持模块加载轻量。"""
    book_tree = _load_book(Path(bundle), chapter)
    program = MODULE.build_story(StoryAsset(key, book_tree))
    return program, extract_title(program)
