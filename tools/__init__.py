"""TSKX 开发工具；共享工具继续从主程序源码树加载。"""

from __future__ import annotations

import sys
from pathlib import Path

PLUGIN_TOOLS = Path(__file__).resolve().parent
PLUGIN_ROOT = PLUGIN_TOOLS.parent
sys.path.insert(0, str(PLUGIN_ROOT))
from workspace_paths import main_root  # noqa: E402

MAIN_ROOT = main_root(PLUGIN_ROOT)

if MAIN_ROOT.is_dir() and (MAIN_ROOT / "tools").is_dir():
    shared_tools = str((MAIN_ROOT / "tools").resolve())
    if shared_tools not in __path__:
        __path__.append(shared_tools)
    main_root = str(MAIN_ROOT)
    if main_root not in sys.path:
        sys.path.insert(0, main_root)

plugin_root = str(PLUGIN_ROOT)
if plugin_root not in sys.path:
    sys.path.insert(0, plugin_root)

import games

if plugin_root not in games.__path__:
    games.__path__.insert(0, plugin_root)
