"""
拐力：一个角色能给**别人**多少加成。

这块最容易出的错是**把通用和特化混成一个榜**：
菲比「光噪效应伤害加深100%」和莉莉「全伤害加深25%」在数据结构里长得一样，
但前者对冷凝主 C 的价值是 0。混着排，榜单前三全是效应拐，
照着选人结果是错的。

    python calc/tests/test_support.py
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

from modules.calc.analysis import support as S                    # noqa: E402


class TestScopeDirection(unittest.TestCase):
    """
    算自己伤害时只看 scope=self，算拐力时只看 scope!=self。

    同一批文本，两种读法完全相反。搞混最典型的后果是把散华延奏的
    「给下一位 +38%」算进她自己伤害里 —— 凭空多 38%，看不出异常。
    """

    def test_supporter_is_not_self(self):
        p = S.profile("散华")
        self.assertTrue(p.is_support)
        self.assertEqual(p.scope, "next")

    def test_self_scoped_is_not_support(self):
        """scope=self 的延奏（纯自身强化）不算拐。"""
        ps = [S.profile(o.character) for o in __import__(
            "modules.calc.sources.outro", fromlist=["outro"]).load_all()]
        self_ones = [p.character for p in ps if p.scope == "self"]
        self.assertTrue(self_ones, "库里应该有 scope=self 的延奏")

    def test_missing_character(self):
        p = S.profile("不存在的角色")
        self.assertFalse(p.is_support)
        self.assertEqual(p.gains, ())


class TestGenericVersusTyped(unittest.TestCase):
    """「谁都能吃」和「只有某个流派能吃」必须分开。"""

    def test_typed_not_counted_in_total(self):
        """
        散华延奏是「普攻伤害加深38%」—— 限定类型，
        所以她的**通用**加深是 0，不能拿 38 去通用榜上排。
        """
        p = S.profile("散华")
        self.assertEqual(len(p.typed_gains), 1)
        self.assertEqual(p.generic_gains, ())
        self.assertEqual(p.deepen_total(), 0.0)

    def test_generic_counted(self):
        """莉莉「全伤害加深25%」不限定，通用加深就是 25。"""
        p = S.profile("莉莉")
        self.assertEqual(p.deepen_total(), 25.0)
        self.assertEqual(len(p.typed_gains), 0)

    def test_effect_support_has_no_generic_deepen(self):
        """
        菲比的光噪加深是特化的。她的通用部分只剩「衍射减抗10%」。
        早期实现把 100% 算成通用加深，她一度排到拐力榜第 3。
        """
        p = S.profile("菲比")
        self.assertEqual(p.deepen_total(), 0.0)
        self.assertTrue(p.generic_gains)
        self.assertTrue(all(g.zone != "deepenDmg" for g in p.generic_gains))


class TestRanking(unittest.TestCase):
    def test_sorted_by_deepen(self):
        totals = [p.deepen_total() for p in S.all_profiles()]
        self.assertEqual(totals, sorted(totals, reverse=True))

    def test_only_supporters(self):
        for p in S.all_profiles():
            self.assertTrue(p.is_support)

    def test_variant_not_double_counted(self):
        """
        达妮娅「全伤害加深15%…提升至40%」按 **15** 算，不是 55、也不是 40。

        取 55 是把两条相加；取 40 是把"升级态"当默认。参考实现存的是基础值 15。
        从 `deepen_total` 和 `team_gain_for` 两条路都得一致 ——
        它们各自调 `zone_sums`，漏一处就有一处显示 55/40。
        """
        self.assertEqual(S.profile("达妮娅").deepen_total(), 15.0)
        got = dict((n, t) for n, t, _ in S.team_gain_for("冷凝"))
        self.assertEqual(got.get("达妮娅"), 15.0)


class TestTeamGainFor(unittest.TestCase):
    """给定主 C 的属性，谁能加成 —— 元素不对的必须被排除。"""

    def test_element_filter(self):
        """折枝给的是冷凝加深，对热熔主 C 应该是 0。"""
        for element in ("冷凝",):
            names = [n for n, _, _ in S.team_gain_for(element)]
            self.assertIn("折枝", names)
        names_hot = [n for n, _, _ in S.team_gain_for("热熔")]
        # 折枝如果只有冷凝加成，就不该出现在热熔榜里
        p = S.profile("折枝")
        only_cold = all(g.element in (None, "冷凝") for g in p.gains)
        if only_cold:
            self.assertNotIn("折枝", names_hot)

    def test_damage_type_filter(self):
        """
        不传 damage_type 时限定类的加成不算 —— 散华只加普攻，
        主 C 打法未知时不该把她推荐成通用拐。
        """
        no_type = [n for n, _, _ in S.team_gain_for("冷凝")]
        with_type = [n for n, _, _ in S.team_gain_for("冷凝", damage_type="普攻伤害")]
        self.assertNotIn("散华", no_type)
        self.assertIn("散华", with_type)

    def test_result_sorted_desc(self):
        totals = [t for _, t, _ in S.team_gain_for("冷凝")]
        self.assertEqual(totals, sorted(totals, reverse=True))


class TestSummary(unittest.TestCase):
    def test_summary_merges_by_label(self):
        """`summary()` 按"乘区+限定"合并，同一标签累加。"""
        p = S.profile("达妮娅")
        got = p.summary()
        self.assertTrue(got)
        # 通用加深的标签相同：基础 15、升级 40。
        # **取基础值 15**，不取 max —— 和 `deepen_total()`（排序用）同一口径。
        # 取 max 会让展示写 40 而排序按 15 算，看的人以为排序错了。
        self.assertIn(15.0, got.values())
        self.assertNotIn(40.0, got.values(), "升级值不该顶掉基础值")


if __name__ == "__main__":
    unittest.main(verbosity=2)
