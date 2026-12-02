"""
命令行入口：
    python -m pipelines.updater --status               # 离线查看本地各数据源缺口（秒出）
    python -m pipelines.updater --check                # 探测线上版本 + 缺口体检（不修改文件）
    python -m pipelines.updater                        # 一键增量更新（版本相同自动跳过重抓配表，补抓社区源）
    python -m pipelines.updater --force                # 强制全量重抓并重建库
    python -m pipelines.updater --only frames,icons    # 只更新指定阶段
    python -m pipelines.updater --skip echo_icons      # 跳过指定阶段
"""

from __future__ import annotations

import argparse
import sys

from .runner import PIPELINE_STEPS, format_report, run_update


def main(argv: list[str] | None = None) -> int:
    keys = ", ".join(s[0] for s in PIPELINE_STEPS)
    ap = argparse.ArgumentParser(description="鸣潮版本持续更新总控（支持社区滞后数据源保留与提醒）")
    ap.add_argument("--status", action="store_true", help="离线检查本地各数据源滞后与缺口（不联网）")
    ap.add_argument("--check", action="store_true", help="探测线上版本并体检缺口（不写入数据）")
    ap.add_argument("--force", action="store_true", help="即使线上版本与本地一致也强制重抓配表并重建库")
    ap.add_argument("--only", default="", help=f"只执行指定步骤（逗号分隔，可选：{keys}）")
    ap.add_argument("--skip", default="", help="跳过指定步骤（逗号分隔）")
    args = ap.parse_args(argv)

    mode = "status" if args.status else ("check" if args.check else "update")
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    skip = {x.strip() for x in args.skip.split(",") if x.strip()}

    report = run_update(mode=mode, only=only, skip=skip, force=args.force)
    print(format_report(report))
    has_fail = any(s.status == "failed" for s in report.steps)
    return 1 if has_fail else 0


if __name__ == "__main__":
    sys.exit(main())
