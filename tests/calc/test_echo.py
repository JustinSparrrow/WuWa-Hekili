"""
声骸配装：底值、固定攻击、套装件数、词条分路。

这几条都是"错了两边都不报错、只是数字差一点"的类型。

    python calc/tests/test_echo.py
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

from modules.calc.core.build import Build                # noqa: E402
from modules.calc.core.panel import compute_panel        # noqa: E402
from modules.calc.sources.echo import (EchoPlan, EchoSlot, plan_from_dict,   # noqa: E402
                               standard_plan)
from modules.storage import dao                          # noqa: E402


class TestBaseStats(unittest.TestCase):
    """每个声骸都白给一份底值，和随机主词条**叠加**。"""

    def test_standard_costs(self):
        """标准 5 槽 = 1×4C + 2×3C + 2×1C。"""
        plan = standard_plan("凌冽决断之心")
        self.assertEqual([s.cost for s in plan.slots], [4, 3, 3, 1, 1])

    def test_base_flat(self):
        """
        底值：4C 攻击+150、3C +100、1C 生命+2280。

        标准 5 槽 = 350 攻击 + 4560 生命。漏了它就是从声骸身上少拿 350 点攻击。
        """
        plan = standard_plan("凌冽决断之心")
        base = plan.base_flat()
        self.assertAlmostEqual(base.get("atk_flat", 0), 350)
        self.assertAlmostEqual(base.get("hp_flat", 0), 4560)

    def test_fixed_atk_not_in_percent(self):
        """
        固定攻击在**乘完百分比之后**才加。

        塞进百分比里会跟着基数放大；不接就是整段消失。两种都不报错。
        """
        ch = dao.get_character("散华")
        w = dao.get_weapon("千古洑流")
        traits = dao.list_traits("散华")
        p0 = compute_panel(ch, w, traits)
        p1 = compute_panel(ch, w, traits, extra={"atk_flat": 300})
        # 固定值不吃百分比：差值必须恰好是 300，不能被 pct 放大
        self.assertAlmostEqual(p1.atk - p0.atk, 300, places=1)


class TestSetEffects(unittest.TestCase):
    """套装按「≤ 实际件数的最大档」取，不写死 2/5。"""

    def test_five_piece(self):
        plan = standard_plan("凌冽决断之心")
        effs = plan.active_effects()
        self.assertEqual(len(effs), 1)
        self.assertEqual(effs[0].pieces, 5)

    def test_mixed_counts(self):
        """
        2+2+1 混搭：按 `set_name` 统计件数，不是按槽位数。

        只看"有 5 个槽"会误判成 5 件套生效。
        """
        slots = (EchoSlot(4, "A"), EchoSlot(3, "A"),
                 EchoSlot(3, "B"), EchoSlot(1, "B"), EchoSlot(1, None))
        plan = EchoPlan(slots=slots)
        self.assertEqual(plan.set_counts(), {"A": 2, "B": 2})

    def test_empty_plan(self):
        """不配声骸是合法输入（"裸装 vs 满配"是最常用的一组对比）。"""
        plan = EchoPlan()
        self.assertEqual(plan.panel_bonus(), {})
        self.assertEqual(plan.active_effects(), [])


class TestStatRouting(unittest.TestCase):
    """词条分两条路：属性类进面板，伤害类进增伤区。"""

    def test_attribute_goes_to_panel(self):
        plan = standard_plan("凌冽决断之心",
                             main_stats={4: "暴击伤害"},
                             sub_stats=[("暴击率", 0)])
        bonus = plan.panel_bonus()
        self.assertIn("crit_dmg", bonus)
        self.assertIn("crit_rate", bonus)
        # 属性类不该出现在伤害 buff 里
        zones = {b.zone for b in plan.entry_buffs()}
        self.assertNotIn("critRate", zones)

    def test_damage_stat_goes_to_buffs(self):
        plan = standard_plan("凌冽决断之心",
                             sub_stats=[("共鸣技能伤害加成", 0)])
        zones = {b.zone for b in plan.entry_buffs()}
        self.assertIn("bonusDmg", zones)

    def test_fixed_atk_mapping(self):
        """
        「固定攻击」和「攻击」都要映射到 atk_flat。

        副词条池叫「固定攻击」，主词条/底值叫「攻击」。只写一个的话，
        副词条那三条会掉进"伤害类"分支，变成垃圾 buff。
        """
        plan = standard_plan("凌冽决断之心", sub_stats=[("固定攻击", 0)])
        self.assertGreater(plan.panel_bonus().get("atk_flat", 0), 0)
        # 且不能变成增伤
        self.assertNotIn("bonusDmg", {b.zone for b in plan.entry_buffs()})


class TestFromDict(unittest.TestCase):
    """结构化配装（给"玩家自己的配装"和外部数据对接）。"""

    def test_minimal(self):
        plan = plan_from_dict({"slots": [
            {"cost": 4, "mainStat": {"type": "暴击率", "value": 22},
             "substats": [{"type": "暴击率", "value": 8.1}]}]},
            default_set="凌冽决断之心")
        self.assertEqual(len(plan.slots), 1)
        self.assertEqual(plan.slots[0].main, "暴击率")
        self.assertEqual(plan.slots[0].set_name, "凌冽决断之心")
        self.assertAlmostEqual(plan.panel_bonus()["crit_rate"], 22 + 8.1)

    def test_nested_plan_key(self):
        """外部接口常见的外层包一层：`{"plan": {"slots": [...]}}`。"""
        plan = plan_from_dict({"plan": {"slots": [{"cost": 1}]}})
        self.assertEqual(len(plan.slots), 1)

    def test_base_not_from_dict(self):
        """
        `secondMainStat`（底值）不从配装读 —— 它由 cost 决定，查库更可靠。
        配装里填错也不该影响结果。
        """
        plan = plan_from_dict({"slots": [
            {"cost": 4, "secondMainStat": {"type": "攻击", "value": 999}}]})
        self.assertAlmostEqual(plan.base_flat().get("atk_flat", 0), 150)


class TestBuild(unittest.TestCase):
    """配装模型。"""

    def test_frozen(self):
        """不可变 —— 对比时两套并排，一方被就地改就会算错。"""
        b = Build(character="散华")
        with self.assertRaises(Exception):
            b.weapon = "千古洑流"          # type: ignore[misc]

    def test_empty_echo_is_valid(self):
        """没有声骸也能算（不是"忘了填"）。"""
        b = Build(character="散华")
        self.assertIsNone(b.echo)


if __name__ == "__main__":
    unittest.main(verbosity=2)
