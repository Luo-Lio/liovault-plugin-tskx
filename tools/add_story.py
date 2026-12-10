"""把一章 Utage 剧本编译成 StoryProgram 并追加进资源库(派生数据,独立版本)。

为什么单独一个工具:剧本程序是从客户端 bundle 现算出来的派生数据,采集流程里
没有它的位置;工具复用当前索引条目,只写本次重编剧本,再发布新版本化索引。

数据链路(每一步都留痕,不猜):
    <章节>.chapter 的 dataList[0] → 对应 .book 的 importGridList → build_story。

用法::

    python tools/add_story.py --chapter 1002002 --library-root data/library-root

退出码 0 表示新代际已发布并激活;1 表示前置条件不满足(库/索引/缓存缺件);
2 表示剧本编译失败或暂存校验未通过(都不会发布)。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import MAIN_ROOT as _MAIN_ROOT  # noqa: E402,F401

from core.library import manifest, schema  # noqa: E402
from core.library.layout import active_game_root, active_index_path  # noqa: E402
from core.library.locks import CollectionInProgressError, game_collection_lock  # noqa: E402
from core.library.schema import IndexEntry  # noqa: E402
from core.library.writer import GenerationWriter  # noqa: E402
from games.tskx.module import MODULE, StoryAsset, StoryParseError  # noqa: E402

#: 章节条目在索引里的键模板;源索引里就是按这个键登记章节资产的。
CHAPTER_KEY = "Assets/{section}/{name}.chapter.asset"


def load_book(bundle: Path, chapter: str) -> tuple[dict, dict]:
    """从缓存 bundle 里取出章节资产并解析出它指向的 book 类型树。

    不按 ``m_Name`` 猜键: ``.chapter`` 与 ``.book`` 之间的归属关系由
    ``dataList`` 的 PPtr 决定,文件名只用来定位起始对象。

    Args:
        bundle: 缓存里的 ``<sha>.bundle`` 文件路径。
        chapter: 章节号,如 ``1002002``,对应 ``<chapter>.chapter`` 对象。

    Returns:
        tuple: ``(chapter_tree, book_tree)``,均为 ``read_typetree()`` 的原始字典。

    Raises:
        FileNotFoundError: bundle 不存在。
        LookupError: 找不到该章节对象,或它没有可解析的 dataList。

    复杂度:
        时间 O(bundle 对象数),空间 O(对象数 + 类型树大小)。
    """
    import UnityPy  # 采集侧依赖,放函数内避免观看层被动引入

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
    return chapter_tree, book_obj.read_typetree()


def extract_title(program: dict) -> str:
    """从编译结果里取这一章的标题。

    标题不是 ``chapterName``(实测全空),而是 book 里的一条 ``sprite`` 指令:
    ``Arg1=Title``、``Text`` 列写成 ``第１話,お姉ちゃんな彼女,P`` 这样的三段逗号表。
    第一段是序号,第二段才是人读的标题。

    Args:
        program: ``build_story`` 的输出。

    Returns:
        str: 标题;没有 Title 行时返回空串(不用文件名冒充标题)。

    复杂度:
        时间 O(指令数),空间 O(1)。
    """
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


def extract_speakers(program: dict) -> dict[str, int]:
    """统计这一章里每个说话人出现的句数。

    为什么要这个:角色剧情按角色分册,但章节号是 ``1001001`` 这种给程序看的编号,
    资源里也没有名字表。剧本每句台词的 ``Arg1`` 就是显示名(``サーシャ-制服`` 这种),
    去掉服装后缀后统计,就能得到"这一册是谁的故事"。名字来自台词本身,不是猜的。

    Args:
        program: ``build_story`` 的输出。

    Returns:
        dict: 说话人名到句数,按句数降序、名字升序排列。

    复杂度:
        时间 O(指令数),空间 O(说话人数)。
    """
    counts: dict[str, int] = {}
    for instruction in program.get("instructions") or []:
        if instruction.get("op") != "text":
            continue
        args = instruction.get("args") or []
        raw = args[0] if args else ""
        if not isinstance(raw, str):
            continue
        name = raw.split("-")[0].strip()
        if not name:
            continue
        counts[name] = counts.get(name, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def compile_one(bundle: Path, chapter: str, key: str) -> tuple[dict, str]:
    """编译一章剧本。

    Args:
        bundle: 缓存 bundle 路径。
        chapter: 章节号。
        key: 章节在索引里的资源键,写进 program.key。

    Returns:
        tuple: ``(program, title)``。

    Raises:
        LookupError: 章节对象或它指向的 book 缺失。
        StoryParseError: 指令表无法编译。

    复杂度:
        时间 O(bundle 对象数 + 指令数),空间 O(单章指令表)。
    """
    _chapter_tree, book_tree = load_book(bundle, chapter)
    program = MODULE.build_story(StoryAsset(key, book_tree))
    return program, extract_title(program)


def main(argv: list[str] | None = None) -> int:
    """命令行入口。

    支持一次编译多章并**只发布一个代际**:每章单独发布会把整库复制一遍,
    成百上千章就是成百上千次全量复制,时间不可接受。

    Args:
        argv: 参数列表;``None`` 时取 ``sys.argv[1:]``。

    Returns:
        int: 0 全部成功、1 前置条件不满足、2 一章都没编译成功。

    复杂度:
    时间 O(索引大小 + 目标章节字节数),空间 O(单文件字节数)。
    """
    parser = argparse.ArgumentParser(description="把 TSKX 剧本编译进资源库(支持批量)")
    parser.add_argument("--library-root", default="data/library-root", help="库根目录")
    parser.add_argument("--game", default="tskx", help="游戏 id")
    parser.add_argument("--chapter", action="append", default=[], help="章节号,可重复;不要和 --all 同时用")
    parser.add_argument("--all", action="store_true", help="编译索引里全部章节")
    parser.add_argument("--limit", type=int, default=0, help="--all 时最多编译多少章,0 表示不限")
    parser.add_argument("--catalog-only", action="store_true", help="不重新编译,只按已入库的剧本重建 story/catalog.json")
    parser.add_argument("--bundle", default="", help="缓存 bundle 路径(单章时可指定)")
    parser.add_argument("--cache", default="data/cache/tskx/bundle", help="bundle 缓存目录")
    args = parser.parse_args(argv)
    if not args.chapter and not args.all and not args.catalog_only:
        parser.error("要么给 --chapter,要么给 --all,要么给 --catalog-only")

    root = Path(args.library_root)
    try:
        with game_collection_lock(root, args.game):
            return _run_locked(root, args)
    except CollectionInProgressError as error:
        print(str(error), file=sys.stderr)
        return 1


def _run_locked(root: Path, args: argparse.Namespace) -> int:
    """在持有游戏锁时读取当前索引并发布剧本派生数据。

    Args:
        root: 资源库根目录。
        args: 已解析的命令行参数。

    Returns:
        int: 0 发布成功,1 前置条件不满足,2 编译或校验失败。
    """
    old_manifest = manifest.read_manifest(root)
    if old_manifest is None:
        print(f"库为空: {root}", file=sys.stderr)
        return 1
    current = next((game for game in old_manifest.games if game.id == args.game), None)
    if current is None:
        print(f"库里没有游戏 {args.game}", file=sys.stderr)
        return 1

    source_dir = active_game_root(root, args.game, manifest=old_manifest)
    index_path = active_index_path(root, args.game, manifest=old_manifest)
    old_index = schema.GenerationIndex.from_dict(
        json.loads(index_path.read_text(encoding="utf-8"))
    )
    chapters = [item for item in old_index.entries if item.kind == "story" and item.key.endswith(".chapter.asset")]
    if args.all:
        targets = chapters
        if args.limit:
            targets = targets[: args.limit]
    else:
        targets = []
        for name in args.chapter:
            hit = next((item for item in chapters if item.key.endswith(f"/{name}.chapter.asset")), None)
            if hit is None:
                print(f"索引里没有章节 {name}", file=sys.stderr)
                continue
            targets.append(hit)
        if not targets and not args.catalog_only:
            return 1

    if args.catalog_only:
        targets = []

    compiled: list[tuple[str, dict, str, IndexEntry]] = []
    failures: list[tuple[str, str]] = []
    for entry in targets:
        chapter = entry.key.rsplit("/", 1)[-1].removesuffix(".chapter.asset")
        bundle = Path(args.bundle) if args.bundle else Path(args.cache) / (entry.source_bundles[0]["name"] if entry.source_bundles else "")
        try:
            program, title = compile_one(bundle, chapter, entry.key)
        except (FileNotFoundError, LookupError, StoryParseError) as error:
            failures.append((chapter, str(error)))
            continue
        compiled.append((chapter, program, title, entry))
        print(f"  编译 {chapter}: {len(program.get('instructions') or [])} 条 · {title or '(无标题行)'}")

    if args.catalog_only:
        for entry in chapters:
            chapter = entry.key.rsplit("/", 1)[-1].removesuffix(".chapter.asset")
            stored = source_dir / "story" / f"{chapter}.json"
            if not stored.is_file():
                continue
            program = json.loads(stored.read_text(encoding="utf-8"))
            compiled.append((chapter, program, extract_title(program), entry))

    if not compiled:
        print("一章都没编译成功,不发布", file=sys.stderr)
        for chapter, reason in failures:
            print(f"  {chapter}: {reason}", file=sys.stderr)
        return 2

    generation = manifest.generation_id_next(root, args.game)
    writer = GenerationWriter(root, args.game, generation)
    try:
        writer.register_existing_index(old_index)

        # 沿用未重编的条目,只替换本次重编剧本与旧目录条目。
        fresh = {f"story/{chapter}.json" for chapter, _program, _title, _entry in compiled}
        entries = [item for item in old_index.entries if item.key not in fresh and item.key != "story/catalog.json"]
        catalog_rows = {}
        old_catalog = source_dir / "story" / "catalog.json"
        if old_catalog.is_file():
            try:
                for row in json.loads(old_catalog.read_text(encoding="utf-8")).get("entries") or []:
                    if isinstance(row, dict) and isinstance(row.get("chapter"), str):
                        catalog_rows[row["chapter"]] = row
            except (ValueError, OSError):
                # 旧清单坏了不该阻断本次编译,本次结果会整章覆盖它。
                catalog_rows = {}
        for chapter, program, title, chapter_entry in compiled:
            payload = (json.dumps(program, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
            relpath = f"story/{chapter}.json"
            file = writer.stage_derived(relpath, payload, "text")
            count = len(program.get("instructions") or [])
            entries.append(IndexEntry(
                key=relpath, kind="other", group="story", tags=["story-program"], files=[file],
                source_bundles=chapter_entry.source_bundles, depends_on=[], complete=True,
                ext={"chapter": chapter, "commands": count},
            ))
            catalog_rows[chapter] = {
                "chapter": chapter, "title": title, "commands": count,
                "speakers": extract_speakers(program),
            }

        catalog_rows = sorted(catalog_rows.values(), key=lambda row: row["chapter"])
        catalog_payload = (json.dumps({"schema": 1, "entries": catalog_rows}, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        catalog_file = writer.stage_derived("story/catalog.json", catalog_payload, "text")
        entries.append(IndexEntry(
            key="story/catalog.json", kind="other", group="story", tags=["story-catalog"],
            files=[catalog_file], source_bundles=[], depends_on=[], complete=True, ext={},
        ))

        writer.write_index(old_index.source, entries)
        report = writer.verify_staging()
        if not report.ok:
            print("暂存版本校验失败,不发布:", *report.failures, sep="\n  ", file=sys.stderr)
            writer.abort()
            return 2
        writer.publish()
    except BaseException:
        writer.abort()
        raise

    print(f"已发布 {generation}: 编译 {len(compiled)} 章,失败 {len(failures)} 章")
    for chapter, reason in failures[:10]:
        print(f"  未编译 {chapter}: {reason}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
