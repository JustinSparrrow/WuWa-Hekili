"""
把一条剧本生成时间轴网页并打开。

为什么要单独一个入口
--------------------
`axis/timeline.py` 只认"剧本 + 一份时长表"，不 import hekili —— 但这个工具要
把**运行时的时长口径**传进去，所以由它来读 config.json / director 的兜底表。
多这一层，axis 就不会隐式依赖 hekili。

用法
----
    python tools/preview_axis.py hekili/configs/routines/爱琳莫轮椅轴.json
    python tools/preview_axis.py 爱琳莫轮椅轴          # 按名字从库里取
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules.axis import timeline                                        # noqa: E402
from modules.hekili.core.director import read_durations                  # noqa: E402
from modules.storage import dao                                          # noqa: E402

OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "out")


def load_durations() -> dict:
    """时长表只有一份口径，在 director 里（含类型转换）。这里不重算。"""
    return read_durations()


def load_routine(target: str) -> dict:
    if target.endswith(".json"):
        with open(target, encoding="utf-8") as f:
            return json.load(f)
    r = dao.get_routine(target)
    if r is None:
        raise SystemExit(f"找不到轴：{target}")
    return r.raw if hasattr(r, "raw") else json.loads(r.raw_json)


def main() -> int:
    ap = argparse.ArgumentParser(description="生成轴时间轴网页")
    ap.add_argument("routine", help="剧本 JSON 路径，或库里轴的名字")
    ap.add_argument("--no-open", action="store_true", help="只生成不打开浏览器")
    args = ap.parse_args()

    raw = load_routine(args.routine)
    name = raw.get("name") or os.path.splitext(os.path.basename(args.routine))[0]
    out = os.path.join(OUT_DIR, f"axis_{name}.html")
    path = timeline.write(raw, load_durations(), out)

    data = timeline.build(raw, load_durations())
    print(f"{path}")
    print(f"{data['total_ms'] / 1000:.1f}s  "
          + "  ".join(f"{r['cn']} {sum(b['ms'] for b in r['blocks']) / 1000:.1f}s"
                      for r in data["rows"]))
    if not args.no_open:
        webbrowser.open("file:///" + path.replace("\\", "/"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
