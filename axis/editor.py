"""
轴编辑器：单页 HTML，选配队 → 折叠动作树 → 拖到时间轴 → 导出 JSON。

三条硬规矩（都是踩过才知道的）
------------------------------
1. **动作树从数据库建，不从图标目录建**。图标只是素材，覆盖不全（56 个角色里
   8 个连一张都没有，漂泊者就是），拿它当数据源会得出"这个角色只有跳跃"这种结论。
   数据库里 61 个角色每个都有 15~30 条动作，那才是权威。
2. **图标内联成 data URI**。页面可能被 http 服（预览面板）打开，也可能被
   file:// 打开，相对路径在 http 下必然 404 —— 上一版"图标全裂"就是这么来的。
   内联之后两种打开方式都对，代价是 HTML 大几百 KB。
3. **拖拽的归属跟着动作走，不跟着泳道走**。赞妮的普攻丢到菲比的泳道上它还该是
   赞妮的动作，否则会造出"菲比用赞妮的动作"这种不存在的步。

名字从哪来
----------
库里的 `label` 就是官方动作名（`普攻·爱弥斯第三段伤害`）。这就是之前一直缺的
"动作身份"—— 编辑器让它变成显式数据：导出的每一步都带 `action`，账本和转换器
以后都不用再猜。
"""

from __future__ import annotations

import base64
import io
import json
import os
import re

from storage import dao

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICON_DIR = os.path.join(ROOT, "data", "icons", "characters")

ELEMENT_COLOR = {"冷凝": "#5BC8FF", "热熔": "#FF6B3D", "导电": "#B18CFF",
                 "气动": "#58E0B0", "衍射": "#FFD24A", "湮灭": "#C0479E"}

#: 槽位 -> (分类名, 剧本动作类型)。顺序就是左栏分类的显示顺序。
SLOT_META = [
    ("basic", "普攻", "basic"),
    ("skill", "共鸣技能", "skill"),
    ("ult", "共鸣解放", "ult"),
    ("forte", "共鸣回路", "execution"),
    ("intro", "变奏", "intro"),
]

#: 库里没有、但剧本要用的固定动作（声骸看装备，跳跃/闪避没有倍率条目）
SYNTHETIC = [("声骸技能", "echo"), ("跳跃", "jump"), ("闪避", "dodge")]

#: 槽位 -> (图标子目录, 文件名前缀)。只用来配"示意图"，不承担身份。
ICON_DIRS = {"basic": "normal_attack", "skill": "resonance_skill",
             "ult": "resonance_liberation", "forte": "forte_circuit",
             "intro": "character", "echo": "echo", "jump": "jump",
             "dodge": "dodge"}

_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7}

#: 库里有些条目 `kind='dmg'` 但根本不是伤害 —— 「普攻倍率提升 25%」被当成一招列出来，
#: 排轴时会以为能打 25% 倍率。用黑名单挡掉：全库 1229 条 dmg 里只有 39 条不以
#: 「伤害」结尾，其中一半是真伤害（`月环·闪避反击`），所以只能按关键词排，
#: 不能按"必须含伤害"这种白名单（会误杀）。
NOT_DAMAGE = ("倍率提升", "增加倍率", "盾量", "上限", "层数", "持续时间",
              "冷却", "消耗", "回复", "能量")

#: 从技能描述里抠状态：「进入灼焰形态」= 这招给状态，「处于灼焰形态时」= 这招要状态。
_RE_GRANT = re.compile(r"进入([\u4e00-\u9fa5·]{2,8}?)(?:形态|状态)")
# 「形态/状态」不能省 —— 省了就会把「处于编队时」抓成状态要求（赞妮踩过）
# 只认「进入 X 形态/状态」这一种确定形状。
#
# 试过抓「需要什么状态」（`处于X形态期间` / `X形态时`），结果全是垃圾：
# 「需射伤害并进入格挡」「需·星屑共振」—— 中文技能描述里形态/状态出现的
# 位置太杂，正则拿不到主语边界。而乱码标签比没有标签更糟（用户会以为数据错了）。
# 「需要什么状态」这一步留给人工标注或 LLM 抽取，不在正则里硬凑。


def is_damage(label: str) -> bool:
    return not any(k in (label or "") for k in NOT_DAMAGE)


