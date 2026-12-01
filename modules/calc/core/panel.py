"""
面板计算：把配表的白值和加成，算成游戏角色详情里显示的那几个数。

为什么从面板开始，而不是直接算伤害
----------------------------------
伤害公式（防御、抗性、等级压制、各乘区）**不在配表里**，得靠实测反推。
一上来就算"DPS 12 万"，没人能验证对不对，错了也看不出来。

面板不一样：游戏里直接显示。攻击 1287、暴击 61.3% —— 拿游戏一对照就知道
是我们算错了还是数据错了。所以先做这一层，把地基验实了再往上堆。

口径（都是实测确认过的）
------------------------
- `character.atk_90` 是**角色自身**攻击（212~425），不含武器
- `weapon.max_atk` 是武器满级白值（412~675）
- **面板攻击 = (角色 + 武器) × (1 + 攻击%) + 固定攻击**，白值吃百分比、固定值不吃
- 暴击率基础 5%、暴击伤害基础 150%、共鸣效率基础 100%
- 武器副属性里叫「攻击」的是**攻击百分比**，不是固定值

固定值为什么必须单独一项
------------------------
声骸副词条里「攻击 +30」是平值。如果写成 `base × (1 + pct)` 再把 30 塞进 pct，
它会跟着基数一起被放大；如果干脆不接，那 30 就整个丢掉。
两种错都不会报错 —— 面板只是"少了点"，看起来完全正常。
所以 `atk_flat` 是一条独立的通路，乘完之后才加。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from modules.calc.core.zones import BASE_CRIT_DMG, BASE_CRIT_RATE, crit_expectation
from modules.storage import dao

def _round_half_up(x: float) -> int:
    """
    四舍五入（.5 向上），**不能用内置 round**。

    Python 的 `round` 是银行家舍入：`round(312.5) == 312`（往偶数靠）。
    JS 的 `Math.round(312.5) == 313`。配表里正好有 312.5 这样的白值，
    差这 1 点会让对拍永远差 1 —— 而且只在部分角色上出现，很难发现。
    """
    return int(x + 0.5) if x >= 0 else -int(-x + 0.5)


# 游戏固定的基础值，不随角色变。
# 暴击两个常量从 zones 里取 —— 公式库里只留一份定义，这里只是转发。
BASE_ENERGY_REGEN = 100.0

# 武器副属性 -> 面板字段。值都是百分比（24.3 表示 24.3%）。
SUB_STAT_FIELD = {
    "暴击": "crit_rate",
    "暴击伤害": "crit_dmg",
    "攻击": "atk_pct",
    "生命": "hp_pct",
    "防御": "def_pct",
    "共鸣效率": "energy_regen",
}

# 技能树属性节点名 -> 面板字段
TRAIT_FIELD = {
    "暴击提升": "crit_rate",
    "暴击伤害提升": "crit_dmg",
    "攻击提升": "atk_pct",
    "生命提升": "hp_pct",
    "防御提升": "def_pct",
    "治疗效果加成提升": "heal_bonus",
    "共鸣效率提升": "energy_regen",
}

# 技能树属性伤害加成节点 -> 元素名（走增伤区 bonusDmg，不进面板属性）
TRAIT_ELEM_BONUS = {
    "冷凝伤害加成提升": "冷凝",
    "热熔伤害加成提升": "热熔",
    "导电伤害加成提升": "导电",
    "气动伤害加成提升": "气动",
    "衍射伤害加成提升": "衍射",
    "湮灭伤害加成提升": "湮灭",
}


@dataclass(frozen=True)
class Panel:
    """一套配装算出来的面板。单位：攻击/生命/防御是点，其余是百分比。"""
    base_atk: float = 0.0        # 角色 + 武器，未加成
    atk: float = 0.0             # 含百分比与固定值后的面板攻击
    atk_pct: float = 0.0
    atk_flat: float = 0.0        # 固定攻击，乘完百分比之后平加
    crit_rate: float = BASE_CRIT_RATE
    crit_dmg: float = BASE_CRIT_DMG
    energy_regen: float = BASE_ENERGY_REGEN
    hp: float = 0.0
    hp_pct: float = 0.0
    hp_flat: float = 0.0
    defense: float = 0.0
    def_pct: float = 0.0
    def_flat: float = 0.0
    # 各个来源分别记了多少，页面上好拆开给人看
    sources: dict = field(default_factory=dict)

    @property
    def crit_multiplier(self) -> float:
        """暴击期望倍率：1 + 暴击率 × (暴伤 - 1)。算期望伤害时乘这个。"""
        return crit_expectation(self.crit_rate, self.crit_dmg)



def compute_panel(character: dao.CharacterMeta,
                  weapon: dao.Weapon | None = None,
                  traits: list[dao.Trait] | None = None,
                  *,
                  include_traits: bool = True,
                  extra: dict | None = None,
                  extra_detail: list[tuple[str, str, float]] | None = None) -> Panel:
    """
    算面板。

    `include_traits` 控制技能树属性节点要不要计入 —— 这个开关存在的理由：
    不确定 `atk_90` 是否已经包含那部分加成，两边都算出来给用户对照游戏决定。

    `extra` 是面板字段字典（`{字段: 值}`），声骸词条就走这里。
    `extra_detail` 是同一批数值的逐条来源，**只影响展示，不影响计算** ——
    传了它，页面上就能看到「3号位主词条·暴击伤害」而不是笼统的「附加」。
    """
    bonus: dict = {}
    detail: list = []

    if weapon is not None:
        f = SUB_STAT_FIELD.get(weapon.sub_stat or "")
        if f and weapon.sub_value:
            bonus[f] = bonus.get(f, 0.0) + weapon.sub_value
            detail.append((f"武器·{weapon.name_cn} 副属性", f, weapon.sub_value))

    if include_traits:
        for t in traits or []:
            f = TRAIT_FIELD.get(t.name)
            if f:
                bonus[f] = bonus.get(f, 0.0) + t.value
                detail.append((f"技能树·{t.name}", f, t.value))

    for f, v in (extra or {}).items():
        bonus[f] = bonus.get(f, 0.0) + v
        if not extra_detail:
            detail.append(("附加", f, v))
    if extra_detail:
        detail.extend(extra_detail)

    char_atk = float(character.atk_90 or 0)
    weapon_atk = float(weapon.max_atk or 0) if weapon else 0.0

    # **白值先取整**，再让百分比去乘。
    #
    # 配表里 35/61 个角色的满级白值是 x.5（287.5 / 312.5 / 462.5…），
    # 但游戏面板只显示整数，社群工具（代号 CC）也是 `round(base)` 之后再算百分比。
    # 不取整的话，攻击百分比越高差得越多：200% 攻击的配装会低 1.5 点，
    # 而且**只在这些角色身上偏低**，做横向对比时看起来像"这个角色弱一点"。
    base_atk = float(_round_half_up(char_atk + weapon_atk))
    base_hp = float(_round_half_up(float(character.hp_90 or 0)))
    base_def = float(_round_half_up(float(character.def_90 or 0)))

    atk_pct = bonus.get("atk_pct", 0.0)
    atk_flat = bonus.get("atk_flat", 0.0)
    hp_pct = bonus.get("hp_pct", 0.0)
    hp_flat = bonus.get("hp_flat", 0.0)
    def_pct = bonus.get("def_pct", 0.0)
    def_flat = bonus.get("def_flat", 0.0)

    # 固定值在乘完百分比之后才加 —— 它不吃加成（见模块 docstring）。
    # 合计取整：面板显示的是整数，社群工具也是 `base + round(flat + base×pct%)`。
    p = Panel(
        base_atk=base_atk,
        atk=float(base_atk + _round_half_up(atk_flat + base_atk * atk_pct / 100)),
        atk_pct=round(atk_pct, 2),
        atk_flat=round(atk_flat, 1),
        crit_rate=round(BASE_CRIT_RATE + bonus.get("crit_rate", 0.0), 2),
        crit_dmg=round(BASE_CRIT_DMG + bonus.get("crit_dmg", 0.0), 2),
        energy_regen=round(BASE_ENERGY_REGEN + bonus.get("energy_regen", 0.0), 2),
        hp=float(base_hp + _round_half_up(hp_flat + base_hp * hp_pct / 100)),
        hp_pct=round(hp_pct, 2),
        hp_flat=round(hp_flat, 1),
        defense=float(base_def + _round_half_up(def_flat + base_def * def_pct / 100)),
        def_pct=round(def_pct, 2),
        def_flat=round(def_flat, 1),
        sources={"bonus": bonus, "detail": detail,
                 "char_atk": char_atk, "weapon_atk": weapon_atk},
    )
    return p


def panel_for(character_name: str, weapon_name: str | None = None,
              *, include_traits: bool = True) -> Panel | None:
    """按名字算面板。走 dao，不在这里写 SQL。"""
    ch = dao.get_character(character_name)
    if ch is None:
        return None
    weapon = None
    if weapon_name:
        cands = dao.list_weapons(min_rarity=1, weapon_type=ch.weapon_type)
        weapon = next((w for w in cands if w.name_cn == weapon_name), None)
    traits = dao.list_traits(character_name)
    return compute_panel(ch, weapon, traits, include_traits=include_traits)
