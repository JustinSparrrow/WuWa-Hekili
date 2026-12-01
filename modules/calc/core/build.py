"""
一套配装（Build）：角色 + 武器 + 声骸 + 共鸣链。

为什么要有这个类，而不是到处传 weapon
--------------------------------------
calc 的目的不是"查一个数"，是**比出哪套更好**。而"更好"永远是对两套
**完整配装**说的。

要是写成 `compare(weapon_a, weapon_b)`，等声骸接进来，
函数签名、页面参数、CLI 参数、存的 URL 全要改一遍 —— 那才是真的返工。
所以先把槽位摆好，**空着的槽位比改不动的签名便宜**。

现在哪些槽是真的：
- `character` / `weapon` / `refine`   ✅ 有数据、进计算
- `echo`（`EchoPlan`）                 ✅ 有数据、进计算
- `chain`                              ⚠️ 有数据，条件过滤还没接

空着和"算 0"必须能区分
----------------------
`weapon=None` 表示没武器（不是"忘了填"），`echo=None` 表示不配声骸。
这两种在对比里都是合法输入 —— "裸装 vs 满配"正是最常用的一组对比。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from modules.storage import dao

if TYPE_CHECKING:
    # 只在类型标注里用到 —— 运行时不 import，否则 core 会反向依赖 sources
    # （build 要声骸的 EchoPlan，但声骸属于"数据来源"层）。
    # 实际用到的只有 `self.echo.slots` / `set_counts()` 这些方法，鸭子类型够了。
    from modules.calc.sources.echo import EchoPlan


@dataclass(frozen=True)
class Build:
    """一套配装。不可变 —— 对比时两套并排放，任何一方被就地改都会算错。"""

    character: str
    weapon: str | None = None
    echo: EchoPlan | None = None
    # 共鸣链层数（0~6）与武器精炼阶（1~5）
    chain: int = 0
    refine: int = 1

    def label(self) -> str:
        """人能读的短名，用在对比表和页面上。"""
        parts = [self.weapon or "无武器"]
        if self.echo and self.echo.slots:
            counts = self.echo.set_counts()
            if counts:
                main = max(counts.items(), key=lambda kv: kv[1])
                parts.append(f"{main[0]}×{main[1]}")
            else:
                parts.append(f"声骸×{len(self.echo.slots)}")
        if self.chain:
            parts.append(f"{self.chain}链")
        if self.refine > 1:
            parts.append(f"精{self.refine}")
        return " + ".join(parts)

    def is_available(self) -> bool:
        """角色和武器都在库里才算能算。声骸不参与判定（没有也能算）。"""
        ch = dao.get_character(self.character)
        if ch is None:
            return False
        return self.weapon is None or any(
            w.name_cn == self.weapon
            for w in dao.list_weapons(min_rarity=1, weapon_type=ch.weapon_type))


def resolve(build: Build) -> tuple[dao.CharacterMeta, dao.Weapon | None, list] | None:
    """
    把名字解析成 dao 对象。算一次缓存不下来，但一次对比也就解析三四次，不值得加缓存。
    解析失败返回 None —— 不抛异常，因为"名字写错"是会频繁发生的输入问题，
    调用方需要能区分"输入错"和"算错了"。
    """
    ch = dao.get_character(build.character)
    if ch is None:
        return None
    weapon = None
    if build.weapon:
        for w in dao.list_weapons(min_rarity=1, weapon_type=ch.weapon_type):
            if w.name_cn == build.weapon:
                weapon = w
                break
        if weapon is None:
            return None
    return ch, weapon, dao.list_traits(build.character)


def builds_for_weapons(character: str) -> list[Build]:
    """该角色武器类型下的所有配装。对比页和 CLI 的默认候选集。"""
    ch = dao.get_character(character)
    if ch is None:
        return []
    return [Build(character=character, weapon=w.name_cn)
            for w in dao.list_weapons(min_rarity=1, weapon_type=ch.weapon_type)]
