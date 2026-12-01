"""
共鸣链：1~6 阶的强化，按玩家实际解锁到第几阶生效。

数据形态和声骸套装**完全一样**
------------------------------
    desc   散华攻击生命低于{0}的目标时，造成的伤害提升{1}。
    params ["70%", "35%"]        ← 一维数组，不是武器那种 [占位符][精炼档]

所以走同一条路：`dao.render_flat` 渲染 → `inline_buffs` 解析。
不要再写第三套解析器 —— 这三处（武器/套装/共鸣链）的文本规则是同一套，
分开写必然漂移：改了一处的「提升至是覆盖」逻辑，另两处忘记改。

为什么必须按阶数过滤
--------------------
共鸣链是**逐阶解锁**的，1 阶玩家吃不到 6 阶效果。
不过滤的话所有人都是"满链"，配装对比全部虚高 —— 而且虚高得一致，
所以看起来"排序还是对的"，更难发现。

作用域
------
6 阶常给队伍加成（散华：引爆后队伍攻击提升 10%，可叠 2 层），
用 `buff_parse.detect_scope` 从文本判，别手工写死。
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from modules.calc.sources import buff_parse as bp
from modules.storage import dao


@dataclass(frozen=True)
class ChainEffect:
    """一阶共鸣链。"""
    level: int
    name: str
    text: str
    buffs: tuple[bp.Buff, ...] = ()

    @property
    def gains(self) -> tuple[bp.Buff, ...]:
        return tuple(b for b in self.buffs if b.is_multiplier and b.value is not None)

    def label(self) -> str:
        if not self.gains:
            return "—"
        return " / ".join(f"{b.label()} {b.value:g}%" for b in self.gains)


@lru_cache(maxsize=128)
def load(character: str) -> tuple[ChainEffect, ...]:
    """
    该角色 1~6 阶的共鸣链（不管玩家解锁到几阶，全给出来）。

    按角色缓存 —— 一次配装对比会调几十次 `effects.collect`。
    """
    out = []
    for ch in dao.list_chains(character):
        text = dao.render_flat(ch.desc, list(ch.params or ()))
        out.append(ChainEffect(
            level=ch.level,
            name=ch.name or f"{ch.level}阶",
            text=text,
            buffs=tuple(bp.inline_buffs(text, extra_moves=True)),
        ))
    return tuple(out)


def active(character: str, level: int) -> list[bp.Buff]:
    """
    解锁到第 `level` 阶时，实际生效的 buff。

    `level=0` 表示没点共鸣链，返回空 —— 这是合法输入，不是"忘了填"。
    """
    if level <= 0:
        return []
    out: list[bp.Buff] = []
    for c in load(character):
        if c.level <= level:
            out.extend(c.buffs)
    return out


def describe(character: str, level: int) -> list[str]:
    """终端展示用：每阶一行「阶数 名字 → 效果」。"""
    lines = []
    for c in load(character):
        mark = "" if c.level <= level else "  (未解锁)"
        lines.append(f"  {c.level}阶 {c.name:<8}{c.label()}{mark}")
    return lines
