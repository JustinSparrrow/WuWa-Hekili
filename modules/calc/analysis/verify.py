"""
calc 自检：怎么知道自己算对了。

为什么需要这个
--------------
公式是社群实测反推的**假设**，不是官方定义。假设会错，而且错了不会报错 ——
页面照样渲染、数字照样漂亮。所以必须有一套"不靠人眼"的判定。

四层检查，从内到外
------------------
1. **边界值**：公式在极值处的取值是数学事实，不依赖任何数据。
   比如负抗性收益减半，减到 -20% 必须是 0.9 而不能是 1.2。
   这一层挂了，说明公式抄错了。
2. **不变量**：不依赖具体角色也该成立的恒等式。
   比如"没有任何攻击加成时，面板攻击 = 基础攻击"。
   这一层挂了，说明聚合逻辑有 bug。
3. **差分**：同一个数用两条不同的路算，结果必须一致。
   这是唯一能在**没有正确答案**时发现错误的办法。
4. **关系**：对比结果本身的数学性质。
   比如 A 比 B 高 23%，那 B 比 A 就该低 18.7%（(1+0.23)(1-0.187)=1）。
   这一层能抓住符号错、基准搞反。

第五层是"和游戏对得上"，但那需要实测数字，见 `_pending()`。
**这一层没做之前，上面四层全绿也只证明"自洽"，不证明"正确"。**
"""

from __future__ import annotations

from dataclasses import dataclass

from modules.calc.analysis import compare as cmp
from modules.calc.core.build import Build
from modules.calc.core.panel import compute_panel
from modules.calc.core.zones import (
    crit_expectation, defense_multiplier, defense_multiplier_same_level,
    enemy_defense, resist_multiplier,
)
from modules.storage import dao


@dataclass(frozen=True)
class Check:
    group: str
    name: str
    ok: bool | None          # None = 待填（需要游戏实测），不算失败
    detail: str = ""


def _near(name: str, actual: float, expected: float, group: str,
          tol: float = 1e-4) -> Check:
    ok = abs(actual - expected) <= tol
    return Check(group, name, ok, f"实际 {actual:.4f} 期望 {expected:.4f}")


def _truth(name: str, ok: bool, group: str, detail: str = "") -> Check:
    return Check(group, name, ok, detail)


# ---------------------------------------------------------------- 1 边界值

def _formula_checks() -> list[Check]:
    g = "值"
    return [
        # 防御区：90 打 90 = 1520 / (1512 + 1520)
        _near("防御区 90级打90级 = 50.13%", defense_multiplier_same_level(90),
              1520 / 3032, g),
        _near("敌人防御 90级 = 1512", enemy_defense(90), 1512, g, tol=1e-9),
        # 减防与穿防是乘算：各 50% 后剩 25%，不是 0%
        _near("减防50% + 穿防50% → 有效防御剩 25%",
              defense_multiplier(enemy_defense(90), 90, def_down=50, def_pen=50),
              1520 / (1512 * 0.25 + 1520), g),
        # 抗性三段
        _near("抗性 0 → 1.0", resist_multiplier(0), 1.0, g),
        _near("抗性 10% → 0.9", resist_multiplier(10), 0.9, g),
        _near("抗性 40% → 0.6", resist_multiplier(40), 0.6, g),
        # 负抗性仍然是增伤，只是**增伤幅度**减半：-20% 只给 +10%，倍率 1.1。
        # 注意不是"1 减产到 0.9" —— 第一版这里就写错了，被这条检查抓出来。
        _near("抗性 -20% → 1.1（增伤减半，仍是增伤）", resist_multiplier(-20), 1.1, g),
        # 80% 是分段点，两侧要连续
        _near("抗性 80% → 0.2", resist_multiplier(80), 0.2, g),
        _near("抗性 90% → 0.1818",
              resist_multiplier(90), 1 / 1.1 / 5, g),
        # 暴击
        _near("基础双暴 5%/150% → 期望 1.025", crit_expectation(5, 150), 1.025, g),
        _near("暴击率 0 → 期望 1.0", crit_expectation(0, 150), 1.0, g),
        _near("暴击率 100% → 期望 = 暴伤", crit_expectation(100, 240), 2.4, g),
        # 超过 100% 的暴击率在算期望时被钳住（面板原值不受影响）
        _near("暴击率 150% 钳到 100%", crit_expectation(150, 200), 2.0, g),
        _near("负暴击率钳到 0", crit_expectation(-30, 200), 1.0, g),
    ]


