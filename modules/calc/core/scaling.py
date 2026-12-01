"""
伤害的缩放属性：这段伤害乘的是攻击、生命上限，还是防御。

为什么必须单独一层
------------------
`panel.atk × 倍率` 是绝大多数角色的写法，但**不是全部**。
卡提希娅普攻第一段倍率只有 2.41% —— 按攻击算 90 级打出来个位数伤害，
按生命上限算才正常。这类角色要是用攻击算，结果会低一个数量级，
而且**不报错**，只是"这个角色怎么这么弱"。

数据从哪来（这是本模块最脆弱的地方）
------------------------------------
**wiki 和 nanoka 都不写缩放属性。**

    wiki 的技能页只显示百分比（`4.78%`），不显示基数
    解包 params 也只有数值，没有 scaling 字段
    文本里出现的「XX%生命上限」全是治疗/护盾量，不是伤害缩放

所以这一层只能**人工维护**，配置在 `data/combat/scaling.json`：

    {"卡提希娅": "hp", "莫宁": "def"}

没写的角色一律按 `attack` —— 这是安全默认（61 个角色里绝大多数确实是攻击）。
写错的表现是伤害差一个数量级，不会崩，所以每条都要能追溯来源。

怎么自己核实
------------
进游戏看角色详情页的技能描述，或者打一下看伤害数字量级：
- 攻击缩放：`面板攻击 × 倍率`
- 生命缩放：`面板生命 × 倍率`（生命值通常是攻击的 20~60 倍）
两者差两个数量级，很好分辨。
"""

from __future__ import annotations

import json
import os
from functools import lru_cache

from modules.storage.connection import data_dir

CONFIG = os.path.join(str(data_dir()), "combat", "scaling.json")

# 缩放属性 → 面板里取哪个字段
SCALING_FIELD = {
    "attack": "atk",
    "hp": "hp",
    "def": "defense",
}

SCALING_CN = {
    "attack": "攻击",
    "hp": "生命上限",
    "def": "防御",
}


@lru_cache(maxsize=2)
def _config(path: str | None = None) -> dict[str, str]:
    p = path or CONFIG
    if not os.path.exists(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            raw = json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}
    # 允许写成 {"角色": "hp"} 或 {"角色": {"scaling": "hp", "source": "..."}}
    out = {}
    for k, v in raw.items():
        if isinstance(v, str):
            out[k] = v
        elif isinstance(v, dict) and v.get("scaling"):
            out[k] = v["scaling"]
    return out


@lru_cache(maxsize=2)
def _overrides(path: str | None = None) -> dict[str, dict[str, str]]:
    """
    按技能类型覆盖的缩放属性。形如：

        {"莫宁": {"scaling": "attack", "overrides": {"共鸣解放": "def"}}}

    为什么需要它：**缩放属性可能是 per-skill 的**。
    莫宁只有「治疗与共鸣解放」按防御，普攻/重击/变奏/技能仍按攻击 ——
    全角色一刀切会让她的普攻虚高 5 倍（def 1563 vs atk 287.5）。
    """
    p = path or CONFIG
    if not os.path.exists(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            raw = json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}
    out: dict[str, dict[str, str]] = {}
    for k, v in raw.items():
        if isinstance(v, dict):
            ov = {kk: vv for kk, vv in (v.get("overrides") or {}).items()
                  if vv in SCALING_FIELD}
            if ov:
                out[k] = ov
    return out


def _as_tags(tags) -> list[str]:
    if not tags:
        return []
    return [tags] if isinstance(tags, str) else [str(x) for x in tags]


def of(character: str, damage_type=None) -> str:
    """
    该角色的伤害缩放属性。没配置的按攻击。

    `damage_type` 可以给单个字符串或集合（`共鸣解放` / {"重击", "光噪效应"}）。
    给了就**先查按类型的覆盖**，命中即用；否则退回角色级配置。
    """
    for tag in _as_tags(damage_type):
        hit = _overrides().get(character, {}).get(tag)
        if hit:
            return hit
    v = _config().get(character, "attack")
    return v if v in SCALING_FIELD else "attack"


def base_value(panel, scaling: str) -> float:
    """
    从面板里取缩放基数。

    `char_level` 之类的东西不在这里 —— 这一层只回答"乘哪个数"。
    """
    field = SCALING_FIELD.get(scaling, "atk")
    return float(getattr(panel, field, 0.0) or 0.0)


def describe(character: str, damage_type=None) -> str:
    """`攻击` / `生命上限` / `防御`，给输出用。"""
    return SCALING_CN.get(of(character, damage_type), "攻击")


def unknown_but_suspicious(character: str, first_hit_pct: float | None = None) -> str:
    """
    一个粗糙的"可能是非攻击缩放"提示。

    判据只有一条：**常态攻击第一段倍率 < 8%**。
    攻击缩放的角色没有这么低的（最低的散华也是 48%），
    低到这个量级只可能是拿生命/防御当基数。

    宁可多提示一条让人去核，也不要静默按攻击算错 —— 后者没人会发现。
    """
    if character in _config():
        return ""
    if first_hit_pct is not None and first_hit_pct < 8:
        return f"{character} 第一段只有 {first_hit_pct:.2f}%，疑似非攻击缩放，请核实"
    return ""
