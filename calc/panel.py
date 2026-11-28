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
- 面板攻击 = (角色 + 武器) × (1 + 攻击%)，**白值也吃百分比**
- 暴击率基础 5%、暴击伤害基础 150%、共鸣效率基础 100%
- 武器副属性里叫「攻击」的是**攻击百分比**，不是固定值
"""

from __future__ import annotations

from dataclasses import dataclass, field

from storage import dao

# 游戏固定的基础值，不随角色变
BASE_CRIT_RATE = 5.0
BASE_CRIT_DMG = 150.0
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


@dataclass(frozen=True)
class Panel:
    """一套配装算出来的面板。单位：攻击/生命/防御是点，其余是百分比。"""
    base_atk: float = 0.0        # 角色 + 武器，未加成
    atk: float = 0.0             # 含百分比加成后的面板攻击
    atk_pct: float = 0.0
    crit_rate: float = BASE_CRIT_RATE
    crit_dmg: float = BASE_CRIT_DMG
    energy_regen: float = BASE_ENERGY_REGEN
    hp: float = 0.0
    defense: float = 0.0
    # 各个来源分别记了多少，页面上好拆开给人看
    sources: dict = field(default_factory=dict)

    @property
    def crit_multiplier(self) -> float:
        """暴击期望倍率：1 + 暴击率 × (暴伤 - 1)。算期望伤害时乘这个。"""
        return 1 + (self.crit_rate / 100) * (self.crit_dmg / 100 - 1)


def _accumulate(target: dict, field_name: str, value: float, source: str) -> None:
    target[field_name] = target.get(field_name, 0.0) + value
    target.setdefault("_detail", []).append((source, field_name, value))


def compute_panel(character: dao.CharacterMeta,
                  weapon: dao.Weapon | None = None,
                  traits: list[dao.Trait] | None = None,
                  *,
                  include_traits: bool = True,
                  extra: dict | None = None) -> Panel:
    """
    算面板。

    `include_traits` 控制技能树属性节点要不要计入 —— 这个开关存在的理由：
    不确定 `atk_90` 是否已经包含那部分加成，两边都算出来给用户对照游戏决定。
    `extra` 用来手工塞声骸词条之类的东西，格式 {面板字段: 值}。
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
        detail.append(("附加", f, v))

    char_atk = float(character.atk_90 or 0)
    weapon_atk = float(weapon.max_atk or 0) if weapon else 0.0
    base_atk = char_atk + weapon_atk

    atk_pct = bonus.get("atk_pct", 0.0)
    hp_pct = bonus.get("hp_pct", 0.0)
    def_pct = bonus.get("def_pct", 0.0)

    p = Panel(
        base_atk=base_atk,
        atk=round(base_atk * (1 + atk_pct / 100), 1),
        atk_pct=round(atk_pct, 2),
        crit_rate=round(BASE_CRIT_RATE + bonus.get("crit_rate", 0.0), 2),
        crit_dmg=round(BASE_CRIT_DMG + bonus.get("crit_dmg", 0.0), 2),
        energy_regen=round(BASE_ENERGY_REGEN + bonus.get("energy_regen", 0.0), 2),
        hp=round(float(character.hp_90 or 0) * (1 + hp_pct / 100), 1),
        defense=round(float(character.def_90 or 0) * (1 + def_pct / 100), 1),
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
