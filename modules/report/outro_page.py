"""
延奏增益表页面 —— 一张表看完「谁能给队友什么」。

为什么单独一页而不是塞进拉表页
------------------------------
拉表页回答「这个角色自己多强」，延奏表回答「他能让队友多强」。
后者是组队计算（第 8 项需求）的输入，面向的是「挑队友」而不是「挑角色」，
两种浏览习惯放一起会互相干扰。

页面是静态的：数据在生成时全部内联，搜索/筛选纯前端，不依赖服务。
"""

from __future__ import annotations

import html
import os

from modules.calc.sources import outro as O
from modules.calc.sources.outro import ZONE_CN
from modules.storage.connection import repo_root

OUT = os.path.join(str(repo_root()), "calc", "out", "outro.html")

# 作用域 → (显示名, 色)。颜色只用于小标签，不做大块着色 ——
# 这张表的信息密度已经很高，再上色就花。
SCOPE_STYLE = {
    "next":            ("给下一位", "#3E6FA3"),
    "team":            ("给全队",   "#8B5CF6"),
    "team_except_self": ("给队友",  "#0891B2"),
    "self":            ("仅自身",   "#94A3B8"),
}

CSS = """
:root{--bg:#F7FAFC;--card:#FFFFFF;--line:#E2E8F0;--text:#1C2530;--muted:#64748B;
--accent:#3E6FA3;--good:#0F766E}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--text);font:14px/1.6 -apple-system,"Segoe UI",
"Microsoft YaHei",sans-serif;padding:32px 24px 64px;max-width:1240px;margin:0 auto}
h1{font-size:22px;font-weight:650;letter-spacing:-.01em}
h1 small{font-weight:400;color:var(--muted);font-size:13px;margin-left:8px}
.sub{color:var(--muted);font-size:13px;margin-top:6px}
.bar{display:flex;gap:10px;margin:22px 0 18px;flex-wrap:wrap;align-items:center}
input[type=search]{flex:1;min-width:200px;padding:9px 13px;border:1px solid var(--line);
border-radius:8px;font-size:13px;background:var(--card);color:var(--text)}
input[type=search]:focus{outline:none;border-color:var(--accent)}
button{padding:8px 14px;border:1px solid var(--line);background:var(--card);border-radius:8px;
font-size:13px;cursor:pointer;color:var(--muted);transition:.12s}
button:hover{border-color:var(--accent);color:var(--accent)}
button.on{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:500}
.wrap{background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}
table{width:100%;border-collapse:collapse;font-size:13px}
th{text-align:left;font-weight:600;font-size:11.5px;letter-spacing:.04em;color:var(--muted);
padding:11px 14px;border-bottom:1px solid var(--line);background:#FBFDFF;
text-transform:uppercase;white-space:nowrap}
td{padding:11px 14px;border-bottom:1px solid #F1F5F9;vertical-align:top}
tr:last-child td{border-bottom:none}
tr:hover td{background:#FAFCFF}
.cn{font-weight:600;white-space:nowrap}
.tag{display:inline-block;font-size:10.5px;padding:1.5px 7px;border-radius:20px;
font-weight:600;color:#fff;letter-spacing:.02em;white-space:nowrap}
.gain{color:#1C2530}
.gain b{color:var(--good);font-weight:650}
.dmg{color:#92400E;font-variant-numeric:tabular-nums;white-space:nowrap}
.none{color:#CBD5E1}
.src{color:var(--muted);font-size:12px;line-height:1.5;max-width:420px}
.kind{font-size:11px;color:var(--muted);white-space:nowrap}
.hide{display:none}
.foot{margin-top:18px;color:var(--muted);font-size:12px;line-height:1.8}
.foot code{background:#EEF2F7;padding:1px 5px;border-radius:4px;font-size:11.5px}
"""


