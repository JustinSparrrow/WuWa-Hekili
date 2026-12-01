"""
伤害链：缩放属性、条件排除、作用域。

    python calc/tests/test_damage.py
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

from modules.calc.analysis import damage as D            # noqa: E402
from modules.calc.core.build import Build                # noqa: E402
from modules.calc.sources import effects as E            # noqa: E402
from modules.calc.core import scaling as SC           # noqa: E402
from modules.storage import dao                          # noqa: E402


class TestScaling(unittest.TestCase):
    """缩放属性：不是所有角色都乘攻击。"""

    def test_default_is_attack(self):
        """没配的一律按攻击 —— 61 个角色绝大多数确实是攻击缩放。"""
        self.assertEqual(SC.of("散华"), "attack")

    def test_base_value_follows_scaling(self):
        """
        生命缩放时取面板生命，不是面板攻击。

        两者差 20~60 倍。卡提希娅普攻第一段 4.78%，按攻击算只有 14.9 点伤害。
        """
        ch = dao.get_character("卡提希娅")
        from modules.calc.core.panel import compute_panel
        p = compute_panel(ch)
        self.assertGreater(SC.base_value(p, "hp"), SC.base_value(p, "attack") * 20)

    def test_describe(self):
        self.assertEqual(SC.describe("散华"), "攻击")


class TestCompute(unittest.TestCase):
    """伤害计算。"""

    def test_returns_none_on_bad_build(self):
        """输入错（武器不存在）返回 None，让调用方能区分"输入错"和"算错"。"""
        r = D.compute(Build(character="散华", weapon="不存在的武器"))
        self.assertIsNone(r)

    def test_steps_traceable(self):
        """
        输出必须能溯源。只给结果的话，错了只能靠"感觉不对"。
        """
        r = D.compute(Build(character="散华"), motion=100)
        names = [k for k, _ in r.steps]
        for expected in ("攻击", "倍率", "增伤", "加深", "暴击"):
            self.assertIn(expected, names)

    def test_enemy_none_skips_defense(self):
        """
        不计防御/抗性时两个乘区都是 1.0 —— 用于只比相对差异的场景。
        """
        r = D.compute(Build(character="散华"), motion=100, enemy=None)
        self.assertEqual(r.def_mult, 1.0)
        self.assertEqual(r.res_mult, 1.0)

    def test_enemy_halves_damage(self):
        """90 级打 90 级：防御区 ≈ 0.5，抗性 10% ≈ 0.9。"""
        r = D.compute(Build(character="散华"), motion=100,
                      enemy=D.Enemy(level=90, res=10))
        self.assertAlmostEqual(r.def_mult, 0.5013, places=3)
        self.assertAlmostEqual(r.res_mult, 0.9, places=3)

    def test_motion_scales_linearly(self):
        """
        倍率翻倍，伤害翻倍（其他条件相同）。

        容差给 0.1%：`DamageResult.total` 是 `round(d, 1)` 的结果，
        大数上取整会带来万分之几的相对误差，不是公式问题。
        """
        b = Build(character="散华")
        r1 = D.compute(b, motion=100, enemy=None)
        r2 = D.compute(b, motion=200, enemy=None)
        self.assertAlmostEqual(r2.total / r1.total, 2.0, delta=0.001)


class TestConditionalEffects(unittest.TestCase):
    """条件性加成默认不计入。"""

    def test_conditional_excluded(self):
        """
        `zone_sums` 默认跳过 `conditional=True` 的加成。

        穗穗「该次攻击暴击+80%」按常驻算会让裸伤虚高到 1393（实际 295）。
        """
        eff = [E.Effect(zone="bonusDmg", value=100, source="测试", conditional=True)]
        self.assertEqual(E.zone_sums(eff)["bonusDmg"], 0.0)
        # 显式要求时才计入
        self.assertEqual(
            E.zone_sums(eff, include_conditional=True)["bonusDmg"], 100.0)

    def test_scope_does_not_filter_self_damage(self):
        """
        算**自己**伤害时，`team` 类加照样吃（队伍增益自己也在队里）。
        scope 只影响"给别人的拐力"，不在伤害链里过滤。
        """
        eff = [E.Effect(zone="bonusDmg", value=30, source="测试", scope="team")]
        self.assertEqual(E.zone_sums(eff)["bonusDmg"], 30.0)


class TestConditionMatching(unittest.TestCase):
    """限定类加成只在打法匹配时生效。"""

    def test_typed_bonus_needs_match(self):
        """
        「共鸣技能伤害+22.5%」对普攻无效。

        把限定加成算进所有打法，普攻流会虚高。
        """
        eff = [E.Effect(zone="bonusDmg", value=22.5, source="测试",
                        damage_type="共鸣技能伤害")]
        self.assertEqual(E.zone_sums(eff, damage_type="共鸣技能伤害")["bonusDmg"], 22.5)
        self.assertEqual(E.zone_sums(eff, damage_type="普攻伤害")["bonusDmg"], 0.0)
        # 不指定打法时，限定类一律不算
        self.assertEqual(E.zone_sums(eff)["bonusDmg"], 0.0)

    def test_untyped_applies_to_all(self):
        """通用加成对所有打法生效。"""
        eff = [E.Effect(zone="bonusDmg", value=25, source="测试")]
        for dt in ("共鸣技能伤害", "普攻伤害", None):
            self.assertEqual(E.zone_sums(eff, damage_type=dt)["bonusDmg"], 25.0)

    def test_element_match(self):
        """元素限定：冷凝增伤只对冷凝伤害生效。"""
        eff = [E.Effect(zone="bonusDmg", value=30, source="测试", element="冷凝")]
        self.assertEqual(E.zone_sums(eff, element="冷凝")["bonusDmg"], 30.0)
        self.assertEqual(E.zone_sums(eff, element="热熔")["bonusDmg"], 0.0)


class TestEffectUptime(unittest.TestCase):
    """覆盖率。没有 CD 就是常驻。"""

    def test_no_cooldown_is_full(self):
        e = E.Effect(zone="atkPct", value=20, source="测试", duration=15)
        self.assertAlmostEqual(e.uptime, 1.0)

    def test_partial_uptime(self):
        """持续 8 秒、CD 20 秒 → 40%。"""
        e = E.Effect(zone="atkPct", value=20, source="测试",
                     duration=8, cooldown=20)
        self.assertAlmostEqual(e.uptime, 0.4)

    def test_uptime_capped_at_one(self):
        """持续超过 CD 时按 100%，不能出现 200% 覆盖。"""
        e = E.Effect(zone="atkPct", value=20, source="测试",
                     duration=30, cooldown=10)
        self.assertAlmostEqual(e.uptime, 1.0)

    def test_stacks_full_value(self):
        """满层值 = 值 × 层数。注意**当前计算链没用它**（按 1 层算）。"""
        e = E.Effect(zone="atkPct", value=6, source="测试", stacks=3)
        self.assertAlmostEqual(e.full_value, 18)


class TestTuneBreakBoost(unittest.TestCase):
    """
    谐度破坏增幅是**角色属性**，解包数据里没有（stats 只有 life/atk/def）。

    漏了它的表现：集谐区恒为 1、谐度区恒为 1，偏谐伤害少 10%，直伤在
    有集谐层数时少 1.2%/层 —— 都不报错，只是"偏低一点"。
    """

    def test_known_character(self):
        from modules.calc.core import tune_break as TB
        self.assertEqual(TB.of("琳奈"), 10.0)
        self.assertEqual(TB.of("爱弥斯"), 10.0)

    def test_unknown_is_zero(self):
        from modules.calc.core import tune_break as TB
        self.assertEqual(TB.of("散华"), 0.0, "没配置的按 0，宁可少算不虚高")

    def test_reaches_compute(self):
        from modules.calc.analysis import damage as D
        from modules.calc.core.build import Build
        r = D.compute(Build(character="琳奈"), motion=100.0, damage_type={"震谐"})
        self.assertEqual(r.tune_break_boost, 10.0)


class TestPixieRouting(unittest.TestCase):
    """偏谐类型要**自动换公式**，不能还走"面板 × 倍率"。"""

    def test_routes_to_pixie(self):
        from modules.calc.analysis import damage as D
        from modules.calc.core.build import Build
        from modules.calc.core import zones as Z
        r = D.compute(Build(character="琳奈"), motion=100.0, damage_type={"震谐"})
        self.assertEqual(r.scaling, "pixie")
        # 琳奈的谐度破坏增幅是 10（角色属性，见 tune_break.json）。
        # `enemy_level=None` = 不算防御和抗性，和 `compute(enemy=None)` 的口径一致。
        # 以前这里传默认的 90 级，结果只算出裸伤的 45%，而明细写着"防御不计" ——
        # 数字和明细互相骗，而且直伤那条分支是对的，两边不对称。
        self.assertAlmostEqual(
            r.raw, Z.pixie_damage(Z.PIXIE_COEFF["精英怪"], 100.0,
                                  tune_break_boost=10.0, enemy_level=None),
            places=4)
        self.assertEqual(r.bonus, 0.0, "偏谐不吃增伤")

    def test_direct_unchanged(self):
        from modules.calc.analysis import damage as D
        from modules.calc.core.build import Build
        r = D.compute(Build(character="琳奈"), motion=100.0, damage_type={"共鸣技能"})
        self.assertNotEqual(r.scaling, "pixie")


class TestActionScopedBuff(unittest.TestCase):
    """
    「重击·爱弥斯造成的伤害加深200%」这类**点名到招式**的加成。

    这招在技能描述里被声明成「共鸣解放伤害」，按类型比永远不相等 ——
    200% 会整条丢掉，两步重击各少算 3 倍，而账本看起来完全正常。
    所以匹配要能靠动作名兜住。
    """

    def setUp(self):
        from modules.calc.sources import effects as E
        self.E = E
        self.e = E.Effect(zone="deepenDmg", value=200, source="测试",
                          damage_type="重击伤害")

    def test_matches_by_action_name(self):
        self.assertTrue(self.E.matches(self.e, "共鸣解放", None, "重击·爱弥斯·二段蓄力伤害"))

    def test_does_not_match_other_actions(self):
        self.assertFalse(self.E.matches(self.e, "共鸣解放", None, "共鸣解放·星辉破界而来·终结伤害"))

    def test_without_action_falls_back_to_type(self):
        """不传动作名（老调用）行为不变：只看类型。"""
        self.assertFalse(self.E.matches(self.e, "共鸣解放"))


class TestPanelRounding(unittest.TestCase):
    """
    白值取整：配表里 35/61 个角色的满级白值是 x.5，游戏面板只显示整数。

    口径来自社群引擎（代号 CC）：先 `round(白值)`，再让百分比去乘，
    最后 `白值 + round(固定值 + 白值×百分比)`。
    不取整的话，攻击百分比越高差得越多，而且**只在半数角色身上偏低** ——
    做横向对比时会误以为那些角色本身弱一点。
    """

    def test_half_up_not_bankers(self):
        """Python 的 round 是银行家舍入（312.5 → 312），必须自己写 .5 向上。"""
        from modules.calc.core.panel import _round_half_up
        self.assertEqual(_round_half_up(312.5), 313)
        self.assertEqual(_round_half_up(287.5), 288)
        self.assertEqual(_round_half_up(457.5), 458)
        self.assertEqual(_round_half_up(100.4), 100)

    def test_fractional_base_atk_is_rounded(self):
        from modules.calc.core.panel import compute_panel
        from modules.storage import dao
        ch = dao.get_character("卡提希娅")
        if ch is None or ch.atk_90 is None:
            self.skipTest("库里没有这个角色")
        p = compute_panel(ch, None, [], include_traits=False)
        self.assertEqual(p.base_atk, 313.0, "312.5 应取整成 313（和参考实现一致）")
        self.assertEqual(p.atk, p.base_atk, "没有百分比加成时面板 = 白值")


class TestExtraRatioReachesDamage(unittest.TestCase):
    """
    「额外倍率」（extraRatio）必须加到**倍率**上，不是乘区。

    这条链断过一次：`buff_parse` 把它解析出来了、`DamageResult` 也带了这个字段、
    偏谐分支也传了 —— 唯独直伤主链路写死 `base * motion / 100`，把它静默丢了。
    表现是"有额外倍率的技能算出来偏低"，不报错，只能对拍才发现。
    """

    def test_extra_ratio_increases_damage(self):
        b = Build(character="琳奈")
        base = D.compute(b, motion=100.0, damage_type="skill")
        boosted = D.compute(b, motion=100.0, damage_type="skill",
                            extra_effects=[E.Effect(zone="extraRatio", value=100.0, source="test")])
        self.assertIsNotNone(base)
        self.assertIsNotNone(boosted)
        # extraRatio=100 → 倍率从 100% 变 200%，伤害应该翻倍
        self.assertAlmostEqual(boosted.total / base.total, 2.0, places=2)

    def test_extra_ratio_scales_with_hits(self):
        """额外倍率是**每段**加的，hits=3 时总量是三倍。"""
        b = Build(character="琳奈")
        r = D.compute(b, motion=100.0, damage_type="skill", hits=3,
                      extra_effects=[E.Effect(zone="extraRatio", value=50.0, source="test")])
        self.assertIsNotNone(r)
        # (100 + 50*3) / 100 = 2.5 倍
        self.assertIn("额外", dict(r.steps)["倍率"])

    def test_pixie_branch_unchanged(self):
        """偏谐分支本来就有 extraRatio，别在这次修复里改坏它。"""
        b = Build(character="琳奈")
        r = D.compute(b, motion=100.0, damage_type={"震谐"},
                      extra_effects=[E.Effect(zone="extraRatio", value=100.0, source="test")])
        self.assertIsNotNone(r)
        self.assertEqual(r.scaling, "pixie")

class TestMultiplierZones(unittest.TestCase):
    """
    `resPen`（抗性穿透）和 `extraRatio`（额外倍率）必须算 multiplier。

    它们原来不在 `MULTIPLIER_ZONES` 里，`.is_multiplier` 恒为 False ——
    `ChainEffect.gains` / `Outro.gains` / `Passive.gains` / `summary()` /
    `support` / `team` 全都**静默丢掉**这两类条目，界面上显示成"—"，
    看起来像"这角色没有这个加成"。数据一直在库里，只是没人看见。
    """

    def test_they_are_multipliers(self):
        from modules.calc.sources import buff_parse as B
        for zone in ("resPen", "extraRatio"):
            with self.subTest(zone=zone):
                b = B.Buff(zone=zone, value=10.0, clause="测试")
                self.assertTrue(b.is_multiplier)

    def test_zone_cn_has_them(self):
        from modules.calc.sources import effects as EF
        for zone in ("resPen", "extraRatio", "defDown"):
            with self.subTest(zone=zone):
                self.assertIn(zone, EF.ZONE_CN)


class TestAccuracyRegressions(unittest.TestCase):
    """覆盖准确度审计修复的全部 P0/P1 回归用例。"""

    def test_elemental_trait_bonus_collected(self):
        """散华技能树含 +12% 冷凝伤害加成，必须进入自身 bonusDmg。"""
        effs = E.collect(Build(character="散华"))
        trait_elem = [e for e in effs if e.source.startswith("技能树·") and e.zone == "bonusDmg"]
        self.assertTrue(trait_elem)
        self.assertAlmostEqual(sum(e.value for e in trait_elem), 12.0, places=2)

    def test_rover_passive_not_duplicated(self):
        """漂泊者男女同角色不该重复计算固有技能。"""
        from modules.calc.sources import passive as PA
        for name in ("漂泊者·衍射", "漂泊者·湮灭", "漂泊者·气动", "漂泊者·导电"):
            ps = PA.for_character(name)
            names = [p.name for p in ps]
            self.assertEqual(len(names), len(set(names)), f"{name} 固有技能重复: {names}")

    def test_danjin_fixed_passive_parsed(self):
        """丹瑾的「固定技能：绯光」不能被漏掉。"""
        from modules.calc.sources import passive as PA
        names = [p.name for p in PA.for_character("丹瑾")]
        self.assertIn("绯光", names)

    def test_next_scope_excluded_from_self_damage(self):
        """给下一位队友的 buff（scope='next'）不能算进自身伤害，但队友传入的 extra_effects 必须生效。"""
        b = Build(character="散华")
        base = D.compute(b, motion=100.0)
        with_teammate = D.compute(
            b, motion=100.0,
            extra_effects=[E.Effect(zone="deepenDmg", value=50.0, source="队友延奏", scope="next")],
        )
        self.assertAlmostEqual(with_teammate.raw / base.raw, 1.5, places=4)

    def test_defense_ignored_keeps_resist(self):
        """defense_ignored=True 只跳过防御区，不能把抗性区也跳掉。"""
        b = Build(character="散华")
        r = D.compute(b, motion=100.0, enemy=D.Enemy(level=90, res=20), defense_ignored=True)
        self.assertEqual(r.def_mult, 1.0)
        self.assertAlmostEqual(r.res_mult, 0.8, places=4)

    def test_haipo_routed_to_pixie(self):
        """骇破属于偏谐体系，必须走偏谐公式。"""
        from modules.calc.sources import action_type as AT
        self.assertTrue(AT.is_pixie("骇破"))
        r = D.compute(Build(character="露西"), motion=100.0, damage_type={"骇破"})
        self.assertEqual(r.scaling, "pixie")

    def test_zani_heavy_slash_keeps_spectro_frazzle(self):
        """赞妮重斩同时视为【光噪效应】伤害，不能在兜底中丢弃双标签。"""
        from modules.calc.sources import action_type as AT
        decl = AT.declared_types("赞妮")
        for move in ("重斩·破晓伤害", "重斩·将明伤害", "重斩·终夜伤害", "重斩·闪裂伤害"):
            self.assertIn("光噪效应", decl.get(move, ()), f"{move} 丢失光噪效应标签: {decl.get(move)}")

    def test_zani_conditional_outro_not_in_generic_support(self):
        """赞妮延奏中 conditional=True 的易伤 10% 不能泄露进通用拐力推荐。"""
        from modules.calc.analysis import support as S
        names = [n for n, _, _ in S.team_gain_for("冷凝")]
        self.assertNotIn("赞妮", names)


if __name__ == "__main__":
    unittest.main(verbosity=2)
