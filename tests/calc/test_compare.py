"""
配装对比：排序依据、刻度区分、差值方向。

两个坑都属于"看起来对、结论反了"：

1. 用攻击排序 → 白值高但副属性差的武器排第一
2. 百分比指标用相对变化 → 暴击率 5%→10% 显示 +100%，读的人以为伤害翻倍

    python calc/tests/test_compare.py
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

from functools import lru_cache                           # noqa: E402

from modules.calc.analysis import compare as C                    # noqa: E402
from modules.calc.core.build import Build, builds_for_weapons     # noqa: E402


@lru_cache(maxsize=1)
def _sanghua_evals():
    """
    散华的全部武器评估，算一次就够。

    不缓存的话同一条流水线要跑三遍（每次约 2 秒）——
    测试慢到让人不想跑，就等于没有测试。
    """
    return C.rank(builds_for_weapons("散华"))


class TestDecisionMetricIsNotAttack(unittest.TestCase):
    """
    面板攻击高 ≠ 伤害高。

    散华：不归孤军 白值更高（面板 1082）但没有增伤，灼霜 面板 1069.5
    却带 28% 冷凝加深（独立乘区）。按攻击排会把不归孤军排第一，结论反了。
    """

    def test_higher_atk_can_lose(self):
        ranked = _sanghua_evals()
        high_atk = max((e for e in ranked if e.ok),
                       key=lambda e: e.values["atk"])
        top = ranked[0]
        self.assertGreater(high_atk.values["atk"], top.values["atk"])
        self.assertLess(high_atk.index, top.index)

    def test_rank_sorts_by_index(self):
        idx = [e.index for e in _sanghua_evals()]
        self.assertEqual(idx, sorted(idx, reverse=True))

    def test_failed_builds_go_last(self):
        """解析失败的不能混进排序里冒充好成绩。"""
        bad = Build(character="散华", weapon="根本不存在的武器")
        good = Build(character="散华", weapon="千古洑流")
        evals = C.rank([bad, good])
        self.assertFalse(evals[-1].ok)

    def test_failure_is_distinguishable_from_zero(self):
        """算不出来和"算出来是 0"必须能分开，否则界面只能显示一个 0。"""
        e = C.evaluate(Build(character="散华", weapon="根本不存在的武器"))
        self.assertFalse(e.ok)
        self.assertEqual(e.values, {})


class TestDeltaScale(unittest.TestCase):
    """点值用相对变化、百分比用百分点。混了就是误导。"""

    @staticmethod
    def _delta(a, b, scale):
        return C.Delta(key="x", label="x", scale=scale, a=a, b=b)

    def test_percent_point(self):
        """暴击率 5% → 10% 是 +5.0pp，不是 +100%。"""
        self.assertEqual(self._delta(5.0, 10.0, "percent_point").text(), "+5.0pp")

    def test_point_is_relative(self):
        """攻击 100 → 123 是 +23%。"""
        self.assertEqual(self._delta(100.0, 123.0, "point").text(), "+23.0%")

    def test_no_change(self):
        self.assertEqual(self._delta(100.0, 100.0, "point").text(), "0.0%")

    def test_zero_baseline_does_not_divide(self):
        """基准为 0 时 `rel` 返回 None，不能是 inf —— 界面上会显示 inf%。"""
        d = self._delta(0.0, 50.0, "multiple")
        self.assertIsNone(d.rel)
        self.assertEqual(d.text(), "+50.0")

    def test_better_direction(self):
        self.assertTrue(self._delta(100.0, 120.0, "point").better())
        self.assertFalse(self._delta(120.0, 100.0, "point").better())
        self.assertIsNone(self._delta(100.0, 100.0, "point").better())


class TestHeadline(unittest.TestCase):
    """结论要能直接念出来，而且方向不能反。"""

    def test_only_reports_decision(self):
        deltas = [
            C.Delta("atk", "面板攻击", "point", 1000, 1200),
            C.Delta("index", "裸伤指数", "multiple", 1000, 1230),
        ]
        self.assertEqual(C.headline(deltas), "强 23.0%")

    def test_symmetric_not_additive(self):
        """
        A 比 B 强 23%，反过来 B 就弱 18.7% —— 不是 23%。
        (1+0.23)(1-0.187)≈1，能抓住符号写反、基准搞反。
        """
        up = C.Delta("index", "裸伤指数", "multiple", 1000, 1230)
        down = C.Delta("index", "裸伤指数", "multiple", 1230, 1000)
        self.assertEqual(C.headline([up]), "强 23.0%")
        self.assertEqual(C.headline([down]), "弱 18.7%")

    def test_near_equal(self):
        d = C.Delta("index", "裸伤指数", "multiple", 1000, 1000.2)
        self.assertIn("基本等价", C.headline([d]))

    def test_zero_baseline(self):
        d = C.Delta("index", "裸伤指数", "multiple", 0, 100)
        self.assertIn("无法比较", C.headline([d]))

    def test_missing_metric(self):
        self.assertEqual(C.headline([]), "缺数据")


class TestComparePairs(unittest.TestCase):
    def test_order_follows_metrics(self):
        ranked = _sanghua_evals()
        a = ranked[0]
        b = next(e for e in ranked if e.label != a.label)
        keys = [d.key for d in C.compare(a, b)]
        self.assertEqual(keys, [m[0] for m in C.METRICS])

    def test_missing_field_skipped(self):
        """一方缺字段就跳过，不要用 0 顶替 —— 那会显示成"暴跌 100%"。"""
        a = C.Evaluation(build=Build("散华"), label="a",
                         values={"atk": 100.0})
        b = C.Evaluation(build=Build("散华"), label="b", values={})
        self.assertEqual(C.compare(a, b), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
