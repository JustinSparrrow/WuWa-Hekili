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

from modules.axis import convert as C                                   # noqa: E402
from modules.storage import contracts as K                              # noqa: E402

ROUTINE = os.path.join(_root, "data", "configs", "routines", "爱琳莫轮椅轴.json")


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
        path = os.path.join(_root, "data", "config.json")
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
        self.assertIsNone(got[1].next_char, "普攻步不该带 next_char")
        self.assertEqual(got[2].next_char, 2, "切人步自己带 next_char")
        self.assertIsNone(got[3].next_char, "同角色不该切")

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
              "parallel", "hold", "uncancellable", "force_general", "motion")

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
            # 没有 `custom_icon` 就**不写这个键**（写了会让运行时跳过 skill.icon）
            self.assertEqual(a.get("custom_icon") or "", b.get("custom_icon") or "",
                             f"第 {i} 步图标")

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
        # 切人步**自己**持有 next_char（指向接替者 = 自己），不是挂在切出前的步上。
        # 挂在前面那步上时 `Director` 会在切人步读到 `intro_None`，实战永久卡死。
        self.assertIsNone(r.steps[1].next_char, "普攻步不该带 next_char")
        self.assertEqual(r.steps[2].next_char, 2, "切人步自己带 next_char")
        self.assertEqual(r.steps[0].ref.action, "普攻·爱弥斯第一段伤害", "库内动作名不能丢")

        back = C.to_editor(r)
        self.assertEqual(back["team_config"], payload["team_config"])
        self.assertEqual([s["action"] for s in back["steps"]],
                         [s["action"] for s in payload["steps"]])

    def test_editor_can_carry_loop_from(self):
        """
        编辑器现在能表达"从第几步开始循环"（时间轴上右键方块设）。

        不传时仍然是 0（整条都循环）—— 这个默认值要钉住：
        改成别的会让没有循环点的老轴被当成"全都是启动轴"，而运行时不会报错，
        只是打完一遍不会回到开头。
        """
        r = C.from_editor({"team_config": {}, "steps": [{"char": "A", "type": "basic"}]})
        self.assertEqual(r.loop_from, 0)
        self.assertEqual(len(r.loop), 1, "loop_from=0 表示整条都是循环")

        r2 = C.from_editor({"loop_from": 1, "team_config": {}, "steps": [
            {"char": "A", "type": "basic"}, {"char": "A", "type": "basic"}]})
        self.assertEqual(r2.loop_from, 1)
        self.assertEqual(len(r2.opener), 1)
        self.assertEqual(len(r2.loop), 1)

    def test_motion_survives_runtime_round_trip(self):
        """
        倍率要能穿过运行时剧本再回来。

        运行时**不读** `motion`（它只管按键和图标），所以第一版转换直接把它扔了。
        后果是"用网页打开一条轴、改两个格子、保存"之后，剩下 88 步的倍率全变 0 ——
        账本从此算 0 伤害，界面上一切正常。踩过一次。
        """
        payload = {"editor": 1, "name": "m", "loop_from": 1,
                   "team_config": {"1": "Aemeath"},
                   "steps": [{"char": "Aemeath", "type": "basic",
                              "action": "普攻·爱弥斯第一段伤害", "motion": 88.3}]}
        runtime = K.to_runtime(C.from_editor(payload))
        self.assertEqual(runtime["opener_script"][0]["motion"], 88.3)

        back = K.from_runtime(runtime)
        self.assertEqual(back.steps[0].ref.motion, 88.3)

    def test_desc_falls_back_to_type_name(self):
        r = C.from_editor({"team_config": {}, "steps": [{"char": "A", "type": "ult"}]})
        self.assertEqual(r.steps[0].desc, "共鸣解放")


