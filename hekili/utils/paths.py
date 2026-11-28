"""
utils.paths — 路径根的唯一定义

v3.0 把代码和资源收进了 `hekili/` 包，根目录只留一个薄入口 `main.py`。
所以"根"有两个，别混：

    repo_root()     仓库根（含 main.py）    → tools/ tests/ 这些包外脚本用
    package_root()  资源根（hekili/）        → assets/ configs/ config.json/ logs/ 都在这儿

历史包袱说一句：以前只有一个 `project_root()`，靠"向上找 main.py"定位，
因为那时候代码和资源都在仓库根下，一个概念就够。现在资源跟着包走了，
必须拆成两个。

`project_root()` 保留为 `package_root()` 的别名——全项目有二十多处
`os.path.join(project_root(), "assets")` 这样的调用，改语义而不改名字
可以零改动迁移。新代码请直接用 `package_root()`。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _frozen() -> bool:
    """打包运行（PyInstaller 等）：资源在 exe 旁边，不能用 __file__ 反推。"""
    return bool(getattr(sys, "frozen", False))


def package_root() -> Path:
    """
    资源根。开发环境是 `hekili/` 包目录，打包后是 exe 所在目录。

    assets / configs / config.json / logs 全部相对它定位。
    """
    if _frozen():
        return Path(os.path.dirname(sys.executable))
    # 本文件在 hekili/utils/paths.py，上两级就是 hekili/
    return Path(__file__).resolve().parent.parent


def project_root() -> Path:
    """`package_root()` 的历史别名。新代码不要用这个名字。"""
    return package_root()


def repo_root() -> Path:
    """
    仓库根（含 main.py 的那层）。只有 tools/ 和 tests/ 需要——
    它们在包外，要找 `tools/factory/db` 这类开发期产物。

    打包后没有仓库概念，与 `package_root()` 相同。
    """
    if _frozen():
        return Path(os.path.dirname(sys.executable))
    return package_root().parent


# 便捷别名：很多脚本在模块加载时就要求根目录，直接取一次缓存起来
ROOT = package_root()
