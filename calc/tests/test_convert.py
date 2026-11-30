"""
轴契约与三个格式之间的转换。

测什么、不测什么
----------------
**不测**"哪个倍率对不对"（那是 calc 的事）。
**测**"换一种格式再换回来，东西还在不在" —— 这是 D1 的全部风险所在：
字段丢了、`next_char` 抄错、图标前缀用错，都**不会报错**，只是提示变错。

    python calc/tests/test_convert.py
"""

import json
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

from axis import convert as C                                   # noqa: E402
from storage import contracts as K                              # noqa: E402

ROUTINE = os.path.join(_root, "hekili", "configs", "routines", "爱琳莫轮椅轴.json")


class TestIcon(unittest.TestCase):
    def test_prefix_and_variant(self):
        self.assertEqual(K.icon_for("basic"), "normal.png")
        self.assertEqual(K.icon_for("basic", 3), "normal_3.png")
        self.assertEqual(K.icon_for("ult", 2), "liberation_2.png")
        self.assertEqual(K.icon_for("intro"), "avatar.png")

    def test_heavy_shares_normal_prefix(self):
        """
        **重击的图标是 `normal_*`，不是 `heavy_*`。**

        游戏里重击也算普攻段数。这条看着像笔误，改错了提示图会全变空白。
        """
        self.assertEqual(K.icon_for("heavy", 2), "normal_2.png")
        self.assertEqual(K.icon_for("heavy", 4), "normal_4.png")

    def test_icon_map_matches_hekili_config(self):
        """
        契约里的图标前缀必须和 `hekili/config.json` 的 `assets.default_filename` 对得上。

        放两份是没办法（axis 读 hekili 的配置就违反"模块不互引"），
        所以拿这条测试盯着。**只有当两边真的分道扬镳时才该红**。
        """
        path = os.path.join(_root, "hekili", "config.json")
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
        theirs = cfg["assets"]["default_filename"]
        for atype, name in theirs.items():
            ours = K.CONFIG_DEFAULT_FILENAME.get(atype)
            self.assertEqual(ours, name, f"{atype} 的默认图标两边不一致")

    def test_unknown_type_does_not_crash(self):
        self.assertEqual(K.icon_for("不存在的类型"), "normal.png")


class TestActionRef(unittest.TestCase):
    def test_rejects_unknown_type(self):
        with self.assertRaises(ValueError):
            K.ActionRef(character="A", type="magic")


class TestInferNextChar(unittest.TestCase):
    def test_switches_only_when_character_changes(self):
        steps = [
            K.RoutineStep(ref=K.ActionRef(character="A", type="basic")),
            K.RoutineStep(ref=K.ActionRef(character="A", type="basic")),
            K.RoutineStep(ref=K.ActionRef(character="B", type="intro")),
            K.RoutineStep(ref=K.ActionRef(character="B", type="skill")),
        ]
        got = K.infer_next_char(steps, {"A": 1, "B": 2})
        self.assertIsNone(got[0].next_char, "同角色不该切")
        self.assertEqual(got[1].next_char, 2, "A→B 要切到 2")
        self.assertIsNone(got[2].next_char, "同角色不该切")
        self.assertIsNone(got[3].next_char, "最后一步没有下一步")

    def test_keeps_explicit_value(self):
        steps = [
            K.RoutineStep(ref=K.ActionRef(character="A"), next_char=3),
            K.RoutineStep(ref=K.ActionRef(character="B")),
        ]
        self.assertEqual(K.infer_next_char(steps, {"A": 1, "B": 2})[0].next_char, 3)


