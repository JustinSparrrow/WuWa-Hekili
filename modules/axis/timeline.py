"""
把一条剧本铺成时间轴网页（DreamForge 那种"每个角色一行、横轴是时间"的图）。

统一复用 `storage.contracts.from_runtime()` 解析步骤与角色归属：
- 切人步（intro / swap）归属接替者（与 Director 一致）
- opener → loop 保留在场角色，不重置回 `initial_char_index`
- 复用 `contracts.TYPE_CN` / `DEFAULT_DURATIONS_MS`，不再维护重复常量
"""

from __future__ import annotations

import html
import json
import os

from modules.storage import dao
from modules.storage.contracts import DEFAULT_DURATIONS_MS, TYPE_CN, from_runtime

#: 三个角色的配色（近黑冷调 + 香槟金唯一强调色）
PALETTE = ("#E8C88C", "#6B8CB0", "#5F8A79")


def _cn(en: str) -> str:
    ch = dao.get_character_by_en(en)
    return ch.name_cn if ch else en


def _type_label(step: dict) -> str:
    t = TYPE_CN.get(step["type"], step["type"])
    v = step.get("variant")
    if v in (None, "") or v in ("heavy", "forte"):
        return t
    return f"{t} · 变体{v}"


def build(routine: dict, durations: dict | None = None) -> dict:
    """
    剧本 -> 画图要用的纯数据。不做 IO，方便测试和以后接别的渲染器。
    """
    dur = dict(DEFAULT_DURATIONS_MS)
    if durations:
        dur.update(durations)

    parsed = from_runtime(routine)
    order = list(parsed.team)
    rows: dict[str, list[dict]] = {en: [] for en in order}
    tables: dict[str, list[dict]] = {}
    phases: list[dict] = []

    t = 0
    for script_key, steps in (("opener_script", parsed.opener),
                              ("loop_script", parsed.loop)):
        if not steps:
            continue
        phases.append({
            "key": script_key,
            "start": t,
            "label": "启动开始" if script_key == "opener_script" else "循环开始",
        })
        run_key, stage = None, 1
        for i, step in enumerate(steps):
            t_ = step.ref.type
            v = step.ref.variant or None
            key = (t_, v)
            stage = stage + 1 if (key == run_key and t_ == "basic") else 1
            run_key = key

            owner = step.ref.character or (order[0] if order else "")
            if owner not in rows:
                rows[owner] = []
                order.append(owner)

            ms = int(step.duration_ms or dur.get(t_, 300))
            parallel = "parallel" in step.flags
            start_ms = max(0, t - ms) if parallel and i > 0 else t
            block = {
                "i": i,
                "type": t_,
                "variant": v,
                "stage": stage,
                "start": start_ms,
                "end": start_ms + ms,
                "ms": ms,
                "label": step.desc or step.ref.action or TYPE_CN.get(t_, t_),
            }
            rows[owner].append(block)
            tables.setdefault(script_key, []).append(
                dict(block, char=_cn(owner), script=script_key))
            if not parallel:
                t += ms

    return {
        "name": parsed.name or "未命名轴",
        "total_ms": t,
        "phases": [p for p in phases if p["start"] > 0],
        "rows": [{"en": en, "cn": _cn(en), "blocks": rows[en]} for en in order if rows[en]],
        "tables": tables,
    }


CSS = """
:root{--bg:#12161d;--panel:#1B2029;--lane:#232A35;--text:#E6E8EC;--muted:#8A94A6;
      --line:#2C3542;--gold:#E8C88C}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);
     font-family:system-ui,-apple-system,'Microsoft YaHei',sans-serif}
header{padding:26px 32px 10px}
h1{margin:0;font-size:19px;font-weight:600;letter-spacing:.5px}
.meta{margin-top:8px;color:var(--muted);font-size:13px}
.chart{margin:14px 32px 0;padding:18px 20px 8px;background:var(--panel);
       border:1px solid var(--line);border-radius:12px}
.ticks{position:relative;height:20px;margin-left:92px;border-bottom:1px solid var(--line)}
.ticks span{position:absolute;top:0;color:var(--muted);font-size:11px;
            transform:translateX(-50%)}
.row{display:flex;align-items:center;height:38px}
.who{width:92px;flex:0 0 92px;color:var(--text);font-size:13px}
.lane{position:relative;flex:1;height:22px;background:var(--lane);border-radius:4px}
.lane b{position:absolute;top:0;height:22px;border-radius:3px;display:block;cursor:default}
.lane b.basic,.lane b.jump{opacity:.45}
.lane b:hover{outline:1px solid var(--text);outline-offset:1px}
.lane i.mark{position:absolute;top:-5px;bottom:-5px;width:1px;background:var(--gold);opacity:.5}
.ticks .marklabel{color:var(--gold)}
.legend{display:flex;gap:18px;margin:12px 0 6px 92px;color:var(--muted);font-size:12px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px}
details{margin:18px 32px 40px;background:var(--panel);border:1px solid var(--line);
        border-radius:12px;padding:12px 16px}
summary{cursor:pointer;color:var(--muted);font-size:13px}
table{width:100%;border-collapse:collapse;margin-top:10px;font-size:12.5px}
th,td{padding:5px 8px;text-align:left;border-bottom:1px solid var(--line)}
th{color:var(--muted);font-weight:500}
td.num{font-variant-numeric:tabular-nums;color:var(--muted)}
.empty{margin:24px 32px;color:var(--muted);font-size:13px}
"""


