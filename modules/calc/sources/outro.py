"""
延奏技能的结构化视图 —— 谁给谁什么，给多少。

为什么单独一个模块
------------------
延奏是鸣潮写轴的核心：切人打延奏，把增益留给下一个站场的人。所以它有两个
完全不同的用途，混在一起会算错：

- **增益型**（`全伤害加深25%`）→ 属于「队友能吃到多少」，是组队计算的输入
- **伤害型**（`造成795%攻击的热熔伤害`）→ 属于「自己这一段打多少」，是轴伤害的输入

一条延奏可能两者都是（相里要：给下一位一个「命中即造成237%伤害」的触发效果）。

数据从哪来
----------
`data/combat/wiki_skills.json`（`factory/wiki_outro_fetcher.py` 抓的）。
解包源的延奏 `params` 是空数组，数值只能从 wiki 来 —— wiki 是编辑者照游戏填的，
数值直接内联在句子里。

名字对不上怎么办
----------------
wiki 把漂泊者按性别分成 8 条（`漂泊者-男-导电`），库里合并成 4 条
（`漂泊者·导电`）。实测男女两版文本**逐字一致**，所以映射时任取一条。

读文件不走 dao
--------------
dao 是 SQL 出口，这里读的是 JSON 原料 —— 用 `storage.connection.data_dir()`
拿路径，不自己拼。依赖方向仍然是 `calc → storage`。
"""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from dataclasses import dataclass

from modules.calc.sources import buff_parse as bp
from modules.storage.connection import data_dir

SRC = os.path.join(str(data_dir()), "combat", "wiki_skills.json")

_SCOPE_ORDER = ("next", "team", "team_except_self", "self")


def db_name(wiki_name: str) -> str:
    """wiki 角色名 → 库里的角色名。目前只有漂泊者需要转换。"""
    m = re.match(r"漂泊者-(男|女)-(.+)", wiki_name)
    if m:
        return f"漂泊者·{m.group(2)}"
    return wiki_name


def skill_title(text: str) -> str:
    """
    从正文里剥出技能名。

    wiki 的延奏 tab 结构是 `技能名\\n\\n描述`，但有些条目是 `延奏技能: XXX\\n\\nXXX\\n\\n描述`，
    名字会重复两遍。取第一行、去掉 `延奏技能:` 前缀即可。
    """
    first = (text or "").splitlines()[0].strip() if text else ""
    return re.sub(r"^延奏技能\s*[:：]\s*", "", first)


@dataclass(frozen=True)
class Outro:
    character: str            # 库里的名字
    wiki_name: str            # wiki 原名（排查映射问题时要看这个）
    title: str                # 延奏技能名
    text: str
    buffs: tuple[bp.Buff, ...] = ()
    damage: dict | None = None
    scope: str = "self"

    @property
    def gains(self) -> tuple[bp.Buff, ...]:
        """
        只留真乘区且有数值的 —— 拐力和 summary 用。

        **排除 `multBoost`**：那是延奏**自身伤害**的倍率提升
        （菲比「赦罪状态：伤害倍率提升255%」），不是交给队友的增益。
        混进拐力会虚高，而且它属于 `outro_damage()` 那条线，两边都算就是重复。
        条件性的（「该次攻击」）保留在 gains 里 —— 由 effects 层决定要不要计入。
        """
        return tuple(b for b in self.buffs
                     if b.is_multiplier and b.value is not None
                     and b.zone != "multBoost")

    @property
    def kind(self) -> str:
        """
        四分类。`state` 不是失败 —— 它表示「效果写在状态描述里、没有可直接取的
        百分比」，这批要么单独建规则，要么人工补，但必须显式标出来而不是静默为零。
        """
        has_gain = bool(self.gains)
        has_dmg = self.damage is not None
        if has_gain and has_dmg:
            return "both"
        if has_gain:
            return "gain"
        if has_dmg:
            return "damage"
        return "state"

    def gain_text(self) -> str:
        """
        把增益压成一行：`全伤害加深 25%`。

        同一效果的基础值和「提升至」值合成一条显示（`15%（强化 40%）`）——
        分开列会让人以为能叠，实际只能取一。
        """
        if not self.gains:
            return "—"
        grouped: dict[str, dict[str, float]] = {}
        for b in self.gains:
            scope = b.damage_type.replace("伤害", "") if b.damage_type else (b.element or "全")
            key = f"{scope}{ZONE_CN.get(b.zone, b.zone)}"
            slot = grouped.setdefault(key, {"base": 0.0, "up": 0.0})
            slot["base" if b.variant == "base" else "up"] = \
                max(slot["base" if b.variant == "base" else "up"], b.value)
        parts = []
        for key, v in grouped.items():
            if v["up"]:
                parts.append(f"{key} {v['base']:g}%（强化 {v['up']:g}%）")
            else:
                parts.append(f"{key} {v['base']:g}%")
        return " / ".join(parts)

    def target_text(self) -> str:
        return bp.SCOPE_CN.get(self.scope, self.scope)


