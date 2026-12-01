"""
统一效果层：把武器、声骸套装、共鸣链、延奏全部收成一种东西，并且**带条件**。

为什么必须有这一层
------------------
四个来源的文本形态不同，但算伤害时它们是同一件事：

    武器·停驻之烟      共鸣解放伤害提升 40%
    套装·凌冽决断之心   共鸣技能伤害提升 22.5%
    延奏·散华          普攻伤害加深 38%
    共鸣链 3 阶         攻击提升 20%

前三者都限定伤害类型，第四者不限定。**条件不匹配就不能算进去** ——
把「共鸣技能 +22.5%」算进普攻伤害，结果会虚高，而且看不出问题。

为什么不用 `Buff` 直接算
------------------------
`Buff` 只知道"是什么"，不知道"从哪来"。而对比结果要给用户解释
「这 23% 是从哪来的」，所以每条效果必须带 `source`。
多包一层 `Effect` 比在 `Buff` 里塞一个 `source` 字段干净 ——
`Buff` 是**文本解析**的产物，不该关心它被哪个装备解析出来的。
"""

from __future__ import annotations

from dataclasses import dataclass

from modules.calc.sources import buff_parse as bp
from modules.calc.core.build import Build, resolve
from modules.storage import dao


@dataclass(frozen=True)
class Effect:
    """一条带来源和条件的加成。值都按百分数存（10 表示 10%）。"""
    zone: str
    value: float
    source: str
    damage_type: str | None = None
    element: str | None = None
    scope: str = "self"
    variant: str = "base"
    # 只对单次攻击 / 低频触发有效（「使该次攻击的暴击率提升80%，每25秒最多触发1次」）。
    # 默认**不计入** —— 按常驻算会虚高十几倍，而虚高比偏低危险：
    # 偏低会被"怎么这么弱"发现，虚高会被当真。
    conditional: bool = False
    # 时效：持续多少秒、多久能再触发、最多叠几层。
    # 这三项来自文本解析（`Buff`），不是配表 —— 配表里没有 buff 的时效。
    duration: float | None = None
    cooldown: float | None = None
    stacks: int = 1
    note: str = ""

    @property
    def uptime(self) -> float:
        """覆盖率 0~1。没有 CD 就是常驻。"""
        if not self.duration or not self.cooldown or self.cooldown <= 0:
            return 1.0
        return min(1.0, self.duration / self.cooldown)

    @property
    def full_value(self) -> float:
        """满层满覆盖的值。算"理论上限"时用。"""
        return self.value * max(self.stacks, 1)

    def timing_text(self) -> str:
        parts = []
        if self.duration:
            parts.append(f"{self.duration:g}秒")
        if self.cooldown:
            parts.append(f"CD{self.cooldown:g}秒")
        if self.stacks > 1:
            parts.append(f"{self.stacks}层")
        if self.duration and self.cooldown:
            parts.append(f"覆盖{self.uptime * 100:.0f}%")
        return " / ".join(parts)

    @property
    def label(self) -> str:
        s = ZONE_CN.get(self.zone, self.zone)
        cond = []
        if self.damage_type:
            cond.append(self.damage_type.replace("伤害", ""))
        if self.element:
            cond.append(self.element)
        return f"{'+'.join(cond)}{s}" if cond else s


ZONE_CN = {
    "atkPct": "攻击%", "atkFlat": "固定攻击",
    "hpPct": "生命%", "hpFlat": "固定生命",
    "defPct": "防御%", "defFlat": "固定防御",
    "critRate": "暴击率", "critDmg": "暴击伤害",
    "energyRegen": "共鸣效率",
    "bonusDmg": "增伤", "deepenDmg": "加深", "multBoost": "倍率",
    "defDown": "减防", "defPen": "无视防御", "resDown": "减抗",
    "dmgTakenInc": "易伤", "finalDmg": "最终伤害",
    "specialFinal1": "特殊乘区",
    # 这两个原来漏了：`buff_parse` 能解析出来，但界面上没有中文名，
    # 汇总表里直接消失（连同 gains 里那一项）。
    "resPen": "抗性穿透",
    "extraRatio": "额外倍率", "tuneBreakBoost": "谐度破坏增幅",
    "tuneStrainLayer": "集谐干涉层数", "unisonBoonLayer": "同奏增益层数",
    "healBonus": "治疗加成", "heal": "治疗量",
    "duration": "持续", "stacks": "层数",
    "interval": "间隔", "restore": "回能", "cap": "上限",
}

# 进面板的（改的是角色属性，不是伤害乘区）
PANEL_ZONES = frozenset({
    "atkPct", "atkFlat", "hpPct", "hpFlat", "defPct", "defFlat",
    "critRate", "critDmg", "energyRegen", "healBonus",
})

# 伤害乘区。
#
# 前四个是 1.x 就有的；后六个是 3.x 加的（易伤 / 最终 / 特殊 / 谐度 / 集谐 / 同奏）。
# **名字和社群引擎（代号 CC）的 action id 一模一样** —— 不是巧合：对拍时两边要
# 能直接对上，改名就等于给自己造一层翻译。
DAMAGE_ZONES = frozenset({
    "bonusDmg", "deepenDmg", "defDown", "defPen", "resDown", "multBoost",
    "dmgTakenInc", "finalDmg", "specialFinal1", "extraRatio", "resPen",
    "tuneBreakBoost", "tuneStrainLayer", "unisonBoonLayer",
})

