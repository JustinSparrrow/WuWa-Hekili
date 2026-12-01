"""
自检框架本身。

`verify` 里那些边界值（负抗性、暴击钳位…）已经在 `test_zones` 里按数学事实钉过了，
这里测的是**这个框架的判断逻辑**：待填项不算失败、失败要被数出来、
报告文字不能把失败说成通过。

一个只会输出 "全部通过" 的自检比没有自检更糟。

    python calc/tests/test_verify.py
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

from modules.calc.analysis import verify as V                     # noqa: E402


class TestCheckModel(unittest.TestCase):
    def test_three_states(self):
        """
        `ok` 是三态：True / False / None。

        None 表示"这项要游戏实测才能判定"，和"通过"必须能区分 ——
        否则待填项会被当成绿灯，`合计 27 通过` 里混进没验证的东西。
        """
        self.assertIsNone(V.Check("g", "待填", None).ok)
        self.assertTrue(V.Check("g", "通过", True).ok)
        self.assertFalse(V.Check("g", "失败", False).ok)


class TestNearHelper(unittest.TestCase):
    def test_within_tolerance(self):
        self.assertTrue(V._near("x", 1.0, 1.00005, "g").ok)

    def test_outside_tolerance(self):
        c = V._near("x", 1.0, 1.01, "g")
        self.assertFalse(c.ok)
        self.assertIn("实际", c.detail)

    def test_custom_tolerance(self):
        self.assertTrue(V._near("x", 1.0, 1.01, "g", tol=0.05).ok)


class TestReport(unittest.TestCase):
    """报告是给人看的，数错就会把失败读成通过。"""

    def test_pending_not_counted_as_failure(self):
        checks = [V.Check("A", "通过1", True),
                  V.Check("A", "待填", None)]
        text, ok = V.report(checks)
        self.assertTrue(ok)
        self.assertIn("1 通过 / 0 失败", text)
        self.assertIn("1 项待填", text)

    def test_failure_counted(self):
        checks = [V.Check("A", "通过", True), V.Check("A", "挂了", False)]
        text, ok = V.report(checks)
        self.assertFalse(ok)
        self.assertIn("1 通过 / 1 失败", text)

    def test_groups_rendered_once(self):
        """同一组只打一次标题 —— 否则报告会长得没法看。"""
        checks = [V.Check("甲组", "a", True), V.Check("甲组", "b", True),
                  V.Check("乙组", "c", True)]
        text, _ = V.report(checks)
        self.assertEqual(text.count("── 甲组 ──"), 1)
        self.assertEqual(text.count("── 乙组 ──"), 1)

    def test_marks_differ(self):
        text, _ = V.report([V.Check("g", "ok", True),
                            V.Check("g", "bad", False),
                            V.Check("g", "skip", None)])
        self.assertIn("[OK]", text)
        self.assertIn("[FAIL]", text)
        self.assertIn("[ -- ]", text)


class TestRealRun(unittest.TestCase):
    """真跑一遍：当前库应该全绿，且待填项没被悄悄删掉。"""

    def test_all_green(self):
        checks = V.run()
        text, ok = V.report(checks)
        self.assertTrue(ok, text)
        self.assertGreater(len(checks), 20)

    def test_pending_item_still_listed(self):
        """
        那一项是"拿游戏实测数字反推公式"，没做之前必须一直显示待填。

        它消失只有两种可能：被删了（自检假装完整），或者被标成通过了
        （凭空声称对上了游戏）。
        """
        pending = [c for c in V.run() if c.ok is None]
        self.assertTrue(pending, "待填项不见了")
        self.assertTrue(any("实测" in (c.detail + c.name) for c in pending),
                        [c.name for c in pending])


if __name__ == "__main__":
    unittest.main(verbosity=2)
