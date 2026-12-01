"""
组队总伤：主 C 吃到队友加成之后打多少，以及每个队友各贡献多少。

这一块只做**能可靠做的那部分**
------------------------------
一个三人队里，能确凿算出来的只有「延奏交给下一位」这一条链路：
辅助打延奏 → 主 C 接过来 → 主 C 的乘区变大。武器特效里的「为其他角色」
、套装的全队光环、以及未来可能的队伍机制，都还需要单独确认触发条件，
这一版先不算（`notes` 里会写明）。

**不做"队伍总输出"**。那需要每个角色各打多久（轴+动作时长），
而那两样现在都没有。只算主 C 一个人吃满加成后的伤害，
以及每个队友对这一份伤害的边际贡献 —— 这个数在"选配装/选拐"时直接可用。

为什么用"去掉某个人"来算贡献
----------------------------
加成是按乘区相加的：两个都加深 30% 的队友，合起来是 1+0.6=1.6，
第二个人带来的增量是 1.6/1.3=1.23 倍，不是 1.3 倍。所以"贡献"依赖队伍里还有谁，
不能给每个角色标一个固定数值。

用留一法（去掉他 → 算差多少）得到的数**不依赖计算顺序**，
而且天然体现了边际递减。

副词条是控制变量
----------------
所有成员用**同一套副词条**（`CONTROL_SUBS`，同一档位）。理由：要比的是
"这两个队友谁更好"，不是"谁抽到的词条更好"。词条一变，结论就变成运气比较。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from modules.calc.analysis import damage as D
from modules.calc.core.build import Build
from modules.calc.sources import effects as E
from modules.calc.sources import outro as O
from modules.calc.sources.echo import auto_plan
from modules.storage import dao

#: 组队计算的**控制变量**：所有成员用同一套副词条、同一档位。
#: 改这里等于改全队假设，不要按角色分别给 —— 那样差异里就混进了词条运气。
CONTROL_SUBS: tuple[str, ...] = ("暴击率", "暴击伤害", "攻击%", "共鸣效率")

#: 默认档位。-1 = 最高档（理论上限），0~7 指定档。
CONTROL_TIER = -1


@dataclass(frozen=True)
class Member:
    """队伍里的一个人。只描述"他是谁、带什么"，不含任何计算。"""

    character: str
    weapon: str | None = None
    echo_set: str | None = None
    chain: int = 0

    def build(self) -> Build:
        plan = None
        if self.echo_set:
            ch = dao.get_character(self.character)
            plan = auto_plan(self.echo_set, ch.element if ch else None,
                             subs=list(CONTROL_SUBS), tier=CONTROL_TIER)
        return Build(character=self.character, weapon=self.weapon,
                     echo=plan, chain=self.chain)


@dataclass
class TeamResult:
    """一次组队计算的结果。"""

    main: str
    damage: float = 0.0                 # 吃满队友加成
    solo: float = 0.0                   # 主 C 单人（同配装、无队友）
    effects: int = 0                    # 队友一共给了多少条
    contributions: list[tuple[str, float]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def gain(self) -> float:
        """队友带来的总增益（比例，0.35 = +35%）。"""
        if not self.solo:
            return 0.0
        return self.damage / self.solo - 1.0


def _outro_of(character: str) -> O.Outro | None:
    return next((o for o in O.load_all() if o.character == character), None)


def buffs_from(character: str) -> tuple[list[E.Effect], list[str]]:
    """
    一个角色**能给别人**的加成（延奏部分）。

    返回 `(效果列表, 说明)`。`scope=self` 的延奏是纯自身强化，不算拐 ——
    把它算进来是"散华延奏 +38% 进她自己的伤害"那类错误。
    """
    o = _outro_of(character)
    if o is None or o.scope == "self":
        return [], []

    out = [
        E.Effect(zone=b.zone, value=b.value, source=f"{character}·{o.title}",
                 damage_type=b.damage_type, element=b.element,
                 scope=b.scope, variant=b.variant,
                 conditional=b.conditional, note=b.clause[:40],
                 duration=b.duration, cooldown=b.cooldown, stacks=b.stacks)
        for b in o.gains
    ]
    notes = []
    if o.scope == "next":
        # 游戏里「下一位登场」只给紧跟着上场的那个人。这里不知道实际切人顺序，
        # 统一假设主 C 接下所有人的延奏 —— 是**上限**，不是稳定值。
        notes.append(f"{character} 的延奏是「给下一位」，此处假设主 C 接下它（上限）")
    return out, notes


def team_gain(members: list[Member], main_index: int = 0
              ) -> tuple[list[E.Effect], list[str]]:
    """全队给主 C 的加成（不含主 C 自己给的）。"""
    effects: list[E.Effect] = []
    notes: list[str] = []
    for i, m in enumerate(members):
        if i == main_index:
            continue
        got, why = buffs_from(m.character)
        effects.extend(got)
        notes.extend(why)
    return effects, notes


def compute_team(members: list[Member], main_index: int = 0, *,
                 motion: float = 100.0, damage_type: str | None = None,
                 enemy: D.Enemy | None = None) -> TeamResult | None:
    """
    算主 C 在队友加成下的伤害，以及每个队友的边际贡献。

    `damage_type` 不传时，限定某类技能的加成一律不计 ——
    和单人计算同一套规则，否则组队和单人的数没法对照。
    """
    if not members:
        return None
    main = members[main_index]
    build = main.build()

    groups = []
    for i, m in enumerate(members):
        if i == main_index:
            continue
        got, _ = buffs_from(m.character)
        if got:
            groups.append((m.character, got))

    all_effects, notes = team_gain(members, main_index)

    full = D.compute(build, motion=motion, damage_type=damage_type,
                     enemy=enemy, extra_effects=all_effects)
    solo = D.compute(build, motion=motion, damage_type=damage_type, enemy=enemy)
    if full is None or solo is None:
        return None

    result = TeamResult(main=main.character, damage=full.total, solo=solo.total,
                        effects=len(all_effects), notes=notes)

    # 留一法：去掉他之后掉多少（用未取整的 raw 计算，避免 0.1 舍入放大误差）
    for name, _ in groups:
        rest = [e for n, g in groups if n != name for e in g]
        without = D.compute(build, motion=motion, damage_type=damage_type,
                            enemy=enemy, extra_effects=rest)
        if without is None or not without.raw:
            continue
        result.contributions.append((name, full.raw / without.raw - 1.0))

    result.contributions.sort(key=lambda x: -x[1])
    return result


def render(result: TeamResult) -> str:
    """终端展示：主 C 伤害 + 每人贡献。"""
    lines = [
        f"═══ {result.main} 队伍收益 ═══",
        f"  单人        {result.solo:,.1f}",
        f"  组队        {result.damage:,.1f}   (+{result.gain * 100:.1f}%)",
        f"  队友加成    {result.effects} 条",
    ]
    if result.contributions:
        lines.append("")
        lines.append(f"  {'角色':<12}{'边际贡献':>10}")
        for name, gain in result.contributions:
            lines.append(f"  {name:<12}{gain * 100:>9.1f}%")
    if result.notes:
        lines.append("")
        for n in result.notes:
            lines.append(f"  · {n}")
    return "\n".join(lines)
