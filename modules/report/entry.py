"""
入口页：选角色，点一下直接进拉表页。

只做一件事：把 61 个角色摆出来让人点。
不在这里选武器 —— 拉表页顶部有下拉框，进去再切就行，切换还是实时的。
入口页再选一遍等于同一件事做两次，而且多一次点击才能看到数据。

可用的信息尽量前置（元素、武器类型、星级、满级攻击），
因为"我要找谁"经常是从"我要个衍射、能扛的"开始的，不是从名字开始的。
"""

from __future__ import annotations

import json
import os

from modules.storage import dao, repo_root
from modules.storage.connection import report_out_dir

OUT = str(report_out_dir() / "index.html")

ELEMENT_COLOR = {
    "冷凝": "#7AB8D9", "热熔": "#E8734A", "导电": "#B08BD9",
    "气动": "#6FC9A8", "衍射": "#E8C88C", "湮灭": "#8B6B9E",
}

# 筛选按钮的顺序：和游戏里元素面板一致
ELEMENT_ORDER = ["冷凝", "热熔", "导电", "气动", "衍射", "湮灭"]

CSS = """
:root{--bg:#F7F9FC;--card:#FFF;--text:#1C2530;--muted:#64748B;--line:#E2E8F0;
      --accent:#3E6FA3}
*{box-sizing:border-box}
body{margin:0;padding:26px 32px 56px;background:var(--bg);color:var(--text);
     font-family:system-ui,-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;
     font-size:13px;line-height:1.6}
header{margin-bottom:18px}
h1{font-size:20px;font-weight:600;margin:0 0 3px}
header .sub{color:var(--muted);font-size:12px}
header .sub a{color:var(--accent);text-decoration:none}
header .sub a:hover{text-decoration:underline}

.tools{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:18px}
#q{font:inherit;font-size:13px;padding:8px 12px;border-radius:8px;width:250px;
   border:1px solid var(--line);background:#FFF}
#q:focus{outline:2px solid #BFD4EA;outline-offset:1px}
.chips{display:flex;gap:6px;flex-wrap:wrap}
.chip{display:inline-flex;align-items:center;gap:6px;padding:5px 11px;border-radius:999px;
      border:1px solid var(--line);background:#FFF;color:var(--muted);cursor:pointer;
      font-size:12px;user-select:none}
.chip:hover{border-color:#CFE0F0;color:var(--text)}
.chip.on{background:#EEF4FA;border-color:#B9D2E8;color:var(--accent);font-weight:500}
.chip .d{width:7px;height:7px;border-radius:50%}
.count{margin-left:auto;font-size:12px;color:var(--muted);
       font-variant-numeric:tabular-nums}

.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(196px,1fr));gap:11px}
.c{position:relative;background:var(--card);border:1px solid var(--line);
   border-radius:11px;padding:13px 15px 12px 18px;cursor:pointer;overflow:hidden;
   transition:border-color .13s,box-shadow .13s,transform .13s}
.c:hover{border-color:#B9D2E8;box-shadow:0 3px 12px rgba(28,37,48,.08);
         transform:translateY(-1px)}
.c::before{content:'';position:absolute;left:0;top:0;bottom:0;width:3px;
           background:var(--ec,#CBD5E1)}
.c .top{display:flex;align-items:baseline;gap:7px}
.c .nm{font-size:14px;font-weight:600}
.c .en{font-size:11px;color:var(--muted);white-space:nowrap;overflow:hidden;
       text-overflow:ellipsis;min-width:0}
.c .meta{display:flex;align-items:center;gap:5px;margin-top:4px;font-size:11px;
         color:var(--muted)}
.c .meta .d{width:6px;height:6px;border-radius:50%}
.c .bt{margin-top:8px;padding-top:8px;border-top:1px solid #F1F5F9;
       font-size:11px;color:var(--muted);display:flex;gap:12px;
       font-variant-numeric:tabular-nums}
.c .bt b{color:var(--text);font-weight:600;font-size:12.5px}
.st{color:#E0A93B;font-size:9px;letter-spacing:-1px}
.none{padding:40px;text-align:center;color:var(--muted);font-size:13px}
"""