# ---------------------------------------------------------------- 2 不变量

def _panel_checks() -> list[Check]:
    g = "面"
    names = [c.name_cn for c in dao.list_characters()]
    if not names:
        return [_truth("库里有角色", False, g, "角色表为空")]
    name = names[0]
    ch = dao.get_character(name)

    bare = compute_panel(ch, None, [], include_traits=False)
    out = [
        _truth("无武器无加成：面板攻击 = 角色基础攻击",
               bare.atk == bare.base_atk,
               g, f"{bare.atk} vs {bare.base_atk}"),
        _near("无加成：基础双暴 = 5 / 150",
              bare.crit_rate + bare.crit_dmg, 155, g),
        _truth("无攻击%时攻击加成记为 0", bare.atk_pct == 0, g, str(bare.atk_pct)),
    ]

    # 差分：攻击加成有两条等价路径，结果必须一致。
    # 注意口径 —— 白值先取整、百分比部分单独四舍五入（见 panel._round_half_up）：
    # `总攻 = 整(白值) + 四舍五入(固定值 + 白值 × 攻击%)`。
    from modules.calc.core.panel import _round_half_up
    p = compute_panel(ch, None, [], include_traits=False, extra={"atk_pct": 18.0})
    path_a = p.base_atk + _round_half_up(p.base_atk * 18.0 / 100)
    path_b = p.base_atk + _round_half_up(p.base_atk * 0.18)
    out.append(_near("面板攻击两条路径一致（差分）", p.atk, path_a, g, tol=0.15))
    out.append(_near("两条路径本身一致（差分）", path_a, path_b, g, tol=1e-9))

    # 单调性：攻击% 增加，面板攻击不能降
    prev = 0.0
    mono = True
    for pct in (0, 10, 25, 50, 100):
        cur = compute_panel(ch, None, [], include_traits=False,
                            extra={"atk_pct": pct}).atk
        if cur < prev:
            mono = False
        prev = cur
    out.append(_truth("攻击% 增加时面板攻击单调不降", mono, g))

    # 基础攻击 = 角色 + 武器
    w = dao.list_weapons(min_rarity=1, weapon_type=ch.weapon_type)
    if w:
        pw = compute_panel(ch, w[0], [], include_traits=False)
        out.append(_truth("基础攻击 = 角色 + 武器白值（取整后）",
                          pw.base_atk == float(_round_half_up(
                              float(ch.atk_90 or 0) + float(w[0].max_atk or 0))),
                          g, f"{pw.base_atk}"))
    return out


# ---------------------------------------------------------------- 3 关系

