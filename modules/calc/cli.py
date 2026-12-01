"""
calc 的命令行入口。

    python -m modules.calc.cli 散华               # 生成单个角色的拉表页
    python -m modules.calc.cli --all             # 全部 61 个角色 + 入口页
    python -m modules.calc.cli --panel 散华       # 只在终端打印面板，不出页面
    python -m modules.calc.cli --atlas           # 单页查询界面（所有角色放一起横向对比）
    python -m modules.calc.cli --entry           # 入口页（角色墙，点进去看拉表）

配装对比（回答"哪套更好"）：
    python -m modules.calc.cli 散华 --compare                       # 武器排行
    python -m modules.calc.cli 散华 --compare --focus 共鸣技能伤害     # 带上该技能的增伤
    python -m modules.calc.cli 散华 --compare --echo 凌冽决断之心      # 在满档声骸基础上比
    python -m modules.calc.cli 散华 --weapon 奔雷 --vs 停驻之烟        # 两把逐项对比

算伤害（回答"能打多少"，唯一会算绝对值的命令）：
    python -m modules.calc.cli 散华 --dmg --motion 300 --focus 共鸣技能伤害
    python -m modules.calc.cli 散华 --dmg --echo 凌冽决断之心 --enemy-level 90 --enemy-res 10

看数据（回答"能给别人什么"）：
    python -m modules.calc.cli --outro           # 延奏原始数据
    python -m modules.calc.cli --support         # 拐力榜（分通用/特化）
    python -m modules.calc.cli --support 散华     # 单个角色的拐力详情

日常入口是 calc/out/index.html：选角色 → 拉表页 → 顶部下拉换武器。
"""

from __future__ import annotations

import argparse
import os
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
_root = HERE
while True:
    _root = os.path.dirname(_root)
    if os.path.exists(os.path.join(_root, "main.py")) or _root == os.path.dirname(_root):
        break
sys.path.insert(0, _root)

from modules.report import atlas, entry                                  # noqa: E402
from modules.calc.analysis import compare as cmp                                     # noqa: E402
from modules.calc.analysis import verify                                             # noqa: E402
from modules.calc.core.build import Build                                       # noqa: E402
from modules.calc.sources.echo import auto_plan                                     # noqa: E402
from modules.calc.core.panel import panel_for                                     # noqa: E402
from modules.report.report import OUT_DIR, write_character                     # noqa: E402
from modules.storage import dao                                              # noqa: E402


def _w(s: str) -> int:
    """显示宽度。中文占两格 —— 不处理这个，中文表格永远对不齐。"""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def _pad(s: str, n: int) -> str:
    return s + " " * max(0, n - _w(s))


def cmd_outro(only: str = "") -> None:
    """
    延奏增益表。回答的是「这个角色能给队友什么」，不是「他自己能打多少」。

    分组顺序按有用程度排：给下一位 > 给全队 > 给队友（除自己）> 自身。
    前三种才是组队计算要用的 —— 延奏的用法就是切人时把增益留给主 C。
    """
    from modules.calc.sources import outro as O

    items = O.load_all()
    if not items:
        print("没有延奏数据，先跑：python -m pipelines.factory.wiki_outro_fetcher")
        return

    if only:
        hit = [o for o in items if o.character == only or o.wiki_name == only]
        if not hit:
            print(f"没有 {only} 的延奏数据")
            return
        for o in hit:
            print(f"═══ {o.character} · {o.title} ═══")
            print(f"  作用域：{o.target_text()}   类型：{KIND_CN[o.kind]}")
            print(f"  增益：{o.gain_text()}")
            if o.damage:
                d = o.damage
                parts = " + ".join(f"{p['pct']:g}%×{p['times']}" if p["times"] > 1
                                   else f"{p['pct']:g}%" for p in d["parts"])
                print(f"  伤害：{d['multiplier']:g}% 攻击"
                      f"（{parts}）{d['element'] or '无属性'}")
            print(f"  原文：{' '.join(o.text.split())}")
        return

    groups = O.by_scope(items)
    useful = sum(1 for o in items if o.scope != "self" and o.gains)
    print(f"═══ 延奏增益 · {len(items)} 条（其中能给别人的 {useful} 条）═══\n")

    for scope, group in groups.items():
        label = O.bp.SCOPE_CN.get(scope, scope)
        print(f"── {label}（{len(group)} 条）")
        print(f"  {_pad('角色', 15)}{_pad('延奏', 17)}{_pad('增益', 46)}伤害")
        for o in group:
            dmg = ""
            if o.damage:
                dmg = f"{o.damage['multiplier']:g}% {o.damage['element'] or ''}伤害"
            # 状态型不是解析失败：效果写在状态描述里、没有可直接取的百分比。
            # 显示「—」会让人以为是漏了，所以显式说清楚。
            gain = o.gain_text() if o.kind != "state" else "状态型（无数值）"
            print(f"  {_pad(o.character, 15)}{_pad(o.title, 17)}"
                  f"{_pad(gain, 46)}{dmg}")
        print()


