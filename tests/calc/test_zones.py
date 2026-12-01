"""
乘区公式的边界值。

为什么测这个而不是测"结果对不对"
--------------------------------
公式本身是**社群实测反推**的，没有官方文档。所以真正能钉住的只有**边界行为**：
负抗性收益减半、暴击率钳在 0~100、减防乘算而减抗加算。
这些一旦写反，所有角色的伤害都错，而且错得很均匀 —— 排序看着还是对的。

    python calc/tests/test_zones.py
"""

import os
import sys
import unittest

_root = os.path.dirname(os.path.abspath(__file__))
while not os.path.exists(os.path.join(_root, "main.py")):
    _parent = os.path.dirname(_root)
    if _parent == _root:
        break
    _root = _parent
if _root not in sys.path:
    sys.path.insert(0, _root)

from modules.calc.core import zones as Z          # noqa: E402


class TestDefense(unittest.TestCase):
    """防御区。和抗性区相反：减防/穿防是**乘算**。"""

    def test_enemy_defense_formula(self):
        """敌人防御 = 792 + 8×等级。90 级 = 1512。"""
        self.assertEqual(Z.enemy_defense(90), 1512)
        self.assertEqual(Z.enemy_defense(1), 800)

    def test_same_level_is_half(self):
        """90 级打 90 级 ≈ 50.13% —— 这是所有"绝对值"伤害的基准刻度。"""
        self.assertAlmostEqual(Z.defense_multiplier_same_level(90), 0.5013, places=3)

    def test_def_down_is_multiplicative(self):
        """
        减防 50% + 穿防 50% ≠ 减 100%，而是 1 - 0.25 = 75%。

        写成加算的话，"减防100%"会让伤害无穷大（除零前就被 max(0.01) 兜住），
        表现是数值离谱但不崩 —— 很难注意到。
        """
        both = Z.defense_multiplier(1512, 90, def_down=50, def_pen=50)
        only_down = Z.defense_multiplier(1512, 90, def_down=50)
        self.assertGreater(both, only_down)
        # 乘算：等效减防 75%，不是 100%
        equiv = Z.defense_multiplier(1512, 90, def_down=75)
        self.assertAlmostEqual(both, equiv, places=6)

    def test_never_zero(self):
        """防御再高也不该让伤害归零，封底 1%。"""
        self.assertGreaterEqual(Z.defense_multiplier(1512, 90, def_down=200), 0.01)


class TestResistBasic(unittest.TestCase):
    """抗性区，三段。和防御区相反：减抗/抗穿是**加算**。"""

    def test_positive_resist(self):
        self.assertAlmostEqual(Z.resist_multiplier(10), 0.9, places=6)
        self.assertAlmostEqual(Z.resist_multiplier(0), 1.0, places=6)

    def test_negative_resist_halved(self):
        """负抗性收益**减半**：减到 -20% 只等于 +10%。"""
        self.assertAlmostEqual(Z.resist_multiplier(-20), 1.1, places=6)

    def test_high_resist_inverse(self):
        """80% 以上换成反比函数，收益骤降。90% 抗性只剩 18.2%。"""
        self.assertAlmostEqual(Z.resist_multiplier(90), 1 / 5.5, places=4)
        # 80% 是分界点，两边都要连续
        below = Z.resist_multiplier(79.9)
        above = Z.resist_multiplier(80.1)
        self.assertAlmostEqual(below, above, places=2)

    def test_res_pen_and_down_add(self):
        """抗穿和减抗**加算**（同一个 r 里减），这是和防御区最容易记反的一处。"""
        both = Z.resist_multiplier(30, res_pen=10, res_down=10)
        summed = Z.resist_multiplier(10)      # 30 - 10 - 10 = 10
        self.assertAlmostEqual(both, summed, places=6)


