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
    - 80% 以上换成反比函数 `1/(1+5r)`，收益骤降
    抗穿与减抗在这里是**加算**（同一个 r 里减），和防御区相反。

    高抗那一支以前写成 `1/((r+0.2)*5)`，代数上等于 `1/(5r+1)`，
    但看不出和社区说法（`1/(1+5*res)`）是一回事 —— 改成等价形式，
    免得下次有人以为是两套公式。

    另一个参照实现（`@wutheringtools/formulas` 0.1.1）在 90% 抗性下给 0.1，
    是它**漏写了 >= 0.8 这一段**，不是我们错。分歧到此为止。
    """
    r = (base_res - res_pen - res_down) / 100
    if r < 0:
        return 1 + abs(r) / 2
    if r < 0.8:
        return 1 - r
    return 1 / (1 + 5 * r)


def vuln_multiplier(dmg_taken_inc: float = 0.0, dmg_red_pen: float = 0.0,
                    enemy_reduction: float = 0.0) -> float:
    """
    易伤区（对敌）。「使目标受到 X% 伤害提升」走这里，**和增伤不是一个区**。

    公式是 `max(0, 1 + (易伤 - 穿免 - 敌人免伤) / 100)`：
    三项同区加算，穿免专门抵消敌人的免伤。

    和「受到伤害降低」一字之差、含义相反 —— 后者是减伤，不是易伤。
    解析时只认「受到伤害提升 / 增加」，遇到「降低」必须放过。
    """
    return max(0.0, 1 + (dmg_taken_inc - dmg_red_pen - enemy_reduction) / 100)


def tune_strain_multiplier(tune_break_boost: float, layers: float) -> float:
    """
    集谐区：`1 + 0.0012 × 谐度破坏增幅 × 集谐·干涉层数`。

    0.0012 是「每点增幅、每层干涉」的换算率（社群实测口径），
    所以 100 点增幅、3 层 = +36% —— 震谐队的伤害大头就在这一项。
    """
    return 1 + 0.0012 * tune_break_boost * layers


def tune_break_multiplier(tune_break_boost: float) -> float:
    """
    谐度区：`1 + 谐度破坏增幅 / 100`。

    **只用于偏谐伤害（`tune` 公式），不乘直伤。** 参考实现里直伤链是
    `加深 → 增伤 → 易伤 → 抗性 → 防御 → 集谐 → 同奏 → 最终 → 特殊 → 暴击`，
    没有这一项；它在 `tune` 链里才出现。挂错链会让带增幅的队伍凭空翻倍。
    """
    return 1 + tune_break_boost / 100


def unison_multiplier(layers: float) -> float:
    """同奏区：每层【同奏增益】+3%，`1 + 0.03 × 层数`。"""
    return 1 + 0.03 * layers


#: 偏谐（震谐 / 集谐）的 90 级基准系数。乘上敌人类型倍率才是"每 100% 倍率"的伤害。
#:
#: 它不是"面板攻击"，是敌人侧的固定值 —— 所以偏谐伤害不吃攻击力、增伤和双暴，
#: 面板再高也一动不动。
#:
#: 数值来自 `@wutheringtools/formulas` 的 `getTuneBreakLevelModifier(90)`，
#: 类型倍率来自 `getTuneBreakEnemyTypeMultiplier`（Common 1 / Elite 3 / Overlord 14 / Calamity 14）。
#: 我们以前硬编码的是另一套（10027.001 / 2148.675 / 716.186），
#: 差 0.03～0.08（相对 1e-4），结论一致但来源不干净。**只支持 90 级**——
#: 等级系数是查表（1 级 2.215、60 级 130.868、80 级 437.085），非线性，没有公式。
PIXIE_BASE_90 = 716.22

#: 敌人类型倍率。BOSS（Overlord）/ 灾兽（Calamity）都是 14。
PIXIE_TYPE_MULT = {
    "BOSS": 14,
    "精英怪": 3,
    "小怪": 1,
}

#: 兼容旧调用：三元组形式的绝对系数。
PIXIE_COEFF = {k: PIXIE_BASE_90 * v for k, v in PIXIE_TYPE_MULT.items()}

#: 没指定敌人时的档位。和参考实现的默认敌人配置一致。
PIXIE_COEFF_DEFAULT = "精英怪"


def pixie_damage(coefficient: float, motion: float, *, extra_ratio: float = 0.0,
                 hits: int = 1,
                 deepen: float = 0.0,
                 dmg_taken_inc: float = 0.0, dmg_red_pen: float = 0.0,
                 enemy_reduction: float = 0.0,
                 enemy_level: int | None = 90, char_level: int = 90,
                 enemy_res: float = 10.0,
                 def_down: float = 0.0, def_pen: float = 0.0,
                 res_pen: float = 0.0, res_down: float = 0.0,
                 tune_break_boost: float = 0.0, tune_strain_layers: float = 0.0,
                 unison_layers: float = 0.0,
                 final: float = 0.0, special1: float = 0.0, special2: float = 1.0) -> float:
    """
    偏谐伤害（震谐响应 / 谐度破坏）。**和直伤不是一套公式**：

        敌人偏谐系数 × 倍率 × 加深 × 易伤 × 抗性 × 防御
                     × 集谐 × 谐度 × 同奏 × 最终 × 特殊

    三处和直伤不同，每一处都容易照抄错：

    1. **基值是敌人系数，不是面板攻击** —— 倍率直接乘系数（`1880.75%` 就是 ×1880.75）
    2. **没有增伤区**（`bonusDmg`），也没有暴击（系数基类下暴击率 0、暴伤 100）
    3. **谐度区在这里才生效**（直伤链里没有它）

    所以它不能套 `per100`（面板 × 倍率）—— 那会既多算面板，又漏掉谐度。
    """
    # **倍率要除以 100**：系数是「每 100% 倍率打多少」，motion 是百分数（1880.75）。
    # 这里踩过一个 100 倍的坑：社群引擎 CoconutCore 的直伤用 parseRatio()（除 100），
    # tune 分支却用 num()（不除），同一个字段两种解析。我们照着它抄，
    # 于是「1880.75% 的震谐伤害」算出 182 万 —— 比角色一发大招高 100 倍。
    # 对拍抓不到（两个错误互相抵消），是拿第二个实现（@wutheringtools/formulas）
    # 交叉验证 + 量级常识才发现的。
    d = coefficient * ((motion + extra_ratio * max(hits, 1)) / 100)
    d *= deepen_multiplier(deepen)
    d *= vuln_multiplier(dmg_taken_inc, dmg_red_pen, enemy_reduction)
    # `enemy_level=None` = 不算防御和抗性（和 `damage()` 同一约定）。
    # 以前这里没有这个判断，固定按 90 级 10% 抗性算 —— 于是调用方传
    # `enemy=None`「只看相对」时，明细写着"防御不计""抗性不计"，
    # 实际结果只有裸伤的 45%：数字和明细互相骗。
    if enemy_level is not None:
        d *= resist_multiplier(enemy_res, res_pen, res_down)
        d *= defense_multiplier(enemy_defense(enemy_level), char_level, def_down, def_pen)
    d *= tune_strain_multiplier(tune_break_boost, tune_strain_layers)
    d *= tune_break_multiplier(tune_break_boost)
    d *= unison_multiplier(unison_layers)
    d *= 1 + final / 100
    d *= (1 + special1 / 100 if special1 else 1) * special2
    return d


#: 效应结算的基准值（90 级）。效应伤害的基值 = 它 × 层数倍率。
EFFECT_BASE = 3674.0

#: 各效应「每层倍率」。数组下标 = 层数-1；`[常规, 爆发]` 的二元组取第一项算常规。
#: 数据来自参考实现（`effect-data.ts`），和它的表逐值一致。
EFFECT_TABLE = {
    # 只到**实机可达上限**：光噪/霜渐/聚爆/风蚀 基础 10 层，穗穗大招「山河水境」
    # 让上限 +3（持续 15s，不可叠加）→ 13 层封顶。
    # 以前这里一路外推到 19 层（9.9804），是社群引擎按 11 层起的斜率线性延的，
    # **没有依据**；超上限的层数按满层算，不外推。
    "光噪效应": [0.3, 0.5439, 0.7878, 1.0317, 1.2756, 1.5195, 1.7634, 2.0073, 2.2512,
                2.4951, 3.3268, 4.1585, 4.9902],
    "霜渐效应": [0.245, 0.4442, 0.6434, 0.8426, 1.0417, 1.2409, 1.4401, 1.6393, 1.8385,
                2.0377, 2.7169, 3.3961, 4.0753],
    "聚爆效应": [0.84, 1.5229, 2.2058, 2.8888, 3.5717, 4.2546, 4.9375, 5.6204, 6.3034,
                6.9863, 9.315, 11.6438, 13.9726],
    # 电磁不在穗穗的 +3 列表里，基础上限 10 —— 11 层以上待核，先截到 10。
    "电磁效应": [[0.5, 0.5], [0.9065, 0.9065], [1.313, 1.313], [1.7195, 1.7195],
                [2.126, 2.126], [2.5325, 2.5325], [2.939, 2.939], [3.3455, 3.3455],
                [3.752, 3.752], [4.1585, 4.1585]],
    "风蚀效应": [0.45, 1.125, 2.25, 3.375, 4.5, 5.625, 6.75, 7.875, 9.0, 10.125,
                11.25, 12.375],
}


def effect_value(kind: str, layers: int, *, burst: bool = False) -> float:
    """
    效应在 N 层时的倍率。

    **超过可达上限按满层算**（不返回 0、也不外推）：
    光噪 14 层和 13 层是同一个数。理由是 14 层以上不是"更强"，
    而是"这版本到不了" —— 返回 0 会让高层看起来没伤害，外推会凭空造数据。

    类型不认识或层数 < 1 才返回 0。
    """
    data = EFFECT_TABLE.get(kind)
    if not data or layers < 1:
        return 0.0
    entry = data[min(layers, len(data)) - 1]
    if isinstance(entry, list):
        return float(entry[1] if burst else entry[0])
    return 0.0 if burst else float(entry)


def effect_damage(value: float, *, extra_ratio: float = 0.0, hits: int = 1,
                  round_base: bool = True, deepen: float = 0.0,
                  dmg_taken_inc: float = 0.0, dmg_red_pen: float = 0.0,
                  enemy_reduction: float = 0.0,
                  enemy_level: int | None = 90, char_level: int = 90,
                 enemy_res: float = 10.0,
                  def_down: float = 0.0, def_pen: float = 0.0,
                  res_pen: float = 0.0, res_down: float = 0.0,
                  tune_break_boost: float = 0.0, tune_strain_layers: float = 0.0,
                  unison_layers: float = 0.0,
                  final: float = 0.0, special1: float = 0.0, special2: float = 1.0) -> float:
    """
    效应结算 / 效应系数直伤。

        base = round(3674 × 层数倍率)        （`effectHit` 不取整）
        × 加深 × 易伤 × 抗性 × 防御 × 集谐 × 谐度 × 同奏 × 最终 × 特殊

    和偏谐一样：**不吃增伤、不吃暴击**，基值不是面板攻击。
    区别是基值来自「90 级效应系数 × 层数表」，不是敌人系数。
    """
    base = EFFECT_BASE * (value + extra_ratio * max(hits, 1))
    if round_base:
        base = float(round(base))
    d = base
    d *= deepen_multiplier(deepen)
    d *= vuln_multiplier(dmg_taken_inc, dmg_red_pen, enemy_reduction)
    # `enemy_level=None` = 不算防御和抗性（和 `damage()` 同一约定）。
    # 以前这里没有这个判断，固定按 90 级 10% 抗性算 —— 于是调用方传
    # `enemy=None`「只看相对」时，明细写着"防御不计""抗性不计"，
    # 实际结果只有裸伤的 45%：数字和明细互相骗。
    if enemy_level is not None:
        d *= resist_multiplier(enemy_res, res_pen, res_down)
        d *= defense_multiplier(enemy_defense(enemy_level), char_level, def_down, def_pen)
    d *= tune_strain_multiplier(tune_break_boost, tune_strain_layers)
    d *= tune_break_multiplier(tune_break_boost)
    d *= unison_multiplier(unison_layers)
    d *= 1 + final / 100
    d *= (1 + special1 / 100 if special1 else 1) * special2
    return d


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


def damage(bases: float, motion: float, *, extra_ratio: float = 0.0, hits: int = 1,
           bonus: float = 0.0, deepen: float = 0.0,
           crit_rate: float = BASE_CRIT_RATE, crit_dmg: float = BASE_CRIT_DMG,
           enemy_level: int | None = None, char_level: int = 90,
           enemy_res: float = 10.0,
           def_down: float = 0.0, def_pen: float = 0.0,
           res_pen: float = 0.0, res_down: float = 0.0,
           dmg_taken_inc: float = 0.0, dmg_red_pen: float = 0.0,
           enemy_reduction: float = 0.0,
           final: float = 0.0, special1: float = 0.0, special2: float = 1.0,
           tune_break_boost: float = 0.0, tune_strain_layers: float = 0.0,
           unison_layers: float = 0.0) -> float:
    """
    单段期望伤害，**十个乘区全齐**（和社群引擎同一条链）。

    `enemy_level=None` 时不打敌人：防御和抗性都回 1.0。

    乘区顺序不影响乘积（全是乘法），但 `special` 内部是
    `(special1 ? 1+s1% : 1) × special2`，别摊平成加法。
    """
    # 「额外倍率」是**加到倍率上**，不是乘区：`motion + 额外倍率 × 段数`。
    d = bases * ((motion + extra_ratio * max(hits, 1)) / 100)
    d *= deepen_multiplier(deepen)
    d *= bonus_multiplier(bonus)
    d *= vuln_multiplier(dmg_taken_inc, dmg_red_pen, enemy_reduction)
    d *= crit_expectation(crit_rate, crit_dmg)
    d *= tune_strain_multiplier(tune_break_boost, tune_strain_layers)
    # **谐度区不进直伤链**：参考实现里 `tuneBreak = 1 + 增幅/100` 只挂在
    # 「偏谐伤害（tune）」那条公式上，直伤链是 集谐 → 同奏 → 最终。
    # 挂在直伤上会让带增幅的队伍凭空翻倍。
    d *= unison_multiplier(unison_layers)
    d *= 1 + final / 100
    d *= (1 + special1 / 100 if special1 else 1) * special2
    if enemy_level is not None:
        d *= defense_multiplier(enemy_defense(enemy_level), char_level, def_down, def_pen)
        d *= resist_multiplier(enemy_res, res_pen, res_down)
    # 没给敌人等级 = **没有敌人**，抗性区也要回 1.0。
    # 以前只跳过防御区、抗性照乘默认的 10%，于是"裸伤"比参考实现低 10%，
    # 而两边都叫"不计敌人"，对拍时差这 10% 会被误判成公式错。
    return d