def states_of(desc: str | None) -> list[str]:
    """这招**进入**哪些形态/状态。"""
    if not desc:
        return []
    return sorted(set(_RE_GRANT.findall(desc)))


def _seg_no(label: str) -> int:
    """`普攻·爱弥斯第三段伤害` -> 3。不是"第 N 段"的返回 99，排到后面。"""
    m = re.search(r"第([一二三四五六七])段", label or "")
    return _CN_NUM.get(m.group(1), 99) if m else 99


# ------------------------------------------------------------------ 图片内联

def _inline_png(path: str, size: int) -> str:
    """
    缩到 size 见方并转成 data URI。失败返回空串 —— 调用方会退回"文字块"，
    绝不输出一个会 404 的 src（那正是上一版"图标全裂"的原因）。
    """
    if not os.path.exists(path):
        return ""
    try:
        from PIL import Image
    except ImportError:                 # 没装 Pillow 就原样内联，别缩
        with open(path, "rb") as f:
            return "data:image/png;base64," + base64.b64encode(f.read()).decode()
    try:
        im = Image.open(path).convert("RGBA")
        im.thumbnail((size, size), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=True)
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return ""


def _icon_for(en: str, slot: str, idx: int) -> str:
    """第 idx 个动作配这个槽位的第 idx 张图标（只求形似，身份靠 action 字段）。"""
    sub = ICON_DIRS.get(slot)
    if not sub:
        return ""
    directory = os.path.join(ICON_DIR, en, sub)
    if not os.path.isdir(directory):
        return ""
    files = [f for f in os.listdir(directory) if f.endswith(".png")]
    if not files:
        return ""

    def num(f: str) -> int:
        m = re.search(r"_(\d+)\.png$", f)
        return int(m.group(1)) if m else 1

    files.sort(key=num)
    return _inline_png(os.path.join(directory, files[min(idx, len(files) - 1)]), 44)


# ------------------------------------------------------------------ 数据组装

def build_payload() -> dict:
    characters = []
    for c in dao.list_characters():
        en = c.name_en
        if not en:
            continue
        # 漂泊者四个形态的 name_en 是 `Rover: Spectro` 这种带冒号的，
        # 既不是合法目录名（Windows 不许冒号），也找不到图 —— 取冒号前那段。
        # 后果是四个形态共用 `Rover/` 一套图（那套目前还是空的），先保证路径合法。
        icon_en = en.split(":")[0].strip()
        skills = {s.slot: s for s in dao.list_skills(c.name_cn)}
        cats = []
        for slot, label, action_type in SLOT_META:
            rows = [a for a in dao.find_actions(c.name_cn, slot=slot, kind="dmg")
                    if a.effective and is_damage(a.label)]
            if not rows:
                continue
            rows.sort(key=lambda a: (_seg_no(a.label), a.label))
            desc = (skills.get(slot).desc if skills.get(slot) else None) or ""
            grants = states_of(desc)
            # 状态持续多久是**解包参数**（kind='duration'），不是从描述里猜的
            lasting = [f"{a.label.replace('持续时间', '')} {a.effective:g}s"
                       for a in dao.find_actions(c.name_cn, slot=slot, kind="duration")
                       if a.effective and ("形态" in a.label or "状态" in a.label)]
            flat = re.sub(r"<[^>]+>", "", desc).replace("\n", " ")
            items = [{
                "action": a.label,
                "label": a.label.replace("伤害", ""),
                "type": action_type,
                "motion": round(a.effective, 2),
                "icon": _icon_for(icon_en, slot, i),
                # 悬停要知道这招干嘛用的 —— 只说倍率等于什么都没说
                "desc": flat[:240],
            } for i, a in enumerate(rows)]
            cats.append({"label": label, "items": items,
                         "skill": skills.get(slot).name if skills.get(slot) else "",
                         "grants": grants, "lasting": lasting})

        for label, action_type in SYNTHETIC:
            icon = _inline_png(
                os.path.join(ICON_DIR, icon_en, ICON_DIRS[action_type],
                             f"{action_type}.png"), 44)
            cats.append({"label": label, "items": [{
                "action": label, "label": label, "type": action_type,
                "motion": 0.0, "icon": icon}]})

        characters.append({
            "en": en, "cn": c.name_cn, "element": c.element or "",
            "color": ELEMENT_COLOR.get(c.element or "", "#6B7C93"),
            # 只有 8 个角色有真头像（avatar.png）。试过拿 intro.png 兜底，
            # 但那是变奏的**技能图标**（白描剪影），放进人物格子像加载失败，
            # 不如统一的"元素色 + 名字首字"干净。真头像要单独补一批。
            "avatar": _inline_png(os.path.join(ICON_DIR, icon_en, "character", "avatar.png"), 72),
            "cats": cats,
        })
    return {"characters": characters}


HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>排轴编辑器</title><style>__CSS__</style></head>
<body>
<div class="app">
  <aside class="side">
    <div class="brand">排轴编辑器</div>
    <div id="pick"><button id="btnPick" class="big">＋ 选择配队</button>
      <p class="hint">选 3 个角色，展开分类把动作拖到右边时间轴上</p></div>
    <div id="cards"></div>
  </aside>
  <main class="main">
    <div class="bar">
      <button id="btnImport">导入</button>
      <button id="btnExport">导出 JSON</button>
      <button id="btnClear">清空</button>
      <span id="stat" class="stat"></span>
      <span class="tip">双击方块删除 · 拖方块可插入</span>
    </div>
    <div class="chart">
      <div class="ticks" id="ticks"></div>
      <div id="lanes"></div>
      <div class="legend" id="legend"></div>
    </div>
    <div class="empty" id="emptyHint">左边选好角色后，把动作拖到这里</div>
    <input type="file" id="fileIn" accept=".json" hidden>
  </main>
</div>

<div class="mask" id="mask">
  <div class="modal">
    <div class="modal-h"><b>选择配队</b><span class="hint">点角色填入当前槽位</span>
      <button id="btnClose" class="x">✕</button></div>
    <div class="slots" id="slots"></div>
    <div class="search"><input id="q" placeholder="搜角色名 / 英文名"></div>
    <div class="grid" id="grid"></div>
    <div class="modal-f"><button id="btnDone" class="primary">完成</button></div>
  </div>
</div>
<script>const P = __DATA__;__JS__</script>
</body></html>"""

CSS = """
:root{--bg:#12161d;--panel:#1B2029;--lane:#232A35;--text:#E6E8EC;
      --muted:#8A94A6;--line:#2C3542;--gold:#E8C88C}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--text);overflow:hidden;
     font-family:system-ui,-apple-system,'Microsoft YaHei',sans-serif;font-size:13px}
.app{display:flex;height:100vh}
.side{width:300px;flex:0 0 300px;background:var(--panel);border-right:1px solid var(--line);
      display:flex;flex-direction:column;overflow-y:auto}
.brand{padding:18px 18px 12px;font-size:15px;font-weight:600;letter-spacing:.5px}
#pick{padding:8px 18px 24px}
.big{width:100%;padding:14px;background:transparent;color:var(--gold);
     border:1px dashed var(--gold);border-radius:10px;font-size:14px;cursor:pointer}
