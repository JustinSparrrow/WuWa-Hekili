"""
生成并打开**排轴编辑器**页面（选配队 → 拖图标 → 导出 JSON）。

和 preview_axis 的区别：那个是把**已有的轴**画成只读图，这个是让你**自己排**。
两者共用同一份时长口径，但代码互不依赖。

用法：
    python tools/open_axis_editor.py
    python tools/open_axis_editor.py --no-open    # 只生成
"""

from __future__ import annotations

import argparse
import os
import sys
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from axis import editor                                          # noqa: E402
from tools.preview_axis import load_durations                    # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "calc", "out", "axis_editor.html")


def main() -> int:
    ap = argparse.ArgumentParser(description="打开排轴编辑器")
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()

    path = editor.write(OUT, load_durations())
    print(path)
    if not args.no_open:
        webbrowser.open("file:///" + path.replace("\\", "/"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