class TestCrit(unittest.TestCase):
    """暴击期望。钳位只在算期望时做，面板原值要留。"""

    def test_base_values(self):
        """基础 5% / 150% → 期望 1.025。"""
        self.assertAlmostEqual(Z.crit_expectation(5, 150), 1.025, places=6)

    def test_clamped_above_100(self):
        """
        暴击率超过 100% 按 100% 算。

        不钳的话 150% 暴击率会算出 2.0 以上的倍率 —— 而游戏里溢出的暴击率
        是浪费掉的（除非有"转暴伤"的机制，那种读的是原值）。
        """
        self.assertAlmostEqual(Z.crit_expectation(150, 200), 2.0, places=6)
        self.assertAlmostEqual(Z.crit_expectation(100, 200), 2.0, places=6)

    def test_clamped_below_zero(self):
        """负暴击率（被 debuff 扣穿）按 0 算，不能出现 1 以下。"""
        self.assertAlmostEqual(Z.crit_expectation(-10, 200), 1.0, places=6)

    def test_crit_dmg_below_one(self):
        """暴伤低于 100% 时期望小于 1 —— 数学上允许，不要自作聪明钳到 1。"""
        self.assertLess(Z.crit_expectation(50, 80), 1.0)


class TestMultipliers(unittest.TestCase):
    """增伤和加深：**两个独立乘区**，不能相加。"""

    def test_bonus_adds_within_zone(self):
        """同区相加 —— 这就是"稀释"的来源。"""
        self.assertAlmostEqual(Z.bonus_multiplier(20, 30), 1.5, places=6)

    def test_deepen_is_separate(self):
        """
        增伤 50% 和加深 50% 是 1.5 × 1.5 = 2.25，不是 1 + 1.0 = 2.0。

        混成一个区的话，带加深的角色会被系统性低估（或者其他角色高估），
        而且看起来都"合理"。
        """
        self.assertAlmostEqual(Z.bonus_multiplier(50) * Z.deepen_multiplier(50),
                               2.25, places=6)
        self.assertNotAlmostEqual(Z.bonus_multiplier(50) * Z.deepen_multiplier(50),
                                  1 + 1.0, places=2)


class TestEffect(unittest.TestCase):
    """
    效应结算：基值是「3674 × 层数倍率」，不是面板攻击，也不吃增伤/暴击。

    期望值来自参考引擎（同一组输入：effectCoeff=3674、90 级 10% 抗性）。
    """

    def test_table(self):
        self.assertAlmostEqual(Z.effect_value("光噪效应", 1), 0.3)
        self.assertAlmostEqual(Z.effect_value("风蚀效应", 12), 12.375)
        self.assertAlmostEqual(Z.effect_value("电磁效应", 3), 1.313)
        self.assertEqual(Z.effect_value("光噪效应", 0), 0.0, "层数从 1 开始")
        self.assertAlmostEqual(Z.effect_value("光噪效应", 99), 4.9902, places=6,
                               msg="超过实机上限按满层算，不返回 0")
        self.assertEqual(Z.effect_value("不存在的效应", 1), 0.0)

    def test_damage(self):
        self.assertAlmostEqual(Z.effect_damage(Z.effect_value("光噪效应", 1)),
                               497.2084432717678, places=4)
        self.assertAlmostEqual(Z.effect_damage(Z.effect_value("光噪效应", 2)),
                               901.4722955145119, places=4)

    def test_effect_hit(self):
        """效应系数直伤：基值不取整，且不吃谐度区（tune_break_multiplier 只用于偏谐）。"""
        base = Z.effect_damage(3.5, round_base=False)
        self.assertAlmostEqual(base, 5801.817941952506, places=4)
        self.assertAlmostEqual(
            Z.effect_damage(3.5, round_base=False, tune_break_boost=100),
            base, places=4,
            msg="效应结算不吃谐度区，tune_break_boost=100 且 0 层集谐时数值必须不变",
        )

    def test_vuln_dmg_red_pen_cancels_reduction(self):
        """穿免（正数）抵消敌人免伤：30% 免伤 + 30% 穿免 = 1.0。"""
        self.assertAlmostEqual(Z.vuln_multiplier(0, dmg_red_pen=30, enemy_reduction=30), 1.0, places=6)
        self.assertAlmostEqual(Z.vuln_multiplier(20, dmg_red_pen=10, enemy_reduction=30), 1.0, places=6)


