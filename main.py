"""
WuWa_Hekili 运行入口。

根目录只留这一个文件，是因为 `modules/hekili/utils/paths.py` 的 `repo_root()`
和 `tools/`、`tests/` 下那批独立脚本都靠"向上找 main.py"来定位仓库根。

两种启动模式
------------
1. 正常启动（无 `--worker`）：转交给 `app.bootstrap.main()` 拉起 Qt 桌面外壳。
2. 子命令工作模式（`--worker <task> [args...]`）：
   不加载 Qt，直接运行后台管线任务后退出。这样 PyInstaller 打包成单 EXE 后，
   主程序或本地 HTTP 沙盘都可以用 `[sys.executable, "--worker", "kurobbs-sync"]`
   安全地拉起子进程，无需用户本机安装 Python，也不破坏 `modules/` 零依赖 `pipelines/` 的边界。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _dispatch_worker(argv: list[str]) -> int:
    """
    执行 `--worker <name> [extra_args...]`。

    仅在传入 `--worker` 时延迟 import 对应管线模块，正常启动不增加任何冷启动开销。
    """
    if getattr(sys, "frozen", False):
        os.chdir(os.path.dirname(sys.executable))

    # 强制 UTF-8 输出，避免 Windows GBK 控制台/管道把中文日志打成乱码
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    if not argv:
        print("用法: --worker <kurobbs-login|kurobbs-sync|updater> [参数...]", file=sys.stderr)
        return 2

    task, rest = argv[0], argv[1:]
    # 改写 sys.argv，让被调模块的 argparse 拿到干净的参数列表
    sys.argv = [f"wuwa-worker-{task}", *rest]

    if task == "kurobbs-login":
        from pipelines.kurobbs.login import main as fn
        return int(fn() or 0)
    if task == "kurobbs-sync":
        from pipelines.kurobbs.sync import main as fn
        return int(fn() or 0)
    if task == "updater":
        from pipelines.updater.__main__ import main as fn
        return int(fn() or 0)

    print(f"未知的 worker 任务：{task}", file=sys.stderr)
    return 2


def _run() -> int:
    if len(sys.argv) >= 2 and sys.argv[1] == "--worker":
        return _dispatch_worker(sys.argv[2:])
    from app.bootstrap import main
    return main()


if __name__ == "__main__":
    sys.exit(_run())
