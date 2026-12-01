"""
文本解析：每一条都是**真实踩过的坑**。

这里的用例不是"覆盖率驱动"，是"错过的才写"。每条注释里的例子都来自真实
游戏文案，改判定顺序或正则最容易悄悄弄坏其中一条 —— 而弄坏的表现不是
报错，是"这个角色算出来偏低/偏高一点"，没人会发现。

    python calc/tests/test_buff_parse.py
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

from modules.calc.sources import buff_parse as bp        # noqa: E402


def _one(text, zone=None):
    """取第一条（或指定乘区的第一条）buff。"""
    bs = bp.inline_buffs(text)
    if zone:
        bs = [b for b in bs if b.zone == zone]
    return bs[0] if bs else None


class TestExtraMove(unittest.TestCase):
    """「造成 X% 攻击的伤害」这类：链里是白给的一招，技能里是技能自己的倍率。"""

    def test_chain_extra_move(self):
        from modules.calc.sources import chain as CH
        buffs = [b for c in CH.load("鉴心") if c.level == 6 for b in c.buffs]
        self.assertTrue(any(b.zone == "extraRatio" and abs(b.value - 556.67) < 0.01
                            for b in buffs), buffs)

    def test_extra_move_times_count(self):
        """
        参考实现的额外倍率是**总量**：2 个猎杀影 ×100% = 200、最多 4 次 ×419.59 = 1678.36。
        次数可能写在下一句（布兰特：`…造成 440% 伤害。爆炸最多可触发 2 次`）。
        """
        from modules.calc.sources import chain as CH

        def extra(name: str, level: int) -> float:
            return next(b.value for c in CH.load(name) if c.level == level
                        for b in c.buffs if b.zone == "extraRatio")

        self.assertAlmostEqual(extra("卡卡罗", 6), 200.0)
        self.assertAlmostEqual(extra("吟霖", 6), 1678.36)
        self.assertAlmostEqual(extra("布兰特", 2), 880.0)
        self.assertAlmostEqual(extra("相里要", 1), 48.0)

    def test_range_keeps_only_delta(self):
        """
        「由 270% 提升至 560%」：270 是技能**原本就有**的倍率提升，链只补 290。

        以前两条都记（270 和 560），270 是重复计算。参考实现只存补差。
        """
        got = bp.inline_buffs("伤害倍率提升效果由270%提升至560%")
        self.assertEqual([(b.zone, b.value) for b in got], [("multBoost", 290.0)])
        got = bp.inline_buffs("伤害倍率提升效果从255%变为480%")
        self.assertEqual([(b.zone, b.value) for b in got], [("multBoost", 225.0)])

    def test_probability_is_not_damage(self):
        """「有 10% 概率免疫伤害」不是额外一击。"""
        self.assertEqual(bp.inline_buffs("釉瑚有10%概率免疫伤害和受击"), [])

    def test_skill_text_unchanged(self):
        """技能描述里同样的话不能变成额外倍率（会把它自己的伤害再算一遍）。"""
        got = bp.inline_buffs("造成100%攻击的冷凝伤害")
        self.assertEqual(got, [])


class TestZonePriority(unittest.TestCase):
    """判定顺序即优先级。这几条顺序写反都不会报错。"""

    def test_crit_dmg_not_bonus(self):
        """
        「暴击伤害提升100%」必须判成 critDmg。

        因为在「伤害加成/提升」之前判，否则会被归成 `bonusDmg<暴击伤害>`
        —— 数值一样，但那是增伤区不是暴击。散华 5 阶共鸣链踩过。
        """
        b = _one("共鸣回路冰绽的暴击伤害提升100%")
        self.assertEqual(b.zone, "critDmg")
        self.assertEqual(b.value, 100)
        # 面板属性不该挂伤害类型（否则会拼出 critDmg<暴击伤害> 这种自己限定自己）
        self.assertIsNone(b.damage_type)

    def test_mult_boost_not_bonus(self):
        """
        「伤害**倍率**提升」是抬高倍率，不是增伤。

        今汐「变奏技能蟠龙清辉伤害倍率提升50%」= 特殊乘区 ×1.5，
        判成增伤会算成 +50%（差很多，因为增伤是加法）。

        注意措辞：**「倍率提升」和「倍率增加」在参考实现里是两个乘区** ——
        提升 → specialFinal1，增加 → extraRatio（加到倍率上）。
        这里的真实文本是「提升」。
        """
        b = _one("变奏技能蟠龙清辉伤害倍率提升50%")
        self.assertEqual(b.zone, "multBoost")

    def test_each_layer_is_not_interval(self):
        """
        「每层」的「每」不是频率词。

        忌炎 6 阶「每层【锐意之势】使…伤害倍率提升120%」曾被判成 interval，
        倍率提升整条丢失。
        """
        b = _one("每层【锐意之势】使共鸣解放苍躣八荒·后动的伤害倍率提升120%")
        self.assertEqual(b.zone, "multBoost")
        self.assertEqual(b.value, 120)

    def test_real_interval_still_works(self):
        """
        反过来，「每15秒可触发1次」仍要判成 interval。

        注意它**不会**作为独立 buff 出现 —— 时效会被回填到主效果的
        `cooldown` 上。所以断言的是 atkPct 的 cooldown，不是找一条 zone=interval。
        """
        b = _one("攻击提升10%，每15秒可触发1次")
        self.assertEqual(b.zone, "atkPct")
        self.assertEqual(b.cooldown, 15)


class TestDamageType(unittest.TestCase):
    """伤害类型的限定词。这几条都出现过「抢走」的情况。"""

    def test_effect_damage_type(self):
        """「聚爆效应**伤害**加深」——效应直接修饰伤害，是类型。"""
        b = _one("目标受到的聚爆效应伤害加深60%")
        self.assertEqual(b.damage_type, "聚爆效应伤害")

    def test_effect_on_enemy_is_not_type(self):
        """
        「对拥有【异常效应】的**目标**造成的**气动伤害**」——
        异常效应是敌人的状态条件，气动才是归属。

        卡提希娅延奏踩过：判成「气动 + 异常效应伤害」双重限定。
        """
        b = _one("对拥有【异常效应】的目标造成的气动伤害加深17.5%")
        self.assertEqual(b.element, "气动")
        self.assertIsNone(b.damage_type)

    def test_skill_name_is_not_type(self):
        """
        「施放**延奏技能**·XX时，导电伤害加深20%」——
        技能名里的「延奏技能」不能当伤害类型，会把「导电」挤掉。

        吟霖 / 丹瑾 / 秋水三条都踩过。
        """
        b = _one("施放延奏技能·XX时，下一位登场角色导电伤害加深20%")
        self.assertEqual(b.element, "导电")
        self.assertIsNone(b.damage_type)

    def test_all_attribute_is_not_type(self):
        """
        「所有角色**全属性**伤害加成」——全属性=所有元素，不限定。

        今汐 4 阶曾被截成「有角色全属性伤害」。
        """
        b = _one("附近队伍中所有角色全属性伤害加成提升20%")
        self.assertIsNone(b.damage_type)
        self.assertIsNone(b.element)

    def test_pronoun_is_not_type(self):
        """「受到**该**伤害」——代词不是类型。赞妮延奏踩过。"""
        b = _one("造成全伤害加成10%，受到该伤害提升")
        if b is not None:
            self.assertNotIn("该", b.damage_type or "")

    def test_type_across_form_qualifier(self):
        """
        「**重击**·机兵造成的伤害加深200%」——类型和「伤害」之间隔着形态限定。

        爱弥斯固有踩过：旧正则只允许隔 2 个字，判不出类型 → 落到"无类型"，
        等于给**所有**伤害加 200% 加深，账凭空 ×3 且看不出异常
        （用轴账本对账时才发现：他每一段伤害都乘了 3）。

        注意「机兵」这个形态维度我们还没有，所以这里只能收到「重击」——
        偏保守地接受了"本体重击也吃到"的误差。
        """
        b = _one("重击·机兵造成的伤害加深200%")
        self.assertEqual(b.damage_type, "重击伤害")

    def test_type_across_skill_name(self):
        """
        「**共鸣解放**星辉破界而来·终结伤害加深25%」——类型后跟的是技能名。

        旧写法把兜底正则截出来的「界而来·终结」当类型（`{2,6}` 长度上限切了一半），
        这种类型库里永远不存在 → 这条加成**从来不生效**，而且看着有数据。
        """
        b = _one("共鸣解放星辉破界而来·终结伤害加深25%")
        self.assertEqual(b.damage_type, "共鸣解放伤害")


class TestTiming(unittest.TestCase):
    """时效（持续/冷却/层数）必须挂到效果上，不能是独立 buff。"""

    def test_same_sentence(self):
        """同句内的时效属于本句主效果。"""
        b = _one("忌炎的攻击提升28%，持续15秒，每15秒可触发1次")
        self.assertEqual(b.zone, "atkPct")
        self.assertEqual(b.duration, 15)
        self.assertEqual(b.cooldown, 15)
        self.assertAlmostEqual(b.uptime, 1.0)      # 15/15 = 100%

    def test_cross_sentence_pure_timing(self):
        """
        本句没时效，且**下一句是纯时效句** → 继承。

        穗穗：「…冷凝伤害提升240%。每25秒最多触发1次。」
        """
        b = _one("造成的冷凝伤害提升240%。每25秒最多触发1次。")
        self.assertEqual(b.duration or 0, 0)       # 一次性，没有持续
        self.assertEqual(b.cooldown, 25)

    def test_no_cross_sentence_with_own_effect(self):
        """
        下一句自己有主效果时**不继承**。

        「攻击+10%。暴击+5%，持续8秒。」里那个 8 秒属于暴击，不属于攻击。
        继承的话攻击也会被安上 8 秒持续。
        """
        bs = bp.inline_buffs("攻击提升10%。暴击提升5%，持续8秒。")
        atk = next(b for b in bs if b.zone == "atkPct")
        self.assertIsNone(atk.duration)

    def test_stacks(self):
        """「可叠加N层」记在 stacks，不当独立 buff。"""
        b = _one("攻击提升6%，可叠加2层，持续10秒")
        self.assertEqual(b.stacks, 2)
        self.assertEqual(b.duration, 10)


class TestConditional(unittest.TestCase):
    """只对单次攻击生效的加成，不能当常驻。"""

    def test_once_attack_is_conditional(self):
        """
        穗穗「使**该次攻击**的暴击率提升80%」——覆盖率不到 5%。

        按常驻算，裸伤从 295 虚高到 1393（全角色最高）。
        """
        bs = bp.inline_buffs(
            "并使该次攻击的暴击率提升80%，造成的冷凝伤害提升240%。每25秒最多触发1次。")
        self.assertTrue(bs)
        for b in bs:
            self.assertTrue(b.conditional, f"{b.zone} 应该被标为条件性")

    def test_normal_buff_not_conditional(self):
        """普通的「施放技能时，持续N秒」不算条件性 —— 循环里能维持覆盖。"""
        b = _one("施放变奏技能时，攻击提升20%，持续8秒")
        self.assertFalse(b.conditional)


class TestNoise(unittest.TestCase):
    """三类会混进结果的噪音，长得都像正常数据。"""

    def test_conversion_formula_skipped(self):
        """
        「每超过1%共鸣效率**计算为**0.2%伤害提升」是换算比率，不是固定加成。

        穗穗一条延奏曾因此多出 4 条垃圾（1 / 0.2 / 0.12 / 0.1）。
        """
        bs = bp.inline_buffs(
            "每超过1%的共鸣效率计算为0.2%的伤害提升，上限12%。")
        self.assertEqual(bs, [], "换算公式不该产出 buff")

    def test_fullwidth_percent(self):
        """
        全角「％」要能解析。今汐「衍射属性伤害加成提升20％」曾整条消失。
        """
        b = _one("今汐的衍射属性伤害加成提升20％")
        self.assertIsNotNone(b)
        self.assertEqual(b.value, 20)
        self.assertEqual(b.element, "衍射")

    def test_damage_motion_not_buff(self):
        """「造成100%攻击的伤害」是倍率，不是加成。"""
        bs = bp.inline_buffs("对周围的目标造成总计菲比攻击528.41%的衍射伤害。")
        self.assertEqual(bs, [])


class TestTemplate(unittest.TestCase):
    """模板路径（武器 / 共鸣链）：一维参数 + 时效回填。"""

    def test_flat_params(self):
        from modules.storage import dao
        text = dao.render_flat("攻击提升{0}，持续{1}秒。", ["28%", "15"])
        b = bp.inline_buffs(text)[0]
        self.assertEqual(b.zone, "atkPct")
        self.assertEqual(b.value, 28)
        self.assertEqual(b.duration, 15)

    def test_render_flat_vs_template(self):
        """
        `render_flat` 处理一维，`render_template` 处理二维。

        把一维喂给 `render_template`，`params[slot][level-1]` 会取到字符串的
        第 N 个字符，或者 TypeError 走 except 保留 `{0}` —— 两种都不报错。
        """
        from modules.storage import dao
        self.assertEqual(dao.render_flat("生命提升{0}", ["10%"]), "生命提升10%")
        # 二维才会按档位取
        self.assertEqual(dao.render_template("生命提升{0}", [["5%", "10%"]], 2),
                         "生命提升10%")


class TestHealVsPanelHP(unittest.TestCase):
    """
    「生命上限」既可能是治疗量，也可能是面板生命%。

    区分的唯一依据是**有没有治疗动词**：

        回复 1.5% 生命上限      → 治疗量
        基于生命上限的护盾      → 护盾量
        生命上限提升 12%        → 面板生命%

    早期把「生命上限」整个当治疗，白芷 3 阶共鸣链因此解析成
    `heal 12`（治疗加成），面板一点没加 —— 血条短了一截，不报错。
    """

    def test_panel_hp_not_heal(self):
        got = [(b.zone, b.value) for b in bp.inline_buffs("白芷的生命上限提升12%，持续10秒")]
        self.assertIn(("hpPct", 12.0), got)

    def test_heal_still_heal(self):
        """带「治疗量」的仍然是治疗区，不能因为改了判定就变成面板生命。"""
        got = [(b.zone, b.value) for b in bp.inline_buffs("治疗量为生命上限的8%")]
        self.assertIn(("heal", 8.0), got)

    def test_shield_is_not_panel(self):
        """「基于生命上限的护盾」是护盾量，不是给角色加面板生命。"""
        got = [b.zone for b in bp.inline_buffs("获得基于莉莉10%生命上限的护盾")]
        self.assertNotIn("hpPct", got)


class TestRangeUpgrade(unittest.TestCase):
    """
    「由 A 提升至 B」要记成**补差 B-A**，而且必须标 `base`（累加）。

    踩过两个坑，都在同一段里：
    1. `value *= count` 写在区间比对**之前** → 带次数的句子和 A/B 都对不上，
       整条悄悄走 else，既不跳过也不改写成补差。
    2. 补差恰好等于 A（`B == 2A`）时，`forced` 用**改写后**的值和 A 比，
       判成 `upgraded` → `summary()` 取 max 而不是相加，
       「由 200% 提升至 400%」算出来还是 200%。
    """

    def test_b_equals_2a_is_base_not_upgraded(self):
        out = bp.inline_buffs("共鸣解放倍率由200%提升至400%")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].value, 200.0)          # 补差 = 400 - 200
        self.assertEqual(out[0].variant, "base")       # 累加项，不能取 max

    def test_count_only_applies_to_extra_ratio(self):
        """
        次数只对 `extraRatio` 生效（「造成 X% 攻击的伤害，最多 2 次」）。

        顺带记一个**没被测试覆盖**的修法：`value *= count` 原来写在区间比对
        之前，带次数的区间句会因此和 A/B 都对不上。已经挪到之后，
        但真实语料里「由 A 提升至 B」和「最多 N 次」几乎不同时出现，
        构造不出自然的用例 —— 这里只钉住"普通乘区不乘次数"。
        """
        out = bp.inline_buffs("技能倍率由50%提升至100%，最多可触发2次")
        self.assertEqual(out[0].value, 50.0)           # multBoost 不吃次数

    def test_plain_value_still_works(self):
        out = bp.inline_buffs("攻击提升20%")
        self.assertEqual(out[0].value, 20.0)
        self.assertEqual(out[0].variant, "base")


class TestParserAccuracyFixes(unittest.TestCase):
    """覆盖解析准确度修复：模板截断、血量阈值、固定暴伤、减攻/减防、换算句、点数增幅、作用域。"""

    def test_template_crit_dmg_not_truncated(self):
        out = bp.parse_template("施放共鸣技能时，暴击伤害提升{0}", [["20%"]], refine=1)
        self.assertEqual([(b.zone, b.value) for b in out], [("critDmg", 20.0)])

    def test_template_hp_threshold_not_hp_buff(self):
        out = bp.parse_template("生命高于{0}时攻击提升{1}，生命低于{2}时回复{3}生命",
                                [["80%"], ["15%"], ["40%"], ["5%"]], refine=1)
        zones = [b.zone for b in out]
        self.assertNotIn("hpPct", zones)
        self.assertIn("atkPct", zones)

    def test_fixed_crit_dmg_not_stacked_or_extra_ratio(self):
        out = bp.inline_buffs("暴击伤害固定为275%", extra_moves=True)
        self.assertEqual(out, [])

    def test_enemy_atk_down_ignored_and_def_down_mapped(self):
        self.assertEqual(bp.inline_buffs("使目标攻击降低20%"), [])
        out = bp.inline_buffs("使目标防御降低18%")
        self.assertEqual([(b.zone, b.value) for b in out], [("defDown", 18.0)])

    def test_flat_tune_break_points_parsed(self):
        out = bp.inline_buffs("谐度破坏增幅提升20点")
        self.assertEqual([(b.zone, b.value) for b in out], [("tuneBreakBoost", 20.0)])

    def test_periodic_atk_buff_not_swallowed_as_interval(self):
        out = bp.inline_buffs("自身攻击每1.5秒提升5%")
        self.assertEqual([(b.zone, b.value) for b in out], [("atkPct", 5.0)])

    def test_different_scope_same_value_not_deduped(self):
        out = bp.inline_buffs("队伍中角色气动伤害提升15%，自身气动伤害额外提升15%")
        self.assertEqual(len(out), 2)
        self.assertEqual({b.scope for b in out}, {"team", "self"})

    def test_conversion_clause_skipped(self):
        out = bp.inline_buffs("每超过1%的共鸣效率使自身声骸技能伤害加成提升2%")
        self.assertEqual(out, [])

    def test_outro_damage_covers_variants(self):
        d1 = bp.outro_damage("造成100%的衍射伤害。")
        d2 = bp.outro_damage("造成总计菲比攻击528.41%的衍射伤害。")
        self.assertIsNotNone(d1)
        self.assertAlmostEqual(d1["multiplier"], 100.0)
        self.assertIsNotNone(d2)
        self.assertAlmostEqual(d2["multiplier"], 528.41)


if __name__ == "__main__":
    unittest.main(verbosity=2)
