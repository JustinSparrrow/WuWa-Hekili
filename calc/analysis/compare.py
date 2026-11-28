"""
配装对比：算出哪套更好、好多少。

calc 的产出不是数字，是**决策**
--------------------------------
"琳奈带停驻之烟面板 1078" 这句话没用。有用的是
"停驻之烟比鸣动之风高 23%"。所以这个模块的输出是差值，不是绝对值。

为什么主指标是「裸伤指数」而不是面板攻击
----------------------------------------
面板攻击高 ≠ 伤害高。武器副属性可能是暴击/暴伤，白值就低。
举例：白值 675 无副属性 vs 白值 500 + 暴击 24.3%，后者面板攻击低，
但期望伤害更高。**拿攻击排序会把结论排反**。

所以排序依据是 `攻击 × 暴击期望`，也就是"同倍率、同敌人前提下的相对伤害"。
叫「裸伤指数」而不是「伤害」是因为它不含增伤区、防御区、抗性区 ——
那些要等声骸和敌人参数进来。**名字必须诚实，不然以后自己会被骗。**

百分比怎么显示
--------------
分两种刻度，混了就会误导：

- **点值 / 倍率**（攻击、期望倍率、裸伤指数）→ 显示相对变化 `+23.4%`
- **本身就是百分比的属性**（暴击率、暴伤、充能）→ 显示绝对变化 `+24.3pp`

暴击率 5% → 10%，说 `+100%` 数学上没错，但读的人会以为是伤害翻倍。
实际情况是"多了 5 个百分点"，所以必须给 `+5.0pp`。
"""

from __future__ import annotations

from dataclasses import dataclass

from calc.core.build import Build, resolve
from calc.core.panel import compute_panel

# 指标定义：(字段, 显示名, 刻度)
#   point = 点值（攻击类），percent_point = 百分点（暴击/充能类），multiple = 倍率
METRICS: tuple[tuple[str, str, str], ...] = (
    ("base_atk", "基础攻击", "point"),
    ("atk", "面板攻击", "point"),
    ("crit_rate", "暴击率", "percent_point"),
    ("crit_dmg", "暴击伤害", "percent_point"),
    ("crit_mult", "暴击期望", "multiple"),
    ("energy_regen", "共鸣效率", "percent_point"),
    ("index", "裸伤指数", "multiple"),
)

# 决策只看这一个。其余是指标是"为什么"。
DECISION_KEY = "index"


@dataclass(frozen=True)
class Evaluation:
    """一套配装算出来的所有比较维度。"""
    build: Build
    label: str
    values: dict
    ok: bool = True

    @property
    def index(self) -> float:
        return self.values.get(DECISION_KEY, 0.0)


@dataclass(frozen=True)
class Delta:
    """一个指标的 A→B 变化。"""
    key: str
    label: str
    scale: str
    a: float
    b: float

    @property
    def diff(self) -> float:
        return self.b - self.a

    @property
    def rel(self) -> float | None:
        """相对 A 的变化比例。A=0 时无意义，返回 None 而不是 inf。"""
        if not self.a:
            return None
        return (self.b - self.a) / self.a

    def text(self) -> str:
        """给人看的字符串：`+23.4%` / `-10.2%` / `+5.0pp` / `0.0%`。"""
        if self.b == self.a:
            return "0.0%"
        if self.scale == "percent_point":
            return f"{self.diff:+.1f}pp"
        r = self.rel
        if r is None:
            return f"{self.diff:+.1f}"
        return f"{r * 100:+.1f}%"

    def better(self) -> bool | None:
        """这个指标变化对玩家是好是坏。None = 看不出来 / 无变化。"""
        if self.b == self.a:
            return None
        return self.diff > 0


def evaluate(build: Build, *, damage_type: str | None = None) -> Evaluation:
    """
    算一套配装。解析失败时 ok=False，values 为空 —— 让调用方能区分输入错和算错。

    `damage_type` 是**看哪类技能的伤害**。不传时限定类的增伤一律不算
    （"没说算什么"就没法声称"共鸣技能 +22.5%"能吃到），只有通用加成进结果。
    所以对比"这套对共鸣技能流强多少"必须传它。
    """
    from calc.analysis import damage as dmg

    r = dmg.compute(build, motion=100.0, damage_type=damage_type, enemy=None)
    if r is None:
        return Evaluation(build=build, label=build.label(), values={}, ok=False)
    return Evaluation(
        build=build,
        label=build.label(),
        values={
            "base_atk": r.base_atk,
            "atk": r.atk,
            "crit_rate": r.crit_rate,
            "crit_dmg": r.crit_dmg,
            "crit_mult": round(r.crit_mult, 4),
            "energy_regen": r.energy_regen,
            # 裸伤指数：不含防御/抗性，只回答"这两套谁更能打"
            "index": r.total,
        },
    )


def compare(a: Evaluation, b: Evaluation) -> list[Delta]:
    """A 为基准，B 为候选。返回逐项变化，顺序同 METRICS。"""
    out = []
    for key, label, scale in METRICS:
        if key not in a.values or key not in b.values:
            continue
        out.append(Delta(key=key, label=label, scale=scale,
                         a=a.values[key], b=b.values[key]))
    return out


def headline(deltas: list[Delta]) -> str:
    """一句话结论。只报决策指标，不罗列 —— 结论要能直接念出来。"""
    for d in deltas:
        if d.key == DECISION_KEY:
            r = d.rel
            if r is None:
                return "无法比较（基准为 0）"
            if abs(r) < 0.0005:
                return "两套基本等价（差异 <0.05%）"
            verb = "强" if r > 0 else "弱"
            return f"{verb} {abs(r) * 100:.1f}%"
    return "缺数据"


def rank(builds: list[Build], *, damage_type: str | None = None) -> list[Evaluation]:
    """
    按裸伤指数从高到低排。

    排序只看 index，不看攻击 —— 理由见模块开头。攻击高的那套经常排在后面，
    这是**正常的**，不是 bug。
    """
    evals = [evaluate(b, damage_type=damage_type) for b in builds]
    good = [e for e in evals if e.ok]
    bad = [e for e in evals if not e.ok]
    good.sort(key=lambda e: e.index, reverse=True)
    return good + bad