def cmd_team(names: list[str], *, focus: str | None = None,
             motion: float = 100.0, main_weapon: str | None = None,
             echo_set: str | None = None) -> None:
    """
    组队收益：主 C 吃满队友加成后打多少，每个队友贡献多少。

    只算主 C 一份伤害 —— 队伍总输出还需要每个人各打多久（轴 + 动作时长），
    那两样现在都没有。这个数在"选拐"和"选配装"时直接用得上。
    """
    from modules.calc.analysis import team as T

    if len(names) < 2:
        print("至少要有主 C 和一个队友：--team 主C 队友1 [队友2]")
        return

    # 第一个是主 C：武器/声骸用命令行给的，其余人用默认（不带声骸）
    members = [T.Member(names[0], main_weapon, echo_set)]
    members += [T.Member(n) for n in names[1:]]

    r = T.compute_team(members, motion=motion, damage_type=focus)
    if r is None:
        print("算不出来（角色名可能不在库里）")
        return
    print(T.render(r))


def cmd_support(only: str = "", focus: str | None = None,
                element: str | None = None) -> None:
    """
    拐力：一个角色能给**别人**多少加成。

    和 --outro 的区别：`--outro` 是原始数据（每条延奏的文本和效果），
    这个经过筛选 —— 只留能给别人的、分通用/特化、能按主 C 过滤。
    """
    from modules.calc.analysis import support as S

    if only:
        p = S.profile(only)
        if not p.gains:
            print(f"{only} 没有可给别人吃的延奏增益")
            return
        print(f"═══ {only} · {p.title} · 给{p.target_text()} ═══")
        print(f"  通用加深 {p.deepen_total():g}%   通用增伤 {p.bonus_total():g}%")
        print("\n  通用（谁都能吃）：")
        for g in p.generic_gains:
            print(f"    {_pad(g.label, 24)}{g.value:>6g}%")
        if p.typed_gains:
            print("\n  特化（只对特定打法有效）：")
            for g in p.typed_gains:
                print(f"    {_pad(g.label, 24)}{g.value:>6g}%")
        return

    profiles = S.all_profiles()
    print(f"═══ 通用拐力榜 · {len(profiles)} 个角色（只算不限伤害类型的加成）═══")
    print(f"  {_pad('角色', 15)}{_pad('给谁', 14)}{_pad('延奏', 16)}"
          f"{_pad('加深', 8)}{_pad('增伤', 8)}特化")
    for p in profiles[:25]:
        typed = f"{len(p.typed_gains)} 条" if p.typed_gains else ""
        print(f"  {_pad(p.character, 15)}{_pad(p.target_text(), 14)}"
              f"{_pad(p.title, 16)}{_pad(f'{p.deepen_total():g}%', 8)}"
              f"{_pad(f'{p.bonus_total():g}%', 8)}{typed}")

    if element:
        print(f"\n── 给 {element} 主 C 的实际加成 ──")
        for name, total, detail in S.team_gain_for(element, damage_type=focus)[:10]:
            print(f"  {_pad(name, 15)}{_pad(f'{total:g}%', 8)}{detail}")

    print("\n  注：「加深」是独立乘区，不和主 C 已有的增伤稀释，最接近白给；"
          "\n      「增伤」会和主 C 已有增伤相加，实际价值取决于他缺不缺。")


