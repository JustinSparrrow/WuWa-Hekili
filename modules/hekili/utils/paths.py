"""
paths — 路径根定义（区分仓库根、运行期数据根与界面资源根）。

- `repo_root()`：仓库根（开发期含 `main.py`，打包后等同 exe 目录）
- `data_root()`：运行期数据与配置根（`data/`，打包后在 exe 同级 `data/`）
- `app_root()` ：界面资源根（`app/`，打包后在 `_internal/app/`）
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
