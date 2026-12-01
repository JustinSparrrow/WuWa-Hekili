"""
声骸配装：5 个槽位 → 面板加成 + 套装效果。

为什么槽位只记「cost + 套装 + 词条」而不记声骸名
------------------------------------------------
同 cost 同套装的声骸，词条池完全一样，具体是哪个（「鸣钟之龟」还是「无冠者」）
只影响技能描述，不影响面板和套装数值。而配装对比要的就是数值。

所以 `EchoSlot` 不存声骸名 —— 存了会让人以为它参与计算，其实不参与。
真要看声骸技能伤害，走 `echo.skill_params` 那条线（另一件事）。

每槽都有一个「底值」，很容易漏
------------------------------
带一个 4C 声骸固定给攻击 +150，3C 给 +100，1C 给生命 +2280。
这**不是主词条**，是白给的，和随机主词条叠加。数据在
`echo_main_stat` 里标 `is_fixed=1`，从库里取，不写死 —— 下个版本调了不用改代码。

词条分两条通路
--------------
- **属性类**（攻击%/暴击/充能）→ 面板，进 `Panel`
- **伤害类**（共鸣技能伤害加成 11.6%）→ 增伤区，是 `Buff`

这两类混在一起处理会算错：把伤害加成塞进面板当百分比，面板攻击会虚高；
反过来把攻击%当增伤区，暴击期望就丢了一项。
"""

from __future__ import annotations

from dataclasses import dataclass

from modules.calc.sources import buff_parse as bp
from modules.storage import dao

# 词条名 -> 面板字段。带 % 的是百分比，不带的是固定值。
#
# 「固定攻击」和「攻击」**都映射到 atk_flat**，但它们是两套叫法，不能只写一个：
#   声骸主词条/底值  叫「攻击」（4C 底值 +150）
#   声骸副词条       叫「固定攻击」（4 档：30/40/50/60）
# 只写「攻击」的话，副词条里那三条固定值会掉进「伤害类」分支，
# 变成一条 `bonusDmg` 的垃圾 buff，面板上则悄悄少了 5 条固定攻击。
STAT_FIELD = {
    "攻击%": "atk_pct",
    "攻击": "atk_flat",
    "固定攻击": "atk_flat",
    "生命%": "hp_pct",
    "生命": "hp_flat",
    "固定生命": "hp_flat",
    "防御%": "def_pct",
    "防御": "def_flat",
    "固定防御": "def_flat",
    "暴击率": "crit_rate",
    "暴击伤害": "crit_dmg",
    "共鸣效率": "energy_regen",
    "治疗效果加成": "heal_bonus",
}


@dataclass(frozen=True)
class EchoSlot:
    """一个声骸槽。`cost` 必填（决定底值），其余可空。"""
    cost: int
    set_name: str | None = None
    main: str | None = None                  # 主词条名，如 "暴击率"
    subs: tuple[tuple[str, float], ...] = ()  # 副词条 (名, 值)

    def label(self) -> str:
        return f"{self.cost}C" + (f"·{self.main}" if self.main else "")


