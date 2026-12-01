"""
动作伤害类型的回归测试。

这些用例都是**真实踩过的坑**，不是构造的：
按名字判类型会静默算错——倍率对、段数对，只是吃错了增伤。

跑法：python calc/tests/test_action_type.py
"""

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

from modules.calc.sources import action_type as AT  # noqa: E402


class TestParse(unittest.TestCase):
    def test_skill_level(self):
        """「该技能伤害为X」——整条技能。"""
        desc = "重击·爱弥斯\n消耗耐力，按住普攻进行蓄力。\n该技能伤害为共鸣解放伤害。"
        self.assertEqual(AT.parse(desc), [("重击·爱弥斯", "共鸣解放")])

    def test_entry_level(self):
        """「此次伤害为重击伤害」——单条。"""
        desc = "重击·位势转换\n攻击目标造成热熔伤害，此次伤害为重击伤害。"
        self.assertEqual(AT.parse(desc), [("重击·位势转换", "重击")])

    def test_this_time_variant(self):
        """「本次伤害为」「此伤害为」也算，别只认「此次」。"""
        for text in ("本次伤害为声骸技能伤害。", "此伤害为普攻伤害。"):
            got = AT.parse("某招\n" + text)
            self.assertEqual(got, [("某招", "声骸技能" if "声骸" in text else "普攻")])

    def test_no_declaration(self):
        self.assertEqual(AT.parse("普攻\n进行最多4段连续攻击。"), [])


class TestSimultaneous(unittest.TestCase):
    """「同时视为」是**追加**类型，不是替换。"""

    def test_simultaneous_effect(self):
        desc = "空中攻击\n造成气动伤害，同时视为【风蚀效应】伤害。"
        self.assertEqual(AT.parse(desc), [("空中攻击", "风蚀效应")])

    def test_primary_plus_simultaneous(self):
        desc = "破袭反击\n造成衍射伤害，此次伤害为重击伤害，同时视为【光噪效应】伤害。"
        self.assertEqual(AT.parse(desc), [("破袭反击", "重击"), ("破袭反击", "光噪效应")])

    def test_cast_echo_is_not_damage_type(self):
        """「同时视为施放声骸技能」讲的是触发机制，不是伤害归属。"""
        desc = "海面之下\n施放此技能时，同时视为施放声骸技能。"
        self.assertEqual(AT.parse(desc), [])

    def test_declared_keeps_both(self):
        table = AT.declared_types("卡提希娅")
        self.assertEqual(table.get("空中攻击"), ("普攻", "风蚀效应"))

    def test_types_of_returns_all(self):
        decl = {"某招伤害": ("重击", "光噪效应")}
        self.assertEqual(AT.types_of("某招伤害", decl), ("光噪效应",))
        self.assertEqual(AT.category_of("某招伤害", "basic", decl), "重击")


class TestDeclared(unittest.TestCase):
    def test_heavy_that_is_ult_damage(self):
        """爱弥斯的重击写着"该技能伤害为共鸣解放伤害"——按名字判必错。"""
        table = AT.declared_types("爱弥斯")
        self.assertEqual(table.get("重击·爱弥斯·二段蓄力伤害"), ("共鸣解放",))
        self.assertNotIn("普攻·爱弥斯第一段伤害", table, "同一技能里的普攻不该被一起改")

    def test_entry_level_in_skill(self):
        """莫宁：同一个「质能等价」里三个招式三种类型。"""
        table = AT.declared_types("莫宁")
        self.assertEqual(table.get("重击·位势转换伤害"), ("重击",))
        self.assertEqual(table.get("谐振场伤害"), ("共鸣解放",))
        self.assertEqual(table.get("震谐响应·粒子射流伤害"), ("震谐",))

    def test_whole_skill_fallback(self):
        """卡提希娅的标签没有招式名前缀（「第一段伤害」），只能整条技能兜底。"""
        table = AT.declared_types("卡提希娅")
        self.assertEqual(table.get("第一段伤害"), ("普攻",))

    def test_unknown_type_kept(self):
        """词表外的类型（震谐/骇破）照实返回 —— 上层要能看出"没法算"，不能当普攻。"""
        self.assertEqual(AT.declared_types("琳奈").get("震谐响应·光谱解析伤害"), ("震谐",))


class TestTwoAxes(unittest.TestCase):
    """类别和类型是**两条轴**，一次伤害可以同时属于两边（震谐响应＝共鸣技能＋震谐）。"""

    def test_declared_category_wins(self):
        decl = {"重击·某招伤害": ("共鸣解放",)}
        self.assertEqual(AT.category_of("重击·某招伤害", "basic", decl), "共鸣解放")
        self.assertIsNone(AT.type_of("重击·某招伤害", decl), "类别不该同时算成类型")

    def test_fallback_by_name(self):
        self.assertEqual(AT.category_of("重击·某招伤害", "basic", {}), "重击")

    def test_forte_without_declaration(self):
        self.assertIsNone(AT.category_of("某某伤害", "forte", {}))

    def test_intro(self):
        self.assertEqual(AT.category_of("来点儿颜色瞧瞧！伤害", "intro", {}), "变奏技能")

    def test_pixie_type_is_type_not_category(self):
        decl = {"震谐响应·光谱解析伤害": "震谐"}
        self.assertIsNone(AT.category_of("震谐响应·光谱解析伤害", "forte", decl))
        self.assertEqual(AT.type_of("震谐响应·光谱解析伤害", decl), "震谐")
        self.assertTrue(AT.is_pixie("震谐"))
        self.assertFalse(AT.is_pixie("普攻"))

    def test_effect_type(self):
        decl = {"某某伤害": "风蚀效应"}
        self.assertEqual(AT.type_of("某某伤害", decl), "风蚀效应")
        self.assertFalse(AT.is_pixie("风蚀效应"), "效应不是偏谐，照常吃增伤")


if __name__ == "__main__":
    unittest.main(verbosity=2)
