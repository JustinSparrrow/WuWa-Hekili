"""
伤害乘区的纯函数实现。

为什么单独一个文件
------------------
这些是**数学定义**，不该散落在 panel / compare / 未来的伤害计算里。
每散一份就多一份漂移机会 —— 比如"暴击期望要不要把暴击率钳在 0~100"，
panel 里写一版不钳的、伤害计算里写一版钳的，两处都对，但结果不同，
而且谁都看不出问题。

来源见 `docs/damage-formula.md`。**官方从未公开，这些都是社群实测反推**
（主要依据一份 Unlicense 公有领域的开源实现，可逐条审查）。所以每个函数都配一条
边界值，由 `calc/analysis/verify.py` 钉住 —— 公式本身是假设，只有边界值对得上才算数。

单位约定
--------
- 百分比一律用**百分数**传（10 表示 10%），不要传 0.1
- 抗性、减防、穿透都是"降低多少"，正数表示降低
"""

from __future__ import annotations

LEVEL_BASE = 800
LEVEL_STEP = 8
ENEMY_DEF_BASE = 792

# 游戏固定基础值
BASE_CRIT_RATE = 5.0
BASE_CRIT_DMG = 150.0


def enemy_defense(enemy_level: int) -> float:
    """敌人防御力。实测规律：792 + 8 × 等级，90 级 = 1512。"""
    return ENEMY_DEF_BASE + LEVEL_STEP * enemy_level


def defense_multiplier(enemy_def: float, char_level: int,
                       def_down: float = 0.0, def_pen: float = 0.0) -> float:
    """
    防御区。

    减防与穿防是**乘算**（(1-a)(1-b)），和抗性区相反 —— 这是最容易记反的一处。
    结果封底 1%（`max(0.01)`），因为再高的防御也不该让伤害归零。
    """
    def_eff = max(enemy_def * (1 - def_down / 100) * (1 - def_pen / 100), 0.0)
    char_term = LEVEL_BASE + LEVEL_STEP * char_level
    return max(char_term / (def_eff + char_term), 0.01)


def defense_multiplier_same_level(level: int = 90) -> float:
    """同级对照值：90 级打 90 级 = 1520 / 3032 ≈ 50.13%。"""
    return defense_multiplier(enemy_defense(level), level)


def resist_multiplier(base_res: float, res_pen: float = 0.0,
                      res_down: float = 0.0) -> float:
    """
    抗性区，三段。

    - 负抗性收益**减半**：减到 -20% 只等于 +10%
    - 80% 以上换成反比函数，收益骤降
    抗穿与减抗在这里是**加算**（同一个 r 里减），和防御区相反。
    """
    r = (base_res - res_pen - res_down) / 100
    if r < 0:
        return 1 + abs(r) / 2
    if r < 0.8:
        return 1 - r
    return 1 / ((r + 0.2) * 5)


def crit_expectation(crit_rate: float, crit_dmg: float) -> float:
    """
    暴击期望倍率 = 1 + 等效暴击率 × (暴伤 - 1)。

    暴击率钳在 0~100：低于 0 视为必不暴，高于 100 视为必暴。
    **只在算期望时钳**，面板原值要保留 —— "溢出暴击转暴伤"那类机制读的是原值。
    """
    rate = min(max(crit_rate, 0.0), 100.0) / 100
    return 1 + rate * (crit_dmg / 100 - 1)


def bonus_multiplier(*values: float) -> float:
    """增伤区：1 + 所有增伤之和。**同区相加**，这是"稀释"的来源。"""
    return 1 + sum(values) / 100


def deepen_multiplier(*values: float) -> float:
    """加深区：1 + 所有加深之和。**独立乘区**，不与增伤相加。"""
    return 1 + sum(values) / 100


def damage(bases: float, motion: float, *, bonus: float = 0.0, deepen: float = 0.0,
           crit_rate: float = BASE_CRIT_RATE, crit_dmg: float = BASE_CRIT_DMG,
           enemy_level: int | None = None, char_level: int = 90,
           enemy_res: float = 10.0,
           def_down: float = 0.0, def_pen: float = 0.0,
           res_pen: float = 0.0, res_down: float = 0.0) -> float:
    """
    单段期望伤害。`enemy_level=None` 时不计防御区（回 1.0），用于只看相对差异。

    这是"裸伤"口径：不含易伤、最终、特殊、集谐/谐度/同奏那些区。
    缺了它们不影响**同一角色换配装**的比较（都是公因子），但算绝对值时会偏低。
    """
    d = bases * (motion / 100)
    d *= deepen_multiplier(deepen)
    d *= bonus_multiplier(bonus)
    d *= crit_expectation(crit_rate, crit_dmg)
    if enemy_level is not None:
        d *= defense_multiplier(enemy_defense(enemy_level), char_level, def_down, def_pen)
        d *= resist_multiplier(enemy_res, res_pen, res_down)
    # 没给敌人等级 = **没有敌人**，抗性区也要回 1.0。
    # 以前只跳过防御区、抗性照乘默认的 10%，于是"裸伤"比参考实现低 10%，
    # 而两边都叫"不计敌人"，对拍时差这 10% 会被误判成公式错。
    return d
