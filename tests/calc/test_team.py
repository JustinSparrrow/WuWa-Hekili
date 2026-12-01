"""
组队收益：主 C 吃满队友加成后打多少，每个队友贡献多少。

这块最容易错的两件事：

1. **把 `scope=self` 的延奏当成拐** —— 那是角色自己的强化，给别人是 0
2. **把几个队友的加成简单相加当成倍率** —— 同乘区相加是线性的，
   但乘到伤害上是边际递减的。25% 加深在已有 20% 时只值 20.8%

    python calc/tests/test_team.py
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

from modules.calc.analysis import team as T                     # noqa: E402
from modules.calc.sources import outro as O                     # noqa: E402


def _team():
    """散华 + 折枝 + 莉莉：一个冷凝普攻 C，一个冷凝拐，一个通用加深拐。"""
    return [T.Member("散华", "千古洑流"), T.Member("折枝"), T.Member("莉莉")]


class TestBuffsFrom(unittest.TestCase):
    def test_self_scoped_gives_nothing(self):
        """
        `scope=self` 的延奏是纯自身强化，给别人是 0。

        算成拐的话，这个角色会凭空出现在所有人的推荐名单里。
        """
        # 现有数据里 scope=self 的延奏恰好都没有可提的数值，所以这条现在
        # 是"空跑"的守卫 —— 将来某个自身强化被解析出数字时，它才会真正生效。
        for o in O.load_all():
            if o.scope != "self":
                continue
            got, _ = T.buffs_from(o.character)
            self.assertEqual(got, [], o.character)

    def test_next_scoped_returns_buffs(self):
        got, notes = T.buffs_from("散华")
        self.assertTrue(got)
        self.assertTrue(notes, "「给下一位」要留下假设说明")

    def test_effect_carries_type_and_element(self):
        """条件必须跟着走，否则组队时会变成无条件加成。"""
        got, _ = T.buffs_from("散华")
        e = got[0]
        self.assertEqual(e.damage_type, "普攻伤害")
        self.assertEqual(e.zone, "deepenDmg")

    def test_unknown_character(self):
        self.assertEqual(T.buffs_from("不存在的角色"), ([], []))


class TestTeamDamage(unittest.TestCase):
    def test_teammates_increase_damage(self):
        r = T.compute_team(_team(), damage_type="普攻伤害")
        self.assertIsNotNone(r)
        self.assertGreater(r.damage, r.solo)
        self.assertAlmostEqual(r.gain, 0.45, places=3)

    def test_damage_type_filter_matters(self):
        """
        不指定打法时，折枝的「共鸣技能伤害加深 25%」不算；
        指定了才进 —— 这条差异就是 25%。

        两边算法必须同一套：组队里放宽条件，组队数就没法和单人数对照。
        """
        no_type = T.compute_team(_team())
        with_type = T.compute_team(_team(), damage_type="共鸣技能伤害")
        self.assertAlmostEqual(no_type.gain, 0.45, places=3)
        self.assertAlmostEqual(with_type.gain, 0.70, places=3)

    def test_solo_baseline_has_no_teammate_buffs(self):
        r = T.compute_team(_team(), damage_type="普攻伤害")
        solo = T.compute_team([T.Member("散华", "千古洑流")], damage_type="普攻伤害")
        # 单人队没有队友，solo == damage
        self.assertAlmostEqual(solo.solo, solo.damage, places=6)
        # 主 C 自己的基线不受队友影响
        self.assertAlmostEqual(r.solo, solo.damage, places=6)

    def test_empty_team(self):
        self.assertIsNone(T.compute_team([]))


class TestContributions(unittest.TestCase):
    def test_marginal_is_sublinear(self):
        """
        25% 加深在已有 20% 加深时，边际只有 20.8%，不是 25%。

        (1+0.45)/(1+0.20) = 1.208 —— 这就是"同乘区边际递减"。
        直接按 25% 报，会让"再加一个拐"的收益看起来比实际高。
        """
        r = T.compute_team(_team(), damage_type="普攻伤害")
        got = dict(r.contributions)
        self.assertAlmostEqual(got["莉莉"], 0.208, places=3)
        self.assertLess(got["莉莉"], 0.25)

    def test_order_independent(self):
        """留一法不依赖排列顺序 —— 换个队伍顺序结论不变。"""
        a = T.compute_team(_team(), damage_type="普攻伤害")
        b = T.compute_team([T.Member("散华", "千古洑流"),
                            T.Member("莉莉"), T.Member("折枝")],
                           damage_type="普攻伤害")
        self.assertAlmostEqual(a.damage, b.damage, places=3)
        self.assertAlmostEqual(dict(a.contributions)["折枝"],
                               dict(b.contributions)["折枝"], places=4)

    def test_sorted_desc(self):
        r = T.compute_team(_team(), damage_type="共鸣技能伤害")
        gains = [g for _, g in r.contributions]
        self.assertEqual(gains, sorted(gains, reverse=True))


class TestControlVariables(unittest.TestCase):
    """副词条是控制变量：所有人同一套、同一档，差异只来自配队。"""

    def test_same_echo_means_same_subs(self):
        a = T.Member("散华", echo_set="凝夜白霜").build()
        b = T.Member("折枝", echo_set="凝夜白霜").build()
        subs_a = {n for s in a.echo.slots for n, _ in s.subs}
        subs_b = {n for s in b.echo.slots for n, _ in s.subs}
        self.assertEqual(subs_a, subs_b)
        self.assertEqual(subs_a, set(T.CONTROL_SUBS))

    def test_no_echo_when_not_given(self):
        self.assertIsNone(T.Member("散华").build().echo)


if __name__ == "__main__":
    unittest.main(verbosity=2)
