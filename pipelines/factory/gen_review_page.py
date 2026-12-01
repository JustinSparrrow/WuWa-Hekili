"""
把数据库里的角色表/武器表导出成可直接翻的 HTML 检查页。

为什么需要这个
--------------
数据对不对，只有本人能判断 —— 抓取器能保证"结构和源一致"，
保证不了"这个数值跟游戏里看到的一样"。用 SQL 客户端翻表效率太低，
生成一个能搜索、筛选、排序的单页，比让人写 SQL 快得多。

不依赖任何前端构建：数据直接内联进 HTML，双击就能开，也能丢进 git。

用法
----
    python factory/gen_review_page.py            # 生成两份
    python factory/gen_review_page.py --weapon   # 只生成武器页
    python factory/gen_review_page.py --char     # 只生成角色页
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
_root = HERE
while True:
    _root = os.path.dirname(_root)
    if os.path.exists(os.path.join(_root, "main.py")) or _root == os.path.dirname(_root):
        break
sys.path.insert(0, _root)
sys.path.insert(0, HERE)

from modules.storage import dao                                                    # noqa: E402
from modules.storage import db_path, render_template as render_effect, repo_root   # noqa: E402
from modules.storage.connection import report_out_dir          # noqa: E402

DB = str(db_path())
def _dataset_version() -> str:
    """
    库里 dataset 的版本号。**别再写死 `ww/3.8`** —— 换版本后页脚一直骗人，
    而且没人会去核对页脚。
    """
    try:
        from modules.storage.connection import connect as _connect
        conn = _connect(readonly=True)
        try:
            row = conn.execute(
                "SELECT version FROM dataset ORDER BY id DESC LIMIT 1").fetchone()
            return str(row[0]) if row and row[0] else "?"
        finally:
            conn.close()
    except Exception:
        return "?"


OUT_DIR = str(report_out_dir())

# 元素配色：和 hekili 的 theme.py 同一套，免得看起来像两个产品
ELEMENT_COLORS = {
    "冷凝": "#7AB8D9", "热熔": "#E8734A", "导电": "#B08BD9",
    "气动": "#6FC9A8", "衍射": "#E8C88C", "湮灭": "#8B6B9E",
}

BASE_CSS = """
  :root{--bg:#F7F9FC;--card:#FFFFFF;--text:#1C2530;--muted:#64748B;
        --line:#E2E8F0;--accent:#3E6FA3;--warn:#C2410C;--warnbg:#FFF7ED}
  *{box-sizing:border-box}
  body{margin:0;padding:32px;background:var(--bg);color:var(--text);
       font-family:system-ui,-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;
       font-size:13px;line-height:1.6}
  h1{font-size:17px;font-weight:500;margin:0 0 4px}
  .sub{color:var(--muted);font-size:12px;margin-bottom:18px}
  .bar{display:flex;gap:10px;align-items:center;margin-bottom:14px;flex-wrap:wrap}
  input,select{padding:7px 10px;border:1px solid var(--line);border-radius:7px;
               background:#fff;font-size:13px;color:var(--text);outline:none;
               font-family:inherit}
  input:focus,select:focus{border-color:var(--accent)}
  input{width:220px}
  .stat{color:var(--muted);font-size:12px;margin-left:auto}
  .stat b{color:var(--text);font-weight:500}
  .wrap{background:var(--card);border:1px solid var(--line);border-radius:12px;
        overflow:auto;box-shadow:0 1px 3px rgba(28,37,48,.04)}
  table{border-collapse:collapse;width:100%}
  th{position:sticky;top:0;background:#F1F5F9;font-weight:500;font-size:12px;
     color:var(--muted);text-align:left;padding:9px 12px;
     border-bottom:1px solid var(--line);cursor:pointer;user-select:none;
     white-space:nowrap}
  th:hover{color:var(--accent)}
  td{padding:8px 12px;border-bottom:1px solid #F1F5F9;vertical-align:top}
  tr:hover td{background:#FAFCFF}
  tr.bad td{background:var(--warnbg)}
  .cn{font-weight:500}
  a.cn{color:var(--text);text-decoration:none;border-bottom:1px dashed #C7D2DE}
  a.cn:hover{color:var(--accent);border-bottom-color:var(--accent)}
  .en{color:var(--muted);font-size:12px;margin-left:6px}
  .num{font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}
  .el{display:inline-flex;align-items:center;gap:5px}
  .dot{width:7px;height:7px;border-radius:50%}
  .tag{display:inline-block;background:#EEF4FA;color:#3E6FA3;border-radius:4px;
       padding:1px 6px;font-size:11px;margin-right:4px}
  .miss{color:var(--warn);font-size:11px}
  .fx{color:#475569;font-size:12px}
  .tag{display:inline-block;background:#EEF4FA;color:#3E6FA3;border-radius:4px;
       padding:1px 5px;font-size:10px;margin-left:5px;font-weight:400}
  code{background:#F1F5F9;border-radius:3px;padding:1px 4px;font-size:11px}
  .fx b{color:var(--text);font-weight:500}
  .skin{color:var(--muted);font-size:11px;font-style:italic}
"""


def _page(title: str, subtitle: str, body: str, script: str) -> str:
    # 四个页面之间的导航条。角色查询是日常主入口，其余三个是体检用。
    nav = ('<div class="sub" style="margin:-6px 0 14px">'
           '<a href="character_atlas.html">角色查询</a> · '
           '<a href="character_table.html">角色表</a> · '
           '<a href="weapon_table.html">武器表</a> · '
           '<a href="echo_table.html">声骸表</a></div>')
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>{title}</title><style>{BASE_CSS}</style></head>
<body>
<h1>{title}</h1>
<div class="sub">{subtitle}</div>
{nav}
{body}
<script>
{script}
</script>
</body></html>"""


# ---------------------------------------------------------------- 武器页

def gen_weapon(conn: sqlite3.Connection) -> str:
    conn.row_factory = sqlite3.Row
    rows = []
    for r in conn.execute("""
        SELECT w.id, w.name_cn, w.name_en, w.rarity, wt.name_cn AS type,
               w.max_atk, w.sub_stat, w.sub_value_max, w.sub_is_percent,
               w.effect_name, w.effect_text, w.is_cosmetic,
               (SELECT COUNT(DISTINCT refine) FROM weapon_refine WHERE weapon_id = w.id) AS refines
        FROM weapon w LEFT JOIN weapon_type wt ON wt.id = w.weapon_type_id
        WHERE w.dataset_id = (SELECT MAX(id) FROM dataset)
        ORDER BY w.rarity DESC, w.name_cn
    """):
        d = dict(r)
        # 精炼文本在前端展开，这里只把参数带过去
        params = []
        for p in conn.execute(
                "SELECT slot, refine, value_text FROM weapon_refine "
                "WHERE weapon_id = ? ORDER BY slot, refine", (d["id"],)):
            if len(params) <= p["slot"]:
                params.append([None] * 5)
            params[p["slot"]][p["refine"] - 1] = p["value_text"]
        d["params"] = params
        d["fx1"] = render_effect(d["effect_text"], params, 1) if d["effect_text"] else ""
        d["fx5"] = render_effect(d["effect_text"], params, 5) if d["effect_text"] else ""
        rows.append(d)

    data = json.dumps(rows, ensure_ascii=False)
    body = """
<div class="bar">
  <input id="q" placeholder="搜索武器名 / 特效名 / 特效内容">
  <select id="rarity"><option value="">全部星级</option>
    <option value="5">5 星</option><option value="4">4 星</option></select>
  <select id="type"><option value="">全部类型</option></select>
  <select id="sub"><option value="">全部副属性</option></select>
  <label style="color:#64748B;font-size:12px">
    <input type="checkbox" id="noskin" checked style="width:auto;vertical-align:middle">
    隐藏外观投影</label>
  <span class="stat" id="stat"></span>
</div>
<div class="wrap"><table>
<thead><tr>
  <th data-k="name_cn">武器</th><th data-k="rarity" class="num">星级</th>
  <th data-k="type">类型</th><th data-k="max_atk" class="num">满级ATK</th>
  <th data-k="sub_stat">副属性</th><th data-k="effect_name">特效</th>
  <th>精炼1 效果</th>
</tr></thead><tbody id="tb"></tbody>
</table></div>"""

    script = f"""
const DATA = {data};
let sortKey='rarity', sortAsc=false;
function fill(id,key){{
  const s=document.getElementById(id);
  [...new Set(DATA.map(d=>d[key]))].filter(Boolean).sort().forEach(v=>{{
    const o=document.createElement('option'); o.value=v; o.textContent=v; s.appendChild(o);
  }});
}}
function render(){{
  const q=document.getElementById('q').value.trim().toLowerCase();
  const rar=document.getElementById('rarity').value;
  const typ=document.getElementById('type').value;
  const sub=document.getElementById('sub').value;
  const noskin=document.getElementById('noskin').checked;
  let rows=DATA.filter(d=>{{
    if(noskin && d.is_cosmetic) return false;
    if(rar && String(d.rarity)!==rar) return false;
    if(typ && d.type!==typ) return false;
    if(sub && d.sub_stat!==sub) return false;
    if(q){{
      const hay=[d.name_cn,d.name_en,d.effect_name,d.effect_text].join(' ').toLowerCase();
      if(!hay.includes(q)) return false;
    }}
    return true;
  }});
  rows.sort((a,b)=>{{
    let x=a[sortKey], y=b[sortKey];
    if(x==null) x=-Infinity; if(y==null) y=-Infinity;
    if(typeof x==='string') return x.localeCompare(y,'zh')*(sortAsc?1:-1);
    return (x-y)*(sortAsc?1:-1);
  }});
  document.getElementById('tb').innerHTML = rows.map(d=>{{
    const sv = d.sub_value_max==null ? '-' :
      (d.sub_is_percent ? d.sub_value_max+'%' : d.sub_value_max);
    const fx = d.is_cosmetic
      ? '<span class="skin">外观投影，无数值</span>'
      : (d.fx1 ? d.fx1.replace(/\\n/g,'<br>') : '<span class="miss">无特效</span>');
    return `<tr class="${{d.is_cosmetic?'':''}}">
      <td><span class="cn">${{d.name_cn}}</span><span class="en">${{d.name_en||''}}</span></td>
      <td class="num">${{d.rarity}}★</td>
      <td>${{d.type||'?'}}</td>
      <td class="num">${{d.max_atk==null?'-':d.max_atk}}</td>
      <td>${{d.sub_stat||'-'}} <span style="color:#64748B">${{sv}}</span></td>
      <td>${{d.effect_name?'<span class="tag">'+d.effect_name+'</span>':'-'}}</td>
      <td class="fx">${{fx}}</td>
    </tr>`;
  }}).join('');
  document.getElementById('stat').innerHTML =
    `显示 <b>${{rows.length}}</b> / ${{DATA.length}} 把`;
}}
document.querySelectorAll('th[data-k]').forEach(th=>th.onclick=()=>{{
  const k=th.dataset.k; sortAsc=(k===sortKey)?!sortAsc:false; sortKey=k; render();
}});
['q','rarity','type','sub','noskin'].forEach(id=>
  document.getElementById(id).addEventListener('input',render));
fill('type','type'); fill('sub','sub_stat');
render();
"""
    n = len(rows)
    n5 = sum(1 for r in rows if r["rarity"] == 5 and not r["is_cosmetic"])
    n4 = sum(1 for r in rows if r["rarity"] == 4 and not r["is_cosmetic"])
    sub_txt = (f"共 {n} 条：5★ {n5} · 4★ {n4} · 外观投影 "
               f"{sum(1 for r in rows if r['is_cosmetic'])} &nbsp;·&nbsp; "
               f"source: static.nanoka.cc / ww/{_dataset_version()} / zh &nbsp;·&nbsp; 满级（Lv90、精炼 1-5）")
    return _page("武器表数据检查", sub_txt, body, script)


# ---------------------------------------------------------------- 角色页

def gen_character(conn: sqlite3.Connection) -> str:
    conn.row_factory = sqlite3.Row
    rows = []
    for r in conn.execute("""
        SELECT ch.id, ch.game_id, ch.name_cn, ch.name_en, ch.code, ch.rarity,
               ch.hp_90, ch.atk_90, ch.def_90,
               e.name_cn AS element, w.name_cn AS weapon,
               (SELECT COUNT(*) FROM skill s WHERE s.character_id = ch.id) AS skills,
               (SELECT COUNT(*) FROM skill_param p JOIN skill s2 ON s2.id = p.skill_id
                 WHERE s2.character_id = ch.id) AS params,
               (SELECT COUNT(*) FROM chain c WHERE c.character_id = ch.id) AS chains,
               (SELECT GROUP_CONCAT(tag, '|') FROM character_tag t
                 WHERE t.character_id = ch.id) AS tags
        FROM character ch
        LEFT JOIN element e ON e.id = ch.element_id
        LEFT JOIN weapon_type w ON w.id = ch.weapon_id
        WHERE ch.dataset_id = (SELECT MAX(id) FROM dataset)
        ORDER BY ch.game_id
    """):
        d = dict(r)
        d["tags"] = (d["tags"] or "").split("|") if d["tags"] else []
        rows.append(d)

    data = json.dumps(rows, ensure_ascii=False)
    body = """
<div class="bar">
  <input id="q" placeholder="搜索中文名 / 英文名 / 代号">
  <select id="el"><option value="">全部元素</option></select>
  <select id="wp"><option value="">全部武器</option></select>
  <span class="stat" id="stat"></span>
</div>
<div class="wrap"><table>
<thead><tr>
  <th data-k="name_cn">角色</th><th data-k="element">元素</th><th data-k="weapon">武器</th>
  <th data-k="rarity" class="num">稀有</th><th data-k="hp_90" class="num">HP</th>
  <th data-k="atk_90" class="num">ATK</th><th data-k="def_90" class="num">DEF</th>
  <th data-k="skills" class="num">技能</th><th data-k="params" class="num">参数</th>
  <th data-k="chains" class="num">共鸣链</th><th>定位标签</th>
</tr></thead><tbody id="tb"></tbody>
</table></div>"""

    script = f"""
const DATA = {data};
const COLORS = {json.dumps(ELEMENT_COLORS, ensure_ascii=False)};
let sortKey='name_cn', sortAsc=true;
function bad(r){{ return r.def_90 < 500 || !r.name_en || r.params === 0 || r.chains !== 6; }}
function fill(id,key){{
  const s=document.getElementById(id);
  [...new Set(DATA.map(d=>d[key]))].filter(Boolean).sort().forEach(v=>{{
    const o=document.createElement('option'); o.value=v; o.textContent=v; s.appendChild(o);
  }});
}}
function render(){{
  const q=document.getElementById('q').value.trim().toLowerCase();
  const el=document.getElementById('el').value, wp=document.getElementById('wp').value;
  let rows=DATA.filter(r=>{{
    const hit=!q || [r.name_cn,r.name_en,r.code,r.game_id].some(v=>String(v||'').toLowerCase().includes(q));
    return hit && (!el||r.element===el) && (!wp||r.weapon===wp);
  }});
  rows.sort((a,b)=>{{
    let x=a[sortKey], y=b[sortKey];
    if(typeof x==='string') return x.localeCompare(y,'zh')*(sortAsc?1:-1);
    return ((x||0)-(y||0))*(sortAsc?1:-1);
  }});
  document.getElementById('tb').innerHTML = rows.map(r=>`
    <tr class="${{bad(r)?'bad':''}}">
      <td><a class="cn" href="characters/${{r.name_cn}}.html"
             title="打开 ${{r.name_cn}} 的详情页（面板 / 技能 / 共鸣链）">${{r.name_cn}}</a><span class="en">${{r.name_en||''}}</span>
          ${{r.code?'':'<span class="miss"> 无代号</span>'}}</td>
      <td><span class="el"><span class="dot" style="background:${{COLORS[r.element]||'#999'}}"></span>${{r.element||'?'}}</span></td>
      <td>${{r.weapon||'?'}}</td>
      <td class="num">${{r.rarity}}★</td>
      <td class="num">${{(r.hp_90||0).toFixed(0)}}</td>
      <td class="num">${{(r.atk_90||0).toFixed(0)}}</td>
      <td class="num">${{r.def_90<500?'<span class="miss">'+r.def_90+'</span>':(r.def_90||0).toFixed(0)}}</td>
      <td class="num">${{r.skills}}</td>
      <td class="num">${{r.params}}</td>
      <td class="num">${{r.chains===6?r.chains:'<span class="miss">'+r.chains+'</span>'}}</td>
      <td>${{r.tags.slice(0,3).map(t=>`<span class="tag">${{t}}</span>`).join('')}}</td>
    </tr>`).join('');
  document.getElementById('stat').innerHTML = `显示 <b>${{rows.length}}</b> / ${{DATA.length}} 个角色`;
}}
document.querySelectorAll('th[data-k]').forEach(th=>th.onclick=()=>{{
  const k=th.dataset.k; sortAsc=(k===sortKey)?!sortAsc:true; sortKey=k; render();
}});
['q','el','wp'].forEach(id=>document.getElementById(id).addEventListener('input',render));
fill('el','element'); fill('wp','weapon');
render();
"""
    n = len(rows)
    return _page("角色表数据检查",
                 f"共 {n} 个角色 &nbsp;·&nbsp; source: static.nanoka.cc / ww/{_dataset_version()} / zh "
                 f"&nbsp;·&nbsp; 满级（技能 Lv10、角色 Lv90）",
                 body, script)


# ---------------------------------------------------------------- 声骸页

def _echo_stats_html(conn: sqlite3.Connection) -> str:
    """
    声骸词条池（主词条 + 副词条）的只读表格。

    为什么服务端渲染、不走前端筛选：这是**规则**不是数据，一共 20 多行，
    永远不需要搜索排序。放进来是为了改 seed_echo_stats.sql 之后能立刻肉眼核对。
    """
    main = dao.list_main_stats(conn=conn)
    subs = dao.sub_stat_tiers(conn=conn)

    # 属性展示顺序：固定白值 → 双暴 → 治疗 → 属性伤害 → 效率 → 百分比
    order = ["攻击", "生命", "暴击率", "暴击伤害", "治疗效果加成",
             "冷凝伤害加成", "热熔伤害加成", "导电伤害加成", "气动伤害加成",
             "衍射伤害加成", "湮灭伤害加成", "共鸣效率",
             "攻击%", "生命%", "防御%"]
    by_stat: dict[str, dict[int, dao.MainStat]] = {}
    for m in main:
        by_stat.setdefault(m.stat, {})[m.cost] = m
    seen = [s for s in order if s in by_stat] + [s for s in by_stat if s not in order]

    def cell(m: dao.MainStat | None) -> str:
        if m is None:
            return '<td class="num" style="color:#B8C1CC">—</td>'
        tag = '<span class="tag">白值</span>' if m.is_fixed else ""
        return f'<td class="num">{m.display}{tag}</td>'

    main_rows = "".join(
        f'<tr><td class="cn">{s}</td>' + "".join(
            cell(by_stat[s].get(c)) for c in (4, 3, 1)) + "</tr>"
        for s in seen)

    # 副词条：档位数量不一致（8 或 4），所以按最宽的一行补空格
    sub_order = ["暴击率", "暴击伤害", "攻击%", "生命%", "防御%", "共鸣效率",
                 "固定生命", "固定攻击", "固定防御",
                 "普攻伤害加成", "重击伤害加成", "共鸣技能伤害加成", "共鸣解放伤害加成"]
    sub_order = [s for s in sub_order if s in subs] + [s for s in subs if s not in sub_order]
    width = max((len(v) for v in subs.values()), default=0)
    head = "".join(f'<th class="num">{i + 1}</th>' for i in range(width))
    sub_rows = "".join(
        f'<tr><td class="cn">{s}</td>' + "".join(
            f'<td class="num">{v:g}</td>' for v in subs[s])
        + "".join('<td class="num" style="color:#B8C1CC">—</td>'
                  for _ in range(width - len(subs[s]))) + "</tr>"
        for s in sub_order)

    return f"""
<h2 style="font-size:14px;font-weight:500;margin:0 0 6px">词条池（游戏全局规则）</h2>
<div class="sub" style="margin-bottom:10px">
  五星声骸 +25 口径 · 配表里没有这两张表的数据，是手工维护的
  （<code>storage/seed_echo_stats.sql</code>）· 主词条按 cost 分池，<b>副词条全 cost 通用</b>
</div>
<div class="wrap" style="margin-bottom:18px"><table>
<thead><tr><th style="width:130px">主词条</th><th class="num">4C</th><th class="num">3C</th>
<th class="num">1C</th></tr></thead>
<tbody>{main_rows}</tbody></table></div>
<div class="wrap" style="margin-bottom:26px"><table>
<thead><tr><th style="width:150px">副词条（{len(sub_order)} 种）</th>{head}</tr></thead>
<tbody>{sub_rows}</tbody></table></div>
"""


def gen_echo(conn: sqlite3.Connection) -> str:
    """
    声骸页分两块：上面套装（2/5 件效果），下面声骸本体（技能 + 所属套装）。

    为什么要分：套装是配队时先选的东西（"这套要不要凑 5 件"），
    声骸是凑完套装再挑的具体成员。两个问题、两个视图。
    """
    set_rows = dao.list_echo_sets(conn)
    echo_rows = dao.list_echoes(conn=conn)

    sets = [{
        "name": s.name_cn, "count": s.echo_count,
        "e2": s.effect_2 or "", "e5": s.effect_5 or "",
    } for s in set_rows]

    echoes = []
    for e in echo_rows:
        tiers = e.skill_param_rows or 0
        echoes.append({
            "name": e.name_cn, "code": e.code, "category": e.category,
            "intensity": e.intensity, "cost": e.cost, "sets": e.sets,
            "costSrc": e.cost_source or "",
            "rarity": e.rarity,
            "skill1": dao.render_template(e.skill_desc, e.skill_params, 1) if tiers else "",
            "skillN": dao.render_template(e.skill_desc, e.skill_params, tiers) if tiers > 1 else "",
            "tiers": tiers,
        })

    body = _echo_stats_html(conn) + """
<h2 style="font-size:14px;font-weight:500;margin:0 0 10px">套装（<span id="nset"></span>）</h2>
<div class="wrap" style="margin-bottom:26px"><table>
<thead><tr><th style="width:130px">套装</th><th style="width:70px" class="num">声骸数</th>
<th>2 件套</th><th>5 件套</th></tr></thead>
<tbody id="tset"></tbody></table></div>

<h2 style="font-size:14px;font-weight:500;margin:0 0 10px">声骸（<span id="necho"></span>）</h2>
<div class="bar">
  <input id="q" placeholder="搜索名称 / 套装 / 技能内容">
  <select id="cost"><option value="">全部 cost</option>
    <option value="4">4C</option><option value="3">3C</option>
    <option value="1">1C</option><option value="0">cost 未知</option></select>
  <select id="intensity"><option value="">全部强度</option></select>
  <select id="set"><option value="">全部套装</option></select>
  <span class="stat" id="stat"></span>
</div>
<div class="wrap"><table>
<thead><tr>
  <th data-k="name" style="width:150px">声骸</th>
  <th data-k="cost" class="num" style="width:60px">cost</th>
  <th data-k="intensity" style="width:80px">强度</th>
  <th data-k="category" style="width:120px">类别</th>
  <th style="width:140px">套装</th>
  <th>声骸技能（首档）</th>
</tr></thead><tbody id="tb"></tbody>
</table></div>"""

    script = f"""
const SETS = {json.dumps(sets, ensure_ascii=False)};
const DATA = {json.dumps(echoes, ensure_ascii=False)};
let sortKey='cost', sortAsc=false;

document.getElementById('nset').textContent = SETS.length;
document.getElementById('necho').textContent = DATA.length;
document.getElementById('tset').innerHTML = SETS.map(s=>`
  <tr>
    <td class="cn">${{s.name}}</td>
    <td class="num">${{s.count}}</td>
    <td class="fx">${{s.e2||'<span class="miss">缺</span>'}}</td>
    <td class="fx">${{s.e5||'<span class="miss">缺</span>'}}</td>
  </tr>`).join('');

function fill(id,key){{
  const s=document.getElementById(id);
  [...new Set(DATA.map(d=>d[key]))].filter(v=>v!=null&&v!=='').sort()
    .forEach(v=>{{const o=document.createElement('option');o.value=v;o.textContent=v;s.appendChild(o);}});
}}
function fillSets(){{
  const s=document.getElementById('set');
  [...new Set(DATA.flatMap(d=>d.sets))].filter(Boolean).sort()
    .forEach(v=>{{const o=document.createElement('option');o.value=v;o.textContent=v;s.appendChild(o);}});
}}
function render(){{
  const q=document.getElementById('q').value.trim().toLowerCase();
  const cost=document.getElementById('cost').value;
  const inten=document.getElementById('intensity').value;
  const set=document.getElementById('set').value;
  let rows=DATA.filter(d=>{{
    if(cost!=='' && String(d.cost??0)!==cost) return false;
    if(inten && d.intensity!==inten) return false;
    if(set && !d.sets.includes(set)) return false;
    if(q){{
      const hay=[d.name,d.category,d.sets.join(' '),d.skill1].join(' ').toLowerCase();
      if(!hay.includes(q)) return false;
    }}
    return true;
  }});
  rows.sort((a,b)=>{{
    let x=a[sortKey], y=b[sortKey];
    if(x==null) x=-1; if(y==null) y=-1;
    if(typeof x==='string') return x.localeCompare(y,'zh')*(sortAsc?1:-1);
    return (x-y)*(sortAsc?1:-1);
  }});
  document.getElementById('tb').innerHTML = rows.map(d=>`
    <tr>
      <td><span class="cn">${{d.name}}</span>
          <div style="color:#94A3B8;font-size:11px">${{d.code||''}}</div></td>
      <td class="num">${{d.cost==null?'<span class="miss">?</span>'
        :d.cost+'C'+(d.costSrc==='rank'?'<span class="tag" title="配表缺强度，按魔物等级推定">推定</span>':'')}}</td>
      <td>${{d.intensity||'<span class="miss">缺</span>'}}</td>
      <td style="color:#64748B">${{d.category||'-'}}</td>
      <td>${{d.sets.map(s=>`<span class="tag">${{s}}</span>`).join('')}}</td>
      <td class="fx">${{d.skill1||'<span class="miss">无技能文本</span>'}}</td>
    </tr>`).join('');
  document.getElementById('stat').innerHTML =
    `显示 <b>${{rows.length}}</b> / ${{DATA.length}} 个`;
}}
document.querySelectorAll('th[data-k]').forEach(th=>th.onclick=()=>{{
  const k=th.dataset.k; sortAsc=(k===sortKey)?!sortAsc:false; sortKey=k; render();
}});
['q','cost','intensity','set'].forEach(id=>
  document.getElementById(id).addEventListener('input',render));
fill('intensity','intensity'); fillSets();
render();
"""
    n4 = sum(1 for e in echoes if e["cost"] == 4)
    n3 = sum(1 for e in echoes if e["cost"] == 3)
    n1 = sum(1 for e in echoes if e["cost"] == 1)
    return _page("声骸与套装数据检查",
                 f"共 {len(echoes)} 个声骸 · {len(sets)} 个套装 &nbsp;·&nbsp; "
                 f"4C {n4} · 3C {n3} · 1C {n1} &nbsp;·&nbsp; "
                 f"source: static.nanoka.cc / ww/{_dataset_version()} / zh",
                 body, script)


def main() -> None:
    ap = argparse.ArgumentParser(description="生成角色/武器数据检查页")
    ap.add_argument("--weapon", action="store_true", help="只生成武器页")
    ap.add_argument("--char", action="store_true", help="只生成角色页")
    ap.add_argument("--echo", action="store_true", help="只生成声骸页")
    args = ap.parse_args()

    if not os.path.exists(DB):
        print(f"数据库不存在：{DB}\n先跑 build_combat_db.py")
        return
    os.makedirs(OUT_DIR, exist_ok=True)
    conn = sqlite3.connect(DB)

    want_both = not (args.weapon or args.char or args.echo)
    if want_both or args.weapon:
        html = gen_weapon(conn)
        path = os.path.join(OUT_DIR, "weapon_table.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"武器页：{path}（{os.path.getsize(path) / 1024:.0f} KB）")
    if want_both or args.char:
        html = gen_character(conn)
        path = os.path.join(OUT_DIR, "character_table.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"角色页：{path}（{os.path.getsize(path) / 1024:.0f} KB）")
    if want_both or args.echo:
        html = gen_echo(conn)
        path = os.path.join(OUT_DIR, "echo_table.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"声骸页：{path}（{os.path.getsize(path) / 1024:.0f} KB）")

    conn.close()


if __name__ == "__main__":
    main()