KIND_CN = {"gain": "增益", "damage": "伤害", "both": "增益+伤害", "state": "状态（无数值）"}


def cmd_audit(only: str = "") -> None:
    """
    全角色体检。回答的是「61 个角色的数据/算法有没有坏掉的」。

    和 `--verify` 的分工：verify 查**公式**（边界值、不变量），
    audit 查**数据**（某个角色的倍率没解析出来、固有技能没抓到、缩放配错）。
    公式对但数据坏，算出来照样是错的，两者都得有。
    """
    from modules.calc.analysis import audit

    rows = audit.run([only] if only else None)
    bad = [r for r in rows if not r.ok]

    print(f"═══ 全角色体检 · {len(rows)} 个 · 可疑 {len(bad)} 个 ═══\n")
    print(f"  {_pad('角色', 13)}{_pad('缩放', 8)}{_pad('基数', 7)}"
          f"{_pad('裸伤', 9)}{_pad('满配', 10)}{_pad('效果', 6)}"
          f"{_pad('固有', 6)}{_pad('链', 4)}条件")
    for r in sorted(rows, key=lambda x: x.bare):
        print(f"  {_pad(r.character, 13)}{_pad(r.scaling, 8)}"
              f"{_pad(f'{r.atk:.0f}', 7)}{_pad(f'{r.bare:.0f}', 9)}"
              f"{_pad(f'{r.equipped:.0f}', 10)}{_pad(str(r.effects), 6)}"
              f"{_pad(str(r.passive_n), 6)}{_pad(str(r.chain_n), 4)}"
              f"{r.conditional_n or ''}")

    if bad:
        print(f"\n── 可疑 {len(bad)} 个 ──")
        for r in bad:
            for w in r.warnings:
                print(f"  · {r.character}：{w}")
    else:
        print("\n  全部通过（但不等于正确 —— 数值本身还要靠 --verify 和实测）")


def cmd_chain(name: str, level: int) -> None:
    """看一个角色的共鸣链解析结果，含时效（持续/冷却/层数）。"""
    from modules.calc.sources import chain as C

    rows = C.load(name)
    if not rows:
        print(f"库里没有 {name} 的共鸣链")
        return
    print(f"═══ {name} · 解锁到 {level} 阶 ═══")
    for c in rows:
        mark = "" if c.level <= level else "  (未解锁)"
        gains = [b for b in c.buffs
                 if b.is_multiplier and b.value is not None
                 and b.zone not in ("duration", "interval", "stacks", "cooldown")]
        if not gains:
            print(f"  {c.level}阶 {_pad(c.name, 10)}—{mark}")
            continue
        for i, b in enumerate(gains):
            head = f"  {c.level}阶 {_pad(c.name, 10)}" if i == 0 else " " * 18
            t = f"  [{b.timing_text()}]" if b.timing_text() else ""
            cond = "（条件性）" if b.conditional else ""
            print(f"{head}{_pad(b.label(), 22)}{b.value:>6g}%{t}{cond}{mark}")