def _ticks(total_ms: int, phases: list[dict]) -> str:
    total_s = total_ms / 1000
    step = 1 if total_s <= 10 else (5 if total_s <= 30 else 10)
    out = []
    sec = 0
    while sec * 1000 <= total_ms:
        pct = sec * 1000 / total_ms * 100
        out.append(f'<span style="left:{pct:.3f}%">{sec}s</span>')
        sec += step
    for p in phases:
        pct = p["start"] / total_ms * 100
        out.append(f'<span class="marklabel" style="left:{pct:.3f}%">{p["label"]}</span>')
    return "".join(out)


def render_html(data: dict) -> str:
    total = data["total_ms"] or 1
    colors = {r["en"]: PALETTE[i % len(PALETTE)] for i, r in enumerate(data["rows"])}
    phases = data.get("phases") or []

    rows_html = []
    for r in data["rows"]:
        marks = "".join(
            f'<i class="mark" style="left:{p["start"] / total * 100:.3f}%"></i>' for p in phases)
        blocks = []
        for b in r["blocks"]:
            left = b["start"] / total * 100
            width = max(0.35, (b["end"] - b["start"]) / total * 100)
            tip = (f'{b["label"]} · {_type_label(b)}'
                   f' · {b["ms"]}ms · {b["start"] / 1000:.2f}s 起')
            blocks.append(
                f'<b class="{b["type"]}" style="left:{left:.3f}%;width:{width:.3f}%;'
                f'background:{colors[r["en"]]}" title="{html.escape(tip)}"></b>')
        rows_html.append(
            f'<div class="row"><span class="who">{html.escape(r["cn"])}</span>'
            f'<div class="lane">{marks}{"".join(blocks)}</div></div>')

    legend = "".join(
        f'<span><i style="background:{colors[r["en"]]}"></i>{html.escape(r["cn"])}</span>'
        for r in data["rows"])

    table_rows = []
    for script, steps in data["tables"].items():
        label = {"opener_script": "启动轴", "loop_script": "循环轴"}.get(script, script)
        table_rows.append('<tr><th colspan="6" style="padding-top:14px">'
                          f'{label}（{len(steps)} 步）</th></tr>')
        for s in steps:
            table_rows.append(
                f'<tr><td class="num">{s["i"]}</td><td>{html.escape(s["char"])}</td>'
                f'<td>{html.escape(_type_label(s))}</td>'
                f'<td>{html.escape(str(s["label"]))}</td>'
                f'<td class="num">{s["ms"]}</td>'
                f'<td class="num">{s["start"] / 1000:.2f}s</td></tr>')

    team = " / ".join(r["cn"] for r in data["rows"])
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>{html.escape(data["name"])} · 时间轴</title><style>{CSS}</style></head>
<body>
<header>
  <h1>{html.escape(data["name"])}</h1>
  <div class="meta">{html.escape(team)} · 共 {total / 1000:.1f}s ·
    时长来源：剧本 duration_ms，缺的按类型兜底</div>
</header>
<section class="chart">
  <div class="ticks">{_ticks(total, phases)}</div>
  {"".join(rows_html)}
  <div class="legend">{legend}<span><i style="background:{PALETTE[0]};opacity:.45"></i>浅色 = 普攻 / 跳跃</span></div>
</section>
<details>
  <summary>步骤明细（{sum(len(v) for v in data["tables"].values())} 步，点开核对）</summary>
  <table><tr><th>#</th><th>角色</th><th>动作</th><th>剧本 desc</th><th>时长</th><th>起始</th></tr>
  {"".join(table_rows)}</table>
</details>
</body></html>"""


def write(routine: dict, durations: dict | None, out_path: str) -> str:
    page = render_html(build(routine, durations))
    parent = os.path.dirname(os.path.abspath(out_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)
    return out_path


if __name__ == "__main__":
    import sys
    path = sys.argv[1]
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    print(write(raw, DEFAULT_DURATIONS_MS, os.path.join("out", "axis.html")))
