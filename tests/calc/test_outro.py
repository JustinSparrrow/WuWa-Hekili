"""
延奏技能的解析：伤害类型判定、作用域、覆盖型变体。

这批用例密度最高，因为延奏文本是**自然语言手写**的，规则全靠踩错例反推。
每一条都对应一个真实角色，改规则时它们就是回归网：

    python calc/tests/test_outro.py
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

from modules.calc.analysis.damage import effective_damage_type      # noqa: E402
from modules.calc.sources import effects as E                         # noqa: E402
from modules.calc.sources import outro as O                           # noqa: E402
from modules.storage import dao                                       # noqa: E402


def _outro(character: str) -> O.Outro:
    for o in O.load_all():
        if o.character == character:
            return o
    raise AssertionError(f"{character} 没有延奏")


class TestDamageTypeDecision(unittest.TestCase):
    """
    延奏里「加深 X%」的 X 有三个维度，判错就把限定范围放大了
    —— 数值不变，但对所有伤害都生效，等于虚高。

    | 写法 | 归属 | 例 |
    |---|---|---|
    | 「导电伤害加深」 | `element="导电"` | 吟霖 |
    | 「共鸣解放伤害加深」 | `damage_type` | 吟霖 |
    | 「【风蚀效应】的伤害加深」 | `damage_type="风蚀效应伤害"` | 夏空 |
    """

    def test_effect_is_not_a_target_state(self):
        """
        卡提希娅：「对拥有【异常效应】的**目标**造成的气动伤害加深17.5%」。

        「异常效应」描述的是**敌人的状态**，不是伤害类型。
        早期实现把它当成了 `异常效应伤害`，于是对任何敌人都算 17.5% 加成。
        """
        o = _outro("卡提希娅")
        g = o.gains[0]
        self.assertEqual(g.zone, "deepenDmg")
        self.assertEqual(g.value, 17.5)
        self.assertIsNone(g.damage_type)
        self.assertEqual(g.element, "气动")

    def test_effect_tail_counts_as_type(self):
        """
        夏空：「目标受到【风蚀效应】**的伤害**加深100%」。

        和上面的差别只有「的」和「伤害」三个字 —— 这里效应**就是**伤害类型。
        漏判的后果是整个 100% 变成通用加深。
        """
        g = _outro("夏空").gains[0]
        self.assertEqual(g.damage_type, "风蚀效应伤害")

    def test_skill_name_is_not_type(self):
        """
        吟霖：「施放**延奏技能**·策电时，下一位登场角色**导电**伤害加深20%」。

        白名单里先命中了「延奏技能」，把「导电」挤掉了。
        现在要求技能类型必须**紧跟"伤害"**才算。
        """
        g = _outro("吟霖").gains[0]
        self.assertIsNone(g.damage_type)
        self.assertEqual(g.element, "导电")

    def test_two_types_in_one_sentence(self):
        """吟霖同一句里还有「共鸣解放伤害加深25%」，两条都要保住。"""
        types = {(b.value, b.damage_type, b.element) for b in _outro("吟霖").gains}
        self.assertIn((20.0, None, "导电"), types)
        self.assertIn((25.0, "共鸣解放伤害", None), types)


class TestRewriteToOtherType(unittest.TestCase):
    """
    「此次伤害视为声骸技能伤害」—— 页签是延奏，伤害归属却是声骸。

    这是唯一一处**文案可以推翻技能类型**的地方，判定链第 1 层。
    """

    def test_outro_damage_element(self):
        dmg = _outro("仇远").damage
        self.assertIsNotNone(dmg)
        self.assertEqual(dmg["element"], "气动")
        self.assertEqual(dmg["multiplier"], 100.0)

    def test_effective_type_overrides(self):
        o = _outro("仇远")
        self.assertEqual(effective_damage_type(o.text, "延奏技能伤害"), "声骸技能伤害")

    def test_no_rewrite_keeps_fallback(self):
        """没写「视为」就沿用调用方给的类型，不要凭空造。"""
        self.assertEqual(effective_damage_type("造成100%攻击的冷凝伤害", "普攻伤害"),
                         "普攻伤害")


class TestVariants(unittest.TestCase):
    """「提升至」是**覆盖**不是叠加。"""

    def test_upgraded_defaults_to_base(self):
        """
        达妮娅：「全伤害加深15%…该效果提升至40%」。

        两条不能相加（会得到 55），也不能默认取 40 —— **默认是 15**。
        参考实现把这条存成 `value=15`、名字里注明「提升至 40%」：
        升级是"条件触发后"的状态，不是默认状态。

        我们以前取 max(15, 40)=40，等于默认处在升级态，凡是带"提升至"的
        加成都系统性偏高（爱弥斯的延奏加深从 20 回到 10 就是这个原因）。
        """
        gains = list(_outro("达妮娅").gains)
        self.assertIn("upgraded", [b.variant for b in gains])
        self.assertEqual(E.zone_sums(gains)["deepenDmg"], 15.0)


class TestNoiseFiltering(unittest.TestCase):
    """解析出的"垃圾 buff"危害最大：看着正常，其实是凭空的加成。"""

    def test_conversion_formula_not_a_buff(self):
        """
        穗穗：「每超过1%的共鸣效率**计算为**0.2%的伤害提升」。

        这是换算公式，不是固定加成。早期解析出 `bonusDmg 1` + `bonusDmg 0.2`
        两条，一条延奏凭空多出 4 条垃圾。
        """
        zones = [b.zone for b in _outro("穗穗").gains]
        self.assertEqual(zones, ["deepenDmg"])
        self.assertEqual(_outro("穗穗").gains[0].value, 25.0)

    def test_mult_boost_excluded(self):
        """
        菲比：「赦罪状态：伤害**倍率**提升255%」是她延奏**自身伤害**的倍率，
        不是交给队友的增益。混进拐力会让"她能给多少加成"虚高。
        """
        zones = {b.zone for b in _outro("菲比").gains}
        self.assertNotIn("multBoost", zones)


class TestScope(unittest.TestCase):
    """给谁 —— 判错会让施放者吃到自己的延奏（最典型的一类虚高）。"""

    def test_next(self):
        self.assertEqual(_outro("散华").scope, "next")

    def test_team(self):
        self.assertEqual(_outro("莉莉").scope, "team")

    def test_team_except_self(self):
        self.assertEqual(_outro("卡提希娅").scope, "team_except_self")


class TestCoverage(unittest.TestCase):
    """结构完整性：少一条就是解析把整段丢了，而列表里看不出来。"""

    def test_every_character_has_outro(self):
        have = {o.character for o in O.load_all()}
        missing = [c.name_cn for c in dao.list_characters() if c.name_cn not in have]
        self.assertEqual(missing, [])

    def test_kind_matches_content(self):
        """四分类必须自洽：`gain` 有增益没伤害，`damage` 反过来。"""
        for o in O.load_all():
            if o.kind == "gain":
                self.assertTrue(o.gains, o.character)
                self.assertIsNone(o.damage, o.character)
            elif o.kind == "damage":
                self.assertFalse(o.gains, o.character)
                self.assertIsNotNone(o.damage, o.character)


if __name__ == "__main__":
    unittest.main(verbosity=2)
