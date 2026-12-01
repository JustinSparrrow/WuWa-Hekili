"""
运行时接契约层的测试：`Director.from_routine` 和直接传 dict 必须等价。

为什么单独测这个
----------------
`from_routine` 只是"换了个入口"，但它内部做了一次形状转换（Routine → dict）。
转换错的表现是**提示顺序不对**，不是崩溃 —— 而且只在真机跑起来才看得出来。
所以这里用同一份剧本走两条路，逐字段比。
"""

import json
import os
import sys
import unittest

_root = os.path.abspath(__file__)
while True:
    _root = os.path.dirname(_root)
    if os.path.exists(os.path.join(_root, "main.py")) or _root == os.path.dirname(_root):
        break
if _root not in sys.path:
    sys.path.insert(0, _root)

from modules.hekili.core.director import Director                        # noqa: E402
from modules.storage.contracts import from_runtime, to_runtime           # noqa: E402

ROUTINE = os.path.join(_root, "data", "configs", "routines", "爱琳莫轮椅轴.json")


class NullAsset:
    """Director 只在画界面时用 asset_mgr，测试里给个空壳就够。"""

    def __getattr__(self, name):
        return lambda *a, **kw: ""


class TestFromRoutine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(ROUTINE, encoding="utf-8") as f:
            cls.data = json.load(f)

    def _by_dict(self):
        return Director(
            team_config={int(k): v for k, v in self.data["team_config"].items()},
            opener_script=self.data["opener_script"],
            loop_script=self.data["loop_script"],
            start_char_index=self.data["initial_char_index"],
            asset_mgr=NullAsset(),
        )

    def _by_routine(self):
        return Director.from_routine(from_runtime(self.data), asset_mgr=NullAsset())

    def test_same_team_and_length(self):
        a, b = self._by_dict(), self._by_routine()
        self.assertEqual(a.team, b.team)
        self.assertEqual(len(a.opener), len(b.opener))
        self.assertEqual(len(a.loop), len(b.loop))
        self.assertEqual(a.current_char_idx, b.current_char_idx)

    def test_same_steps(self):
        """每一步的 type / next_char 必须一致 —— 差一个，提示就在错的角色上。"""
        a, b = self._by_dict(), self._by_routine()
        for seg in ("opener", "loop"):
            theirs, ours = getattr(a, seg), getattr(b, seg)
            for i, (x, y) in enumerate(zip(theirs, ours)):
                self.assertEqual(x.get("type"), y.get("type"), f"{seg}#{i} type")
                self.assertEqual(x.get("next_char"), y.get("next_char"), f"{seg}#{i} next_char")

    def test_runtime_roundtrip_is_stable(self):
        """`from_runtime` → `to_runtime` → `from_runtime` 不该越转越少东西。"""
        once = from_runtime(self.data)
        twice = from_runtime(to_runtime(once))
        self.assertEqual(len(once.steps), len(twice.steps))
        self.assertEqual(once.loop_from, twice.loop_from)
        self.assertEqual([s.ref.character for s in once.steps],
                         [s.ref.character for s in twice.steps])


class TestBadFile(unittest.TestCase):
    def test_empty_payload(self):
        """空对象不该崩，要返回一条空轴（controller 那边会自己判断要不要拦）。"""
        r = from_runtime({})
        self.assertEqual(r.steps, ())
        self.assertEqual(len(r.team), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
