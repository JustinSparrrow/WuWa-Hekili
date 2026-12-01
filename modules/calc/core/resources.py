"""
角色资源：按轴模拟「每层 +X%」这类资源的余额。

为什么要有这一层
----------------
配表里只有「这条加成每层 +7%」，没有「层数从哪来、上限多少、什么时候清」。
参考实现（社群工具）的做法是把每档枚举成一条数据让人手选 —— 它能算，但要人先知道选几层。
我们要的是**按轴自动推**：走一遍剧本，每一步涨多少、剩多少、够不够放下一招。

三类资源，性质不同
------------------
| 类 | 例子 | 谁攒 | scope |
|---|---|---|---|
| 角色资源 | 黯核、共鸣率 | 自己打出来 | `self` |
| 队伍资源 | 余火（全队放声骸都涨） | 全队动作 | `team` |
| 敌人资源 | 心识锁定、偏谐值 | 全队打出来 | `team`（挂敌人身上） |

`self` 只认该角色自己的动作，`team` 认全队任何人的动作。

只记账，不算伤害（第一步）
--------------------------
伤害依赖余额，余额依赖前面所有步骤。所以**先跑一遍纯记账**，
确认「第几步见底」这类信息对得上，再把 `affects` 接进 `compute`。
两件事一起上，数字变了分不清是记账错还是乘区错。

时间缺失怎么处理
----------------
轴只有"按了什么"，没有"过了多久"。所以：
- 持续时间类（「15 秒内」）默认**不衰减**，真要衰减用 `decay.per_step`
- 冷却类（「每 25 秒 1 次」）按每步 1 次算
- **所有近似都进 `warnings`**，不静默

收支不足：报警，不夹到 0
------------------------
夹到 0 会让轴"看起来能打"，而且伤害还照算 —— 这是最坏的一种错。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from functools import lru_cache

from modules.storage.connection import data_dir

CONFIG = os.path.join(str(data_dir()), "combat", "resources.json")


@dataclass
class Affects:
    """一层资源给哪个乘区、多少。`ladder` 用于分段（前 N 层一个价、之后另一个价）。"""

    zone: str
    per_stack: float = 0.0
    #: [(层数上限, 每层值)]，按顺序累加。清宵「前 7 层每层 7%、8~15 层每层 2%」
    ladder: list[tuple[int, float]] = field(default_factory=list)
    damage_type: str | None = None
    #: 多标签（`["重击", "声骸技能"]`）。嘉贝莉娜的「强化攻击」不是独立类型，
    #: 是 5 个技能各自吃原本的标签 —— 一个字符串装不下。
    damage_types: tuple[str, ...] = ()
    element: str | None = None

    @property
    def tags(self) -> tuple[str, ...]:
        if self.damage_types:
            return self.damage_types
        return (self.damage_type,) if self.damage_type else ()

    def value_at(self, stacks: float) -> float:
        """
        N 层时的总加成。

        阶梯是**分段累加**：7 层 ×7% + 3 层 ×2% = 55%（不是 10 ×2%）。
        """
        if not self.ladder:
            return self.per_stack * stacks
        total = 0.0
        left = stacks
        for upto, per in self.ladder:
            take = min(left, upto)
            if take <= 0:
                break
            total += take * per
            left -= take
        return total


@dataclass
class ResourceDef:
    character: str
    name: str
    max: float
    init: float = 0.0
    scope: str = "self"          # self | team
    gain: dict[str, float] = field(default_factory=dict)
    #: `None` 表示"消耗全部"
    spend: dict[str, float | None] = field(default_factory=dict)
    affects: list[Affects] = field(default_factory=list)
    decay_per_step: float = 0.0
    notes: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.character}·{self.name}"


@dataclass
class StepBalance:
    """轴上一步之后的余额快照。"""

    index: int
    character: str
    action: str
    deltas: dict[str, float] = field(default_factory=dict)
    balances: dict[str, float] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _parse_affects(raw: list) -> list[Affects]:
    out = []
    for item in raw or []:
        ladder = [(int(upto), float(per)) for upto, per in (item.get("ladder") or [])]
        out.append(Affects(
            zone=item.get("zone", "bonusDmg"),
            per_stack=float(item.get("per_stack") or 0.0),
            ladder=ladder,
            damage_type=item.get("damage_type"),
            damage_types=tuple(item.get("damage_types") or ()),
            element=item.get("element"),
        ))
    return out


@lru_cache(maxsize=2)
def load(path: str | None = None) -> tuple[ResourceDef, ...]:
    """读 `resources.json`。下划线开头的键是说明，不当角色。"""
    p = path or CONFIG
    if not os.path.exists(p):
        return ()
    try:
        with open(p, encoding="utf-8") as f:
            raw = json.load(f)
    except (json.JSONDecodeError, OSError):
        return ()

    out: list[ResourceDef] = []
    for character, block in raw.items():
        if character.startswith("_") or not isinstance(block, dict):
            continue
        for name, spec in block.items():
            if name.startswith("_") or not isinstance(spec, dict):
                continue
            gain = {g["action"]: float(g.get("amount", 1))
                    for g in (spec.get("gain") or []) if g.get("action")}
            # `amount: "all"` = 消耗当前全部（达妮娅的黯核）
            spend: dict[str, float | None] = {}
            for s in spec.get("spend") or []:
                if not s.get("action"):
                    continue
                amt = s.get("amount", 1)
                spend[s["action"]] = None if amt == "all" else float(amt)
            notes = list(spec.get("_note") or [])
            out.append(ResourceDef(
                character=character,
                name=name,
                max=float(spec.get("max", 0) or 0),
                init=float(spec.get("init", 0) or 0),
                scope=spec.get("scope", "self"),
                gain=gain,
                spend=spend,
                affects=_parse_affects(spec.get("affects")),
                decay_per_step=float((spec.get("decay") or {}).get("per_step", 0) or 0),
                notes=notes,
            ))
    return tuple(out)


def _lookup(table: dict, action: str) -> tuple[bool, object]:
    """
    动作名 → (是否命中, 增量)。先精确、再前缀。

    前缀是必要的：规则里写「重击·爱弥斯·二段蓄力」，而库里的动作名是
    「重击·爱弥斯·二段蓄力伤害」—— 差一个「伤害」后缀就匹配不上了。
    但**只做前缀、不做包含**：`变奏` 能前缀命中 `变奏技能伤害`，
    而 `爱弥斯` 不该命中 `普攻·爱弥斯第一段伤害`（那是别人的事）。

    **必须返回"是否命中"**：`spend` 的值可以是 `None`（消耗全部），
    如果只返回值，`None` 就同时表示"没匹配"和"消耗全部"——两者的后果差得很远。
    """
    if action in table:
        return True, table[action]
    for key, amount in table.items():
        if action.startswith(key):
            return True, amount
    return False, None


def _match(table: dict[str, float], action: str) -> float | None:
    """只要值的版本（`gain` 用，不存在 None 值的歧义）。"""
    hit, value = _lookup(table, action)
    return float(value) if hit and value is not None else None


def simulate(steps: list[tuple[str, str]],
             defs: tuple[ResourceDef, ...] | None = None) -> list[StepBalance]:
    """
    纯记账：按顺序走一遍轴，返回每一步之后的余额。

    `steps` 是 `[(角色, 动作名)]`，直接来自账本的行。
    """
    defs = defs if defs is not None else load()
    if not defs:
        return []

    # **只启用队伍里真有的角色**。
    # `scope: team` 说的是"全队动作都算"，不是"不管在不在队里都算"——
    # 不筛的话，嘉贝莉娜（队伍资源）和达妮娅（init=2）会在爱琳莫的轴上
    # 凭空记账，看起来像她们在队里。
    on_field = {c for c, _ in steps}
    defs = tuple(d for d in defs if d.character in on_field)
    if not defs:
        return []

    # 括号里的资源和它的当前值
    state: dict[str, float] = {d.key: d.init for d in defs}
    out: list[StepBalance] = []

    for i, (character, action) in enumerate(steps):
        row = StepBalance(index=i, character=character, action=action)

        for d in defs:
            # self 只认自己做，team 认所有人
            if d.scope == "self" and d.character != character:
                continue

            gain = _match(d.gain, action) or 0.0
            balance = state[d.key]

            spent, raw_spend = _lookup(d.spend, action)
            if spent:
                # `None` = 消耗全部（达妮娅的黯核），此时花的就是当前余额
                amount = balance if raw_spend is None else float(raw_spend)
                if raw_spend is not None and balance < amount:
                    # **不夹到 0**：夹了会让轴看起来能打
                    row.warnings.append(
                        f"{d.key} 需要 {amount:g}，当前 {balance:g}（{action}）")
                balance -= amount
            else:
                amount = 0.0
            # 溢出**不报警**：攒满是正常行为（同步率 30 + 200 就是该截到 200）。
            # 报成警告会让真正的"放不出来"淹没在噪音里。只记实际增量。
            actual_gain = gain
            if gain:
                before = balance
                balance = min(d.max, balance + gain) if d.max else balance + gain
                actual_gain = balance - before
            if spent or gain:
                row.deltas[d.key] = actual_gain - amount

            if d.decay_per_step:
                before = balance
                balance = max(0.0, balance - d.decay_per_step)
                if balance != before:
                    row.deltas[d.key] = row.deltas.get(d.key, 0.0) - (before - balance)

            state[d.key] = balance

        # 快照：记"这一步有变化"的和"当前非零"的，免得输出几百行 0。
        # 衰减到 0 也要记 —— 否则看不到"它是在这一步没的"。
        row.balances = {k: round(v, 4) for k, v in state.items()
                        if v or k in row.deltas}
        out.append(row)

    return out


def effects_at(row: StepBalance, defs: tuple[ResourceDef, ...] | None = None):
    """
    这一行余额能给出哪些加成。返回 `[(zone, value, damage_type, element, source)]`。

    **还没接进 compute** —— 按设计稿，先确认账记得对，再接伤害。
    """
    defs = defs if defs is not None else load()
    out = []
    for d in defs:
        stacks = row.balances.get(d.key, 0.0)
        if not stacks:
            continue
        for a in d.affects:
            value = a.value_at(stacks)
            if value:
                out.append((a.zone, value, a.tags, a.element,
                            f"资源·{d.name} {stacks:g}"))
    return out


def report(rows: list[StepBalance]) -> str:
    """给人看的余额流。只打有变化或有警告的行。"""
    lines = []
    for r in rows:
        if not r.deltas and not r.warnings:
            continue
        delta = "  ".join(f"{k.split('·')[-1]}{v:+g}" for k, v in r.deltas.items())
        bal = "  ".join(f"{k.split('·')[-1]}={v:g}" for k, v in r.balances.items())
        lines.append(f"[{r.index:>3}] {r.character}·{r.action[:26]:<28} {delta:<18} → {bal}")
        for w in r.warnings:
            lines.append(f"      ⚠ {w}")
    return "\n".join(lines) if lines else "（没有任何资源变化）"
