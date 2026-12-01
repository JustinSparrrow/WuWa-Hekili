"""
全角色体检：把"算得出来"和"算得可疑"分开。

这是唯一一个**必须跑全部角色**才有效的检查 —— 单个角色算错的表现是
"这个角色怎么这么弱"，只有横着比才看得出"她只有别人的百分之一"。

    python calc/tests/test_audit.py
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

from functools import lru_cache                           # noqa: E402

from modules.calc.analysis import audit                           # noqa: E402
from modules.storage import dao                                   # noqa: E402


#: 体检一次要跑"建配装 → 汇总效果 → 算两次伤害"，单个角色约 0.3 秒。
#: 全量 61 个就是 17 秒 —— 放进每次都要跑的测试里，结果是没人愿意跑测试。
#: 所以这里取**有代表性的样本**，全量交给 `python -m modules.calc.cli --audit`：
#: 那个命令本来就是偶尔诊断时用的，慢一点无所谓。
#:
#: 样本选法：覆盖六元素、五种武器、以及已知会报警的那一个。
#: 10 个角色把六元素、五把武器、以及已知会报警的那一个都覆盖住。
#: 再多就是线性变慢，而信号不增加。
SAMPLE = ("散华",      # 冷凝 · 迅刀
          "忌炎",      # 气动 · 长刃
          "今汐",      # 衍射 · 音感仪
          "达妮娅",     # 热熔
          "吟霖",      # 导电
          "椿",        # 湮灭 · 臂铠
          "卡卡罗",     # 导电 · 长刃
          "卡提希娅",    # 气动 · 迅刀（缩放待核实）
          "莉莉",      # 衍射 · 佩枪
          "折枝")      # 冷凝 · 音感仪


@lru_cache(maxsize=1)
def _sample_rows():
    return audit.run(list(SAMPLE))


class TestAuditOne(unittest.TestCase):
    def test_normal_character_is_clean(self):
        row = audit.audit_one("散华")
        self.assertTrue(row.ok, row.warnings)
        self.assertGreater(row.atk, 0)
        self.assertGreater(row.bare, 0)
        self.assertGreater(row.chain_n, 0)

    def test_equipped_higher_than_bare(self):
        """带了武器和 6 链，伤害必须高于裸装 —— 低了说明聚合把加成丢了。"""
        row = audit.audit_one("散华")
        self.assertGreater(row.equipped, row.bare)

    def test_unknown_character(self):
        row = audit.audit_one("不存在的角色")
        self.assertFalse(row.ok)


class TestFirstHitLookup(unittest.TestCase):
    """
    `_first_hit_pct` 是"疑似缩放属性"检查的唯一数据源。

    `dao.find_actions` 的 `slot` 是**英文枚举**（basic/skill/ult）。
    传中文「常态攻击」会静默返回空列表，于是这条检查**永远不触发** ——
    不报错、不告警，只是所有角色都"没可疑"。
    """

    def test_english_slot_works(self):
        self.assertIsNotNone(audit._first_hit_pct("散华"))

    def test_chinese_slot_returns_empty(self):
        """
        反向确认：传中文查不到任何动作。

        这不是"文档写错了"，而是这条检查失效的方式 ——
        空列表 → `_first_hit_pct` 返回 None → 所有角色都"没可疑"。
        所以必须有一条用例钉住"英文 slot 才是对的"。
        """
        self.assertEqual(dao.find_actions("散华", slot="常态攻击"), [])
        self.assertIsNotNone(dao.find_actions("散华", slot="basic"))


class TestSuspiciousScaling(unittest.TestCase):
    """
    没配缩放属性、倍率却低到不合常理的，要标出来。

    攻击缩放最低的散华首段也有 48%，掉到个位数只可能是在按生命/防御算。
    """

    def test_configured_scaling_not_flagged(self):
        """
        卡提希娅配了 hp 之后，**不该**再被标"疑似非攻击缩放"。

        这条以前是反的（断言她被标记）—— 当时她还没配，默认按攻击，
        首段 2.2% 触发启发式。现在配了 hp，再报就是重复告警。
        """
        row = audit.audit_one("卡提希娅")
        self.assertEqual(row.scaling, "hp")
        self.assertFalse(any("缩放" in w for w in row.warnings), row.warnings)

    def test_scaling_default_is_attack(self):
        """没配置的一律按攻击（安全默认）。"""
        self.assertEqual(audit.SC.of("散华"), "attack")
        self.assertEqual(audit.SC.of("库里没有这个人"), "attack")

    def test_detector_itself(self):
        """启发式本身：首段 < 8% **且**未配置才报。"""
        self.assertTrue(audit.SC.unknown_but_suspicious("散华", 2.2))
        self.assertEqual(audit.SC.unknown_but_suspicious("散华", 48.0), "")
        self.assertEqual(audit.SC.unknown_but_suspicious("卡提希娅", 2.2), "",
                         "已配置的不该再报")

    def test_life_scaling_ratio_is_normal(self):
        """
        生命缩放角色的"裸伤/基数"比值和攻击系一致（≈1.0~1.5）。

        这条钉的是阈值口径：以前用绝对值（> 20000 算异常），
        卡提希娅基数 1.6 万、裸伤 2.4 万，健康数据被误报成"重复计算"。
        """
        for name in ("卡提希娅", "莫宁", "桃祈", "爱弥斯"):
            row = audit.audit_one(name)
            self.assertGreater(row.bare / row.atk, audit.LOW_RATIO, name)
            self.assertLess(row.bare / row.atk, audit.HIGH_RATIO, name)


class TestThresholds(unittest.TestCase):
    """阈值常量本身也是约定，被人随手改掉会让检查失效。"""

    def test_thresholds_sane(self):
        """阈值是**比值**，正常值 ≈1.0（只吃暴击期望 1.025）。"""
        self.assertLess(audit.LOW_RATIO, audit.HIGH_RATIO)
        self.assertGreater(audit.LOW_RATIO, 0)
        self.assertLess(audit.LOW_RATIO, 1.0, "下限必须低于正常值")
        self.assertGreater(audit.HIGH_RATIO, 2.0, "上限要给加成留余量")

    def test_sample_covers_all(self):
        """样本里每个角色都能跑完，且名字一个不少。"""
        rows = _sample_rows()
        self.assertEqual([r.character for r in rows], list(SAMPLE))

    def test_run_accepts_subset(self):
        """`run(names)` 只跑给定的名字 —— CLI 传参依赖这个。"""
        self.assertEqual(len(audit.run(["散华"])), 1)

    def test_sample_is_actually_diverse(self):
        """
        样本要真的覆盖不同元素/武器，否则这条测试会退化成"只测散华"。

        库里角色一变（新增/改名），SAMPLE 就可能指向不存在的名字，
        这条会立刻红 —— 比等到 12 条用例全报"库里没有"更好定位。
        """
        rows = _sample_rows()
        # 元素一共只有 6 种，所以比的是"覆盖了几种"而不是"各不相同"
        self.assertGreaterEqual(len({r.element for r in rows}), 5)
        self.assertGreaterEqual(len({r.weapon_type for r in rows}), 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
