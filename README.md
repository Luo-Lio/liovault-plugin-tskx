# LioVault 插件：TSKX

TSKX 的 LioVault 游戏插件。插件提供游戏模块、清单与观看层页面，主程序通过 `plugin.json` 加载；页面依赖的共享模块由主程序 `/app/core/` 提供。

游戏资源格式、分类规则与解析边界见 [docs/game.md](docs/game.md)。

## 目录

```text
tskx/                          Python 包，含 plugin.json、game.json
viewer/app/games/tskx/         游戏页面与游戏专属模块
viewer/app/assets/games/tskx/  游戏品牌图（icon、logo、hero-icon）
tests/                         Python 测试与合成夹具
tests/viewer/                  Node 观看层测试
tests/tools/                   TSKX 数据工具测试
tools/                         TSKX 数据构建与维护工具
conftest.py                    把本仓测试接入主程序共享契约
```

## 开发环境

需要 Python 3.12、Node.js 22 与 LioVault 主程序源码。测试默认从本仓向上查找 `LioVault/`；独立检出或主程序不在相邻位置时，把 `LIOVAULT_ROOT` 指向它的 `LioVault/` 目录：

```powershell
$env:LIOVAULT_ROOT = "<主程序源码>/LioVault"
```

如果本仓检出在主程序工作区内，通常不需要设置。

运行 Python 测试：

```powershell
python -B -m pytest
```

观看层测试会先把主程序的共享 `viewer/app/core` 复制到本仓，再交给 Node。该副本只用于测试，不会进入插件包：

```powershell
npm test
```

直接从工作目录加载插件，不打包、不签名：

```powershell
cd <主程序源码>/LioVault
python -B -m collector.cli serve --library <库路径> --port 10724 --no-browser --no-tray --plugin-dir <本仓根>
```

打开 `http://127.0.0.1:10724/`，设置 → 插件里应显示 TSKX 的来源为「开发目录」。开发插件优先于同 id 的已安装版本，不参与移除。

## 数据工具

TSKX 专属数据构建与维护脚本及其测试位于本仓的 `tools/` 与 `tests/tools/`。运行测试前把 `LIOVAULT_ROOT` 指向主程序的 `LioVault/` 目录；工具会从该目录导入共享的 `core`、`collector` 与 `tools` 模块。插件包本身不包含这些开发工具，也不依赖它们运行。

## 构建与安装

构建未签名包，用于检查包内布局：

```powershell
python -B "$env:LIOVAULT_ROOT\tools\build_plugin.py" --plugin tskx --source tskx --viewer viewer/app/games/tskx --no-sign --out dist
```

正式包由维护者用插件仓库私钥签名，不使用 `--no-sign`。构建工具会读取 `tskx/plugin.json` 与 `tskx/game.json`，把 Python 包放到 zip 的 `tskx/`，把页面放到 `viewer/app/games/tskx/`，品牌图放到 `viewer/app/assets/games/tskx/`，并写入 `files.json` 与签名。品牌图按 `--viewer` 目录的相邻位置自动发现，不需要额外参数。私钥不进入仓库，也不通过 PR 传递。

安装正式包走主程序的「设置 → 插件」：在线仓库是主入口，离线导入只接受同源签名包。

## 版本与贡献

- 改游戏模块或页面后，更新 `tskx/plugin.json` 的 `version`；兼容的主程序最低版本写在 `minAppVersion`。
- 插件加载 API 当前为 `apiVersion: 1`。改变入口、依赖或页面契约时先确认主程序仍兼容。
- PR 需要同时通过 Python 与 Node 测试；不要提交游戏资源、密钥、日志或本机路径。