class TestEditorKeepsEverything(unittest.TestCase):
    """
    编辑器格式必须装得下运行时剧本的**每一个**字段。

    这条是拿真实剧本跑的：`from_runtime → to_editor → from_editor → to_runtime`
    之后逐字段比。少写一个字段不会有任何报错，只是保存之后：
      - `parallel` 丢了 → 并行轨整个关掉，提示变慢
      - `variant` 丢了  → 图标退回通用图，重击看起来像普攻
      - `aliases` 丢了  → 悬浮窗显示槽位号（"1"）而不是简称（"爱"）
    这三种都踩过，所以钉在测试里而不是靠人眼。
    """

    FIELDS = ("type", "desc", "custom_icon", "next_char", "action", "variant",
              "parallel", "hold", "uncancellable", "force_general",
              "duration_ms", "expected_events")

    @classmethod
    def setUpClass(cls):
        with open(ROUTINE, encoding="utf-8") as f:
            cls.raw = json.load(f)
        cls.editor = C.to_editor(C.from_runtime(cls.raw))
        cls.back = K.to_runtime(C.from_editor(cls.editor))

    def test_every_field_survives(self):
        theirs = self.raw["opener_script"] + self.raw["loop_script"]
        ours = self.back["opener_script"] + self.back["loop_script"]
        diffs = [f"{i}.{f}: {a.get(f)!r}->{b.get(f)!r}"
                 for i, (a, b) in enumerate(zip(theirs, ours))
                 for f in self.FIELDS if a.get(f) != b.get(f)]
        self.assertEqual(diffs, [])

    def test_aliases_survive(self):
        self.assertEqual(self.back["team_aliases"], self.raw["team_aliases"])

    def test_parallel_is_marked(self):
        """单独钉一次：`parallel` 只有 2/90 步，混在 900 个值里最容易被放过去。"""
        steps = self.editor["steps"]
        marked = [i for i, s in enumerate(steps) if s.get("parallel")]
        self.assertEqual(marked, [26, 67])

    def test_bound_flag(self):
        """
        `bound` 区分"这招没伤害"和"不知道是哪招"。

        黑话时代的轴只存 `action="技能伤害"`，库里查不到 —— 这时候倍率 0
        不是真的 0，是没绑上。编辑器要能分开说，否则用户以为算漏了。
        """
        steps = self.editor["steps"]
        bound = sum(1 for s in steps if s.get("bound"))
        # 27 而不是 17：切人步的 `character` 归给**接替者**之后，它的变奏伤害
        # （"以旋律穿越长空伤害" 这种）也能对上 `v_action` 了。以前归给切出前的
        # 角色，那 10 步永远查不到 —— 和运行时卡死是同一个根因。
        self.assertEqual(bound, 27, "27 步能对上库里的动作（含 10 个变奏）")
        self.assertEqual(len(steps) - bound, 63)


class TestSwapVsIntro(unittest.TestCase):
    """
    `swap`（裸切）和 `intro`（协奏切人）是同一颗键上的两种语义。

    区别只在协奏账本：
        intro  前人打延奏(-100) + 本人变奏(+10)
        swap   不耗不回

    **物理上必须是同一个键**（`intro_2`）—— 玩家只按一下，拆成两步会让
    提示要求连推两格，实战跟不上。所以它们共享图标前缀和按键查找，
    只在类型名上分开。
    """

    def test_swap_is_an_action_type(self):
        self.assertIn("swap", K.ACTION_TYPES)
        self.assertEqual(K.TYPE_CN["swap"], "切人")

    def test_swap_uses_avatar_icon(self):
        self.assertEqual(K.icon_for("swap"), "avatar.png")
        self.assertEqual(K.icon_for("intro"), "avatar.png")

    def test_swap_survives_runtime_round_trip(self):
        """裸切存进运行时剧本再读回来，type 不能变成 intro。"""
        raw = {"name": "t", "team_config": {"1": "A", "2": "B"},
               "initial_char_index": 1,
               "opener_script": [{"type": "swap", "desc": "切人", "next_char": 2}],
               "loop_script": []}
        back = K.to_runtime(K.from_runtime(raw))
        self.assertEqual(back["opener_script"][0]["type"], "swap")

    def test_editor_keeps_swap(self):
        ed = {"name": "t", "team_config": {"1": "A", "2": "B"}, "loop_from": 0,
              "steps": [{"char": "A", "type": "swap", "label": "裸切"}]}
        self.assertEqual(C.from_editor(ed).steps[0].ref.type, "swap")


