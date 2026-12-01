"""
一个页面查所有角色：左侧列表，右侧详情，数据全嵌在 HTML 里，不联网不跳转。

为什么做成单页而不是 61 个文件
------------------------------
61 个独立页的问题是"查"起来太累：想对比两个角色得来回点、开两个标签。
而写轴 / 核对数据时的真实动作就是**反复横跳**——"琳奈这套面板多少，
爱弥斯呢"。所以做成左边一列随时切、右边立刻变。

代价是整个 HTML 有 2~3MB，首次打开慢半秒。本地读盘，可以接受。
"""

from __future__ import annotations

import json
import os

from modules.calc.core.panel import compute_panel
from modules.storage import connect, dao, repo_root
from modules.storage.connection import report_out_dir

# 生成物一律落在 out/report/，不进 docs/。
# docs/ 只放人写的文档（changelog / 设计稿），混进生成物以后就分不清
# 哪些是"删了没事"、哪些是"删了就丢"，git 里还会多出成片的 diff 噪音。
OUT = str(report_out_dir() / "character_atlas.html")

ELEMENT_COLOR = {
    "冷凝": "#7AB8D9", "热熔": "#E8734A", "导电": "#B08BD9",
    "气动": "#6FC9A8", "衍射": "#E8C88C", "湮灭": "#8B6B9E",
}

KIND_CN = {
    "dmg": "伤害", "concert": "协奏", "cd": "冷却",
    "energy": "共鸣能量", "sta": "耐力", "duration": "持续", "other": "其它",
}


def _weapon_payload(ch: dao.CharacterMeta, traits: list) -> list:
    """该角色能用的每把武器，各算一套面板（含/不含技能树两种口径）。"""
    out = []
    for w in dao.list_weapons(min_rarity=1, weapon_type=ch.weapon_type):
        if w.is_cosmetic or not w.max_atk:
            continue
        p = compute_panel(ch, w, traits)
        p0 = compute_panel(ch, w, traits, include_traits=False)
        out.append({
            "n": w.name_cn, "r": w.rarity, "atk": w.max_atk,
            "sub": w.sub_stat or "", "subV": w.sub_value or 0,
            "atkP": p.atk, "cr": p.crit_rate, "cd": p.crit_dmg, "er": p.energy_regen,
            "atkP0": p0.atk, "cr0": p0.crit_rate, "cd0": p0.crit_dmg, "er0": p0.energy_regen,
        })
    # 白值高的在前，同白值按稀有度
    out.sort(key=lambda x: (-x["atk"], -(x["r"] or 0)))
    return out


def _skill_payload(ch_name: str, conn) -> list:
    """按 slot 分组，每组带上参数行和描述。"""
    acts = dao.find_actions(ch_name, conn=conn)
    by_slot: dict[str, list] = {}
    for a in acts:
        by_slot.setdefault(a.slot, []).append({
            "label": a.label, "kind": KIND_CN.get(a.kind, a.kind),
            "v": a.effective, "hits": a.hits, "raw": a.kind,
        })
    out = []
    for sk in dao.list_skills(ch_name, conn=conn):
        out.append({
            "slot": sk.slot,
            "slotCn": dao.SLOT_CN.get(sk.slot, sk.slot),
            "name": sk.name or "",
            "desc": (sk.desc or "").replace("\n", " ").strip(),
            "params": by_slot.get(sk.slot, []),
        })
    return out


def build_payload() -> list:
    conn = connect(readonly=True)
    try:
        chars = dao.list_characters(conn=conn)
        out = []
        for ch in chars:
            traits = dao.list_traits(ch.name_cn, conn=conn)
            traits_agg: dict[str, float] = {}
            for t in traits:
                traits_agg[t.name] = round(traits_agg.get(t.name, 0.0) + t.value, 2)
            out.append({
                "name": ch.name_cn,
                "en": ch.name_en or "",
                "el": ch.element or "",
                "wp": ch.weapon_type or "",
                "rarity": ch.rarity,
                "hp": ch.hp_90, "atk": ch.atk_90, "def": ch.def_90,
                "traits": [{"n": k, "v": v} for k, v in traits_agg.items()],
                "weapons": _weapon_payload(ch, traits),
                "skills": _skill_payload(ch.name_cn, conn),
                "chains": [{"lv": c.level, "n": c.name, "d": (c.desc or "").replace("\n", " ")}
                           for c in dao.list_chains(ch.name_cn, conn=conn)],
            })
        return out
    finally:
        conn.close()


