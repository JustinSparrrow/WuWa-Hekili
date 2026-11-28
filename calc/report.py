"""
把角色数据渲染成一张能核对、也能直接查的页面。

这个页面有两个身份，缺一不可：
1. **给人查的**：某个角色什么倍率、几步协奏、带哪把武器面板多少
2. **给数据做体检的**：所有字段摊开，哪条归错类、哪个倍率离谱，一眼能看见

所以它不是"顺便加的 UI"，是 calc 这一层唯一的输出形式。
"""

from __future__ import annotations

import html
import os
import re
from datetime import datetime

from storage import dao, repo_root

KIND_CN = {
    "dmg": "伤害", "concert": "协奏", "cd": "冷却",
    "energy": "共鸣能量", "sta": "耐力", "duration": "持续", "other": "其它",
}

ELEMENT_COLOR = {
    "冷凝": "#7AB8D9", "热熔": "#E8734A", "导电": "#B08BD9",
    "气动": "#6FC9A8", "衍射": "#E8C88C", "湮灭": "#8B6B9E",
}

OUT_DIR = os.path.join(str(repo_root()), "docs", "characters")

CSS = """
:root{--bg:#F7F9FC;--card:#FFF;--text:#1C2530;--muted:#64748B;--line:#E2E8F0;
      --accent:#3E6FA3;--warn:#C2410C;--warnbg:#FFF7ED;--ok:#15803D;--okbg:#F0FDF4}
*{box-sizing:border-box}
body{margin:0;padding:28px 32px 60px;background:var(--bg);color:var(--text);
     font-family:system-ui,-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;font-size:13px;
     line-height:1.6}
h1{font-size:19px;font-weight:600;margin:0 0 2px;display:flex;align-items:center;gap:9px}
h2{font-size:13px;font-weight:500;color:var(--muted);margin:26px 0 9px;
   text-transform:uppercase;letter-spacing:.4px}
.sub{color:var(--muted);font-size:12px}
.dot{width:9px;height:9px;border-radius:50%;display:inline-block}
.tag{display:inline-block;background:#EEF4FA;color:#3E6FA3;border-radius:4px;
     padding:1px 6px;font-size:11px;margin-left:6px;font-weight:400}
.wrap{background:var(--card);border:1px solid var(--line);border-radius:12px;
      overflow:auto;box-shadow:0 1px 3px rgba(28,37,48,.04)}
table{border-collapse:collapse;width:100%;white-space:nowrap}
th{background:#F1F5F9;font-weight:500;font-size:12px;color:var(--muted);
   text-align:left;padding:8px 12px;border-bottom:1px solid var(--line)}
td{padding:7px 12px;border-bottom:1px solid #F1F5F9;vertical-align:top}
tr:last-child td{border-bottom:none}
tr:hover td{background:#FAFCFF}
.num{font-variant-numeric:tabular-nums;text-align:right}
.cn{font-weight:500}
.muted{color:var(--muted)}
.cards{display:flex;gap:14px;flex-wrap:wrap;margin-bottom:6px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;
      padding:14px 18px;min-width:170px;box-shadow:0 1px 3px rgba(28,37,48,.04)}
.card .k{font-size:11px;color:var(--muted);margin-bottom:2px}
.card .v{font-size:21px;font-weight:600;font-variant-numeric:tabular-nums}
.card .n{font-size:11px;color:var(--muted)}
.fx{white-space:normal;color:#475569;font-size:12px;line-height:1.65;max-width:720px}
.note{background:#F8FAFC;border:1px solid var(--line);border-radius:9px;
      padding:11px 14px;font-size:12px;color:#475569;line-height:1.75;margin:0 0 16px}
.note b{color:var(--text);font-weight:500}
.warn{background:var(--warnbg);border-color:#FED7AA;color:#9A3412}
.warn b{color:#9A3412}
code{background:#F1F5F9;border-radius:3px;padding:1px 5px;font-size:11px}
.ph{background:#FEF3C7;color:#92400E;border-radius:3px;padding:0 3px;font-size:11px}
a{color:var(--accent);text-decoration:none}
a:hover{text-decoration:underline}
"""


def _card(label: str, value: str, note: str = "") -> str:
    return (f'<div class="card"><div class="k">{label}</div>'
            f'<div class="v">{value}</div>'
            f'<div class="n">{note}</div></div>')


