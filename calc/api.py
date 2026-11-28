"""
calc 对外的门面。

**外壳只应该 import 这个文件**，不直接碰 `calc.core` / `sources` / `analysis` / `render`。
内部四层怎么挪、函数放哪个文件，外面不用跟着改。

这里只做两件事：
    · 转发：把要暴露的东西 re-export 出来
    · 轻量组装：把"选角色 → 选武器 → 算面板 → 算伤害"这类连续动作包一个函数，
      免得每个调用方都抄一遍五行的初始化

**不写计算逻辑**。任何公式都在下面的层里，这里只是接线。
"""

from __future__ import annotations

# ---- 转发：算一次要用的核心对象 ----------------------------------------
from calc.core.build import Build, builds_for_weapons, resolve   # noqa: F401
from calc.core.panel import compute_panel                        # noqa: F401
from calc.analysis.damage import Enemy, compute as compute_damage  # noqa: F401
from calc.analysis.compare import compare, rank                   # noqa: F401
from calc.sources.echo import auto_plan, standard_plan            # noqa: F401
from calc.sources.buff_parse import DAMAGE_TYPES                  # noqa: F401
from calc.render.report import write_character                    # noqa: F401


# ---------------------------------------------------------------- 选项列表

def list_characters() -> list:
    """全部角色（按中文名排序）。"""
    from storage import dao
    return dao.list_characters()


def list_weapons(character: str) -> list:
    """该角色能用的武器（按白值降序）。只列同武器类型，排除外观投影。"""
    from storage import dao
    ch = dao.get_character(character)
    if ch is None:
        return []
    rows = dao.list_weapons(min_rarity=1, weapon_type=ch.weapon_type)
    return sorted(rows, key=lambda w: (w.rarity or 0, w.max_atk or 0), reverse=True)


def list_echo_sets() -> list[str]:
    """全部声骸套装名。"""
    from storage import dao
    try:
        return [s.name_cn for s in dao.list_echo_sets()]
    except Exception:                              # noqa: BLE001
        return []


def damage_types() -> tuple[str, ...]:
    """伤害类型下拉里能选的值（"普攻"…"延奏技能"）。"""
    return tuple(f"{t}伤害" for t in DAMAGE_TYPES)


# ---------------------------------------------------------------- 组合动作

def summarize(character: str, weapon: str | None = None, *,
              echo_set: str | None = None, focus: str | None = None,
              motion: float = 100.0, chain: int = 0) -> dict:
    """
    算出页面要显示的那几个数。

    返回 `{ok, atk, base_atk, crit_rate, crit_dmg, crit_mult, total, focus, reason}`。
    失败时 `ok=False` 并带 `reason` —— 调用方要能区分"算出来是 0"和"根本没算成"。
    """
    from storage import dao

    ch = dao.get_character(character)
    if ch is None:
        return {"ok": False, "reason": f"库里没有「{character}」"}

    if weapon is None:
        cands = list_weapons(character)
        if not cands:
            return {"ok": False, "reason": "没有可用武器"}
        weapon = cands[0].name_cn

    plan = auto_plan(echo_set, ch.element) if echo_set else None
    build = Build(character=character, weapon=weapon, echo=plan, chain=chain)

    if resolve(build) is None:
        return {"ok": False, "reason": f"「{weapon}」不在 {character} 的可用武器里"}

    r = compute_damage(build, motion=motion, damage_type=focus, enemy=Enemy())
    if r is None:
        return {"ok": False, "reason": "计算失败"}

    return {
        "ok": True,
        "atk": r.atk,
        "base_atk": r.base_atk,
        "crit_rate": r.crit_rate,
        "crit_dmg": r.crit_dmg,
        "crit_mult": r.crit_mult,
        "total": r.total,
        "focus": r.damage_type,
        "element": r.element,
    }


def make_page(character: str, weapon: str | None = None) -> str | None:
    """生成角色拉表页（HTML），返回文件路径。失败返回 None。"""
    try:
        return write_character(character, weapon)
    except Exception:                              # noqa: BLE001
        import traceback
        traceback.print_exc()
        return None
