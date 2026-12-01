"""
全角色体检：每一条能不能算出来、算得合不合理。

为什么要有这个
--------------
`verify.py` 查的是**公式本身**（边界值、不变量），查不出"某个角色的数据解析坏了"。
比如卡提希娅的倍率解析成 0、某个角色固有技能没抓到、scaling 配错 ——
这些是**数据问题**，只有把 61 个角色都跑一遍才看得见。

三类检查
--------
1. **能算**：面板攻击 > 0、伤害 > 0、没有负数 NaN
2. **合理**：同一角色的伤害量级不应该是别人的百倍或千分之一
3. **疑似**：没配缩放属性但倍率异常低的，标出来让人工核实

不追求"通过/失败"，追求**把可疑的都摆到台面上**。
一个角色算出来 3000、另一个 30 万，很可能不是角色弱，是解析错了。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from modules.calc.analysis import damage as D
from modules.calc.sources import effects as E
from modules.calc.core import scaling as SC
from modules.calc.core.build import Build
from modules.storage import dao

# 判据是**比值**不是绝对值：裸装 100% 倍率的伤害 ÷ 缩放基数。
#
# 为什么不用绝对值：生命缩放的角色基数是 1.5~1.9 万，裸伤自然两万多，
# 拿「> 20000 就算异常」去判，健康数据会被误报成"重复计算"。
# 比值则和缩放属性无关 —— 实测 20 个角色（含生命/防御系）全落在 1.03~1.49。
LOW_RATIO = 0.3      # 正常 ≈1.0（只吃暴击期望 1.025）；0.3 以下说明倍率没解析出来
HIGH_RATIO = 15.0    # 正常 1~1.5；15 以上基本是同一段伤害被算了两遍


@dataclass
class Row:
    character: str
    element: str
    weapon_type: str
    scaling: str
    #: **缩放基数**（攻击/生命上限/防御，取决于 scaling）。字段名沿用 `atk` 是为了
    #: 不破坏报告和 CLI 的列名，但别假设它一定是攻击力。
    atk: float
    hp: float
    bare: float                        # 裸装 100% 倍率伤害
    equipped: float                    # 有武器 + 满链
    effects: int = 0
    passive_n: int = 0
    chain_n: int = 0
    # 被排除的条件性加成条数（只对单次攻击 / 低频触发的）。
    # 必须显式给出来 —— 否则用户不知道"为什么这角色算出来比预期低"。
    conditional_n: int = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.warnings


def _best_weapon(character: str) -> str | None:
    ch = dao.get_character(character)
    if ch is None:
        return None
    cands = [w for w in dao.list_weapons(min_rarity=1, weapon_type=ch.weapon_type)
             if not w.is_cosmetic]
    if not cands:
        return None
    five = [w for w in cands if w.rarity == 5] or cands
    return max(five, key=lambda w: w.max_atk or 0).name_cn


def _first_hit_pct(character: str) -> float | None:
    """
    常态攻击第一段倍率，用来判断缩放属性是否可疑。

    `slot` 是英文枚举（basic / skill / ult / forte / intro / outro），
    不是中文页签 —— 传中文会静默返回空列表，然后"疑似缩放"这条检查永远不触发。
    """
    for r in dao.find_actions(character, slot="basic"):
        # 用 `effective`（COALESCE(实测, 解包)），不是原始解包值 ——
        # 实测过的动作应该以实测为准，这也是视图里就定好的口径
        if "第一段" in (r.label or "") and r.effective:
            return float(r.effective)
    return None


def audit_one(character: str) -> Row:
    ch = dao.get_character(character)
    if ch is None:
        # 名字打错、或者版本更新删了角色。命令行传错一个名字不该 traceback，
        # 应该和"数据有问题"一样被列进报告里
        return Row(character=character, element="?", weapon_type="?",
                   scaling="?", atk=0.0, hp=0.0, bare=0.0, equipped=0.0,
                   warnings=[f"库里没有「{character}」"])

    row = Row(character=character, element=ch.element or "?",
              weapon_type=ch.weapon_type or "?", scaling=SC.of(character),
              atk=0.0, hp=0.0, bare=0.0, equipped=0.0)

    bare_b = Build(character=character)
    rb = D.compute(bare_b, motion=100.0)
    if rb is None:
        row.warnings.append("裸装算不出来（配装解析失败）")
        return row
    row.atk = rb.st_base
    row.hp = ch.hp_90 or 0.0          # 上面已经查过了，不要再查一次
    row.bare = rb.total

    weapon = _best_weapon(character)
    eq_b = Build(character=character, weapon=weapon, chain=6)
    re_ = D.compute(eq_b, motion=100.0)
    row.equipped = re_.total if re_ else 0.0

    effs = E.collect(eq_b)
    row.effects = len(effs)
    row.passive_n = sum(1 for e in effs if e.source.startswith("固有"))
    row.chain_n = sum(1 for e in effs if e.source.startswith("共鸣链"))
    row.conditional_n = sum(1 for e in effs if e.conditional)

    # ---- 检查 ----
    if row.atk <= 0:
        row.warnings.append("攻击基数 <= 0")
    if row.bare <= 0:
        row.warnings.append("裸装伤害 <= 0 —— 倍率或面板有问题")
    else:
        ratio = row.bare / row.atk
        if ratio < LOW_RATIO:
            row.warnings.append(
                f"裸装伤害只有基数的 {ratio:.2f} 倍（{row.bare:.0f} / {row.atk:.0f}），"
                f"检查倍率是否解析成小数")
        elif ratio > HIGH_RATIO:
            row.warnings.append(
                f"裸装伤害是基数的 {ratio:.2f} 倍（{row.bare:.0f} / {row.atk:.0f}），"
                f"检查是否重复计算")

    sus = SC.unknown_but_suspicious(character, _first_hit_pct(character))
    if sus:
        row.warnings.append(sus)
    if row.chain_n == 0:
        row.warnings.append("6 阶共鸣链没解析出任何数值")

    return row


def run(characters: list[str] | None = None) -> list[Row]:
    names = characters or [c.name_cn for c in dao.list_characters()]
    return [audit_one(n) for n in names]