def cmd_compare(name: str, baseline: str | None, *,
                focus: str | None = None, echo_set: str | None = None) -> None:
    """
    列出该角色所有可用武器，按裸伤指数排序，每行给相对基准的差值。

    `focus` 是看哪类技能 —— 传了才会把「限定该类伤害」的加成算进去。
    不传时只有通用加成生效，武器排行跟"只看面板"差不多。
    `echo_set` 给一套满档声骸，让武器对比在"同一声骸基础"上进行。
    """
    ch = dao.get_character(name)
    if ch is None:
        print(f"库里没有 {name}")
        return

    plan = auto_plan(echo_set, ch.element) if echo_set else None
    builds = [Build(character=name, weapon=w.name_cn, echo=plan)
              for w in dao.list_weapons(min_rarity=1, weapon_type=ch.weapon_type)]
    evals = cmp.rank(builds, damage_type=focus)
    if not evals:
        print(f"{name} 的武器类型（{ch.weapon_type}）下没有可选武器")
        return

    base = next((e for e in evals if e.build.weapon == baseline), None) \
        if baseline else evals[0]
    if base is None:
        print(f"基准武器 {baseline} 不在 {name} 的可选列表里")
        return

    scope = f" · {focus}" if focus else " · 通用"
    if echo_set:
        scope += f" · {echo_set}"
    print(f"═══ {name} · {ch.element} · {ch.weapon_type} · {len(evals)} 把{scope} ═══")
    print(f"  基准：{base.label}（裸伤指数 {base.index:.1f}）")
    print(f"  {'':4}{_pad('武器', 20)}{_pad('星', 5)}{_pad('白值', 8)}"
          f"{_pad('副属性', 16)}{_pad('面板攻击', 12)}{_pad('指数', 10)}对比")
    for i, e in enumerate(evals, 1):
        w = next(x for x in dao.list_weapons(min_rarity=1, weapon_type=ch.weapon_type)
                 if x.name_cn == e.build.weapon)
        sub = (f"{w.sub_stat} {w.sub_value:g}%" if w.sub_stat and w.sub_value else "—")
        d = next((d for d in cmp.compare(base, e) if d.key == cmp.DECISION_KEY), None)
        tag = "  ←基准" if e.build.weapon == base.build.weapon else (d.text() if d else "")
        atk_v = e.values["atk"]
        # 星数用数字不用符号：`★` 的 east-asian 宽度是 ambiguous，
        # 不同终端算 1 格还是 2 格不一致，表格就会歪。
        print(f"  {i:<4}{_pad(w.name_cn, 20)}{_pad(str(w.rarity or 0), 5)}"
              f"{_pad(f'{w.max_atk:g}', 8)}{_pad(sub, 16)}"
              f"{_pad(f'{atk_v:g}', 12)}"
              f"{_pad(f'{e.index:.0f}', 10)}{tag}")

    print(f"\n  结论：{evals[0].label} 最强"
          + (f"，比基准 {cmp.headline(cmp.compare(base, evals[0]))}"
             if base is not evals[0] else ""))


def cmd_damage(name: str, *, weapon: str | None = None, echo_set: str | None = None,
               motion: float = 100.0, focus: str | None = None,
               enemy_level: int = 90, enemy_res: float = 10.0,
               refine: int = 1, chain: int = 0) -> None:
    """
    算一段伤害，并把每一步乘区打出来。

    这是唯一会**算绝对值**的命令。其余（--compare / --panel）都只回答相对差异。
    绝对值能不能对上游戏，取决于防御区和抗性区的参数 —— 所以敌人等级/抗性
    可以调，默认 90 级 10% 抗性（大世界普通怪的常见值）。
    """
    from modules.calc.analysis import damage as dmg
    from modules.calc.core import scaling as SC

    ch = dao.get_character(name)
    if ch is None:
        print(f"库里没有 {name}")
        return
    if weapon is None:
        cands = [w for w in dao.list_weapons(min_rarity=1, weapon_type=ch.weapon_type)
                 if not w.is_cosmetic]
        five = [w for w in cands if w.rarity == 5] or cands
        weapon = max(five, key=lambda w: w.max_atk or 0).name_cn

    plan = auto_plan(echo_set, ch.element) if echo_set else None
    build = Build(character=name, weapon=weapon, echo=plan, refine=refine, chain=chain)
    r = dmg.compute(build, motion=motion, damage_type=focus,
                    enemy=dmg.Enemy(level=enemy_level, res=enemy_res))
    if r is None:
        print("配装解析失败（武器名可能不在该角色可用列表里）")
        return

    print(f"═══ {name} · {build.label()} ═══")
    if r.damage_type or r.element:
        print(f"  伤害归属：{r.damage_type or '—'} / {r.element or '—'}")
    if SC.of(name) != "attack":
        print(f"  缩放属性：{SC.describe(name)}（不是攻击，别拿面板攻击去对）")
    for k, v in r.steps:
        print(f"  {_pad(k, 8)}{v}")
    print(f"  {'=' * 44}")
    print(f"  {'期望伤害':<8}{r.total:,.0f}")
    print("\n  注：'裸伤指数' 是这个数除以倍率、乘回 100 —— 用于跨技能比较。")


