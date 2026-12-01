"""
打开**排轴编辑器**（选配队 → 拖动作 → 设循环起点 → 存成运行时剧本）。

和 preview_axis 的区别：那个是把**已有的轴**画成只读图，这个是让你**自己排**。

两种打开方式
------------
默认走**本地服务**（`axis.serve`）：页面的「保存到项目」能直接写进
`configs/routines/`，和主程序里点「新建轴」走的是同一条路。

`--static` 生成一个独立的 HTML 文件，双击就能开 —— 适合发给别人看。
代价是「保存到项目」和「导出运行时剧本」是灰的：页面拿不到 Python，
而这两个动作**必须**由 Python 做转换（不能让 JS 再写一份，
两份转换逻辑迟早漂移，漂移时两边都不报错）。

用法：
    python tools/open_axis_editor.py
    python tools/open_axis_editor.py --static      # 生成单文件 HTML
    python tools/open_axis_editor.py --no-open     # 只起服务，打印地址
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules.axis import editor                                          # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "out", "axis_editor.html")


def _keep_alive(srv) -> int:
    """服务是后台线程，主线程要活着 —— 进程一退服务就没了。"""
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        srv.stop()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="打开排轴编辑器")
    ap.add_argument("--static", action="store_true",
                    help="生成单文件 HTML（不能保存回项目）")
    ap.add_argument("--no-open", action="store_true", help="不自动开浏览器")
    args = ap.parse_args()

    from modules.hekili.core.director import read_durations
    from modules.hekili.utils.config_manager import config
    durations = read_durations(config)
    char_durations = config.get("timing.character_durations", {}) or {}

    if args.static:
        path = editor.write(OUT, durations=durations, char_durations=char_durations)
        print(path)
        if not args.no_open:
            webbrowser.open("file:///" + path.replace("\\", "/"))
        return 0

    from modules.axis import serve
    srv = serve.EditorServer(
        on_saved=lambda n: print(f"[saved] {n}", flush=True),
        durations=durations,
        char_durations=char_durations,
    )
    url = srv.start()
    print(url, flush=True)
    if not args.no_open:
        webbrowser.open(url)
    return _keep_alive(srv)


if __name__ == "__main__":
    sys.exit(main())
