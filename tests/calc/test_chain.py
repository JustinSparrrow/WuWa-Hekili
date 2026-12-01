"""
共鸣链：1~6 阶的解析，按解锁阶数过滤。

每条用例都对应一次真实踩过的坑。共同点是**不报错、只是数值归错地方**：

    python calc/tests/test_chain.py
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

from modules.calc.sources import chain as C              # noqa: E402
from modules.storage import dao                          # noqa: E402


def _buffs(character: str, level: int) -> list:
    """某一阶解析出的 (zone, value, damage_type) 列表。"""
    for c in C.load(character):
        if c.level == level:
            return [(b.zone, b.value, b.damage_type) for b in c.buffs]
    return []


class TestZoneOrdering(unittest.TestCase):
    """
    判定顺序错了不会崩，只会把数值放进另一个乘区 —— 看起来完全正常。

    散华 5 阶原文「暴击伤害提升100%」，含「伤害提升」四个字。
    如果「伤害加成/提升」排在「暴击伤害」前面判，它就会变成
    `bonusDmg<暴击伤害>`：数值一样，但那 100% 从暴击区跑到了增伤区。
    """

    def test_crit_dmg_not_bonus(self):
        self.assertIn(("critDmg", 100.0, None), _buffs("散华", 5))

    def test_crit_rate_is_plain(self):
        """1 阶「暴击率提升15%」是面板属性，不该带任何限定词。"""
        self.assertIn(("critRate", 15.0, None), _buffs("散华", 1))

    def test_bonus_keeps_damage_type(self):
        """4 阶「下次重击爆裂伤害提升120%」要保住「重击」这个限定。"""
        self.assertIn(("bonusDmg", 120.0, "重击伤害"), _buffs("散华", 4))


class TestIntervalNotMisread(unittest.TestCase):
    """
    「每层」的「每」不是频率词。

    忌炎 6 阶：「每层【锐意之势】使…伤害倍率提升120%」。
    早期实现里 `if "每" in text` 就判 interval，结果 120% 的倍率提升
    整条丢失（只剩一条 interval 120），而且日志里看不出异常。
    """

    def test_per_layer_is_mult_boost(self):
        """
        「每层」不能当频率词，120% 必须留下。

        伤害类型的期望值后来改过一次：原文是
        「使**共鸣解放**苍躣八荒·后动的伤害倍率提升{2}」，本来就限定在共鸣解放上。
        早期解析取不到类型（判成 None = 对所有伤害生效），等于给这个角色
        所有伤害都加 120% —— 放宽「技能名到伤害」的匹配距离后才判得出来。
        """
        buffs = _buffs("忌炎", 6)
        self.assertIn(("multBoost", 120.0, "共鸣解放伤害"), buffs)
        self.assertNotIn("interval", [z for z, _, _ in buffs])


class TestLevelFilter(unittest.TestCase):
    """
    共鸣链逐阶解锁。不过滤 = 所有人都是满链，配装对比全部虚高，
    而且**虚高得一致**，排序看起来还是对的 —— 更难发现。
    """

    def test_zero_level_is_empty(self):
        """没点共鸣链是合法输入，不是"忘了填"。"""
        self.assertEqual(C.active("散华", 0), [])

    def test_three_levels(self):
        got = {(b.zone, b.value) for b in C.active("散华", 3)}
        self.assertEqual(got, {("critRate", 15.0), ("bonusDmg", 35.0)})

    def test_active_is_prefix_union(self):
        """`active(n)` 必须等于前 n 阶的并集 —— 不能多也不能少。"""
        for n in range(1, 7):
            expected = [b for c in C.load("散华") if c.level <= n for b in c.buffs]
            self.assertEqual(len(C.active("散华", n)), len(expected), f"{n} 阶")

    def test_six_levels_covered(self):
        """全部角色都要有 6 阶，缺阶说明解析把整条丢了。"""
        missing = [c.name_cn for c in dao.list_characters()
                   if len(C.load(c.name_cn)) != 6]
        self.assertEqual(missing, [])


class TestScope(unittest.TestCase):
    """6 阶常给队伍加成，作用域从文本判，不要手写死。"""

    def test_team_buff(self):
        """散华 6 阶「引爆后队伍攻击提升10%」是给全队的。"""
        line = [c for c in C.load("散华") if c.level == 6][0]
        self.assertEqual([(b.zone, b.scope) for b in line.buffs],
                         [("atkPct", "team")])


if __name__ == "__main__":
    unittest.main(verbosity=2)