CSS = """
:root{--bg:#F7F9FC;--card:#FFF;--text:#1C2530;--muted:#64748B;--line:#E2E8F0;
      --accent:#3E6FA3;--warn:#C2410C;--warnbg:#FFF7ED;--sel:#EAF2FB}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--text);
     font-family:system-ui,-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;
     font-size:13px;line-height:1.6;display:flex;overflow:hidden}

aside{width:236px;flex:0 0 236px;background:var(--card);border-right:1px solid var(--line);
      display:flex;flex-direction:column;height:100vh}
aside .top{padding:14px 12px 8px;border-bottom:1px solid var(--line)}
aside h1{font-size:14px;font-weight:600;margin:0 0 9px}
aside input,aside select{width:100%;padding:6px 9px;border:1px solid var(--line);
      border-radius:7px;font-size:12.5px;font-family:inherit;color:var(--text);
      background:#fff;outline:none;margin-bottom:6px}
aside input:focus,aside select:focus{border-color:var(--accent)}
#list{overflow:auto;flex:1;padding:6px}
.item{display:flex;align-items:center;gap:7px;padding:6px 8px;border-radius:7px;
      cursor:pointer;font-size:12.5px}
.item:hover{background:#F5F8FC}
.item.sel{background:var(--sel);color:var(--accent);font-weight:500}
.item .dot{width:7px;height:7px;border-radius:50%;flex:0 0 7px}
.item .nm{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.item .st{color:#C8A24A;font-size:10px;letter-spacing:-1px}
#count{padding:0 12px 8px;color:var(--muted);font-size:11px}

main{flex:1;overflow:auto;padding:22px 26px 60px;height:100vh}
.empty{color:var(--muted);text-align:center;margin-top:120px;font-size:13px}
h2{font-size:12.5px;font-weight:500;color:var(--muted);margin:24px 0 8px;
   text-transform:uppercase;letter-spacing:.4px}
h2:first-of-type{margin-top:16px}
.head{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
.head .nm{font-size:20px;font-weight:600}
.head .meta{color:var(--muted);font-size:12px}
.dot{width:9px;height:9px;border-radius:50%;display:inline-block}
.cards{display:flex;gap:10px;flex-wrap:wrap}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;
      padding:10px 14px;min-width:124px;box-shadow:0 1px 2px rgba(28,37,48,.04)}
.card .k{font-size:11px;color:var(--muted)}
.card .v{font-size:18px;font-weight:600;font-variant-numeric:tabular-nums}
.card .n{font-size:10.5px;color:var(--muted)}
.wrap{background:var(--card);border:1px solid var(--line);border-radius:10px;
      overflow:auto;box-shadow:0 1px 2px rgba(28,37,48,.04)}
table{border-collapse:collapse;width:100%;white-space:nowrap}
th{background:#F1F5F9;font-weight:500;font-size:11.5px;color:var(--muted);text-align:left;
   padding:7px 11px;border-bottom:1px solid var(--line);position:sticky;top:0;z-index:1}
td{padding:6px 11px;border-bottom:1px solid #F1F5F9;vertical-align:top}
tr:last-child td{border-bottom:none}
tbody tr:hover td{background:#FAFCFF}
.num{font-variant-numeric:tabular-nums;text-align:right}
.cn{font-weight:500}
.muted{color:var(--muted)}
.tag{display:inline-block;background:#EEF4FA;color:#3E6FA3;border-radius:4px;
     padding:0 5px;font-size:10px;margin-left:5px}
.cur td{background:var(--sel)!important}
.fx{white-space:normal;color:#475569;font-size:12px;line-height:1.7;min-width:320px}
.ph{background:#FEF3C7;color:#92400E;border-radius:3px;padding:0 3px;font-size:11px}
.note{background:#F8FAFC;border:1px solid var(--line);border-radius:9px;
      padding:10px 13px;font-size:12px;color:#475569;line-height:1.75;margin:10px 0 4px}
.note.warn{background:var(--warnbg);border-color:#FED7AA;color:#9A3412}
.note b{color:inherit;font-weight:600}
code{background:#F1F5F9;border-radius:3px;padding:1px 4px;font-size:11px}
.wrow{cursor:pointer}
"""

