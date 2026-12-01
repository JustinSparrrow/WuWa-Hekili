"""
把一条剧本铺成时间轴网页（DreamForge 那种"每个角色一行、横轴是时间"的图）。

为什么要网页而不是画在 Qt 里
--------------------------
时间轴要缩放、悬停看数值、以后还要和 buff 覆盖叠一起。Qt 那边是手绘 + 写死像素，
做一遍悬停要自己算坐标；浏览器这些全是免费的。`calc/render/` 已经有同一套
"Python 拼 HTML → 打开浏览器"的管线，"配装计算"和"排轴"走同一条路。

时长从哪来
----------
`build()` **只接收一份 {类型: 毫秒} 表**，不自己去读 config、也不 import hekili ——
因为这个模块属于 axis，跨模块拿 hekili 的兜底值会变成隐式依赖。
调用方（`tools/preview_axis.py`）负责把 config.json 的 `timing.durations_ms`
或 director 的兜底表传进来。

现在是占位值的图**依然有用**：比例大体对，能看出谁占了多少时间、哪段有空档。
等动作时长标定完，同一张图自动变准，这里一行都不用改。
"""

from __future__ import annotations

import html
import json
import os

from modules.storage import dao

#: 动作类型 -> 中文。图例和悬停都用它，不去读剧本里的 desc（那是作者随手写的）。
TYPE_CN = {
    "basic": "普攻", "heavy": "重击", "skill": "共鸣技能", "ult": "共鸣解放",
    "echo": "声骸技能", "execution": "共鸣回路", "intro": "变奏", "jump": "跳跃",
    "dodge": "闪避",
}

#: 三个角色的配色。项目主色是"近黑冷调 + 香槟金唯一强调色"，所以只让
#: 第一个（通常是主 C）用金色，另两个用中性冷色 —— 三块金色会互相吃掉重点。
PALETTE = ("#E8C88C", "#6B8CB0", "#5F8A79")


def _cn(en: str) -> str:
    ch = dao.get_character_by_en(en)
    return ch.name_cn if ch else en


def _type_label(step: dict) -> str:
    """
    "共鸣解放 + 变体 2" 这种人读的动作名。

    `variant` 有两种来源：解析器自动加的标记（`heavy`＝长按、`forte`＝回路）
    和作者选的数字（`2`＝第二套动作表）。**标记不该露给用户看**，
    数字要留下 —— 它决定这一步到底按哪个键。
    """
    t = TYPE_CN.get(step["type"], step["type"])
    v = step.get("variant")
    if v in (None, "") or v in ("heavy", "forte"):
        return t
    return f"{t} · 变体{v}"


def build(routine: dict, durations: dict) -> dict:
    """
    剧本 -> 画图要用的纯数据。不做 IO，方便测试和以后接别的渲染器。

    每个角色一行；块有起止时间（毫秒），所以"并发/空档"在图上直接可见 ——
    串行算出来的轴不会有空档，真实轴一定会有，那是下一轮（合轴）要看的。
    """
    team_en = {str(k): str(v) for k, v in (routine.get("team_config") or {}).items()}
    order = [team_en[k] for k in sorted(team_en)]
    start = team_en.get(str(routine.get("initial_char_index", 1)), order[0] if order else "")

    rows = {en: [] for en in order}
    tables = {}
    phases = []
    cur, t = start, 0
    for script_key in ("opener_script", "loop_script"):
        script = routine.get(script_key)
        if not isinstance(script, list):
            continue
        # 阶段边界要标出来：启动轴打完才进循环轴，之后循环会重复，
        # 不在图上分界的话 41 秒是一条看不出节奏的直线
        phases.append({
            "key": script_key, "start": t,
            "label": {"opener_script": "循环开始", "loop_script": "循环开始"}.get(script_key, ""),
        })
        cur = start
        run_key, stage = None, 1
        for i, step in enumerate(script):
            if not isinstance(step, dict):
                continue
            t_ = step.get("type")
            v = step.get("variant")
            key = (t_, v)
            stage = stage + 1 if (key == run_key and t_ == "basic") else 1
            run_key = key

            # 剧本自带的 duration_ms 优先，其次按类型取兜底（director 就是这优先级）
            ms = step.get("duration_ms") or durations.get(t_, 300)
            block = {
                "i": i, "type": t_, "variant": v, "stage": stage,
                "start": t, "end": t + ms, "ms": ms,
                "label": step.get("desc") or TYPE_CN.get(t_, t_),
            }
            rows[cur].append(block)
            tables.setdefault(script_key, []).append(
                dict(block, char=_cn(cur), script=script_key))
            t += ms

            nxt = step.get("next_char")
            if nxt is not None:
                cur = team_en.get(str(nxt), cur)

    return {
        "name": routine.get("name") or "未命名轴",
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
    """整秒刻度，密度跟着总长走（10s 以内每 1s，30s 内每 5s，再长每 10s）。"""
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
    时长来源：剧本 duration_ms，缺的按类型兜底（占位值）</div>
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


def write(routine: dict, durations: dict, out_path: str) -> str:
    page = render_html(build(routine, durations))
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)
    return out_path


if __name__ == "__main__":            # 手工调试用：给了路径就直接出图
    import sys
    path = sys.argv[1]
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    print(write(raw, {"basic": 290, "heavy": 700, "skill": 520, "ult": 1100,
                      "echo": 520, "execution": 600, "jump": 280, "intro": 500},
                os.path.join("out", "axis.html")))