class TestReferenceParity(unittest.TestCase):
    """
    和社群计算引擎（代号 CC）**逐项对拍**的固定值。

    这些期望值不是"我们算出来觉得对"，而是把同一组输入（面板 1000、倍率 100%、
    暴击 5/150、敌人 90 级 10% 抗性…）喂给那套引擎跑出来的原值。
    它的许可协议是 Unlicense（公有领域），公式可逐条审查 ——
    所以这组数可以当"外部真值"用，而不是自说自话。

    覆盖的乘区：暴击 → 增伤 → 加深 → 防御 → 抗性 → 减防/穿防/减抗。
    没覆盖的：易伤 / 最终 / 谐度 / 同奏 —— **我们还没建模**（见 zones.damage 的说明）。
    """

    BASE = 1000.0

    def _check(self, expected: float, **kw) -> None:
        got = Z.damage(self.BASE, 100.0, **kw)
        self.assertAlmostEqual(got, expected, places=3,
                               msg=f"输入 {kw} 得到 {got}，参考实现是 {expected}")

    def test_bare_panel(self):
        self._check(1025.0)

    def test_bonus_and_deepen(self):
        """增伤 × 加深 是两个独立乘区：1.4 × 1.2，不是 1 + 0.6。"""
        self._check(1722.0, bonus=40, deepen=20)

    def test_enemy_defense_and_resist(self):
        self._check(776.944591029, bonus=40, deepen=20, enemy_level=90, enemy_res=10)

    def test_penetration(self):
        """防御区是乘算、抗性区是加算 —— 这里两个同时出现，最容易记反。"""
        self._check(982.882473623, bonus=40, deepen=20, enemy_level=90,
                    enemy_res=10, def_pen=20, res_down=15)

    def test_crit_and_def_down(self):
        self._check(3543.655651208, bonus=120, deepen=60, crit_rate=80, crit_dmg=240,
                    enemy_level=90, enemy_res=10, def_down=10)

    def test_negative_resist(self):
        """负抗性收益减半：-20% 只等于 +10%。"""
        self._check(565.237467018, enemy_level=90, enemy_res=-20)

    def test_high_resist(self):
        """80% 以上换成反比函数，收益骤降。"""
        self._check(93.427680499, enemy_level=90, enemy_res=90)

    # ── 3.x 追加的六个区，逐项和参考实现对齐 ──
    def test_vuln(self):
        """易伤是独立区：1 + 20%，不是并进增伤。"""
        self._check(1230.0, dmg_taken_inc=20)

    def test_final(self):
        self._check(1332.5, final=30)

    def test_tune_strain(self):
        """集谐：1 + 0.0012 × 增幅 × 层数 → 100 点 3 层 = +36%。"""
        self._check(1394.0, tune_break_boost=100, tune_strain_layers=3)

    def test_tune_break_not_in_direct(self):
        """
        谐度区**不进直伤链** —— 它只挂在偏谐（tune）公式上。

        这条一开始写错了：把 `1 + 增幅/100` 也乘进直伤，带增幅的队伍凭空翻倍，
        而且翻得"很合理"（增幅越高伤害越高），只有对拍能发现。
        """
        self._check(1025.0, tune_break_boost=100)

    def test_unison(self):
        """同奏：每层 +3%。"""
        self._check(1117.25, unison_layers=3)

    def test_special(self):
        self._check(1537.5, special1=50)

    def test_extra_ratio(self):
        """
        「额外倍率」是**加到倍率上**，不是乘区：`motion + 额外 × 段数`。

        珂莱塔三链的 1032% 就属于这种；按乘区算会差一个数量级。
        """
        self.assertAlmostEqual(Z.damage(1000, 100, extra_ratio=200, hits=3), 7175.0,
                               places=6)

    def test_extra_ratio_one_hit(self):
        self.assertAlmostEqual(Z.damage(1000, 100, extra_ratio=200, hits=1), 3075.0,
                               places=6)