class TestRuntimeRoundTrip(unittest.TestCase):
    """现有剧本 → 契约 → 剧本，关键字段一个都不能少。"""

    @classmethod
    def setUpClass(cls):
        with open(ROUTINE, encoding="utf-8") as f:
            cls.raw = json.load(f)
        cls.routine = C.from_runtime(cls.raw)
        cls.back = C.to_runtime(cls.routine)

    def test_step_count(self):
        total = len(self.raw["opener_script"]) + len(self.raw["loop_script"])
        self.assertEqual(len(self.routine.steps), total)
        self.assertEqual(len(self.back["opener_script"]) + len(self.back["loop_script"]), total)

    def test_loop_boundary_kept(self):
        self.assertEqual(self.routine.loop_from, len(self.raw["opener_script"]))
        self.assertEqual(len(self.back["opener_script"]), len(self.raw["opener_script"]))

    def test_team_kept(self):
        self.assertEqual(self.back["team_config"], self.raw["team_config"])

    def test_aliases_kept(self):
        """
        简称在运行时那侧是 dict（`{"1": "爱"}`），不是列表。

        当列表转会静默变成 `("1","2","3")` —— 界面上显示槽位号而不是简称，
        不报错，只是看着别扭。踩过一次。
        """
        self.assertEqual(self.back["team_aliases"], self.raw["team_aliases"])

    #: 剧本里可能出现的全部字段。少比一个，就可能丢一个 ——
    #: 第一版只比了 4 个，`parallel` 丢了都不知道（并行轨会被静默关掉）。
    FIELDS = ("type", "desc", "custom_icon", "next_char", "action", "variant",
              "parallel", "hold", "uncancellable", "force_general")

    def test_no_field_drift(self):
        """逐字段比：90 步 × 10 个字段，一个都不能差。"""
        theirs = self.raw["opener_script"] + self.raw["loop_script"]
        ours = self.back["opener_script"] + self.back["loop_script"]
        diffs = [f"{i}.{f}: {a.get(f)!r}->{b.get(f)!r}"
                 for i, (a, b) in enumerate(zip(theirs, ours))
                 for f in self.FIELDS if a.get(f) != b.get(f)]
        self.assertEqual(diffs, [])

    def test_parallel_flag_survives(self):
        """
        `parallel` 丢了不会报错，只会让运行时的第二条时间轴关掉、提示变慢。

        这条单独钉一次：它是"静默降级"的典型，混在 900 个值里容易被忽略。
        """
        theirs = [s for s in self.raw["opener_script"] + self.raw["loop_script"]
                  if s.get("parallel")]
        ours = [s for s in self.back["opener_script"] + self.back["loop_script"]
                if s.get("parallel")]
        self.assertEqual(len(ours), len(theirs))
        self.assertTrue(theirs, "这条测试轴本身应该含并行动作")

    def test_variant_is_string(self):
        """`variant` 是字符串枚举（`"2"` / `"heavy"` / `"forte"`），不是数字。"""
        variants = {s.get("variant") for s in self.raw["opener_script"] + self.raw["loop_script"]
                    if s.get("variant")}
        self.assertTrue(variants)
        self.assertIn("heavy", variants, "这条轴上确实有字符串 variant")
        ours = {s.get("variant") for s in self.back["opener_script"] + self.back["loop_script"]
                if s.get("variant")}
        self.assertEqual(ours, variants)
        self.assertEqual(self.back["initial_char_index"], self.raw["initial_char_index"])

    def test_every_step_type_and_icon(self):
        theirs = self.raw["opener_script"] + self.raw["loop_script"]
        ours = self.back["opener_script"] + self.back["loop_script"]
        for i, (a, b) in enumerate(zip(theirs, ours)):
            self.assertEqual(a["type"], b["type"], f"第 {i} 步类型")
            self.assertEqual(a.get("custom_icon"), b["custom_icon"], f"第 {i} 步图标")

    def test_next_char_kept(self):
        theirs = self.raw["opener_script"] + self.raw["loop_script"]
        ours = self.back["opener_script"] + self.back["loop_script"]
        for i, (a, b) in enumerate(zip(theirs, ours)):
            self.assertEqual(a.get("next_char"), b.get("next_char"), f"第 {i} 步切人")

    def test_character_backfilled(self):
        """剧本里没有角色名，得靠 `next_char` 链回填 —— 回填错了整条轴的角色都是错的。"""
        names = [s.ref.character for s in self.routine.steps]
        self.assertEqual(names[0], "Aemeath", "起手是 initial_char_index=1")
        self.assertIn("Mornye", names)
        self.assertIn("Lynae", names)
        self.assertNotIn("", names, "不该有没回填上的步")


class TestEditorRoundTrip(unittest.TestCase):
    def test_round_trip(self):
        payload = {
            "editor": 1, "name": "测试轴",
            "team_config": {"1": "Aemeath", "2": "Lynae"},
            "steps": [
                {"char": "Aemeath", "type": "basic", "action": "普攻·爱弥斯第一段伤害", "motion": 88.3},
                {"char": "Aemeath", "type": "basic", "action": "普攻·爱弥斯第二段伤害", "motion": 97.5},
                {"char": "Lynae", "type": "intro", "action": "", "motion": 120.0},
            ],
        }
        r = C.from_editor(payload)
        self.assertEqual(len(r.steps), 3)
        self.assertEqual(r.steps[1].next_char, 2, "A→Lynae 要切到槽位 2")
        self.assertEqual(r.steps[0].ref.action, "普攻·爱弥斯第一段伤害", "库内动作名不能丢")

        back = C.to_editor(r)
        self.assertEqual(back["team_config"], payload["team_config"])
        self.assertEqual([s["action"] for s in back["steps"]],
                         [s["action"] for s in payload["steps"]])

    def test_editor_has_no_loop_info(self):
        """
        编辑器导出的 JSON 里没有"从哪循环"，所以默认 `loop_from=0`。

        这是**已知缺口**：一条轴排完，循环点只能事后指定。
        测试钉住这个默认值，免得哪天悄悄变了没人发现。
        """
        r = C.from_editor({"team_config": {}, "steps": [{"char": "A", "type": "basic"}]})
        self.assertEqual(r.loop_from, 0)
        self.assertEqual(len(r.loop), 1, "loop_from=0 表示整条都是循环")

    def test_desc_falls_back_to_type_name(self):
        r = C.from_editor({"team_config": {}, "steps": [{"char": "A", "type": "ult"}]})
        self.assertEqual(r.steps[0].desc, "共鸣解放")


class TestRoutineGuards(unittest.TestCase):
    def test_loop_from_out_of_range(self):
        with self.assertRaises(ValueError):
            K.Routine(name="x", steps=(), loop_from=3)

    def test_opener_and_loop_split(self):
        steps = tuple(K.RoutineStep(ref=K.ActionRef(character="A")) for _ in range(5))
        r = K.Routine(name="x", steps=steps, loop_from=2)
        self.assertEqual(len(r.opener), 2)
        self.assertEqual(len(r.loop), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
