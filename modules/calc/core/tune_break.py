"""
谐度破坏增幅：震谐/集谐体系的角色属性。

为什么单独一层
--------------
它不是技能、不是武器、不是声骸 —— 是角色自己的一个属性，
但**解包数据里没有**（`stats` 只有 life/atk/def，`skill_trees` 也没有）。
参考实现把它放在 `lv90BaseStats.tuneBreakBoost`，满级值目前只有两档：0 或 10。

它影响两处：
    - 集谐区：`1 + 0.0012 × 增幅 × 层数`（直伤也吃）
    - 谐度区：`1 + 增幅 / 100`（只作用于偏谐伤害）

数据从哪来
----------
`data/combat/tune_break.json`，来源是参考站点的角色详情接口
（`tools/_private/compare_db_with_ref.py` 顺手核过，和我们的白值一起比的）。
目前只有 6 个角色非 0（都是 10）：爱弥斯 / 琳奈 / 莫宁 / 达妮娅 / 丽贝卡 / 清宵。
没写的按 0 —— 安全默认，漏了只是少算，不会虚高。
"""

from __future__ import annotations

import json
import os
from functools import lru_cache

from modules.storage.connection import data_dir

CONFIG = os.path.join(str(data_dir()), "combat", "tune_break.json")


@lru_cache(maxsize=2)
def _config(path: str | None = None) -> dict[str, float]:
    p = path or CONFIG
    if not os.path.exists(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            raw = json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}
    out: dict[str, float] = {}
    for k, v in raw.items():
        if isinstance(v, (int, float)):
            out[k] = float(v)
        elif isinstance(v, dict) and v.get("value") is not None:
            out[k] = float(v["value"])
    return out


def of(character: str) -> float:
    """该角色的谐度破坏增幅。没配置的按 0。"""
    return _config().get(character, 0.0)