_PANEL_FIELD = {
    "atkPct": "atk_pct", "atkFlat": "atk_flat",
    "hpPct": "hp_pct", "hpFlat": "hp_flat",
    "defPct": "def_pct", "defFlat": "def_flat",
    "critRate": "crit_rate", "critDmg": "crit_dmg",
    "energyRegen": "energy_regen", "healBonus": "heal_bonus",
}


def _to_effects(buffs, source: str) -> list[Effect]:
    out = []
    for b in buffs:
        if b.value is None:
            continue
        out.append(Effect(
            zone=b.zone, value=b.value, source=source,
            damage_type=b.damage_type, element=b.element,
            scope=b.scope, variant=b.variant,
            conditional=b.conditional, note=b.clause[:40],
            duration=b.duration, cooldown=b.cooldown, stacks=b.stacks,
        ))
    return out


def collect(build: Build, *, include_outro: bool = False) -> list[Effect]:
    """
    汇总一套配装的所有效果。

    `include_outro` 默认关闭：延奏的增益是**给下一位**的，施放者自己吃不到。
    算自己的伤害时把它算进来是最典型的错误之一。

    `refine` 只作用于武器特效 —— 声骸没有精炼，共鸣链没有精炼。
    """
    got = resolve(build)
    if got is None:
        return []
    _, weapon, traits = got
    out: list[Effect] = []

    # 技能树 6 种「属性伤害加成提升」节点：它们属于增伤区（bonusDmg），
    # 不进面板属性，之前被丢弃导致散华等 12 个角色各少 12% 属性增伤。
    from modules.calc.core.panel import TRAIT_ELEM_BONUS
    for t in traits or []:
        elem = TRAIT_ELEM_BONUS.get(t.name)
        if elem and t.value:
            out.append(Effect(
                zone="bonusDmg", value=float(t.value),
                source=f"技能树·{t.name}", element=elem,
            ))

    if weapon is not None:
        out += _to_effects(bp.weapon_buffs(weapon, build.refine),
                           f"武器·{weapon.name_cn}")

    if build.echo is not None:
        out += _to_effects(build.echo.entry_buffs(), "声骸词条")
        for e in build.echo.active_effects():
            out += _to_effects(
                bp.inline_buffs(dao.render_flat(e.desc, e.params)),
                f"套装·{e.set_name} {e.pieces}件")

    # 固有技能是点亮即常驻的被动，算自身伤害时必须进 ——
    # 漏了它，带「共鸣技能伤害提升20%」的角色会系统性偏低 20%
    from modules.calc.sources import passive as PA
    for p in PA.for_character(build.character):
        out += _to_effects(list(p.buffs), f"固有·{p.name}")

    # 共鸣链按解锁阶数过滤。不过滤 = 所有人都是满链，配装对比全部虚高，
    # 而且虚高得一致（排序看起来还对），最难发现的那种错。
    if build.chain > 0:
        from modules.calc.sources import chain as CH
        for c in CH.load(build.character):
            if c.level <= build.chain:
                out += _to_effects(list(c.buffs), f"共鸣链{c.level}阶·{c.name}")

    if include_outro:
        from modules.calc.sources import outro as O
        for o in O.load_all():
            if o.character == build.character:
                out += _to_effects(list(o.gains), f"延奏·{o.title}")

    return out


def _norm_tag(tag: str | None) -> str | None:
    """
    统一"X"和"X伤害"两种写法。

    两边来源不同，习惯也不同：**加成文本**里写「共鸣技能伤害加成提升20%」，
    解析出来是 `共鸣技能伤害`；而按槽位推出来的类别是 `共鸣技能`。
    直接比较永远不相等 —— 结果是**所有按类别限定的加成从来没生效过**，
    而且数字只是"略低"，看不出来。爱弥斯的「共鸣解放」类加成差 25%。
    """
    if isinstance(tag, str) and tag.endswith("伤害") and len(tag) > 2:
        return tag[:-2]
    return tag


def _as_tags(damage_type) -> frozenset[str]:
    """
    把"这一下算什么"统一成集合。

    **一次伤害可以同时属于多个标签**：震谐响应·光谱解析既是「共鸣技能」（类别），
    又是「震谐」（类型）。以前一个字符串装不下，只能二选一 ——
    选哪个都会让另一半限定加成失效，而且数字看起来只是"略低"，查不出来。
    """
    if damage_type is None:
        return frozenset()
    if isinstance(damage_type, str):
        return frozenset({_norm_tag(damage_type)})
    return frozenset(_norm_tag(x) for x in damage_type)