def _panel_block(ch: dao.CharacterMeta, weapon: dao.Weapon | None,
                 traits: list, include: bool) -> str:
    """一块面板卡片。include 决定技能树属性算不算进去。"""
    from calc.panel import compute_panel
    p = compute_panel(ch, weapon, traits, include_traits=include)
    crit_note = f"期望 ×{p.crit_multiplier:.3f}"
    items = [
        _card("基础攻击", f"{p.base_atk:g}",
              f"角色 {p.sources['char_atk']:g} + 武器 {p.sources['weapon_atk']:g}"),
        _card("面板攻击", f"{p.atk:g}", f"攻击加成 {p.atk_pct:g}%"),
        _card("暴击率", f"{p.crit_rate:g}%", "基础 5%"),
        _card("暴击伤害", f"{p.crit_dmg:g}%", crit_note),
        _card("共鸣效率", f"{p.energy_regen:g}%", "基础 100%"),
        _card("生命", f"{p.hp:g}", f"基础 {ch.hp_90:g}"),
        _card("防御", f"{p.defense:g}", f"基础 {ch.def_90:g}"),
    ]
    return f'<div class="cards">{"".join(items)}</div>'


def _trait_rows(traits: list[dao.Trait]) -> str:
    """技能树属性节点。同名会重复出现（不同分支各一个），全部累加。"""
    if not traits:
        return ""
    agg: dict[str, float] = {}
    for t in traits:
        agg[t.name] = agg.get(t.name, 0.0) + t.value
    rows = "".join(
        f'<tr><td>{html.escape(name)}</td>'
        f'<td class="num">+{value:g}%</td>'
        f'<td class="num muted">{sum(1 for t in traits if t.name == name)} 个节点</td></tr>'
        for name, value in agg.items())
    return ("<h2>技能树属性节点</h2>"
            '<div class="wrap"><table><thead><tr><th>属性</th>'
            '<th class="num">合计</th><th class="num">节点数</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>')