class TestThirdPartyAnchors(unittest.TestCase):
    """
    第三方实现（`@wutheringtools/formulas` 0.1.1）给出的**外部真值锚点**。

    为什么要单独钉一组：我们原来的参照只有 CoconutCore 一家。
    「两个实现一致」不等于「对」——偏谐那条就是两个一起错了 100 倍
    （它直伤除 100、tune 不除），只有拿第二家比才暴露。

    另一家的许可协议是 GPL-3.0，**不能抄代码**；这里只钉它跑出来的数字，
    数字是游戏数据，不是代码。
    """

    def test_enemy_defense(self):
        """`getEnemyDefense(90) = 1512`，和我们 792 + 8×等级 一致。"""
        for level, expect in ((1, 800), (90, 1512)):
            self.assertAlmostEqual(Z.enemy_defense(level), expect, places=6)

    def test_negative_status_constant(self):
        """`getNegativeStatusLevelConstant`：90 级 3674 / 80 级 2005 / 1 级 11。"""
        self.assertAlmostEqual(Z.EFFECT_BASE, 3674.0, places=6)
        # 我们只支持 90 级，其余等级的值钉在这里当"未支持"的证据
        self.assertEqual(Z.EFFECT_BASE, 3674.0)

    def test_effect_motion_values(self):
        """
        层数表逐值对齐（对方以 1/10000 为单位）：光噪 3000/5439/7878/24951…、风蚀 123750。
        """
        cases = [("光噪效应", 1, 0.3), ("光噪效应", 2, 0.5439), ("光噪效应", 3, 0.7878),
                 ("光噪效应", 10, 2.4951), ("光噪效应", 11, 3.3268), ("光噪效应", 13, 4.9902),
                 ("风蚀效应", 12, 12.375), ("聚爆效应", 1, 0.84), ("聚爆效应", 10, 6.9863)]
        for kind, stacks, expect in cases:
            self.assertAlmostEqual(Z.effect_value(kind, stacks), expect, places=6,
                                   msg=f"{kind} {stacks} 层")

    def test_effect_caps_at_13(self):
        """
        **13 层是实机上限**：基础 10 层 + 穗穗大招「山河水境」+3。

        超过按满层算（4.9902），不返回 0 也不外推：
        - 返回 0 会让"层数堆过头"看起来没伤害
        - 外推（以前到 19 层 9.9804）是凭空造数据，没依据
        """
        self.assertAlmostEqual(Z.effect_value("光噪效应", 13), 4.9902, places=6)
        for n in (14, 19, 30):
            self.assertAlmostEqual(Z.effect_value("光噪效应", n), 4.9902, places=6,
                                   msg=f"{n} 层应按 13 层算")

    def test_electro_caps_at_10(self):
        """电磁不在穗穗的 +3 列表里，基础上限 10。"""
        self.assertAlmostEqual(Z.effect_value("电磁效应", 10), 4.1585, places=6)
        self.assertAlmostEqual(Z.effect_value("电磁效应", 15), 4.1585, places=6)

    def test_tune_break_coefficients(self):
        """`716.22 × (1/3/14)` = 716.22 / 2148.66 / 10027.08。"""
        self.assertAlmostEqual(Z.PIXIE_COEFF["小怪"], 716.22, places=6)
        self.assertAlmostEqual(Z.PIXIE_COEFF["精英怪"], 2148.66, places=6)
        self.assertAlmostEqual(Z.PIXIE_COEFF["BOSS"], 10027.08, places=6)

    def test_tune_break_full_hit(self):
        """
        1880.75% 打 90 级精英、10% 抗性 = **18232.89663443272**。

        这是三家交叉验证过的数：对方给 18232.89663443272，
        我们给 18232.896634432716。以前我们给 1,823,302（高 100 倍）。
        """
        got = Z.pixie_damage(Z.PIXIE_COEFF["精英怪"], 1880.75)
        self.assertAlmostEqual(got, 18232.89663443272, places=5)

    def test_def_multiplier(self):
        """90 级打 90 级：1520 / 3032 ≈ 0.50132。"""
        got = Z.defense_multiplier(Z.enemy_defense(90), 90)
        self.assertAlmostEqual(got, 1520 / 3032, places=10)


