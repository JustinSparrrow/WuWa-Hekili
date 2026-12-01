"""
跨模块闭环：网页编辑器 → 契约 → Director。

为什么需要这一层
----------------
单测各测各的，但"切人步的 `next_char` 挂在哪"这件事是**三方约定**：

    editor.py     拖出来的步，`char` 是这一步属于谁
    contracts     `infer_next_char` / `from_runtime` 决定 next_char 挂哪
    Director      `_key_matches` 在**切人步自身**上读 next_char 匹配按键

三方里任意一边理解错，表现都是"导出 JSON 字段齐全、运行时永久卡死"。
v3.50 之前就是这样：`infer_next_char` 把 next_char 挂在前一步的 `basic` 上，
`Director` 在切人步读到 `intro_None`，**按什么都没反应**。
单测全绿，因为没人把这三段串起来跑一遍。

这个文件只做那一件事：造一条含各种动作的编辑器 JSON，一路走到 Director 里
把键一个个按下去。
"""

import json
import os
import sys
import unittest

_here = os.path.dirname(os.path.abspath(__file__))
_root = _here
while not os.path.exists(os.path.join(_root, "main.py")):
    _parent = os.path.dirname(_root)
    if _parent == _root:
        break
    _root = _parent
if _root not in sys.path:
    sys.path.insert(0, _root)

from modules.axis import convert as C                        # noqa: E402
from modules.hekili.core.director import Director, MODE_HOLD, MODE_TAP  # noqa: E402


class FakeClock:
    """可控时钟：只在自己 `advance()` 时前进。"""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeAssetManager:
    def get_icon_path(self, *a, **k):
        return None

    def get_button_path(self, *a, **k):
        return None


def play_through(test: unittest.TestCase, data: dict, steps: int) -> None:
    """按剧本要求的手势，一步一步按下去。推不动就断言失败。"""
    clock = FakeClock()
    director = Director(
        team_config={int(k): v for k, v in data["team_config"].items()},
        opener_script=data["opener_script"],
        loop_script=data["loop_script"],
        start_char_index=data.get("initial_char_index", 1),
        asset_mgr=FakeAssetManager(),
        hold_threshold=0.5,
        strict_tap=True,
        clock=clock,
    )
    director.timing_enabled = False

    for i in range(steps):
        script = director.get_current_script()
        action = script[director.step_index]

        if action["type"] == "intro":
            key = f"intro_{action['next_char']}"
        elif action["type"] == "swap":
            key = f"intro_{action['next_char']}"
        else:
            key = action["type"]

        mode, threshold = director.resolve_press_mode(action)
        duration = (threshold + 0.15 if mode == MODE_HOLD
                    else min(0.08, threshold * 0.4) if mode == MODE_TAP else 0.1)

        pressed = director.input_received(key, True)
        clock.advance(duration)
        released = director.input_received(key, False)

        if action["type"] in Director.INSTANT_TYPES:
            test.assertTrue(pressed, f"第 {i} 步 {action['type']} 按下没推进：{action}")
        else:
            test.assertTrue(released,
                            f"第 {i} 步 {action['type']} 松手没推进（手势={mode}）")


class TestEditorToDirector(unittest.TestCase):
    """编辑器的导出结果，能不能真的在 Director 里跑起来。"""

    def _editor(self, steps):
        # `loop_from = len(steps)` 表示"全部算启动轴"，方便按顺序断言
        return {"editor": 1, "name": "闭环测试",
                "team_config": {"1": "Aemeath", "2": "Lynae", "3": "Mornye"},
                "loop_from": len(steps), "steps": steps}

    def test_switch_step_matches_its_own_key(self):
        """
        切人步的 `next_char` 必须在**自己身上**。

        这条是 v3.50 那个"实战卡死"的直接回归：`next_char` 挂到前一步时，
        Director 在切人步读到 `intro_None`，任何人按切人键都不会推进。
        """
        ed = self._editor([
            {"char": "Aemeath", "type": "basic", "label": "普攻"},
            {"char": "Lynae", "type": "intro", "label": "变奏入场"},
            {"char": "Lynae", "type": "skill", "label": "共鸣技能"},
        ])
        rt = C.to_runtime(C.from_editor(ed))

        self.assertIsNone(rt["opener_script"][0].get("next_char"),
                          "普攻步不该带 next_char")
        self.assertEqual(rt["opener_script"][1].get("next_char"), 2,
                         "切人步自己带 next_char，指向接替者")
        self.assertEqual(rt["opener_script"][1]["type"], "intro")

        play_through(self, rt, 3)

    def test_swap_goes_through(self):
        """裸切也要能推进（和变奏同一颗键，只是协奏账本不同）。"""
        ed = self._editor([
            {"char": "Aemeath", "type": "basic", "label": "普攻"},
            {"char": "Mornye", "type": "swap", "label": "裸切"},
            {"char": "Mornye", "type": "ult", "label": "解放"},
        ])
        rt = C.to_runtime(C.from_editor(ed))
        self.assertEqual(rt["opener_script"][1].get("next_char"), 3)
        play_through(self, rt, 3)

    def test_round_trip_of_a_real_routine_still_plays(self):
        """
        真实剧本走一遍 `from_runtime → to_editor → from_editor → to_runtime`，
        再交给 Director —— 字段没丢、按键也能对上。
        """
        path = os.path.join(_root, "data", "configs", "routines", "爱琳莫轮椅轴.json")
        if not os.path.exists(path):
            self.skipTest("没有真实剧本可测")
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)

        rt = C.to_runtime(C.from_editor(C.to_editor(C.from_runtime(raw))))
        play_through(self, rt, len(raw["opener_script"]) + 25)

    def test_missing_switch_step_is_rejected(self):
        """
        角色变了却没有切人步 —— 必须**报错**，不能静默导出。

        静默的后果：Director 会一直停在旧角色上，用户看着提示不走，
        而 JSON 里每个字段都"正常"。
        """
        ed = self._editor([
            {"char": "Aemeath", "type": "basic", "label": "普攻"},
            {"char": "Lynae", "type": "basic", "label": "普攻"},   # 没经过切人步
        ])
        with self.assertRaises(ValueError) as ctx:
            C.from_editor(ed)
        self.assertIn("切人步", str(ctx.exception))