def cmd_pair(name: str, a: str, b: str) -> None:
    """两套具体配装的逐项对比。"""
    for label, w in (("A", a), ("B", b)):
        if not Build(character=name, weapon=w).is_available():
            print(f"{label} 的武器 {w} 不可用（不属于 {name} 的武器类型，或库里没有）")
            return
    ea = cmp.evaluate(Build(character=name, weapon=a))
    eb = cmp.evaluate(Build(character=name, weapon=b))
    deltas = cmp.compare(ea, eb)

    print(f"═══ {name} · {a}  →  {b} ═══")
    print(f"  {'指标':<12}{'A':>12}{'B':>12}{'变化':>12}")
    for d in deltas:
        fmt = "{:.4f}" if d.scale == "multiple" else "{:.1f}"
        print(f"  {_pad(d.label, 12)}{fmt.format(d.a):>12}"
              f"{fmt.format(d.b):>12}{d.text():>12}")
    print(f"\n  结论：{b} 比 {a} {cmp.headline(deltas)}")


def cmd_verify() -> None:
    text, ok = verify.report(verify.run())
    print(text)
    print("\n全绿只说明自洽，不说明正确。要和游戏对上才算数 —— 见「待」那一条。")


def cmd_panel(name: str, weapon: str | None) -> None:
    p = panel_for(name, weapon)
    if p is None:
        print(f"库里没有 {name}")
        return
    ch = dao.get_character(name)
    print(f"═══ {name}（{ch.element} · {ch.weapon_type}）═══")
    print(f"  基础攻击 {p.base_atk:g}   面板攻击 {p.atk:g}（加成 {p.atk_pct:g}%）")
    print(f"  暴击率 {p.crit_rate:g}%   暴击伤害 {p.crit_dmg:g}%   "
          f"共鸣效率 {p.energy_regen:g}%")
    print(f"  生命 {p.hp:g}   防御 {p.defense:g}")
    print(f"  暴击期望倍率 ×{p.crit_multiplier:.3f}")
    if p.sources.get("detail"):
        print("\n  加成来源：")
        for src, fld, val in p.sources["detail"]:
            print(f"    {src:<20} {fld:<12} +{val:g}")


