"""
拐力：一个角色能给**别人**多少加成。

和第 6 项（自己打多少）的区别
----------------------------
自己算伤害时，`scope=self` 的才算；
算拐力时，正好相反 —— 只有 `scope != self` 的才有意义。

这两件事在数据上是同一批文本，但读法完全相反。混在一起算，
最常见的错误是把延奏的「给下一位 +38%」算进散华自己的伤害里，
凭空多 38%，而且看起来毫无异常。

「给谁」这层语义从哪来
----------------------
- **延奏**：游戏文案自己写了（「下一位登场角色…」「队伍中的角色…」），
  `buff_parse.detect_scope` 按词判，41/61 条能判出来
- **武器特效**：几乎都是 `self`（自己装备自己吃），少数「为其他角色」的
- **套装**：4/5 件套多半是 `self`

所以拐力这块的实际来源就是延奏 —— 这也符合游戏设计：
辅助角色就是靠延奏把增益交接给主 C。

排序怎么定
----------
不造一个"拐力指数"出来骗人。增益是**分乘区**的：给 38% 加深和给 38% 攻击，
对主 C 的价值取决于主 C 现在缺什么。所以这里只按「加深总量」粗排 ——
加深是独立乘区，不会和主 C 已有加成稀释，最接近"白给"。
要精确评估得等组队计算（第 8 项）把主 C 的面板带进来。
"""

from __future__ import annotations

from dataclasses import dataclass

from modules.calc.sources import buff_parse as bp
from modules.calc.sources import effects as E
from modules.calc.sources import outro as O


@dataclass(frozen=True)
class SupportProfile:
    """一个角色的拐力档案。"""
    character: str
    title: str = ""                      # 延奏技能名
    scope: str = "self"
    gains: tuple[E.Effect, ...] = ()

    @property
    def is_support(self) -> bool:
        """能给别人的才算拐。"""
        return self.scope != "self" and bool(self.gains)

    # ------------------------------------------------------------------
    # 通用 / 特化必须分开算
    # ------------------------------------------------------------------
    # 「全伤害加深25%」和「光噪效应伤害加深100%」在数据结构里长得很像，
    # 但价值差得远：前者给谁都能吃，后者只对打光噪效应的队伍有用。
    # 混在一起排序会让菲比、夏空这类效应拐排到最前面 —— 而她们对
    # 冷凝主 C 的加成是 0。
    @property
    def generic_gains(self) -> tuple[E.Effect, ...]:
        """不限伤害类型的 —— 真能加给任何人。"""
        return tuple(g for g in self.gains if not g.damage_type)

    @property
    def typed_gains(self) -> tuple[E.Effect, ...]:
        """限定了伤害类型/效应的 —— 只对特定流派有用。"""
        return tuple(g for g in self.gains if g.damage_type)

    def _sum(self, gains, zone: str) -> float:
        """
        按乘区求和。**直接复用 `effects.zone_sums`**，不在这里再写一遍 ——
        它已经处理了「提升至 X% 是覆盖不是叠加」，自己写一份必然漏掉。
        """
        return E.zone_sums(list(gains)).get(zone, 0.0)

    def deepen_total(self) -> float:
        """**通用**加深总量。独立乘区，不和主 C 已有的增伤稀释，最适合粗排。"""
        return self._sum(self.generic_gains, "deepenDmg")

    def bonus_total(self) -> float:
        """**通用**增伤总量。会比实际价值高 —— 主 C 已有的增伤越少，这个越值钱。"""
        return self._sum(self.generic_gains, "bonusDmg")

    def summary(self) -> dict[str, float]:
        """
        按乘区合并，只合条件一致的。**「提升至」默认不触发**（取基础值）。

        口径必须和 `deepen_total()` 一致 —— 那个走 `effects.zone_sums()`，
        同样是"没升级时算基础值"。以前这里取 `max(base, upgraded)`，
        于是**同一个角色、同一份 gains**，排序按 20% 算、展示写 40%，
        看的人会以为排序排错了。虚高的方向更危险：偏低会被"怎么这么弱"发现。

        想看升满后的值，读 `gains` 里 `variant == "upgraded"` 的原始条目。
        """
        out: dict[str, float] = {}
        alt: dict[str, float] = {}
        for g in self.gains:
            bucket = alt if g.variant == "upgraded" else out
            bucket[g.label] = bucket.get(g.label, 0.0) + g.value
        for k, v in alt.items():
            if not out.get(k):                # 只有完全没有基础值时，才用升级值
                out[k] = v
        return out

    def target_text(self) -> str:
        return bp.SCOPE_CN.get(self.scope, self.scope)


def profile(character: str) -> SupportProfile:
    """
    一个角色的拐力。目前只读延奏 —— 武器/套装的 `team` 类效果
    在配装不确定时没有稳定答案，等组队计算再一起处理。
    """
    for o in O.load_all():
        if o.character != character:
            continue
        gains = tuple(
            E.Effect(zone=b.zone, value=b.value, source=f"延奏·{o.title}",
                     damage_type=b.damage_type, element=b.element,
                     scope=b.scope, variant=b.variant,
                     conditional=b.conditional, note=b.clause[:40],
                     duration=b.duration, cooldown=b.cooldown, stacks=b.stacks)
            for b in o.gains
        )
        return SupportProfile(character=character, title=o.title,
                              scope=o.scope, gains=gains)
    return SupportProfile(character=character)


def all_profiles(*, generic_only: bool = True) -> list[SupportProfile]:
    """
    全角色的拐力档案，只留能给别人加成的。

    `generic_only=True`（默认）只算通用加成 —— 因为榜单的语义是
    "谁适合当拐"，答案应该对多数主 C 成立。效应拐（菲比的光噪、夏空的风蚀）
    只在对应流派里有用，把它们排上去会误导人选人。
    """
    out = [p for p in (profile(o.character) for o in O.load_all()) if p.is_support]
    if generic_only:
        out = [p for p in out if p.generic_gains]
    out.sort(key=lambda p: (-p.deepen_total(), -p.bonus_total(), p.character))
    return out


def team_gain_for(dps_element: str, candidates: list[str] | None = None,
                  *, damage_type: str | None = None) -> list[tuple[str, float, str]]:
    """
    给定主 C 的属性和打法，哪些角色能给他加成、加多少。

    返回 `(角色, 合计加成%, 说明)`，按加成降序。

    `damage_type` 是主 C 主要打什么（如「共鸣技能伤害」）。**不传时，限定类
    的加成一律不算** —— 效应拐、协同攻击拐、声骸技能拐都只对特定打法有效，
    默认不该出现在"通用推荐"里。

    「合计」是把不同乘区的百分比直接相加，**只用于排序**。跨乘区相加在数学上
    不成立（增伤和加深不能拼成一个数），具体数值看 `summary()`。
    """
    cands = candidates or [p.character for p in all_profiles(generic_only=False)]
    out: list[tuple[str, float, str]] = []
    for name in cands:
        p = profile(name)
        if not p.is_support:
            continue
        # 过滤交给 zone_sums 的匹配逻辑：element 和 damage_type 都对上才算
        zones = E.zone_sums(list(p.gains), damage_type=damage_type, element=dps_element)
        total = sum(zones.values())
        if total <= 0:
            continue
        detail = " / ".join(f"{E.ZONE_CN.get(z, z)} {v:g}%"
                            for z, v in zones.items() if v)
        out.append((name, total, detail))
    out.sort(key=lambda x: -x[1])
    return out
