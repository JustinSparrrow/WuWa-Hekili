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

from modules.storage import dao                                        # noqa: E402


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

class TestSyncRoutines(unittest.TestCase):
    """
    磁盘 → 库的单向同步。

    剧本的唯一事实源是 `configs/routines/*.json`，`routine` 表只是索引缓存。
    这两个方向都不能错：
      - 磁盘上加了/改了文件，库里要跟上（不然列表里看不到新轴）
      - 磁盘上删了文件，库里要清掉（不然点开是"文件不存在"）
    两个方向都不会报错，只是列表默默不对。
    """

    def setUp(self):
        import json
        import tempfile
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        self._json = json

    def _write(self, stem, name):
        path = os.path.join(self.tmp, f"{stem}.json")
        with open(path, "w", encoding="utf-8") as f:
            self._json.dump({"name": name, "opener_script": [], "loop_script": []}, f)

    def test_add_update_delete(self):
        from modules.storage import dao

        # 空目录：把 local 孤儿全清掉（先记条数，测完恢复）
        n_before = len(dao.list_routines())
        added, _updated, removed = dao.sync_routines_from_dir(self.tmp)
        self.assertEqual((added, removed), (0, n_before))
        self.assertEqual(len(dao.list_routines()), 0)

        self._write("x", "测试轴X")
        self._write("y", "测试轴Y")
        added, updated, removed = dao.sync_routines_from_dir(self.tmp)
        self.assertEqual((added, updated, removed), (2, 0, 0))

        # 再跑一次：同样的文件应该是"更新"而不是"新增"
        added, updated, removed = dao.sync_routines_from_dir(self.tmp)
        self.assertEqual((added, updated, removed), (0, 2, 0))

        os.remove(os.path.join(self.tmp, "x.json"))
        added, updated, removed = dao.sync_routines_from_dir(self.tmp)
        self.assertEqual((added, updated, removed), (0, 1, 1))
        self.assertEqual([r.name for r in dao.list_routines()], ["测试轴Y"])

        # 恢复真实剧本目录，别把开发者的轴留在测试库里
        self.addCleanup(dao.sync_routines_from_dir,
                        os.path.join(_root, "data", "configs", "routines"))
        dao.sync_routines_from_dir(os.path.join(_root, "data", "configs", "routines"))

class TestConfigDefaults(unittest.TestCase):
    """
    老 `config.json` 缺新增的键时，`load()` 要补上**但不覆盖用户改过的值**。

    不加这一步的后果：缺 `timing.durations_ms.swap` 时
    `config.get(..., "swap")` 返回**字符串**当成毫秒数；缺
    `assets.folder_mapping.swap` 则裸切找不到图标。两种都不报错。
    """

    def test_fill_missing(self):
        from modules.hekili.utils.config_manager import _fill_missing
        defaults = {"a": 1, "b": {"c": 2, "d": 3}, "e": "x"}
        loaded = {"b": {"c": 99}, "f": "用户自己加的"}
        out = _fill_missing(defaults, loaded)
        self.assertEqual(out["a"], 1)             # 缺的补上
        self.assertEqual(out["b"]["c"], 99)       # 用户改过的不覆盖
        self.assertEqual(out["b"]["d"], 3)        # 嵌套里缺的也补
        self.assertEqual(out["e"], "x")
        self.assertEqual(out["f"], "用户自己加的")  # 多出来的保留