def main() -> None:
    ap = argparse.ArgumentParser(description="角色面板计算与拉表页生成")
    ap.add_argument("character", nargs="?", help="角色中文名")
    ap.add_argument("--all", action="store_true", help="生成全部角色")
    ap.add_argument("--weapon", help="指定武器（默认取该类型白值最高的五星）")
    ap.add_argument("--panel", action="store_true", help="只在终端打印面板，不出页面")
    ap.add_argument("--atlas", action="store_true",
                    help="生成单页查询界面（所有角色嵌在一个 HTML 里）")
    ap.add_argument("--entry", action="store_true",
                    help="生成入口页（选角色 → 跳转拉表）")
    ap.add_argument("--compare", action="store_true",
                    help="列出全部可用武器，按裸伤指数排序，带相对基准的差值")
    ap.add_argument("--focus", metavar="伤害类型",
                    help="看哪类技能的伤害（共鸣技能/普攻/重击…）。不传只算通用加成")
    ap.add_argument("--echo", metavar="套装名",
                    help="配一套满档声骸（如 凌冽决断之心），主词条按角色元素自动选")
    ap.add_argument("--dmg", action="store_true",
                    help="算一段伤害并打印每步乘区（唯一会算绝对值的命令）")
    ap.add_argument("--motion", type=float, default=100.0, metavar="倍率",
                    help="技能倍率，百分数（300 表示 300%%）。默认 100")
    ap.add_argument("--enemy-level", type=int, default=90, help="敌人等级，默认 90")
    ap.add_argument("--enemy-res", type=float, default=10.0, help="敌人抗性%%，默认 10")
    ap.add_argument("--vs", metavar="武器",
                    help="与 --weapon 一起用：两把武器逐项对比")
    ap.add_argument("--verify", action="store_true",
                    help="自检：边界值 / 不变量 / 差分 / 关系")
    ap.add_argument("--outro", nargs="?", const="", metavar="角色",
                    help="延奏增益表：谁能给队友什么。带角色名只看那一个")
    ap.add_argument("--outro-page", action="store_true",
                    help="生成延奏增益页（可搜索筛选的 HTML）")
    ap.add_argument("--support", nargs="?", const="", metavar="角色",
                    help="拐力榜：谁能给队友什么。带角色名看详情")
    ap.add_argument("--audit", nargs="?", const="", metavar="角色",
                    help="全角色体检：61 个角色里哪个数据/算法坏了")
    ap.add_argument("--chain", nargs="?", const="", metavar="角色",
                    help="看共鸣链解析结果")
    ap.add_argument("--chain-level", type=int, default=6, metavar="阶",
                    help="配装用几阶共鸣链（0~6，默认 6）")
    ap.add_argument("--team", nargs="+", metavar="角色",
                    help="组队收益：第一个是主 C，后面是队友。"
                         "例：--team 散华 折枝 莉莉")
    args = ap.parse_args()

    if args.team:
        cmd_team(args.team, focus=args.focus, motion=args.motion,
                 main_weapon=args.weapon, echo_set=args.echo)
        return

    if args.audit is not None:
        cmd_audit(args.audit)
        return

    if args.chain is not None:
        if not args.chain:
            ap.error("--chain 需要角色名")
        cmd_chain(args.chain, args.chain_level)
        return

    if args.support is not None:
        # 带角色名时顺便算「这个属性/打法的队伍，他能提供多少」
        ch = dao.get_character(args.support) if args.support else None
        cmd_support(args.support, focus=args.focus,
                    element=ch.element if ch else None)
        return

    if args.outro_page:
        from modules.report import outro_page
        p = outro_page.write()
        print(f"已生成：{p}")
        print(f"大小 {os.path.getsize(p) / 1024:.0f} KB")
        return

    if args.outro is not None:
        cmd_outro(args.outro)
        return

    if args.verify:
        cmd_verify()
        return

    # --vs 自带对比语义，不用再手动加 --compare（少一个必填项就少一类误用）
    if args.dmg:
        if not args.character:
            ap.error("--dmg 需要指定角色名")
        cmd_damage(args.character, weapon=args.weapon, echo_set=args.echo,
                   motion=args.motion, focus=args.focus,
                   enemy_level=args.enemy_level, enemy_res=args.enemy_res,
                   chain=args.chain_level)
        return

    if args.compare or args.vs:
        if not args.character:
            ap.error("--compare 需要指定角色名")
        if args.vs:
            if not args.weapon:
                ap.error("--vs 需要 --weapon 指定基准武器")
            cmd_pair(args.character, args.weapon, args.vs)
        else:
            cmd_compare(args.character, args.weapon,
                        focus=args.focus, echo_set=args.echo)
        return

    if args.atlas:
        path = atlas.write()
        print(f"已生成：{path}")
        print(f"大小 {os.path.getsize(path) / 1024 / 1024:.2f} MB")
        return

    if args.entry:
        path = entry.write()
        print(f"已生成：{path}")
        print(f"大小 {os.path.getsize(path) / 1024:.0f} KB")
        return

    if args.all:
        names = [c.name_cn for c in dao.list_characters()]
        ok = 0
        for i, n in enumerate(names, 1):
            path = write_character(n, args.weapon)
            if path:
                ok += 1
                print(f"[{i}/{len(names)}] {n}")
        print(f"\n生成 {ok} 个页面 -> {OUT_DIR}")
        # 入口页跳的就是这些文件，一起出，省得两步走还容易忘
        path = entry.write()
        print(f"入口页 -> {path}")
        return

    if not args.character:
        ap.print_help()
        return

    if args.panel:
        cmd_panel(args.character, args.weapon)
        return

    path = write_character(args.character, args.weapon)
    if path is None:
        print(f"库里没有 {args.character}")
        return
    print(f"已生成：{path}")


if __name__ == "__main__":
    main()