def _weapon_rows(ch: dao.CharacterMeta, traits: list, current: str | None) -> str:
    """同武器类型的全部武器，按面板攻击排序 —— 换武器能差多少，一眼看完。"""
    from calc.panel import compute_panel
    ws = dao.list_weapons(min_rarity=1, weapon_type=ch.weapon_type)
    rows = []
    for w in ws:
        p = compute_panel(ch, w, traits)
        mark = ' <span class="tag">当前</span>' if w.name_cn == current else ""
        sub = (f"{w.sub_stat} {w.sub_value:g}%" if w.sub_stat and w.sub_value else "—")
        stars = "★" * (w.rarity or 0)
        rows.append(
            f'<tr><td class="cn">{html.escape(w.name_cn)}{mark}</td>'
            f'<td class="muted">{stars}</td>'
            f'<td class="num">{w.max_atk:g}</td>'
            f'<td>{sub}</td>'
            f'<td class="num">{p.atk:g}</td>'
            f'<td class="num">{p.crit_rate:g}%</td>'
            f'<td class="num">{p.crit_dmg:g}%</td>'
            f'<td class="num">{p.energy_regen:g}%</td></tr>')
    return ("<h2>同类型武器对比</h2>"
            '<div class="wrap"><table><thead><tr><th>武器</th><th>稀有</th>'
            '<th class="num">白值</th><th>副属性</th><th class="num">面板攻击</th>'
            '<th class="num">暴击</th><th class="num">暴伤</th>'
            '<th class="num">充能</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


def _desc_html(desc: str | None) -> str:
    """
    技能描述。配表里的 `{0}{1}` 是占位符，值在 `skill.level` 的参数数组里，
    但**延奏技能整类都没有 level** —— 增益数值只在游戏里显示，配表不给。
    这种占位符不能默默留着，也不能编个 0 出来，标成待补让人知道这里是缺口。
    """
    if not desc:
        return ""
    text = html.escape(desc.replace("\n", " ")).strip()
    has_ph = bool(re.search(r"\{\d+\}", text))
    text = re.sub(r"\{(\d+)\}",
                  r'<span class="ph">{\1}</span>', text)
    if has_ph:
        text += ('<br><span class="muted">↑ <code>{0}{1}</code> 是配表占位符：'
                 '这段数值在解包源里不存在（延奏/固有技能整类都没有），'
                 '只能从游戏内读或社区资料补。</span>')
    return text


def _skill_rows(character: str) -> str:
    """技能全表。按 slot 分组，一行一个参数。"""
    skills = dao.list_skills(character)
    acts = dao.find_actions(character)
    by_slot: dict[str, list] = {}
    for a in acts:
        by_slot.setdefault(a.slot, []).append(a)

    blocks = []
    for sk in skills:
        items = by_slot.get(sk.slot) or []
        name = dao.SLOT_CN.get(sk.slot, sk.slot)
        title = f'<h2>{name} · {html.escape(sk.name or "")}</h2>'

        # 没有数值参数的技能也要显示：延奏增益、固有技能的效果全写在描述里，
        # 跳过它们等于把写轴最需要的"给下一个人加什么"藏起来了。
        if not items:
            desc = _desc_html(sk.desc)
            if not desc:
                continue
            blocks.append(
                f'{title}<div class="wrap"><div class="fx" style="padding:12px 14px">'
                f'{desc}</div></div>')
            continue

        rows = []
        for a in items:
            kind = KIND_CN.get(a.kind, a.kind)
            val = "—" if a.effective is None else f"{a.effective:g}"
            unit = "%" if a.kind == "dmg" else ("s" if a.kind in ("cd", "duration") else "")
            hits = f"{a.hits} 段" if a.hits and a.hits > 1 else ""
            rows.append(
                f'<tr><td>{html.escape(a.label)}</td>'
                f'<td class="muted">{kind}</td>'
                f'<td class="num">{val}{unit}</td>'
                f'<td class="muted">{hits}</td></tr>')
        desc_line = ""
        if sk.desc:
            desc_line = (f'<tr><td colspan="4" class="fx" '
                         f'style="border-top:1px dashed var(--line)">'
                         f'{_desc_html(sk.desc)}</td></tr>')
        blocks.append(
            f'{title}'
            '<div class="wrap"><table><thead><tr><th>参数</th><th>类型</th>'
            f'<th class="num">满级值</th><th>段数</th></tr></thead>'
            f'<tbody>{"".join(rows)}{desc_line}</tbody></table></div>')
    return "".join(blocks)


def _chain_rows(character: str) -> str:
    chains = dao.list_chains(character)
    if not chains:
        return ""
    rows = "".join(
        f'<tr><td class="num muted">{c.level}</td>'
        f'<td class="cn">{html.escape(c.name)}</td>'
        f'<td class="fx">{html.escape((c.desc or "").replace(chr(10), " "))}</td></tr>'
        for c in chains)
    return ("<h2>共鸣链</h2>"
            '<div class="wrap"><table><thead><tr><th class="num">层</th>'
            '<th>名称</th><th>效果</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>')


def render_character(name: str, weapon_name: str | None = None) -> str:
    ch = dao.get_character(name)
    if ch is None:
        return ""

    traits = dao.list_traits(name)
    ws = dao.list_weapons(min_rarity=1, weapon_type=ch.weapon_type)
    if weapon_name:
        weapon = next((w for w in ws if w.name_cn == weapon_name), None)
    else:
        # 没指定就用该类型里白值最高的五星，作为默认参照
        five = [w for w in ws if w.rarity == 5 and not w.is_cosmetic]
        weapon = max(five, key=lambda w: w.max_atk or 0) if five else (ws[0] if ws else None)

    color = ELEMENT_COLOR.get(ch.element or "", "#94A3B8")
    stars = "★" * (ch.rarity or 0)

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>{html.escape(name)} · 角色数据</title><style>{CSS}</style></head><body>

<h1><span class="dot" style="background:{color}"></span>{html.escape(name)}
  <span class="sub" style="font-weight:400">{html.escape(ch.name_en or "")}</span>
</h1>
<div class="sub">{ch.element or "?"} · {ch.weapon_type or "?"} · {stars}
  &nbsp;·&nbsp; 满级 90 / 技能 Lv10
  &nbsp;·&nbsp; 生成于 {datetime.now().strftime("%Y-%m-%d %H:%M")}</div>

<h2>面板 · 不含技能树属性</h2>
{_panel_block(ch, weapon, traits, include=False)}

<h2>面板 · 含技能树属性（{weapon.name_cn if weapon else "无武器"}）</h2>
{_panel_block(ch, weapon, traits, include=True)}
<div class="note warn">
  <b>这两个口径要你确认。</b>不确定解包的 <code>atk_90</code> 是否已经包含技能树加成，
  所以两种都算出来。打开游戏角色详情对一下攻击和暴击：哪个对得上，就说明
  <code>atk_90</code> 是哪个口径，之后统一用一个。
</div>

<div class="note">
  <b>还没算进去的：</b>声骸主副词条、套装效果、共鸣链、固有技能。
  前三样要么依赖你的实际配装，要么数值只写在自然语言描述里（还没结构化）。
  <b>技能树属性</b>已经在上面算进去了（见页面底部明细，同名节点全部累加）。
</div>

{_weapon_rows(ch, traits, weapon.name_cn if weapon else None)}

{_skill_rows(name)}

{_chain_rows(name)}

{_trait_rows(traits)}

</body></html>"""


def write_character(name: str, weapon_name: str | None = None) -> str | None:
    """渲染并落盘，返回文件路径。"""
    page = render_character(name, weapon_name)
    if not page:
        return None
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, f"{name}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    return path
