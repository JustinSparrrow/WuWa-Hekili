"""
hekili 对外的门面。

**外壳（shell）只应该 import 这个文件**，不直接碰 `hekili.core` / `hekili.ui`。
这样内部怎么分层、文件怎么挪，外壳都不用跟着改 —— 等价于 Java 里
`com.xxx.api` 那个包：外部只依赖它，实现类随便重构。

这个文件里只允许出现「转发」和「轻量查询」，不写业务逻辑。
需要算的东西一律在 core / 数据层，这里只做翻译。
"""

from __future__ import annotations

import json
import os
import tempfile

from modules.hekili.utils.logger import log
from modules.hekili.utils.paths import package_root

#: 剧本文件目录（用户自己写的轴落在这里，库是索引）
ROUTINES_DIR = os.path.join(str(package_root()), "configs", "routines")


# ---------------------------------------------------------------- 剧本查询

def sync_routines() -> None:
    """
    磁盘 JSON → 库索引（单向）。

    剧本的**唯一事实源是磁盘**，库只是给列表页 / 首页用的索引缓存。
    启动时和每次打开「连招提示」页时跑一次，把两边追平 ——
    不然会出现"改了文件但列表还是旧的"或者"库里有、文件没了"，两种都不报错。

    失败只记日志：同步是锦上添花，不能因为它挂了就让列表打不开。
    """
    try:
        from modules.storage import dao
        added, updated, removed = dao.sync_routines_from_dir(ROUTINES_DIR)
        if added or updated or removed:
            log.info(f"剧本同步：新增 {added} / 更新 {updated} / 清理 {removed}")
    except Exception as e:                        # noqa: BLE001
        log.warning(f"剧本同步失败（不影响已有列表）: {e}")


def list_routines() -> list:
    """
    剧本列表，最近改过的在前。

    库读不到时返回空列表而不是抛异常 —— 外壳拿不到数据应该显示"还没有轴"，
    不该整窗打开失败。
    """
    try:
        from modules.storage import dao
        return dao.list_routines()
    except Exception as e:                        # noqa: BLE001
        log.warning(f"读取剧本列表失败: {e}")
        return []


def get_routine(name: str):
    """按名字取一条。查不到返回 None。"""
    try:
        from modules.storage import dao
        return dao.get_routine(name)
    except Exception as e:                        # noqa: BLE001
        log.warning(f"读取剧本 {name} 失败: {e}")
        return None


def recent_routine() -> dict | None:
    """
    最近改过的那条轴的概要，给首页的"上次使用"卡片用。

    以前是扫 `configs/routines/*.json` 按 mtime 取最新 —— 现在列表在库里，
    直接问库更准：用户可能只在编辑器里存过、文件被删了但库里还在。
    """
    routines = list_routines()
    if not routines:
        return None
    r = routines[0]
    try:
        from modules.storage import dao
        opener, loop = dao.count_axes(r.raw)
    except Exception:                             # noqa: BLE001
        opener = loop = 0
    team_map = {int(k): v for k, v in (r.team or {}).items()}
    return {
        "name": r.name,
        "team": [team_map[i] for i in sorted(team_map)],
        "opener": opener,
        "loop": loop,
    }


def resolve_routine_path(name: str) -> str | None:
    """
    剧本名 → 可以直接交给 director 的 JSON 文件路径。

    优先原文件（用户可能正在编辑器里改它，就读到最新内容）；
    原文件不在（打包后只读目录、或轴是下载进来的）就把库里的 `raw_json`
    导出成临时文件 —— 这样下游（体检 / director）不用知道"数据从哪来"。

    **唯一实现**：选轴窗和新页面都走这里，不要在各自文件里再写一遍。
    """
    # 1. 目录里的同名文件
    candidate = os.path.join(ROUTINES_DIR, f"{name}.json")
    if os.path.exists(candidate):
        return candidate

    r = get_routine(name)
    if r is None:
        return None

    # 2. 库里记着来源文件名
    if r.file_name:
        p = os.path.join(ROUTINES_DIR, r.file_name)
        if os.path.exists(p):
            return p

    # 3. 从库里导出临时文件
    return _export_raw(r)


def _export_raw(r) -> str:
    fd, path = tempfile.mkstemp(suffix=".json", prefix="hekili_routine_")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(r.raw, f, ensure_ascii=False, indent=2)
    log.debug(f"从库导出剧本到临时文件: {path}")
    return path


# ---------------------------------------------------------------- 轴状态

def routine_health(routine):
    """
    这条轴健不健康：队伍里有没有库里查不到的角色、脚本是不是空的。

    返回 `dao.RoutineHealth`；查不了时返回一个"健康"的空壳 ——
    状态标记是锦上添花，不能因为它挂了就让列表打不开。
    """
    try:
        from modules.storage import dao
        return dao.check_routine(routine)
    except Exception as e:                        # noqa: BLE001
        log.debug(f"剧本健康检查失败: {e}")
        from modules.storage.dao import RoutineHealth
        return RoutineHealth(name=getattr(routine, "name", ""), missing_chars=(),
                             empty_scripts=(), is_active=True)


def set_active(name: str, active: bool) -> None:
    """启用 / 停用一条轴。停用不删 —— 用户可能只是暂时不用。"""
    try:
        from modules.storage import dao
        dao.set_routine_active(name, active)
    except Exception as e:                        # noqa: BLE001
        log.warning(f"切换剧本 {name} 启用状态失败: {e}")
