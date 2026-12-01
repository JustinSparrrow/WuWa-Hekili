"""
paths — 路径根的唯一定义

v3.50 目录重构之后，**资源不再跟着代码包走**，所以"根"按用途分成三个：

    repo_root()   仓库根（含 main.py）      → tools/ tests/ docs/ 这些包外的东西
    data_root()   运行期数据/配置/日志      → data/{combat.db,configs,logs,icons,...}
    app_root()    界面资源                  → app/assets/input（按键图标）

**为什么要拆**：以前只有一个 `package_root()` = `hekili/` 包目录，
`assets / configs / logs / config.json` 全挂在代码包里。后果有三个：

1. 用户写的剧本、产生的日志，和源码混在同一棵树里，删代码怕删到数据；
2. 打包脚本要跨目录东拼西凑（`--add-data hekili/configs;hekili/configs`）；
3. `package_root()` 和 `repo_root()` 两个根并存，谁该用哪个靠记。

现在 `hekili/` 是纯代码包，数据全部在 `data/`，界面资源在 `app/assets/`。
三个根各管一摊，不再有"这个文件到底算资源还是算代码"的纠结。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _frozen() -> bool:
    """打包运行（PyInstaller 等）：资源在 exe 旁边，不能用 __file__ 反推。"""
    return bool(getattr(sys, "frozen", False))


def repo_root() -> Path:
    """
    仓库根 —— 含 `main.py` 的那层。

    开发期靠本文件位置往上找；打包后没有仓库概念，等同 exe 目录。
    """
    if _frozen():
        return Path(os.path.dirname(sys.executable))
    # 本文件在 modules/hekili/utils/paths.py，上三级就是仓库根
    return Path(__file__).resolve().parents[3]


def data_root() -> Path:
    """
    运行期数据根：`data/`。

    `combat.db` / `user.db` / `configs/` / `logs/` / `icons/` / `combat/` 都相对它。
    打包后是 **exe 同级的 `data/`** —— 不是 `_internal/data/`。
    `build.bat` 用的是 `copy "data\\combat.db*" "%OUTDIR%\\data\\"`，
    用户可以直接打开那个目录换库、加剧本，不用钻进 `_internal`。
    """
    if _frozen():
        return Path(os.path.dirname(sys.executable)) / "data"
    return repo_root() / "data"


def app_root() -> Path:
    """
    界面资源根：`app/`。按键图标（`assets/input`）这类纯 UI 素材在这里。

    **不放进 `data/`** —— 它是程序的一部分，跟着界面走；`data/` 放用户和数据的东西。
    """
    if _frozen():
        return Path(os.path.dirname(sys.executable)) / "_internal" / "app"
    return repo_root() / "app"


def package_root() -> Path:
    """
    历史别名，等价 `data_root()`。

    全项目有二十多处 `os.path.join(project_root(), "configs")` 这样的调用，
    改语义不改名字可以零改动迁移。**新代码请直接用 `data_root()`。**
    """
    return data_root()


def project_root() -> Path:
    """`package_root()` 的另一个历史别名。新代码不要用。"""
    return package_root()


# 便捷别名：很多脚本在模块加载时就要根目录，直接取一次缓存起来
ROOT = data_root()