.big:hover{background:rgba(232,200,140,.08)}
.hint{color:var(--muted);font-size:12px;line-height:1.7;margin:10px 0 0}
.card{border-top:1px solid var(--line);padding:10px 12px}
.card-h{display:flex;align-items:center;gap:10px}
.av{border-radius:8px;object-fit:cover;background:var(--lane);flex:0 0 auto}
.fb{display:flex;align-items:center;justify-content:center;border-radius:8px;font-weight:600}
.nm{flex:1;min-width:0}
.nm b{display:block;font-size:13px;font-weight:500}
.nm span{color:var(--muted);font-size:11px}
.rm{background:none;border:none;color:var(--muted);cursor:pointer;font-size:14px;padding:4px}
.rm:hover{color:var(--text)}
details{margin:5px 0 0}
summary{cursor:pointer;color:var(--muted);font-size:12px;padding:4px 2px;list-style:none}
summary::-webkit-details-marker{display:none}
summary:before{content:'\\25B8';display:inline-block;width:12px;transition:transform .12s}
.need{color:#E8A33C;font-size:11px;margin-left:4px}
.give{color:#6FA38C;font-size:11px;margin-left:4px}
details[open]>summary:before{transform:rotate(90deg)}
.items{display:flex;flex-direction:column;gap:2px;padding:4px 0 4px 14px}
.it{display:flex;align-items:center;gap:8px;padding:3px 6px;border-radius:7px;
    background:var(--lane);cursor:grab;border:1px solid transparent}
.it:hover{border-color:var(--gold)}
.it .ic{width:26px;height:26px;border-radius:5px;object-fit:contain;flex:0 0 auto}
.it .nm2{flex:1;min-width:0;font-size:11.5px;white-space:nowrap;overflow:hidden;
         text-overflow:ellipsis}
.it .mo{color:var(--muted);font-size:11px;font-variant-numeric:tabular-nums}
.main{flex:1;display:flex;flex-direction:column;min-width:0}
.bar{display:flex;align-items:center;gap:10px;padding:12px 18px;border-bottom:1px solid var(--line)}
.bar button{background:var(--lane);color:var(--text);border:1px solid var(--line);
            border-radius:7px;padding:6px 12px;font-size:12px;cursor:pointer}
.bar button:hover{border-color:var(--gold);color:var(--gold)}
.stat{color:var(--gold);font-size:12px;margin-left:6px}
.tip{color:var(--muted);font-size:11px;margin-left:auto}
.chart{flex:1;overflow:auto;padding:10px 18px 0}
.ticks{position:relative;height:20px;margin-left:106px;border-bottom:1px solid var(--line)}
.ticks span{position:absolute;top:2px;color:var(--muted);font-size:11px;transform:translateX(-50%)}
.row{display:flex;align-items:center;height:56px}
.who{width:106px;flex:0 0 106px;display:flex;align-items:center;gap:7px;font-size:12px}
.who .av{width:24px;height:24px}
.who .fb{width:24px;height:24px;font-size:11px}
.lane{position:relative;flex:1;height:40px;background:var(--lane);border-radius:6px}
.blk{position:absolute;top:3px;height:34px;border-radius:5px;cursor:grab;
     display:flex;align-items:center;justify-content:center;overflow:hidden;
     border:1px solid rgba(0,0,0,.25)}
.blk img{width:26px;height:26px;pointer-events:none;object-fit:contain}
.blk .tx{font-size:10px;color:#12161d;font-weight:600;pointer-events:none;
         white-space:nowrap;padding:0 3px}
.blk.drag{opacity:.35}
.blk:hover{outline:1px solid var(--gold)}
.legend{display:flex;gap:16px;margin:10px 0 24px 106px;color:var(--muted);font-size:12px}
.legend i{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:5px}
.empty{color:var(--muted);font-size:13px;text-align:center;padding:40px 0}
.mask{position:fixed;inset:0;background:rgba(4,6,9,.72);display:none;
      align-items:center;justify-content:center;z-index:20}
.mask.on{display:flex}
.modal{width:660px;max-height:82vh;background:var(--panel);border:1px solid var(--line);
       border-radius:14px;display:flex;flex-direction:column;overflow:hidden}
.modal-h{display:flex;align-items:center;gap:10px;padding:14px 18px;border-bottom:1px solid var(--line)}
.modal-h .hint{margin:0;flex:1}
.x{background:none;border:none;color:var(--muted);font-size:15px;cursor:pointer}
.slots{display:flex;gap:10px;padding:14px 18px}
.slot{flex:1;height:62px;border:1px dashed var(--line);border-radius:10px;
      display:flex;align-items:center;gap:8px;padding:8px;cursor:pointer}
.slot.on{border-color:var(--gold);background:rgba(232,200,140,.06)}
.slot .av{width:34px;height:34px}
.slot .fb{width:34px;height:34px;font-size:14px}
.slot .ph{color:var(--muted);font-size:12px}
.search{padding:0 18px 8px}
.search input{width:100%;background:var(--lane);border:1px solid var(--line);color:var(--text);
              border-radius:8px;padding:8px 10px;font-size:12px;outline:none}
.grid{flex:1;overflow-y:auto;padding:6px 18px 14px;display:grid;
      grid-template-columns:repeat(auto-fill,minmax(92px,1fr));gap:8px}
.cell{display:flex;flex-direction:column;align-items:center;gap:6px;padding:8px 4px;
      border:1px solid var(--line);border-radius:10px;cursor:pointer;background:var(--lane)}
.cell:hover{border-color:var(--gold)}
.cell.sel{border-color:var(--gold);background:rgba(232,200,140,.1)}
.cell img{width:48px;height:48px;border-radius:10px;object-fit:cover}
.cell .fb2{width:48px;height:48px;border-radius:10px;display:flex;align-items:center;
           justify-content:center;font-size:17px;font-weight:600}
.cell span{font-size:11.5px;text-align:center;line-height:1.2}
.modal-f{padding:12px 18px;border-top:1px solid var(--line);text-align:right}
.primary{background:var(--gold);color:#1B2029;border:none;border-radius:8px;
         padding:8px 20px;font-size:13px;font-weight:600;cursor:pointer}
"""

JS = """
const el = s => document.querySelector(s);
let team = [null, null, null];
let steps = [];                 // {char: 槽位, type, action, label, motion, icon}
let pickSlot = 0;
const COLORS = ['#E8C88C', '#6B8CB0', '#5F8A79'];
const DUR = {basic:290, heavy:700, skill:520, ult:1100, echo:520,
             execution:600, jump:280, dodge:320, intro:500};

const initials = cn => cn.replace(/·.*$/, '').slice(0, 1);
const dur = t => DUR[t] || 300;
function face(c, size){
  if (c.avatar) return `<img class="av" style="width:${size}px;height:${size}px" src="${c.avatar}">`;
  return `<div class="fb" style="width:${size}px;height:${size}px;font-size:${Math.round(size*0.42)}px;`
       + `background:${c.color}22;color:${c.color}">${initials(c.cn)}</div>`;
}

// ---------- 左栏：三个角色 + 折叠动作树（内容来自数据库） ----------
function renderSide(){
  el('#pick').style.display = team.every(v => v === null) ? 'block' : 'none';
  const box = el('#cards'); box.innerHTML = '';
  team.forEach((idx, slot) => {
    if (idx === null) return;
    const c = P.characters[idx];
    const card = document.createElement('div');
    card.className = 'card';
    card.innerHTML = `<div class="card-h">${face(c, 34)}
        <div class="nm"><b>${c.cn}</b><span>${c.element} · 槽位 ${slot + 1}</span></div>
        <button class="rm" title="移出配队">✕</button></div>`;
    card.querySelector('.rm').onclick = () => {
      team[slot] = null;
      steps = steps.filter(s => s.char !== slot);
      renderSide(); render();
    };
    const cats = document.createElement('div');
    c.cats.forEach((cat, ci) => {
      const d = document.createElement('details');
      const parts = [];
      if (cat.grants && cat.grants.length) parts.push("给 " + cat.grants.join("/"));
      if (cat.lasting && cat.lasting.length) parts.push(cat.lasting.join("/"));
      const badge = parts.length ? ` <span class="give">${parts.join(" · ")}</span>` : "";
      d.innerHTML = `<summary>${cat.label}（${cat.items.length}）${badge}</summary>
        <div class="items">${cat.items.map((it, i) => {
          const icon = it.icon
            ? `<img class="ic" src="${it.icon}">`
            : `<div class="fb" style="width:26px;height:26px;font-size:10px;
                 background:${c.color}22;color:${c.color}">${it.label.slice(-2)}</div>`;
          const tip = `${it.action}${it.motion ? " · " + it.motion + "%" : ""}`
                    + (cat.skill ? `\n【${cat.skill}】` : "")
                    + (it.desc ? `\n${it.desc}` : "");
          return `<div class="it" draggable="true" data-slot="${slot}" data-cat="${ci}" data-i="${i}"
                       title="${tip}">
                    ${icon}<span class="nm2">${it.label}</span>
                    ${it.motion ? `<span class="mo">${it.motion}%</span>` : ''}</div>`;
        }).join('')}</div>`;
      cats.appendChild(d);
    });
    card.appendChild(cats);
    box.appendChild(card);
  });
  box.querySelectorAll('.it').forEach(node => {
    node.addEventListener('dragstart', e => {
      const c = P.characters[team[+node.dataset.slot]];
      const item = c.cats[+node.dataset.cat].items[+node.dataset.i];
      e.dataTransfer.setData('text/plain',
        JSON.stringify({kind: 'new', slot: +node.dataset.slot, item}));
      e.dataTransfer.effectAllowed = 'copy';
    });
  });
}

// ---------- 时间轴 ----------
function layout(){
  let t = 0; const out = [];
  steps.forEach(s => { const d = dur(s.type); out.push({s, start: t, end: t + d}); t += d; });
  return {rows: out, total: t || 1};
}
function render(){
  const {rows, total} = layout();
  const lanes = el('#lanes'); lanes.innerHTML = '';
  team.forEach((idx, slot) => {
    if (idx === null) return;
    const c = P.characters[idx];
    const row = document.createElement('div');
    row.className = 'row';
    row.innerHTML = `<div class="who">${face(c, 22)}${c.cn}</div>
      <div class="lane" data-slot="${slot}"></div>`;
    lanes.appendChild(row);
  });
  rows.forEach((r, i) => {
    const lane = lanes.querySelector(`.lane[data-slot="${r.s.char}"]`);
    if (!lane) return;
    const b = document.createElement('div');
    b.className = 'blk';
    b.draggable = true;
    b.style.left = (r.start / total * 100) + '%';
    b.style.width = Math.max(0.7, (r.end - r.start) / total * 100) + '%';
    b.style.background = COLORS[r.s.char % 3];
    b.title = `${r.s.label} · ${r.s.action} · ${dur(r.s.type)}ms · ${(r.start/1000).toFixed(2)}s`;
    b.innerHTML = r.s.icon ? `<img src="${r.s.icon}">`
                           : `<span class="tx">${r.s.label.slice(0, 4)}</span>`;
    b.addEventListener('dragstart', e => {
      e.dataTransfer.setData('text/plain', JSON.stringify({kind: 'move', from: i}));
      b.classList.add('drag');
    });
    b.addEventListener('dragend', () => b.classList.remove('drag'));
    b.addEventListener('dblclick', () => { steps.splice(i, 1); render(); });
    lane.appendChild(b);
  });
  el('#ticks').innerHTML = ticks(total);
  el('#stat').textContent = steps.length ? `${steps.length} 步 · ${(total/1000).toFixed(1)}s` : '';
  el('#emptyHint').style.display = steps.length ? 'none' : 'block';
  el('#legend').innerHTML = team.map((idx, slot) => idx === null ? '' :
    `<span><i style="background:${COLORS[slot%3]}"></i>${P.characters[idx].cn}</span>`).join('');
}
function ticks(total){
  const s = total / 1000, step = s <= 10 ? 1 : (s <= 30 ? 5 : 10);
  let out = '', sec = 0;
  while (sec * 1000 <= total) {
    out += `<span style="left:${(sec*1000/total*100).toFixed(2)}%">${sec}s</span>`;
    sec += step;
  }
  return out;
}
function bindDrop(){
  const host = el('#lanes');
  host.addEventListener('dragover', e => e.preventDefault());
  host.addEventListener('drop', e => {
    e.preventDefault();
    let p; try { p = JSON.parse(e.dataTransfer.getData('text/plain')); } catch { return; }
    const laneEl = e.target.closest('.lane');
    if (!laneEl) return;
    const {rows, total} = layout();
    const rect = laneEl.getBoundingClientRect();
    const x = (e.clientX - rect.left) / rect.width * total;
    let at = rows.findIndex(r => x < (r.start + r.end) / 2);
    if (at < 0) at = steps.length;

    if (p.kind === 'new') {
      // 归属跟着动作走，不跟着泳道走 —— 赞妮的动作永远落在赞妮那行
      steps.splice(at, 0, {char: p.slot, type: p.item.type, action: p.item.action,
                           label: p.item.label, motion: p.item.motion,
                           icon: p.item.icon});
    } else {
      const [moved] = steps.splice(p.from, 1);
      steps.splice(p.from < at ? at - 1 : at, 0, moved);
    }
    render();
  });
}

// ---------- 配队弹窗 ----------
function openPicker(){
  pickSlot = team.findIndex(v => v === null);
  if (pickSlot < 0) pickSlot = 0;
  el('#mask').classList.add('on');
  el('#q').value = ''; drawSlots(); drawGrid('');
}
function drawSlots(){
  el('#slots').innerHTML = team.map((idx, i) => {
    const c = idx === null ? null : P.characters[idx];
    return `<div class="slot ${i === pickSlot ? 'on' : ''}" data-i="${i}">
      ${c ? face(c, 34) : ''}<span class="ph">${c ? c.cn : '空槽位'}</span></div>`;
  }).join('');
  el('#slots').querySelectorAll('.slot').forEach(s => {
    s.onclick = () => { pickSlot = +s.dataset.i; drawSlots(); };
  });
}
function drawGrid(q){
  const kw = q.trim().toLowerCase();
  el('#grid').innerHTML = P.characters.map((c, i) => {
    if (kw && !(c.cn.includes(kw) || c.en.toLowerCase().includes(kw))) return '';
    const tile = c.avatar ? `<img src="${c.avatar}">`
      : `<div class="fb2" style="background:${c.color}22;color:${c.color}">${initials(c.cn)}</div>`;
    return `<div class="cell ${team.includes(i) ? 'sel' : ''}" data-i="${i}">
      ${tile}<span>${c.cn}</span></div>`;
  }).join('');
  el('#grid').querySelectorAll('.cell').forEach(cell => {
    cell.onclick = () => {
      const i = +cell.dataset.i;
      team = team.map(v => v === i ? null : v);
      team[pickSlot] = i;
      const next = team.findIndex(v => v === null);
      if (next >= 0) pickSlot = next;
      drawSlots(); drawGrid(el('#q').value); renderSide();
    };
  });
}

// ---------- 导入导出 ----------
function exportJson(){
  const team_config = {};
  team.forEach((idx, i) => { if (idx !== null) team_config[i + 1] = P.characters[idx].en; });
  const payload = {
    editor: 1, name: '新轴', team_config,
    steps: steps.map(s => ({
      char: P.characters[team[s.char]].en, type: s.type,
      action: s.action, motion: s.motion, label: s.label,
    })),
  };
  const blob = new Blob([JSON.stringify(payload, null, 2)], {type: 'application/json'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'axis_editor.json';
  a.click(); URL.revokeObjectURL(a.href);
}
function importJson(file){
  const fr = new FileReader();
  fr.onload = () => {
    try {
      const d = JSON.parse(fr.result);
      team = [null, null, null];
      Object.keys(d.team_config || {}).forEach(k => {
        const i = P.characters.findIndex(c => c.en === d.team_config[k]);
        if (i >= 0) team[+k - 1] = i;
      });
      steps = (d.steps || []).map(s => {
        let slot = team.findIndex(v => v !== null && P.characters[v].en === s.char);
        if (slot < 0) slot = 0;
        return {char: slot, type: s.type, action: s.action, label: s.label || s.action,
                motion: s.motion || 0, icon: ''};
      });
      renderSide(); render();
    } catch (err) { alert('这个文件读不出来：' + err.message); }
  };
  fr.readAsText(file);
}

el('#btnPick').onclick = openPicker;
el('#btnClose').onclick = () => el('#mask').classList.remove('on');
el('#btnDone').onclick = () => { el('#mask').classList.remove('on'); renderSide(); render(); };
el('#q').oninput = e => drawGrid(e.target.value);
el('#btnExport').onclick = exportJson;
el('#btnClear').onclick = () => { if (!steps.length || confirm('清空这条轴？')) { steps = []; render(); } };
el('#btnImport').onclick = () => el('#fileIn').click();
el('#fileIn').onchange = e => { if (e.target.files[0]) importJson(e.target.files[0]); e.target.value = ''; };
document.addEventListener('keydown', e => { if (e.key === 'Escape') el('#mask').classList.remove('on'); });
bindDrop(); renderSide(); render();
"""


def render(payload: dict) -> str:
    data = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return (HTML.replace("__CSS__", CSS)
                .replace("__DATA__", data)
                .replace("__JS__", JS))


def write(out_path: str, durations: dict | None = None) -> str:
    """`durations` 暂未使用 —— 时长走 JS 里的占位表，等标定完再统一接。"""
    page = render(build_payload())
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)
    return out_path
