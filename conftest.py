"""让插件仓的测试直接命中本仓的 ``games.tskx``，主程序只提供共享契约。

本地开发与 CI 都通过 ``LIOVAULT_ROOT`` 指向主程序的 ``LioVault`` 目录。找不到
主程序时直接失败，避免测试悄悄跑到另一份已安装的代码上。
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))
from workspace_paths import main_root  # noqa: E402

MAIN_ROOT = main_root(REPO_ROOT)

if not (MAIN_ROOT / "core").is_dir() or not (MAIN_ROOT / "games").is_dir():
    raise RuntimeError(
        "找不到主程序：请把 LIOVAULT_ROOT 指向 LioVault 目录，"
        f"当前为 {MAIN_ROOT}"
    )

# 主程序提供 core / collector / tools，插件仓提供自己的 games.tskx 与 tests。
sys.path.insert(0, str(MAIN_ROOT))
sys.path.insert(0, str(REPO_ROOT))

import games  # noqa: E402

if str(REPO_ROOT) not in games.__path__:
    games.__path__.insert(0, str(REPO_ROOT))