def _gain_cell(o: O.Outro) -> str:
    if o.kind == "state":
        return '<span class="none">状态型（效果写在状态描述里，无数值）</span>'
    parts = []
    for b in o.gains:
        scope = b.damage_type.replace("伤害", "") if b.damage_type else (b.element or "全")
        zone = ZONE_CN.get(b.zone, b.zone)
        mark = "（强化）" if b.variant == "upgraded" else ""
        parts.append(f"{scope}{zone} <b>{b.value:g}%</b>{mark}")
    return '<span class="gain">' + " · ".join(parts) + "</span>"


def _dmg_cell(o: O.Outro) -> str:
    d = o.damage
    if not d:
        return '<span class="none">—</span>'
    detail = " + ".join(f"{p['pct']:g}%×{p['times']}" if p["times"] > 1 else f"{p['pct']:g}%"
                        for p in d["parts"])
    return f'<span class="dmg">{d["multiplier"]:g}%</span> <span class="kind">{detail}</span>'


def render() -> str:
    items = O.load_all()
    rows = []
    for o in items:
        label, color = SCOPE_STYLE.get(o.scope, ("?", "#94A3B8"))
        rows.append(
            f'<tr data-s="{o.scope}" data-k="{o.kind}">'
            f'<td class="cn">{html.escape(o.character)}</td>'
            f'<td>{html.escape(o.title)}</td>'
            f'<td><span class="tag" style="background:{color}">{label}</span></td>'
            f'<td>{_gain_cell(o)}</td>'
            f'<td>{_dmg_cell(o)}</td>'
            f'<td class="src">{html.escape(" ".join(o.text.split()))}</td>'
            f"</tr>")

    n_useful = sum(1 for o in items if o.scope != "self" and o.gains)
    n_state = sum(1 for o in items if o.kind == "state")

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>延奏增益表 · 鸣潮</title><style>{CSS}</style></head><body>

<h1>延奏技能一览<small>{len(items)} 条 · 数据来自库街区 wiki</small></h1>
<div class="sub">能给队友增益的 <b>{n_useful}</b> 条 ·
状态型（无数值）<b>{n_state}</b> 条 ·
伤害型延奏给的是自身倍率，不是增益</div>

<div class="bar">
  <input type="search" id="q" placeholder="搜角色名、延奏名或效果（回车不必，直接输入）">
  <button class="on" data-f="">全部</button>
  <button data-f="next">给下一位</button>
  <button data-f="team">给全队</button>
  <button data-f="team_except_self">给队友</button>
  <button data-f="self">仅自身</button>
</div>

<div class="wrap"><table>
<thead><tr><th>角色</th><th>延奏</th><th>作用域</th><th>增益</th><th>伤害倍率</th><th>原文</th></tr></thead>
<tbody id="tb">{''.join(rows)}</tbody>
</table></div>

<div class="foot">
  <b>怎么读这张表</b> —— 「给下一位 / 给全队 / 给队友」才是组队时能吃到的东西；
  「仅自身」那 13 条是延奏技能自己打出的伤害，倍率是攻击力百分比。<br>
  <b>强化</b> 表示「提升至 X%」，是覆盖不是叠加，所以不能和基础值相加。<br>
  数据源：<code>factory/wiki_outro_fetcher.py</code> 抓库街区 wiki 的延奏页签；
  解包源（nanoka）里延奏的 <code>params</code> 是空数组，数值只能从这里补。
</div>

<script>
const q = document.getElementById('q'), tb = document.getElementById('tb');
let filter = '';
function apply() {{
  const kw = q.value.trim().toLowerCase();
  [...tb.rows].forEach(function (tr) {{
    const okS = !filter || tr.dataset.s === filter;
    const okK = !kw || tr.textContent.toLowerCase().includes(kw);
    tr.classList.toggle('hide', !(okS && okK));
  }});
}}
q.addEventListener('input', apply);
document.querySelectorAll('.bar button').forEach(function (b) {{
  b.addEventListener('click', function () {{
    document.querySelectorAll('.bar button').forEach(x => x.classList.remove('on'));
    b.classList.add('on'); filter = b.dataset.f; apply();
  }});
}});
</script>
</body></html>"""


def write(path: str | None = None) -> str:
    p = path or OUT
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(render())
    return p


if __name__ == "__main__":
    print(write())