JS = """
const CHARS = JSON.parse(document.getElementById('cdata').textContent);
const COLORS = %COLORS%;
const ORDER = %ORDER%;
const grid = document.getElementById('grid');
const q = document.getElementById('q');
const chips = document.getElementById('chips');
const count = document.getElementById('count');
let elem = '';

const names = Object.keys(CHARS).sort(function (a, b) {
  const x = CHARS[a], y = CHARS[b];
  if (y.rar !== x.rar) return y.rar - x.rar;          // 五星在前
  const ex = ORDER.indexOf(x.el), ey = ORDER.indexOf(y.el);
  if (ex !== ey) return ex - ey;
  return a.localeCompare(b, 'zh');
});

// 元素筛选按钮。'全部' 单独一个，剩下按游戏里的元素顺序排。
[{ k: '', label: '全部' }].concat(ORDER.map(function (e) {
  return { k: e, label: e };
})).forEach(function (it) {
  const b = document.createElement('span');
  b.className = 'chip' + (it.k === elem ? ' on' : '');
  b.innerHTML = (it.k ? '<span class="d" style="background:' + COLORS[it.k] + '"></span>' : '')
              + it.label;
  b.addEventListener('click', function () {
    elem = it.k;
    document.querySelectorAll('.chip').forEach(function (c) { c.classList.remove('on'); });
    b.classList.add('on');
    render();
  });
  chips.appendChild(b);
});

function match(n) {
  const c = CHARS[n];
  if (elem && c.el !== elem) return false;
  const kw = q.value.trim().toLowerCase();
  if (!kw) return true;
  return (n + ' ' + (c.en || '')).toLowerCase().indexOf(kw) >= 0;
}

function render() {
  const hit = names.filter(match);
  grid.innerHTML = '';
  hit.forEach(function (n) {
    const c = CHARS[n];
    const el = document.createElement('a');
    el.className = 'c';
    el.href = 'characters/' + encodeURIComponent(n) + '.html';
    el.style.setProperty('--ec', COLORS[c.el] || '#CBD5E1');
    el.innerHTML =
      '<div class="top"><span class="nm">' + n + '</span>' +
      '<span class="en">' + (c.en || '') + '</span></div>' +
      '<div class="meta">' +
        '<span class="d" style="background:' + (COLORS[c.el] || '#CBD5E1') + '"></span>' +
        (c.el || '?') + ' · ' + (c.wt || '?') + ' · ' +
        '<span class="st">' + '★'.repeat(c.rar || 0) + '</span></div>' +
      '<div class="bt">攻击 <b>' + c.atk + '</b> 生命 <b>' + c.hp + '</b></div>';
    grid.appendChild(el);
  });
  count.textContent = hit.length + ' / ' + names.length + ' 个角色';
  if (!hit.length) {
    grid.innerHTML = '<div class="none">没找到。换个字试试，或者清掉元素筛选。</div>';
  }
}

q.addEventListener('input', render);
// 回车直接进第一个结果：搜索的时候手指已经在键盘上了，别逼人去点
q.addEventListener('keydown', function (e) {
  if (e.key !== 'Enter') return;
  const first = names.filter(match)[0];
  if (first) location.href = 'characters/' + encodeURIComponent(first) + '.html';
});

render();
"""


def _payload() -> dict:
    """入口页只要角色本身的几个数，不带武器 —— 武器在选择页已经不需要了。"""
    out = {}
    for ch in dao.list_characters():
        out[ch.name_cn] = {
            "en": ch.name_en or "",
            "el": ch.element or "",
            "wt": ch.weapon_type or "",
            "rar": ch.rarity or 0,
            "atk": round(ch.atk_90 or 0, 1),
            "hp": round(ch.hp_90 or 0),
        }
    return out


def render() -> str:
    data = _payload()
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    js = (JS.replace("%COLORS%", json.dumps(ELEMENT_COLOR, ensure_ascii=False))
            .replace("%ORDER%", json.dumps(ELEMENT_ORDER, ensure_ascii=False)))
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>鸣潮 · 角色拉表</title><style>{CSS}</style></head><body>

<header>
  <h1>角色拉表</h1>
  <div class="sub">{len(data)} 个角色 · 点卡片进去看面板与技能
    &nbsp;·&nbsp; <a href="character_atlas.html">全部角色对比页</a></div>
</header>

<div class="tools">
  <input id="q" placeholder="搜角色名或英文名，回车直达" autocomplete="off">
  <div class="chips" id="chips"></div>
  <span class="count" id="count"></span>
</div>

<div class="grid" id="grid"></div>

<script id="cdata" type="application/json">{blob}</script>
<script>{js}</script>
</body></html>"""


def write() -> str:
    """渲染并落盘，返回文件路径。"""
    page = render()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(page)
    return OUT


if __name__ == "__main__":
    p = write()
    print(f"已生成：{p}")
    print(f"大小 {os.path.getsize(p) / 1024:.0f} KB")
