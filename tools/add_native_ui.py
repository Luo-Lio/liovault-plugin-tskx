"""把客户端里的原生 Adv UI 规格追加进资源库(派生数据,独立版本)。

为什么单独一个工具而不是塞进采集流程:原生 UI 来自本机客户端的
``resources.assets``,不属于 CDN 上的任何 bundle,采集范围里没有它的位置;
工具沿用当前索引条目,只写原生 UI 派生文件,再发布新版本化索引。

用法(客户端路径走环境变量,避免把个人路径写进命令行历史)::

    set DSV_TSKX_CLIENT=E:\\dmm\\Twinkle_StarKnightsX
    python tools/add_native_ui.py --library-root data/library-root

退出码 0 表示新代际已发布并激活;1 表示前置条件不满足(未装客户端、库为空);
2 表示校验未通过(不会发布)。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import MAIN_ROOT as _MAIN_ROOT  # noqa: E402,F401

from core.library import manifest, schema  # noqa: E402
from core.library.layout import active_index_path  # noqa: E402
from core.library.locks import CollectionInProgressError, game_collection_lock  # noqa: E402
from core.library.writer import GenerationWriter  # noqa: E402
from games.tskx.module import MODULE  # noqa: E402

#: 派生条目在索引里的固定键后缀,供观看层定位。
ENTRY_KEY = "native-ui/tskx.json"


def main(argv: list[str] | None = None) -> int:
    """命令行入口。

    Args:
        argv: 参数列表;``None`` 时取 ``sys.argv[1:]``。

    Returns:
        int: 0 成功、1 前置条件不满足、2 校验失败。

    复杂度:
    时间 O(索引大小 + 导出字节数),空间 O(单文件字节数)。
    """
    parser = argparse.ArgumentParser(description="把 TSKX 原生 Adv UI 规格追加进资源库")
    parser.add_argument("--library-root", default="data/library-root", help="库根目录")
    parser.add_argument("--game", default="tskx", help="游戏 id")
    parser.add_argument("--client", default=os.environ.get("DSV_TSKX_CLIENT", ""),
                        help="客户端安装目录(默认读环境变量 DSV_TSKX_CLIENT)")
    args = parser.parse_args(argv)

    root = Path(args.library_root)
    if args.client:
        # 模块侧统一从环境变量取客户端路径,命令行只是它的入口别名。
        os.environ["DSV_TSKX_CLIENT"] = args.client
    document = MODULE.native_ui() if args.client else None
    if document is None:
        print("未找到客户端资源:设置 DSV_TSKX_CLIENT 或传 --client", file=sys.stderr)
        return 1
    try:
        with game_collection_lock(root, args.game):
            return _publish_locked(root, args, document)
    except CollectionInProgressError as error:
        print(str(error), file=sys.stderr)
        return 1


def _publish_locked(root: Path, args: argparse.Namespace, document: dict) -> int:
    """在持有游戏锁时合并旧索引并提交原生 UI 派生文件。

    Args:
        root: 资源库根目录。
        args: 已解析的命令行参数。
        document: 客户端导出的原生 UI 文档。

    Returns:
        int: 0 发布成功,1 前置条件不满足,2 校验失败。
    """
    old_manifest = manifest.read_manifest(root)
    if old_manifest is None:
        print(f"库为空: {root}", file=sys.stderr)
        return 1
    current = next((game for game in old_manifest.games if game.id == args.game), None)
    if current is None:
        print(f"库里没有游戏 {args.game}", file=sys.stderr)
        return 1

    index_path = active_index_path(root, args.game, manifest=old_manifest)
    old_index = schema.GenerationIndex.from_dict(
        json.loads(index_path.read_text(encoding="utf-8"))
    )
    generation = manifest.generation_id_next(root, args.game)
    writer = GenerationWriter(root, args.game, generation)
    try:
        writer.register_existing_index(old_index)
        payload = (json.dumps(document, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        entry = writer.add_native_ui(args.game, payload, MODULE.native_ui_assets())
        entries = [item for item in old_index.entries if item.key != entry.key] + [entry]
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
    print(f"已发布 {generation}:追加 {len(entry.files)} 个原生 UI 文件")
    print(f"条目键: {ENTRY_KEY}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