def matches(e: Effect, damage_type=None, element: str | None = None,
            action: str | None = None) -> bool:
    """
    条件匹配。规则是**限定条件必须被满足，未限定则通吃**：

        e 限定「共鸣技能伤害」 + 查「共鸣技能伤害」 → 算
        e 限定「共鸣技能伤害」 + 查「普攻伤害」      → 不算
        e 未限定             + 查任何类型             → 算

    第三行是关键：通用增伤（延奏「全伤害加深」）对所有类型都生效。
    但**不指定类型时（damage_type=None），限定类的效果一律不算** ——
    因为"没说算什么技能的伤害"就没法声称某种限定加成能吃到。

    `damage_type` 可以是字符串，也可以是**集合/元组**（类别 + 类型同时命中）。

    `action` 是这一步的**库内动作名**。它只用来兜住一类错位：
    加成写的是「重击·爱弥斯造成的伤害加深200%」，而这一招在技能描述里被声明成
    「共鸣解放伤害」——按类型比永远不相等，200% 就整条丢掉。
    名称对得上就认，因为**文案点的是这一招**，不是这个类别。
    """
    if e.damage_type and _norm_tag(e.damage_type) not in _as_tags(damage_type):
        if not (action and action.startswith(_norm_tag(e.damage_type) or "")):
            return False
    if e.element and e.element != element:
        return False
    return True


def filter_self(effects: list[Effect], *, include_outro: bool = False) -> list[Effect]:
    """
    过滤出「角色自己能吃到」的效果。

    `scope in ("next", "team_except_self")` 是给下一位/其他队友的加成
    （如锁暝固有、轻云出月 5 件、幽夜隐匿之帷 5 件、停驻之烟），施放者自己吃不到。
    `team`（全队）和 `self`（自身）可以吃到。
    仅当显式 `include_outro=True` 时放过延奏来源的效果。
    """
    out: list[Effect] = []
    for e in effects:
        if e.scope in ("next", "team_except_self"):
            if include_outro and e.source.startswith("延奏·"):
                out.append(e)
            continue
        out.append(e)
    return out


def panel_bonus(effects: list[Effect], *, include_conditional: bool = False) -> dict[str, float]:
    """
    面板类效果汇总成 `{字段: 值}`，直接喂 `compute_panel(extra=...)`。

    带 `damage_type` 限定的面板词条（如「重击·机兵暴击伤害提升300%」）只作用于该特定招式，
    不应进入全局面板。
    """
    out: dict[str, float] = {}
    up: dict[str, float] = {}
    for e in effects:
        if e.conditional and not include_conditional:
            continue
        if e.damage_type:
            continue
        f = _PANEL_FIELD.get(e.zone)
        if not f:
            continue
        if e.variant == "upgraded":
            up[f] = max(up.get(f, 0.0), e.value)
        else:
            out[f] = out.get(f, 0.0) + e.value
    for k, v in up.items():
        if not out.get(k):
            out[k] = v
    return out


def matched_crit_bonus(effects: list[Effect], *, damage_type=None,
                       element: str | None = None, action: str | None = None,
                       include_conditional: bool = False) -> tuple[float, float]:
    """
    收集「只对特定招式生效」的暴击率/暴伤加成（带 `damage_type` 的条目）。

    全局暴击/暴伤已经进入 `Panel`，这里只补充点名到招式的那部分，
    确保普通攻击不会泄露吃到「重击·机兵暴击伤害提升300%」，而打对应招式时能正常生效。
    """
    cr = cd = 0.0
    for e in effects:
        if not e.damage_type or e.zone not in ("critRate", "critDmg"):
            continue
        if e.conditional and not include_conditional:
            continue
        if not matches(e, damage_type, element, action):
            continue
        if e.zone == "critRate":
            cr += e.value
        else:
            cd += e.value
    return cr, cd


def zone_sums(effects: list[Effect], *, damage_type=None,
              element: str | None = None, action: str | None = None,
              include_conditional: bool = False) -> dict[str, float]:
    """
    按乘区求和，返回 `{zone: 总值}`。给算伤害用。

    和 `damage_zones` 的区别：那个返回**带条件标签**的明细（给人看"这 20% 限解放"），
    这个直接出可乘的数（给公式用）。两种需求混在一个返回值里必然有一边别扭。

    `include_conditional=False`（默认）时跳过只对单次攻击生效的加成。
    """
    out: dict[str, float] = {z: 0.0 for z in DAMAGE_ZONES}
    up: dict[str, float] = {}
    for e in effects:
        if e.zone not in DAMAGE_ZONES or not matches(e, damage_type, element, action):
            continue
        if e.conditional and not include_conditional:
            continue
        if e.variant == "upgraded":
            up[e.zone] = max(up.get(e.zone, 0.0), e.value)
        else:
            out[e.zone] = out.get(e.zone, 0.0) + e.value
    # 「提升至 X%」是**覆盖**，不是叠加；而且**默认取基础值**。
    # 参考实现把 `200%（提升至 400%）` 存成 value=200 并在名字里注明升级值 ——
    # 它的默认口径是"没触发升级"。我们以前取 max(200, 400)=400，
    # 等于默认处在升级态，凡是带"提升至"的加成都系统性偏高。
    for k, v in up.items():
        if not out.get(k):
            out[k] = v
    return out