@dataclass(frozen=True)
class EchoPlan:
    """
    一套 5 槽方案。空 `slots` 表示「不配声骸」—— 用来和「满配」对比差多少。

    件数按 `set_name` 统计，不按槽位数 —— 因为 2+2+1 这种混搭很常见，
    只看"有 5 个槽"会误判成 5 件套生效。
    """
    slots: tuple[EchoSlot, ...] = ()

    def set_counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for s in self.slots:
            if s.set_name:
                out[s.set_name] = out.get(s.set_name, 0) + 1
        return out

    def active_effects(self) -> list[dao.SetEffect]:
        """
        实际生效的套装效果：返回所有 `pieces <= 实际件数` 的档位（按件数升序）。

        鸣潮穿戴 5 件套时，2 件套与 5 件套效果**同时生效**；同时兼容 3 件套、1 件套。
        """
        counts = self.set_counts()
        out: list[dao.SetEffect] = []
        for name, n in counts.items():
            tiers = sorted(
                (e for e in dao.echo_set_effects(name) if e.pieces <= n),
                key=lambda e: e.pieces,
            )
            out.extend(tiers)
        return out

    # ---------------------------------------------------------------- 数值

    def base_flat(self) -> dict[str, float]:
        """
        底值。每槽按 cost 给固定攻击/生命，和主词条无关。
        从库里读 `is_fixed` 项，不写死数值。
        """
        out: dict[str, float] = {}
        cache: dict[int, list[dao.MainStat]] = {}
        for slot in self.slots:
            if slot.cost not in cache:
                cache[slot.cost] = [m for m in dao.list_main_stats(cost=slot.cost)
                                    if m.is_fixed]
            for m in cache[slot.cost]:
                f = STAT_FIELD.get(m.stat)
                if f:
                    out[f] = out.get(f, 0.0) + m.value
        return out

    def panel_bonus(self) -> dict[str, float]:
        """属性类加成：底值 + 主词条 + 副词条里属于面板的那部分。"""
        out = dict(self.base_flat())
        for slot in self.slots:
            if slot.main:
                f = STAT_FIELD.get(slot.main)
                if f:
                    v = _main_value(slot.cost, slot.main)
                    out[f] = out.get(f, 0.0) + v
            for name, value in slot.subs:
                f = STAT_FIELD.get(name)
                if f:
                    out[f] = out.get(f, 0.0) + value
        return out

    def panel_entries(self) -> list[tuple[str, str, float]]:
        """(来源, 字段, 值) 明细，给页面拆开看。"""
        out: list[tuple[str, str, float]] = []
        for slot_i, slot in enumerate(self.slots, 1):
            for m in dao.list_main_stats(cost=slot.cost):
                if m.is_fixed and STAT_FIELD.get(m.stat):
                    out.append((f"{slot_i}号位底值", STAT_FIELD[m.stat], m.value))
            if slot.main and STAT_FIELD.get(slot.main):
                out.append((f"{slot_i}号位主词条·{slot.main}",
                            STAT_FIELD[slot.main], _main_value(slot.cost, slot.main)))
            for name, value in slot.subs:
                if STAT_FIELD.get(name):
                    out.append((f"{slot_i}号位副词条·{name}", STAT_FIELD[name], value))
        return out

    # ---------------------------------------------------------------- buff

    def entry_buffs(self) -> list[bp.Buff]:
        """词条里的伤害加成（共鸣技能伤害加成 11.6% / 冷凝伤害加成 30%）。

        属性类词条（攻击%/暴击）不走这里 —— 它们进面板，见 `panel_bonus()`。
        """
        out: list[bp.Buff] = []
        for slot in self.slots:
            if slot.main and slot.main not in STAT_FIELD:
                b = _damage_stat_buff(slot.main, _main_value(slot.cost, slot.main))
                if b:
                    out.append(b)
            for name, value in slot.subs:
                if name not in STAT_FIELD:
                    b = _damage_stat_buff(name, value)
                    if b:
                        out.append(b)
        return out

    def set_buffs(self) -> list[bp.Buff]:
        """
        套装效果。用 `render_flat` 把一维 params 填进 desc，再走 `inline_buffs` ——
        和 wiki 文本同一条解析路径，不用再写一套。

        **注意这是上限估计**：5 件套常带触发条件（「施放共鸣技能时」「每1.5秒」），
        现在当无条件记。直接拿去做稳定 DPS 会偏高，做配装对比则两边同样偏高、
        相对差异仍然可用。
        """
        out: list[bp.Buff] = []
        for e in self.active_effects():
            out.extend(bp.inline_buffs(dao.render_flat(e.desc, e.params)))
        return out

    def buffs(self) -> list[bp.Buff]:
        """词条 + 套装，不分来源的合集。"""
        return self.entry_buffs() + self.set_buffs()


def _main_value(cost: int, stat: str) -> float:
    """主词条满级值。不在池子里返回 0 —— 配错名时宁可少算也不要抛异常。"""
    for m in dao.list_main_stats(cost=cost):
        if m.stat == stat and not m.is_fixed:
            return m.value
    return 0.0


def _damage_stat_buff(stat: str, value: float) -> bp.Buff | None:
    """
    「共鸣技能伤害加成」「冷凝伤害加成」→ Buff。

    这两类只差在限定词：前者的限定是技能类型，后者是元素。
    复用 buff_parse 的判定函数，避免在这里再写一份映射表。
    """
    if not value:
        return None
    dtype = bp._damage_type_of(stat)
    elem = bp._element_of(stat)
    if not dtype and not elem and "伤害" not in stat:
        return None
    zone = "bonusDmg" if "加成" in stat or "提升" in stat else "bonusDmg"
    return bp.Buff(zone=zone, value=value, clause=stat,
                   damage_type=dtype, element=elem)


# ---------------------------------------------------------------- 便利构造

STANDARD_COSTS = (4, 3, 3, 1, 1)


def _tier_value(name: str, tier: int, tiers: dict[str, list[float]]) -> float:
    """
    取副词条第 tier 档。`tier=-1` 是最高档。

    档位数**不统一**（多数 8 档，固定攻防只有 4 档），所以不能按 len() 算比例，
    只能 clamp 到有效范围。要第 5 档但只有 4 档时，取最高档而不是报错 ——
    配装器上少一档比崩掉有用。
    """
    vals = tiers.get(name)
    if not vals:
        return 0.0
    if tier < 0:
        return vals[-1]
    return vals[min(tier, len(vals) - 1)]


