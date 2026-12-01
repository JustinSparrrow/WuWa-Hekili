"""
单段伤害计算：把面板、乘区、敌人参数合成一个数，并且**每一步都能溯源**。

为什么要出「明细」而不只是「结果」
----------------------------------
"这套配装打 8734" 这句话无法验证。有用的是：

    攻击      1754        ← 面板
    × 倍率    300%        ← 技能
    × 增伤    1.76        ← 共鸣技能+76%
    × 加深    1.00
    × 暴击    1.24        ← 暴击 52.5% / 暴伤 271%
    × 防御    0.501       ← 90 级打 90 级
    × 抗性    0.90        ← 10% 抗性
    = 8694

漏了哪一项、哪一项算错了，一眼能看出来。只给结果就只能靠"感觉不对"。

和 `compare.py` 的关系
----------------------
compare 问的是"哪套更好"，damage 问的是"这套打多少"。
前者把防御/抗性约掉（同一角色同一敌人，两套配装这两项一样），
后者必须算。所以 compare 调这里的函数时传 `enemy=None`，防御区回 1.0。
**公式只有这一份**，compare 不另写。

「视为 XX 伤害」这个改写
-----------------------
仇远的延奏：「造成 100%攻击的气动伤害，**此次伤害视为声骸技能伤害**」。
这类描述会改变伤害归属 —— 它吃「声骸技能增伤」而不是「气动增伤」。
不处理的话，带声骸增伤的配装会被系统性低估。见 `effective_damage_type()`。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from modules.calc.sources import effects as E
from modules.calc.core.build import Build, resolve
from modules.calc.core.panel import compute_panel
from modules.calc.sources import action_type as AT
from modules.calc.core.zones import (bonus_multiplier, deepen_multiplier, crit_expectation,
                        defense_multiplier, enemy_defense, resist_multiplier,
                        tune_strain_multiplier, unison_multiplier,
                        vuln_multiplier)

# 「此次伤害视为声骸技能伤害」「该伤害视为共鸣解放伤害」
_AS_TYPE_RE = re.compile(r"(?:此次|该|本)?伤害视为\s*([\u4e00-\u9fa5]{2,6}伤害)")


@dataclass(frozen=True)
class Enemy:
    """敌人参数。默认 90 级 10% 抗性 —— 大世界普通怪的常见值。"""
    level: int = 90
    res: float = 10.0


@dataclass(frozen=True)
class DamageResult:
    """一段伤害的完整拆解。所有乘区单独留一份，页面和终端都能用。"""
    total: float = 0.0
    #: 未取整的原始值。**中间量必须用它** —— `total` 是给人看的（1 位小数），
    #: 拿它去乘倍率会把误差放大：每 100% 差 0.05，12000% 的招式就差 6 点。
    raw: float = 0.0
    atk: float = 0.0
    base_atk: float = 0.0       # 角色白值 + 武器白值，未加成
    motion: float = 0.0
    scaling: str = "attack"     # 这段伤害乘的是什么属性
    st_base: float = 0.0        # 实际参与相乘的基数（攻击 / 生命 / 防御）
    bonus: float = 0.0          # 增伤，百分数
    deepen: float = 0.0         # 加深，百分数
    def_down: float = 0.0
    def_pen: float = 0.0
    res_down: float = 0.0
    # 3.x 追加的乘区。默认值即"没有"，不影响老调用方。
    dmg_taken_inc: float = 0.0  # 易伤（对敌）
    final: float = 0.0          # 最终伤害
    special1: float = 0.0       # 特殊乘区（倍率的提升等）
    tune_break_boost: float = 0.0
    tune_strain_layers: float = 0.0
    unison_layers: float = 0.0
    extra_ratio: float = 0.0     # 「额外倍率」：加到倍率上，不是乘区
    res_pen: float = 0.0         # 抗性穿透（和减抗 res_down 是两回事）
    crit_rate: float = 0.0
    crit_dmg: float = 0.0
    energy_regen: float = 100.0  # 不参与伤害，但对比时要看
    def_mult: float = 1.0
    res_mult: float = 1.0
    damage_type: str | None = None
    element: str | None = None
    steps: list[tuple[str, str]] = field(default_factory=list)

    @property
    def crit_mult(self) -> float:
        return crit_expectation(self.crit_rate, self.crit_dmg)


def effective_damage_type(desc: str | None, fallback: str | None = None) -> str | None:
    """
    技能文案里的「视为 XX 伤害」会改写伤害归属。

    这是**伤害类型判定链**的第 1 层（最高优先级）：文案明说了就以文案为准，
    不要靠技能 slot 去猜。我们数据库里的 `skill_slot` 只知道技能从哪个页签来，
    而「视为声骸技能伤害」的延奏，页签是延奏，伤害归属却是声骸。
    """
    if desc:
        m = _AS_TYPE_RE.search(desc)
        if m:
            return m.group(1)
    return fallback


def _merge_panel(*dicts: dict | None) -> dict[str, float]:
    """多份面板加成相加。**不能用一个覆盖另一个** —— 声骸和武器各自都给攻击%。"""
    out: dict[str, float] = {}
    for d in dicts:
        for k, v in (d or {}).items():
            out[k] = out.get(k, 0.0) + v
    return out


def compute(build: Build, *, motion: float = 100.0,
            damage_type=None, element: str | None = None,
            enemy: Enemy | None = None, include_outro: bool = False,
            defense_ignored: bool = False,
            extra_effects: list | None = None,
            action: str | None = None,
            enemy_kind: str = "精英怪", hits: int = 1) -> DamageResult | None:
    """
    一套配装、一个技能的期望伤害。

    `damage_type` 可以是字符串，也可以是**标签集合**：一次伤害同时属于
    类别（共鸣技能）和类型（震谐）时，两类限定加成都要能命中（见 effects.matches）。

    `motion` 是倍率（百分数，300 表示 300%）。默认 100% —— 这样返回值的
    大小就等于"每 100% 倍率打多少"，方便把不同技能横向比。
    `enemy=None` 或 `defense_ignored=True` 时防御区记 1.0（只比相对差异时用）。

    `action` 是这一步的库内动作名（`重击·爱弥斯·二段蓄力伤害`）。传了它，
    `zone_sums` 就能把「重击·爱弥斯造成的伤害加深 200%」这种**点名到招式**的加成
    认出来 —— 哪怕这招在技能描述里被声明成「共鸣解放伤害」。
    不传也不报错，只是这类加成会被漏掉。

    `extra_effects` 是**别人给的加成**（队友延奏、未来还有队伍光环）。
    它们和自身效果走同一条匹配逻辑：条件不符的自动被排除，面板类自动进面板。
    组队计算唯一的入口就是这里 —— 不要为"有队友"另写一条乘法链，
    那样两套条件判断迟早不一致。
    """
    got = resolve(build)
    if got is None:
        return None
    ch, weapon, traits = got

    effs = E.filter_self(
        E.collect(build, include_outro=include_outro),
        include_outro=include_outro,
    )
    if extra_effects:
        effs = effs + list(extra_effects)
    echo_panel = build.echo.panel_bonus() if build.echo else None
    echo_detail = build.echo.panel_entries() if build.echo else None

    panel = compute_panel(
        ch, weapon, traits, include_traits=True,
        extra=_merge_panel(echo_panel, E.panel_bonus(effs)),
        extra_detail=echo_detail,
    )

    dt = damage_type
    el = element if element is not None else ch.element
    zones = E.zone_sums(effs, damage_type=dt, element=el, action=action)

    # 谐度破坏增幅是**角色属性**，不在技能/武器/声骸里，所以单独加。
    # 集谐区（直伤也吃）和谐度区（只作用于偏谐）都要用它。
    from modules.calc.core import tune_break as TB
    zones["tuneBreakBoost"] = zones.get("tuneBreakBoost", 0.0) + TB.of(build.character)

    # 偏谐（震谐 / 集谐）**走另一条公式**：基值是敌人系数，不吃增伤和双暴，
    # 但吃谐度区 —— 和直伤恰好相反。混着算会同时多算面板、少算谐度。
    tags = {dt} if isinstance(dt, str) else set(dt or ())
    if any(AT.is_pixie(x) for x in tags):
        return _compute_pixie(
            build, panel, zones, motion=motion, element=el, damage_type=dt,
            enemy=enemy, enemy_kind=enemy_kind, hits=hits,
            defense_ignored=defense_ignored)

    bonus = zones.get("bonusDmg", 0.0)
    deepen = zones.get("deepenDmg", 0.0)
    def_down = zones.get("defDown", 0.0)
    def_pen = zones.get("defPen", 0.0)
    res_down = zones.get("resDown", 0.0)
    res_pen = zones.get("resPen", 0.0)
    # 3.x 的六个区。没解析到值时都是 0，乘区因子为 1 —— 和老口径完全一致。
    dmg_taken_inc = zones.get("dmgTakenInc", 0.0)
    final = zones.get("finalDmg", 0.0)
    # 「伤害倍率提升 X%」在参考实现里是 specialFinal1（特殊乘区 1+X%）。
    # 以前我们把它单独记成 `multBoost` 却**没有任何乘区消费它** —— 全库 114 条
    # 共鸣链加成因此被静默丢掉（琳奈一链「幻光折跃倍率提升120%」就是其中之一）。
    special1 = zones.get("specialFinal1", 0.0) + zones.get("multBoost", 0.0)
    tune_boost = zones.get("tuneBreakBoost", 0.0)
    tune_layers = zones.get("tuneStrainLayer", 0.0)
    unison_layers = zones.get("unisonBoonLayer", 0.0)

    # 缩放属性：绝大多数角色乘攻击，但生命/防御缩放的角色乘错了会差 20~60 倍。
    # 见 calc/scaling.py —— 那个配置是人工维护的，默认 attack。
    from modules.calc.core import scaling as SC
    # 按**伤害类型**查，因为缩放可能是 per-skill 的（莫宁：只有共鸣解放按防御）
    sc = SC.of(build.character, dt)
    base = SC.base_value(panel, sc)

    # 「额外倍率」(extraRatio) 是**加到倍率上**，不是乘区。
    # 以前这里写死 `base * motion / 100`，把解析出来的 extraRatio 静默丢了 ——
    # 偏谐分支（_compute_pixie）传了，直伤链路漏了，两边口径不一致还没人发现。
    extra_ratio = zones.get("extraRatio", 0.0)
    eff_motion = motion + extra_ratio * max(hits, 1)
    d = base * (eff_motion / 100)
    d *= deepen_multiplier(deepen)
    d *= bonus_multiplier(bonus)
    d *= vuln_multiplier(dmg_taken_inc)
    d *= tune_strain_multiplier(tune_boost, tune_layers)
    # 谐度区只作用于偏谐伤害，不进直伤链（见 zones.tune_break_multiplier）
    d *= unison_multiplier(unison_layers)
    d *= 1 + final / 100
    if special1:
        d *= 1 + special1 / 100
    extra_cr, extra_cd = E.matched_crit_bonus(effs, damage_type=dt, element=el, action=action)
    eff_cr = round(panel.crit_rate + extra_cr, 2)
    eff_cd = round(panel.crit_dmg + extra_cd, 2)
    cm = crit_expectation(eff_cr, eff_cd)
    d *= cm

    if enemy is not None:
        dm = (1.0 if defense_ignored
              else defense_multiplier(enemy_defense(enemy.level), 90, def_down, def_pen))
        rm = resist_multiplier(enemy.res, res_pen, res_down)
    else:
        dm = rm = 1.0
    d *= dm
    d *= rm

    steps = [
        (SC.SCALING_CN.get(sc, "攻击"), f"{base:g}"),
        ("倍率", f"{motion:g}%" + (f" + 额外 {extra_ratio:g}%×{max(hits, 1)}"
                                    if extra_ratio else "")),
        ("增伤", f"+{bonus:g}% → ×{bonus_multiplier(bonus):.3f}"),
        ("加深", f"+{deepen:g}% → ×{deepen_multiplier(deepen):.3f}"),
        ("易伤", f"+{dmg_taken_inc:g}%"),
        ("最终", f"+{final:g}%"),
        ("谐度", f"+{tune_boost:g}%") if tune_boost else ("谐度", "无"),
        ("集谐", f"{tune_layers:g} 层") if tune_layers else ("集谐", "无"),
        ("同奏", f"{unison_layers:g} 层") if unison_layers else ("同奏", "无"),
        ("暴击", f"{eff_cr:g}% / {eff_cd:g}% → ×{cm:.3f}"),
        ("防御", "无视（1.0）" if (enemy and defense_ignored)
                 else (f"×{dm:.3f}" if enemy else "不计（只看相对）")),
        ("抗性", f"×{rm:.3f}" if enemy else "不计（只看相对）"),
    ]

    return DamageResult(
        total=round(d, 1), raw=d, atk=panel.atk, base_atk=panel.base_atk, motion=motion,
        scaling=sc, st_base=base,
        bonus=bonus, deepen=deepen, def_down=def_down, def_pen=def_pen, res_down=res_down,
        dmg_taken_inc=dmg_taken_inc, final=final, special1=special1,
        tune_break_boost=tune_boost, tune_strain_layers=tune_layers,
        unison_layers=unison_layers, extra_ratio=zones.get("extraRatio", 0.0),
        res_pen=res_pen,
        crit_rate=eff_cr, crit_dmg=eff_cd,
        energy_regen=panel.energy_regen,
        def_mult=round(dm, 4), res_mult=round(rm, 4),
        damage_type=dt, element=el, steps=steps,
    )


def _compute_pixie(build: Build, panel, zones: dict, *, motion: float,
                   element: str | None, damage_type, enemy: "Enemy | None",
                   enemy_kind: str, hits: int = 1,
                   defense_ignored: bool = False) -> DamageResult:
    """偏谐分支。单独一个函数，免得和直伤那串乘区混在一起看花眼。"""
    from modules.calc.core import zones as Z

    coeff = Z.PIXIE_COEFF.get(enemy_kind, Z.PIXIE_COEFF[Z.PIXIE_COEFF_DEFAULT])
    level = enemy.level if enemy else None
    res = enemy.res if enemy else 10.0
    def_down = zones.get("defDown", 0.0)
    def_pen = zones.get("defPen", 0.0)
    res_pen = zones.get("resPen", 0.0)
    res_down = zones.get("resDown", 0.0)
    if enemy is not None:
        dm = (1.0 if defense_ignored
              else Z.defense_multiplier(Z.enemy_defense(level), 90, def_down, def_pen))
        rm = Z.resist_multiplier(res, res_pen, res_down)
    else:
        dm = rm = 1.0
    d = Z.pixie_damage(
        coeff, motion, extra_ratio=zones.get("extraRatio", 0.0), hits=max(hits, 1),
        deepen=zones.get("deepenDmg", 0.0),
        dmg_taken_inc=zones.get("dmgTakenInc", 0.0),
        enemy_level=(None if defense_ignored else level),
        enemy_res=res,
        def_down=def_down, def_pen=def_pen, res_down=res_down, res_pen=res_pen,
        tune_break_boost=zones.get("tuneBreakBoost", 0.0),
        tune_strain_layers=zones.get("tuneStrainLayer", 0.0),
        unison_layers=zones.get("unisonBoonLayer", 0.0),
        final=zones.get("finalDmg", 0.0),
        special1=(zones.get("specialFinal1", 0.0) + zones.get("multBoost", 0.0)),
    )
    if enemy is not None and defense_ignored:
        d *= rm
    return DamageResult(
        total=round(d, 1), raw=d, atk=panel.atk, base_atk=panel.base_atk, motion=motion,
        scaling="pixie", st_base=coeff,
        bonus=0.0,                       # 偏谐不吃增伤
        deepen=zones.get("deepenDmg", 0.0),
        def_down=def_down, def_pen=def_pen, res_down=res_down, res_pen=res_pen,
        dmg_taken_inc=zones.get("dmgTakenInc", 0.0),
        final=zones.get("finalDmg", 0.0),
        special1=(zones.get("specialFinal1", 0.0) + zones.get("multBoost", 0.0)),
        tune_break_boost=zones.get("tuneBreakBoost", 0.0),
        tune_strain_layers=zones.get("tuneStrainLayer", 0.0),
        unison_layers=zones.get("unisonBoonLayer", 0.0),
        extra_ratio=zones.get("extraRatio", 0.0),
        crit_rate=0.0, crit_dmg=100.0,   # 系数基类：必不暴
        energy_regen=panel.energy_regen,
        def_mult=round(dm, 4), res_mult=round(rm, 4),
        damage_type=damage_type, element=element,
        steps=[("敌人系数", f"{coeff:g}（{enemy_kind}）"),
               ("倍率", f"{motion:g}%"),
               ("增伤", "不计（偏谐不吃增伤）"),
               ("暴击", "必不暴（系数基类）"),
               ("谐度", f"+{zones.get('tuneBreakBoost', 0.0):g}%"),
               ("集谐", f"{zones.get('tuneStrainLayer', 0.0):g} 层"),
               ("防御", "无视（1.0）" if (enemy and defense_ignored)
                        else (f"×{dm:.3f}" if enemy else "不计（只看相对）")),
               ("抗性", f"×{rm:.3f}" if enemy else "不计（只看相对）")],
    )


def index(build: Build, *, damage_type: str | None = None,
          element: str | None = None, include_outro: bool = False) -> float:
    """
    配装对比用的「裸伤指数」：100% 倍率、不计防御抗性的期望伤害。

    防御区和抗性区是公因子（同一角色打同一只怪，两套配装完全一样），
    约掉不影响排序。名字里的"裸"就是这个意思 —— 它是**相对量**，
    不能当实际伤害念出来。
    """
    r = compute(build, motion=100.0, damage_type=damage_type, element=element,
                enemy=None, include_outro=include_outro)
    return r.total if r else 0.0