class TestResist(unittest.TestCase):
    """
    抗性区三段：`res<0` 减半 / `0~80%` 线性 / `>=80%` 反比 `1/(1+5r)`。

    曾经和另一个参照实现（`@wutheringtools/formulas` 0.1.1）对不上：
    它在 90% 抗性下给 0.1（纯线性）。**已定论是它漏了高抗分支**，
    我们的三段式和社区说法一致。
    """

    def test_normal_range_agrees(self):
        for res in (0, 10, 40, 60, 80):
            self.assertAlmostEqual(Z.resist_multiplier(res), 1 - res / 100, places=10)

    def test_high_resist_softened(self):
        """80% 以上走反比：90% 抗性 → 1/5.5 ≈ 0.1818（线性会算成 0.1）。"""
        self.assertAlmostEqual(Z.resist_multiplier(90), 1 / 5.5, places=10)
        self.assertAlmostEqual(Z.resist_multiplier(100), 1 / 6, places=10)

    def test_high_resist_form_equivalence(self):
        """
        `1/((r+0.2)×5)` 和 `1/(1+5r)` 是同一个式子。

        写这个测试是因为：老写法看不出它和社区说法（`1/(1+5*res)`）等价，
        容易被当成两套公式又"修"一遍。
        """
        for r_pct in (80, 85, 90, 95, 100, 120):
            r = r_pct / 100
            old_form = 1 / ((r + 0.2) * 5)
            self.assertAlmostEqual(Z.resist_multiplier(r_pct), old_form, places=12)

    def test_negative_resist_halved(self):
        """负抗收益减半：-20% 只等于 +10%。"""
        self.assertAlmostEqual(Z.resist_multiplier(10, res_down=30), 1.1, places=10)


class TestPixie(unittest.TestCase):
    """
    偏谐伤害（震谐响应 / 谐度破坏）**不是直伤那套公式**。

    期望值来自参考引擎跑同一组输入（系数 + 倍率 + 乘区），
    所以这里是"和外部真值对齐"，不是自说自话。
    """

    def test_small_enemy(self):
        self.assertAlmostEqual(Z.pixie_damage(Z.PIXIE_COEFF["小怪"], 1880.75),
                               6077.632211477573, places=4)

    def test_elite(self):
        # 第三方实现（@wutheringtools/formulas）对同一输入给 18232.89663443272
        self.assertAlmostEqual(Z.pixie_damage(Z.PIXIE_COEFF["精英怪"], 1880.75),
                               18232.896634432716, places=4)

    def test_deepen_applies(self):
        self.assertAlmostEqual(
            Z.pixie_damage(Z.PIXIE_COEFF["精英怪"], 1880.75, deepen=25),
            22791.120793040896, places=4)

    def test_boost_and_layer(self):
        """谐度区在偏谐公式里是**生效**的（直伤链里没有它）。"""
        self.assertAlmostEqual(
            Z.pixie_damage(Z.PIXIE_COEFF["精英怪"], 1880.75,
                           tune_break_boost=100, tune_strain_layers=3),
            49593.47884565698, places=3)

    def test_coefficient_shape(self):
        """
        系数是「90 级基准 × 类型倍率」，不是三个独立的魔数。

        基准 716.22、倍率 Common 1 / Elite 3 / Overlord 14。
        绝对值和另一套硬编码（716.186 / 2148.675 / 10027.001）只差 1e-4，
        但那个来源不可追溯 —— 换成可追溯的形式。
        """
        self.assertAlmostEqual(Z.PIXIE_BASE_90, 716.22, places=6)
        self.assertEqual(Z.PIXIE_TYPE_MULT, {"BOSS": 14, "精英怪": 3, "小怪": 1})
        self.assertAlmostEqual(Z.PIXIE_COEFF["BOSS"], 10027.08, places=6)


if __name__ == "__main__":
    unittest.main(verbosity=2)