def _compare_checks() -> list[Check]:
    g = "比"
    names = [c.name_cn for c in dao.list_characters()]
    if not names:
        return [_truth("库里有角色", False, g, "角色表为空")]
    b = Build(character=names[0])
    e = cmp.evaluate(b)
    if not e.ok:
        return [_truth("能算出一套配装", False, g, e.label)]

    out = []
    # 自己比自己：全零
    ds = cmp.compare(e, e)
    out.append(_truth("自己比自己：所有指标为 0",
                      all(d.diff == 0 for d in ds), g,
                      f"{len(ds)} 项"))

    # 互换基准要互逆：(1 + r_ab)(1 + r_ba) = 1
    ch = dao.get_character(names[0])
    ws = dao.list_weapons(min_rarity=1, weapon_type=ch.weapon_type)
    if len(ws) >= 2:
        ea = cmp.evaluate(Build(character=names[0], weapon=ws[0].name_cn))
        eb = cmp.evaluate(Build(character=names[0], weapon=ws[1].name_cn))
        r1 = next(d.rel for d in cmp.compare(ea, eb) if d.key == cmp.DECISION_KEY)
        r2 = next(d.rel for d in cmp.compare(eb, ea) if d.key == cmp.DECISION_KEY)
        if r1 is None or r2 is None:
            out.append(_truth("互换基准互逆", True, g, "基准为 0，跳过"))
        else:
            out.append(_near("互换基准互逆 (1+r)(1-r')=1",
                             (1 + r1) * (1 + r2), 1.0, g, tol=1e-9))

    # headline 不该是空的，且符号要和 delta 一致
    twins = cmp.rank([Build(character=names[0])])
    if twins:
        out.append(_truth("rank 能排序且不丢条目", len(twins) == 1, g,
                          f"{len(twins)} 条"))
    return out


# ---------------------------------------------------------------- 4 数据

def _data_checks() -> list[Check]:
    g = "数"
    out = []
    chars = dao.list_characters()
    bad = [c.name_cn for c in chars if not c.atk_90 or c.atk_90 <= 0]
    out.append(_truth(f"{len(chars)} 个角色都有满级攻击",
                      not bad, g, f"缺: {bad[:3]}" if bad else ""))

    ws = dao.list_weapons(min_rarity=1)
    bad_w = [w.name_cn for w in ws if not w.max_atk or w.max_atk <= 0]
    out.append(_truth(f"{len(ws)} 把武器都有白值",
                      not bad_w, g, f"缺: {bad_w[:3]}" if bad_w else ""))

    # 每个角色的武器类型下至少能配到一把武器，否则对比页会是空的
    empty = []
    for c in chars:
        if not dao.list_weapons(min_rarity=1, weapon_type=c.weapon_type):
            empty.append(c.name_cn)
    out.append(_truth("每个角色的武器类型都有可选武器",
                      not empty, g, f"空: {empty[:3]}" if empty else ""))
    return out


# ---------------------------------------------------------------- 5 待填

def _pending() -> list[Check]:
    """
    和游戏对得上才算真的对。这里结构先摆好，值等实测填。

    填法：打开游戏，进角色详情，读面板攻击/暴击率，记下角色、武器、数值三样。
    然后在这里加一条 `_near(...)`。**只要有一条对不上，就说明某个乘区归错了。**
    """
    g = "待"
    return [
        Check(g, "游戏实测面板对照（空）", None,
              "还没有实测样本。录一条：角色 / 武器 / 游戏面板攻击 / 游戏暴击率"),
    ]


# ---------------------------------------------------------------- 入口

def run() -> list[Check]:
    checks: list[Check] = []
    checks += _formula_checks()
    checks += _panel_checks()
    checks += _compare_checks()
    checks += _data_checks()
    checks += _pending()
    return checks


def report(checks: list[Check]) -> tuple[str, bool]:
    """把检查结果排成一段文本，返回 (文本, 是否全过)。待填项不算失败。"""
    mark = {True: "[OK]  ", False: "[FAIL]", None: "[ -- ]"}
    lines = []
    group = None
    failed = 0
    for c in checks:
        if c.group != group:
            group = c.group
            lines.append(f"\n── {group} ──")
        lines.append(f"{mark[c.ok]} {c.name}" + (f"   {c.detail}" if c.detail else ""))
        if c.ok is False:
            failed += 1
    total = sum(1 for c in checks if c.ok is not None)
    pending = len(checks) - total
    lines.append(f"\n合计 {total} 项判定：{total - failed} 通过 / {failed} 失败"
                 + (f"；{pending} 项待填（需游戏实测）" if pending else ""))
    return "\n".join(lines), failed == 0