def standard_plan(set_name: str, main_stats: dict[int, str] | None = None,
                  sub_stats: list[tuple[str, float]] | None = None,
                  *, tier: int = -1) -> EchoPlan:
    """
    造一套标准 5 槽（1×4C + 2×3C + 2×1C）。

    `sub_stats` 是**单槽**的副词条，会给每个槽都套一份 —— 这是"上限配装"的
    算法：5 个槽都洗满同一组词条。现实里洗不到，但对比上限时这样最公平。

    `tier` 指定档位：`-1`（默认）最高档，`0~7` 指定档，超出自动 clamp。
    传 `sub_stats=[("攻击%", 0), ("暴击率", 0)]` + `tier=3` 就是"每槽都是第 4 档"，
    用来算"中等词条水平"的参考值。
    """
    mains = main_stats or {}
    tiers = dao.sub_stat_tiers()

    slots = []
    for cost in STANDARD_COSTS:
        subs = []
        for name, value in (sub_stats or []):
            # value 非 0 就用它（手工指定），否则查档位表
            subs.append((name, value if value else _tier_value(name, tier, tiers)))
        slots.append(EchoSlot(cost=cost, set_name=set_name,
                              main=mains.get(cost), subs=tuple(subs)))
    return EchoPlan(slots=tuple(slots))


def slot_from_dict(d: dict) -> EchoSlot:
    """
    从结构化字典造一个槽。兼容外部配装格式：

        {"cost": 4,
         "mainStat": {"type": "暴击率", "value": 22},
         "substats": [{"type": "暴击率", "value": 8.1}, ...],
         "set": "凌冽决断之心"}

    `secondMainStat`（底值）**不从这里读** —— 它是 cost 决定的固定值，
    从库里查，配装里填了也不用（填错反而会算错）。
    """
    main = d.get("mainStat") or d.get("main") or {}
    if isinstance(main, str):
        main_name = main
    else:
        main_name = main.get("type") or main.get("name")

    subs = []
    for s in d.get("substats") or d.get("subs") or []:
        if isinstance(s, dict):
            subs.append((s.get("type") or s.get("name"), float(s.get("value") or 0)))
        elif isinstance(s, (list, tuple)) and len(s) == 2:
            subs.append((s[0], float(s[1])))

    return EchoSlot(cost=int(d.get("cost") or 1),
                    set_name=d.get("set") or d.get("set_name"),
                    main=main_name, subs=tuple(subs))


def plan_from_dict(d: dict, default_set: str | None = None) -> EchoPlan:
    """
    从结构化配装造一套。给"玩家自己的配装"和外部数据对接用。

    两种输入都吃：
        {"slots": [...]}           —— 完整方案
        {"plan": {"slots": [...]}} —— 外部接口常见的外层包一层

    `default_set` 用于槽里没写套装名的情况 —— 5 件套配装通常只在外面写一次。
    """
    if "plan" in d and isinstance(d["plan"], dict):
        d = d["plan"]
    slots = []
    for s in d.get("slots") or []:
        slot = slot_from_dict(s)
        if slot.set_name is None and default_set:
            slot = EchoSlot(cost=slot.cost, set_name=default_set,
                            main=slot.main, subs=slot.subs)
        slots.append(slot)
    return EchoPlan(slots=tuple(slots))



def auto_plan(set_name: str, element: str | None = None, *,
              crit_main: str = "暴击伤害",
              subs: list[str] | None = None,
              tier: int = -1) -> EchoPlan:
    """
    按角色属性自动配一套**满档**声骸。

    这是"理论最优"，不是"现实可得" —— 5 个槽的副词条全按最高档给。
    用途是配装方案之间横向比（两边假设一样，差异才有意义），
    不要拿它的绝对值说"我能打这么多"。

    主词条的选择：
    - 4C：暴击伤害（暴击率已经够高时更划算；暴击率不够就传 `crit_main="暴击率"`）
    - 3C：角色元素的伤害加成（`element` 不给就退回攻击%）
    - 1C：攻击%

    副词条默认 暴击率/暴击伤害/攻击%/共鸣效率 —— 这是主 C 的通用四件套。
    **组队计算时所有人用同一套**（`subs` + `tier` 一致），把词条这个变量钉死，
    剩下的差异才只来自配队本身。
    """
    main3 = f"{element}伤害加成" if element else "攻击%"
    sub_names = subs or ["暴击率", "暴击伤害", "攻击%", "共鸣效率"]
    return standard_plan(
        set_name,
        main_stats={4: crit_main, 3: main3, 1: "攻击%"},
        sub_stats=[(n, 0) for n in sub_names],
        tier=tier,
    )
