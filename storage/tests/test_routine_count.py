"""
剧本步数（`dao.count_axes` / `dao.count_steps`）的回归测试。

这几条钉住的都是**不会报错、只是数字不对**的错：

1. 同一根轴被数两遍 —— 剧本同时存了 `opener_script`（list）和
   `original_opener`（源文本），相加会把 49 步数成 50（真实案例：92 vs 90）
2. 手写轴被数成 0 —— 只有 `original_*` 文本的轴，直接 `len(raw["opener_script"])` 得 0
3. 空脚本误判 —— `check_routine` 只看 list 存在与否，会把健康的手写轴标成"过时"

运行：
    python -m unittest discover -s storage/tests -p "test_*.py"
"""

import os
import sys
import unittest

# 向上找含 main.py 的那一级 = 仓库根。不数目录层数 ——
# 这个文件移动过一次目录，数层数的写法会静默指错地方。
_root = os.path.dirname(os.path.abspath(__file__))
while not os.path.exists(os.path.join(_root, "main.py")):
    _parent = os.path.dirname(_root)
    if _parent == _root:
        break
    _root = _parent
sys.path.insert(0, _root)

from storage import dao                                        # noqa: E402


class TestCountAxes(unittest.TestCase):
    """`count_axes` 是步数的唯一实现，各 UI 都调它。"""

    def test_script_list_wins_over_text(self):
        """
        同时有 list 和源文本时，**只认 list**。

        这正是一处真实的漂移：`爱琳莫轮椅轴.json` 里 opener_script 49 项、
        original_opener 是一整行原文（按空白切出 1 个词），
        旧实现相加得 49+1=50，两根轴共 92，实际是 90。
        """
        raw = {
            "opener_script": [{"type": "basic"}] * 49,
            "original_opener": "爱aaaa莫aaazr2a2a2a2e2z2q琳e爱aaaa琳rzq跳跳跳a2爱aafqre3aaaae4z2r2aaaa",
            "loop_script": [{"type": "basic"}] * 41,
            "original_loop": "莫r2a2a2a2e2z2q琳e爱aaaa琳rzq跳跳跳a2爱aafqre3aaaae4z2r2aaaa",
        }
        self.assertEqual(dao.count_axes(raw), (49, 41))
        self.assertEqual(dao.count_steps(raw), 90)

    def test_handwritten_only(self):
        """只有 `original_*` 的手写轴，要按切词数出来，不能是 0。"""
        raw = {"original_opener": "爱aaaa 莫aaa e2z2q",
               "original_loop": "琳 rzq 跳跳跳"}
        self.assertEqual(dao.count_axes(raw), (3, 3))
        self.assertEqual(dao.count_steps(raw), 6)

    def test_empty_script_list_falls_back_to_text(self):
        """
        空 list 不算"有内容"，要退回源文本。

        编辑器清空后可能留下 `"opener_script": []`，此时源文本还是上一次的；
        以空 list 为准会显示 0 步，而用户明明看得到输入框里有字。
        """
        raw = {"opener_script": [], "original_opener": "a a a"}
        self.assertEqual(dao.count_axes(raw), (3, 0))

    def test_comments_ignored(self):
        """`//` 后半行是注释，不该算动作。"""
        raw = {"original_opener": "a a // 这是注释 b c"}
        self.assertEqual(dao.count_axes(raw), (2, 0))

    def test_nothing_at_all(self):
        """空剧本返回 (0, 0)，不抛异常 —— 列表里脏数据不该让选择窗打不开。"""
        self.assertEqual(dao.count_axes({}), (0, 0))
        self.assertEqual(dao.count_steps({"opener_script": None}), 0)


class TestCheckRoutineEmpty(unittest.TestCase):
    """`check_routine` 的"空脚本"判定要和 count_axes 同源。"""

    def _routine(self, raw: dict):
        return dao.Routine(name="测试轴", file_name=None, team={}, aliases={},
                           initial_char=1, step_count=dao.count_steps(raw),
                           source="local", updated_at=None, raw=raw, is_active=True)

    def test_handwritten_is_not_empty(self):
        """
        只有原文的手写轴不算空。

        旧实现 `if not (raw.get("opener_script") or [])` 会把两根轴都判空，
        列表里给一条完全正常的轴挂上「可能过时」。
        """
        h = dao.check_routine(self._routine(
            {"original_opener": "a a a", "original_loop": "a a"}))
        self.assertEqual(h.empty_scripts, ())
        self.assertTrue(h.ok)

    def test_truly_empty_is_flagged(self):
        h = dao.check_routine(self._routine({"opener_script": [], "loop_script": []}))
        self.assertEqual(set(h.empty_scripts), {"opener_script", "loop_script"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