JS = r"""
const DATA = __DATA__;
const COLOR = __COLORS__;
let cur = null, curW = 0;

const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

function ph(t){
  // 配表占位符 {0}{1} —— 标出来，别让人以为是真实数值
  if(!t) return '';
  const has = /\{\d+\}/.test(t);
  let h = esc(t).replace(/\{(\d+)\}/g, '<span class="ph">{$1}</span>');
  if(has) h += '<br><span class="muted">↑ 花括号里是<b>配表占位符</b>：这段数值解包源里没有，只能从游戏内读</span>';
  return h;
}
const num = (v, d=0) => v==null ? '—' : Number(v).toFixed(d).replace(/\.0+$/,'');

function renderList(){
  const q = $('q').value.trim().toLowerCase();
  const el = $('el').value, wp = $('wp').value;
  const rows = DATA.filter(d =>
    (!q || [d.name, d.en].some(v => v.toLowerCase().includes(q))) &&
    (!el || d.el===el) && (!wp || d.wp===wp));
  $('list').innerHTML = rows.map(d => `
    <div class="item ${cur&&cur.name===d.name?'sel':''}" data-n="${esc(d.name)}">
      <span class="dot" style="background:${COLOR[d.el]||'#999'}"></span>
      <span class="nm">${esc(d.name)}</span>
      <span class="st">${'★'.repeat(d.rarity||0)}</span>
    </div>`).join('') || '<div class="muted" style="padding:12px">没有匹配的角色</div>';
  $('count').textContent = `${rows.length} / ${DATA.length} 个角色`;
  $('list').querySelectorAll('.item').forEach(n =>
    n.onclick = () => { select(n.dataset.n); });
}

function cards(d, useTraits){
  const w = d.weapons[curW] || {};
  const suff = useTraits ? '' : '0';
  const atk = w['atkP'+suff], cr = w['cr'+suff], cd = w['cd'+suff], er = w['er'+suff];
  const c = (k,v,n)=>`<div class="card"><div class="k">${k}</div><div class="v">${v}</div><div class="n">${n}</div></div>`;
  const base = (d.atk||0) + (w.atk||0);
  const cm = 1 + (cr/100)*((cd/100)-1);
  return c('基础攻击', num(base,1), `角色 ${num(d.atk)} + 武器 ${num(w.atk,1)}`)
       + c('面板攻击', num(atk,1), `加成 ${num(((atk/base)-1)*100,1)}%`)
       + c('暴击率', num(cr,1)+'%', '基础 5%')
       + c('暴击伤害', num(cd,1)+'%', `期望 ×${cm.toFixed(3)}`)
       + c('共鸣效率', num(er,1)+'%', '基础 100%')
       + c('生命', num(d.hp), '角色面板')
       + c('防御', num(d.def), '角色面板');
}

function weaponTable(d){
  const rows = d.weapons.map((w,i) => `
    <tr class="wrow ${i===curW?'cur':''}" data-i="${i}">
      <td class="cn">${esc(w.n)}${i===curW?'<span class="tag">当前</span>':''}</td>
      <td class="muted">${'★'.repeat(w.r||0)}</td>
      <td class="num">${num(w.atk,1)}</td>
      <td>${w.sub?esc(w.sub)+' '+num(w.subV,2)+'%':'—'}</td>
      <td class="num">${num(w.atkP,1)}</td>
      <td class="num">${num(w.cr,1)}%</td>
      <td class="num">${num(w.cd,1)}%</td>
      <td class="num">${num(w.er,1)}%</td>
    </tr>`).join('');
  return `<div class="wrap"><table><thead><tr><th>武器</th><th>稀有</th>
    <th class="num">白值</th><th>副属性</th><th class="num">面板攻击</th>
    <th class="num">暴击</th><th class="num">暴伤</th><th class="num">充能</th>
    </tr></thead><tbody>${rows}</tbody></table></div>`;
}

function skillTable(d){
  return d.skills.map(s => {
    const title = `<h2>${esc(s.slotCn)}${s.name?' · '+esc(s.name):''}</h2>`;
    if(!s.params.length){
      return s.desc ? `${title}<div class="wrap"><div class="fx" style="padding:10px 12px">${ph(s.desc)}</div></div>` : '';
    }
    const rows = s.params.map(p => {
      const unit = p.raw==='dmg' ? '%' : (p.raw==='cd'||p.raw==='duration' ? 's' : '');
      const hits = p.hits>1 ? p.hits+' 段' : '';
      return `<tr><td>${esc(p.label)}</td><td class="muted">${p.kind}</td>
        <td class="num">${p.v==null?'—':num(p.v,2)+unit}</td>
        <td class="muted">${hits}</td></tr>`;
    }).join('');
    const desc = s.desc ? `<tr><td colspan="4" class="fx" style="border-top:1px dashed var(--line)">${ph(s.desc)}</td></tr>` : '';
    return `${title}<div class="wrap"><table><thead><tr><th>参数</th><th>类型</th>
      <th class="num">满级值</th><th>段数</th></tr></thead><tbody>${rows}${desc}</tbody></table></div>`;
  }).join('');
}

function chainTable(d){
  if(!d.chains.length) return '';
  const rows = d.chains.map(c => `<tr><td class="num muted">${c.lv}</td>
    <td class="cn">${esc(c.n)}</td><td class="fx">${ph(c.d)}</td></tr>`).join('');
  return `<h2>共鸣链</h2><div class="wrap"><table><thead><tr>
    <th class="num">层</th><th>名称</th><th>效果</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function traitTable(d){
  if(!d.traits.length) return '';
  const rows = d.traits.map(t => `<tr><td>${esc(t.n)}</td>
    <td class="num">+${num(t.v,2)}%</td></tr>`).join('');
  return `<h2>技能树属性节点（合计）</h2><div class="wrap"><table><thead>
    <tr><th>属性</th><th class="num">合计</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function render(){
  if(!cur){ $('detail').innerHTML = '<div class="empty">← 左边选一个角色</div>'; return; }
  const d = cur;
  $('detail').innerHTML = `
    <div class="head">
      <span class="dot" style="background:${COLOR[d.el]||'#999'}"></span>
      <span class="nm">${esc(d.name)}</span>
      <span class="meta">${esc(d.en)}</span>
      <span class="meta">· ${esc(d.el)} · ${esc(d.wp)} · ${'★'.repeat(d.rarity||0)}</span>
    </div>
    <h2>面板 · 含技能树属性</h2>
    <div class="cards">${cards(d, true)}</div>
    <div class="note warn"><b>这个口径需要确认。</b>不确定解包的 <code>atk_90</code> 是否已包含
      技能树属性节点，所以两种都算（下面武器表只显示"含"的口径）。
      打开游戏角色详情对一下攻击和暴击，哪个对得上就统一用哪个。</div>
    <h2>面板 · 不含技能树属性</h2>
    <div class="cards">${cards(d, false)}</div>
    <h2>同类型武器（点一行切换面板）</h2>
    ${weaponTable(d)}
    <div class="note"><b>还没算进去的：</b>声骸主副词条、套装效果、共鸣链、固有技能。
      前三样依赖实际配装或数值未结构化。<b>技能树属性</b>已在"含"的口径里。</div>
    ${skillTable(d)}
    ${chainTable(d)}
    ${traitTable(d)}`;

  $('detail').querySelectorAll('.wrow').forEach(n => n.onclick = () => {
    curW = +n.dataset.i; render();
  });
}

function select(name){
  cur = DATA.find(d => d.name === name) || null;
  curW = 0;
  renderList(); render();
}

function init(){
  $('el').innerHTML = '<option value="">全部元素</option>' +
    [...new Set(DATA.map(d=>d.el))].filter(Boolean).sort()
      .map(v=>`<option value="${esc(v)}">${esc(v)}</option>`).join('');
  $('wp').innerHTML = '<option value="">全部武器</option>' +
    [...new Set(DATA.map(d=>d.wp))].filter(Boolean).sort()
      .map(v=>`<option value="${esc(v)}">${esc(v)}</option>`).join('');
  $('q').oninput = renderList;
  $('el').onchange = renderList;
  $('wp').onchange = renderList;
  renderList(); render();
  select(DATA[0] && DATA[0].name);
}
init();
"""

HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>角色数据 · 全库</title><style>__CSS__</style></head>
<body>
<aside>
  <div class="top">
    <h1>角色数据</h1>
    <input id="q" placeholder="搜索中文名 / 英文名">
    <select id="el"></select>
    <select id="wp"></select>
  </div>
  <div id="count"></div>
  <div id="list"></div>
</aside>
<main id="detail"></main>
<script>__JS__</script>
</body></html>"""


def render() -> str:
    data = build_payload()
    js = JS.replace("__DATA__", json.dumps(data, ensure_ascii=False)) \
           .replace("__COLORS__", json.dumps(ELEMENT_COLOR, ensure_ascii=False))
    return HTML.replace("__CSS__", CSS).replace("__JS__", js)


def write() -> str:
    page = render()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(page)
    return OUT