ZONE_CN = {
    "deepenDmg": "伤害加深",
    "bonusDmg": "伤害加成",
    "atkPct": "攻击",
    "hpPct": "生命",
    "defPct": "防御",
    "critRate": "暴击率",
    "critDmg": "暴击伤害",
    "energyRegen": "共鸣效率",
    "defPen": "无视防御",
    "resDown": "减抗",
    "healBonus": "治疗加成",
}


def _build(wiki_name: str, rec: dict) -> Outro | None:
    text = rec.get("outro") or ""
    if not text:
        return None
    buffs = tuple(bp.text_buffs(text))
    return Outro(
        character=db_name(wiki_name),
        wiki_name=wiki_name,
        title=skill_title(text),
        text=text,
        buffs=buffs,
        damage=bp.outro_damage(text),
        scope=bp.detect_scope(text),
    )


@lru_cache(maxsize=4)
def _load_cached(path: str) -> tuple[Outro, ...]:
    """
    真正的解析，按路径缓存。

    为什么必须缓存：`support.profile()` 是「遍历所有延奏找一个角色」，
    `effects.collect()` 是「每次汇总都取一遍延奏」，而 `compare.rank()`
    会对同一角色的二十多把武器各调一次 `collect` —— 不缓存就是二十多次
    完整 JSON 解析 + 正则。实测 `all_profiles()` 从 0.72s 降到 0.02s。

    返回 tuple 而不是 list：缓存对象会被多个调用方共享，
    可变对象一旦被就地改过，后面所有人拿到的都是脏数据。
    """
    if not os.path.exists(path):
        return ()
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)

    out: dict[str, Outro] = {}
    for name, rec in raw.items():
        o = _build(name, rec)
        if o is None:
            continue
        out.setdefault(o.character, o)
    return tuple(sorted(out.values(), key=lambda o: (-len(o.gains), o.character)))


def load_all(path: str | None = None) -> list[Outro]:
    """
    全部延奏。同一个角色名只留一条 —— 漂泊者男女两版文本一致，
    不去重会在报表里出现两行一模一样的数据。

    每次返回**新的 list**（元素是共享的不可变对象），调用方可以放心排序/过滤。
    """
    return list(_load_cached(path or SRC))


def by_scope(outros: list[Outro] | None = None) -> dict[str, list[Outro]]:
    """按作用域分组 —— 组队计算只关心 next / team / team_except_self。"""
    outros = outros if outros is not None else load_all()
    groups: dict[str, list[Outro]] = {}
    for o in outros:
        groups.setdefault(o.scope, []).append(o)
    return {k: groups[k] for k in _SCOPE_ORDER if k in groups} | \
           {k: v for k, v in groups.items() if k not in _SCOPE_ORDER}