class TestRoutineGuards(unittest.TestCase):
    def test_loop_from_out_of_range(self):
        with self.assertRaises(ValueError):
            K.Routine(name="x", steps=(), loop_from=3)

    def test_opener_and_loop_split(self):
        steps = tuple(K.RoutineStep(ref=K.ActionRef(character="A")) for _ in range(5))
        r = K.Routine(name="x", steps=steps, loop_from=2)
        self.assertEqual(len(r.opener), 2)
        self.assertEqual(len(r.loop), 3)


class TestSandboxRoundTrip(unittest.TestCase):
    """
    合轴沙盘的两样新数据必须能原样往返：

        步骤级  resources  {"焰光": -40}      ← 这一步烧了多少焰光
        轴级    sandbox    {充能效率, 自定义资源, 规则}

    丢了的后果都不报错：资源条全变 0、充能效率退回 100%，
    看起来像"这游戏就是这么设计的"。所以钉在测试里。
    """

    def _editor(self):
        return {
            "editor": 1, "name": "沙盘往返",
            "team_config": {"1": "Aemeath", "2": "Lynae"},
            "loop_from": 0, "initial_char": 1,
            "aliases": {"1": "爱"},
            "sandbox": {
                "loop_target_ms": 25000,
                "swap_cd_ms": 1000,
                "team": {"Aemeath": {"er": 1.25, "ult_cost": 125}},
                "resources": [{"name": "焰光", "initial": 60, "max": 100}],
                "rules": [{"when": "光噪", "then": "焰光", "factor": 5,
                           "owner": "Zani"}],
            },
            "steps": [
                {"char": "Aemeath", "slot": "forte", "type": "execution",
                 "action": "重斩·终夜伤害", "label": "重斩·终夜",
                 "motion": 397.63, "duration_ms": 300,
                 "resources": {"焰光": -40}},
                {"char": "Lynae", "type": "intro", "label": "变奏入场"},
            ],
        }

    def test_editor_to_runtime_keeps_them(self):
        rt = K.to_runtime(C.from_editor(self._editor()))
        # loop_from=0 → 整条都在 loop_script（没有启动轴）
        self.assertEqual(rt["loop_script"][0]["resources"], {"焰光": -40.0})
        self.assertEqual(rt["loop_script"][0]["slot"], "forte")
        self.assertEqual(rt["sandbox"]["loop_target_ms"], 25000)
        self.assertEqual(rt["sandbox"]["rules"][0]["factor"], 5)

    def test_runtime_back_to_editor(self):
        """再读回来：编辑器的 resources 是 dict、契约里是元组对。"""
        ed = self._editor()
        back = C.to_editor(C.from_runtime(K.to_runtime(C.from_editor(ed))))
        self.assertEqual(back["steps"][0]["resources"], {"焰光": -40.0})
        self.assertEqual(back["steps"][0]["slot"], "forte")
        self.assertEqual(back["sandbox"], ed["sandbox"])

    def test_slot_survives_because_params_lookup_needs_it(self):
        """
        `slot` 丢了 → 沙盘按 `slot|动作名` 查不到实测参数 →
        填好的占场/脱手时长"不生效"，而且**没有任何报错**。
        """
        rt = K.to_runtime(C.from_editor(self._editor()))
        again = C.from_runtime(rt)
        self.assertEqual(again.steps[0].ref.slot, "forte")

    def test_resources_tolerate_broken_values(self):
        """一条填坏的格子不该让整条轴读不进来。"""
        raw = {"opener_script": [
            {"type": "basic", "desc": "普攻", "resources": {"焰光": "abc", "光噪": 2}}
        ], "loop_script": [], "team_config": {"1": "A"}}
        r = K.from_runtime(raw)
        self.assertEqual(r.steps[0].resources, (("光噪", 2.0),))


if __name__ == "__main__":
    unittest.main(verbosity=2)
