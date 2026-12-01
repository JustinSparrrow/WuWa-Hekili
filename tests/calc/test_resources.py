"""
资源模拟的测试。

重点不是"数值对不对"（那些来自社区信息，核不了），
而是**记账的语义对不对**：溢出要不要报、不足要不要夹、阶梯怎么累加。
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


def _fresh():
    """清掉 lru_cache，让测试看到最新的 resources.json。"""
    from modules.calc.core import resources as R
    R.load.cache_clear()
    return R


class TestAffectsLadder(unittest.TestCase):
    """阶梯是**分段累加**，不是「超过 7 层就整段换成 2%」。"""

    def test_flat(self):
        R = _fresh()
        a = R.Affects(zone="bonusDmg", per_stack=7)
        self.assertEqual(a.value_at(3), 21)
        self.assertEqual(a.value_at(0), 0)

    def test_ladder_qingxiao(self):
        """
        清宵：前 7 层每层 7%，8~15 层每层 2%，满层 65%。

        7×7 + 8×2 = 49 + 16 = 65 —— 这个数和社区给的对得上，
        说明"分段累加"的理解是对的（如果是"整段替换"，10 层只有 20%）。
        """
        R = _fresh()
        a = R.Affects(zone="dmgTakenInc", ladder=[(7, 7), (8, 2)])
        self.assertEqual(a.value_at(7), 49)
        self.assertEqual(a.value_at(8), 51)
        self.assertEqual(a.value_at(15), 65)
        # 超过上限不该继续涨
        self.assertGreaterEqual(a.value_at(20), 65)


class TestMatch(unittest.TestCase):
    def test_exact_and_prefix(self):
        R = _fresh()
        table = {"重击·爱弥斯·二段蓄力": 2, "变奏": 1}
        self.assertEqual(R._match(table, "重击·爱弥斯·二段蓄力"), 2)
        self.assertEqual(R._match(table, "重击·爱弥斯·二段蓄力伤害"), 2)
        self.assertEqual(R._match(table, "变奏技能伤害"), 1)

    def test_no_substring_false_positive(self):
        """
        只做前缀，不做包含。

        `爱弥斯` 不该命中 `普攻·爱弥斯第一段伤害` —— 那样会把
        "角色名"当成规则，一匹配就是全中。
        """
        R = _fresh()
        self.assertIsNone(R._match({"爱弥斯": 1}, "普攻·爱弥斯第一段伤害"))


class TestSimulate(unittest.TestCase):
    def setUp(self):
        R = _fresh()
        self.R = R
        self.defs = (
            R.ResourceDef(character="甲", name="能量", max=10, init=0,
                          gain={"技能A": 4}, spend={"技能B": 6}),
            R.ResourceDef(character="乙", name="标记", max=5, init=0, scope="team",
                          gain={"技能A": 1}),
        )

    def test_gain_and_spend(self):
        rows = self.R.simulate([("甲", "技能A"), ("甲", "技能A"), ("甲", "技能B")],
                               self.defs)
        self.assertEqual(rows[1].balances["甲·能量"], 8)
        self.assertEqual(rows[2].balances["甲·能量"], 2, "8 - 6")

    def test_overflow_clamps_silently(self):
        """
        攒满**不报警**，只截断。

        溢出是正常行为（同步率 30+200 就该截到 200）。报成警告会让
        真正的"放不出来"淹没在噪音里。
        """
        rows = self.R.simulate([("甲", "技能A")] * 4, self.defs)
        # 4 次 ×4 = 16，上限 10
        self.assertEqual(rows[3].balances["甲·能量"], 10)
        self.assertFalse(any("溢出" in w for w in rows[3].warnings), rows[3].warnings)
        # 第 3 次实际只涨了 2（8→10），不是名义的 4；第 4 次已经满了，涨 0
        self.assertEqual(rows[2].deltas["甲·能量"], 2)
        self.assertEqual(rows[3].deltas["甲·能量"], 0)

    def test_shortfall_warns_and_goes_negative(self):
        """
        不足时**报警且余额变成负数**，不夹到 0。

        夹到 0 会让轴"看起来能打"、伤害还照算 —— 这是最坏的一种错。
        负数才能让后面的校验器看出"这一步根本放不出来"。
        """
        rows = self.R.simulate([("甲", "技能B")], self.defs)
        self.assertEqual(rows[0].balances["甲·能量"], -6)
        self.assertTrue(any("需要 6" in w for w in rows[0].warnings))

    def test_scope_self_ignores_other_characters(self):
        """`self` 只认自己的动作：乙打技能A，甲的能量不该涨。"""
        rows = self.R.simulate([("乙", "技能A")], self.defs)
        self.assertNotIn("甲·能量", rows[0].balances)
        self.assertEqual(rows[0].balances["乙·标记"], 1)

    def test_scope_team_counts_everyone(self):
        """`team` 认全队：甲打技能A，同在队里的乙也跟着涨。"""
        rows = self.R.simulate([("甲", "技能A"), ("乙", "无关动作")], self.defs)
        self.assertEqual(rows[0].balances["乙·标记"], 1)

    def test_only_characters_on_field(self):
        """
        不在队里的角色不启用。

        `team` 是"全队动作都算"，不是"不管在不在都算"——
        不筛的话，嘉贝莉娜（余火）会在爱琳莫的轴上凭空攒层。
        """
        R = self.R
        defs = (R.ResourceDef(character="甲", name="能量", max=10, init=0,
                              gain={"技能A": 4}),
                R.ResourceDef(character="丙", name="余火", max=40, init=0,
                              scope="team", gain={"技能A": 8}))
        rows = R.simulate([("甲", "技能A")], defs)
        self.assertIn("甲·能量", rows[0].balances)
        self.assertNotIn("丙·余火", rows[0].balances, "丙不在队里")

    def test_decay(self):
        R = self.R
        defs = (R.ResourceDef(character="甲", name="层", max=9, init=3,
                              decay_per_step=1),)
        rows = R.simulate([("甲", "无关动作")] * 3, defs)
        self.assertEqual(rows[2].balances["甲·层"], 0)


class TestRealData(unittest.TestCase):
    """真实 `resources.json` 的加载（只验结构，不验数值是否有据）。"""

    def test_loads(self):
        R = _fresh()
        defs = R.load()
        keys = {d.key for d in defs}
        self.assertIn("爱弥斯·共鸣率", keys)
        self.assertIn("达妮娅·黯核", keys)
        self.assertIn("嘉贝莉娜·余火", keys)
        self.assertIn("清宵·心识锁定", keys)

    def test_notes_are_kept(self):
        """
        `_missing` 必须能被读出来。

        这条看着没用，其实是在防"假装做完"—— 数据里标了「没查到」，
        代码就得能把它吐出来，否则过两周谁都不记得哪条是估的。
        """
        R = _fresh()
        by_key = {d.key: d for d in R.load()}
        self.assertTrue(by_key["爱弥斯·共鸣率"].notes)
        self.assertTrue(by_key["清宵·心识锁定"].notes)

    def test_yuhuo_ladder(self):
        """余火：40 层 × 1.5 = 60%（满层才给）。"""
        R = _fresh()
        d = next(x for x in R.load() if x.key == "嘉贝莉娜·余火")
        self.assertEqual(d.max, 40)
        self.assertAlmostEqual(d.affects[0].value_at(40), 60.0)
        self.assertAlmostEqual(d.affects[0].value_at(20), 30.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
