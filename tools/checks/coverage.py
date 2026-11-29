"""
覆盖率探针：跑全部测试并汇总覆盖率。

Python 版的 JaCoCo —— 对应关系：

    JaCoCo              coverage.py
    ─────────────────────────────────────────
    jacoco.exec         .coverage（SQLite，已 gitignore）
    HTML 报告           --html → htmlcov/index.html
    Cobertura XML       --xml（CI/Sonar 认这个格式）
    行/分支覆盖         --branch

用法：

    python tools/checks/coverage.py                 # 终端表
    python tools/checks/coverage.py --html          # 另出 htmlcov/
    python tools/checks/coverage.py --branch        # 分支覆盖（更慢）
    python tools/checks/coverage.py --fail-under 60 # 低于阈值返回非 0

**默认不设阈值**。这个项目的错误模式是「数字差一点但不报错」，
覆盖率只用来找盲区（"这个文件一行没测过"），拿它当门槛只会逼出
一堆 `assertIsNotNone` 式的空测试。
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path


def _repo_root() -> Path:
    """向上找含 main.py 的那一级。不数目录层数 —— 这个文件挪过位置。"""
    here = Path(__file__).resolve().parent
    for p in (here, *here.parents):
        if (p / "main.py").exists():
            return p
    return here


ROOT = _repo_root()

# 每套测试负责量哪些包。**按套算 source**，不要写死一个全集：
# 只跑 calc 时如果还去量 hekili/shell/ui，总量会被一堆 0% 稀释成 15%，
# 那个数字没有意义，还会让人误以为代码质量差。
SOURCE_MAP = {
    "calc": ("calc",),
    "storage": ("storage",),
    "hekili": ("hekili", "shell", "ui"),
}

#: (名字, 测试目录, 是否需要 Qt)
SUITES = (
    ("calc", "calc/tests", False),
    ("storage", "storage/tests", False),
    ("hekili", "hekili/tests", True),
)


def _run(cmd: list[str], env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env)


def _has_pyside() -> bool:
    return _run([sys.executable, "-c", "import PySide6"]).returncode == 0


def main() -> int:
    ap = argparse.ArgumentParser(description="跑测试并汇总覆盖率")
    ap.add_argument("--html", action="store_true", help="额外生成 htmlcov/")
    ap.add_argument("--xml", action="store_true", help="额外生成 coverage.xml（Cobertura）")
    ap.add_argument("--branch", action="store_true", help="统计分支覆盖（更慢）")
    ap.add_argument("--fail-under", type=float, default=None,
                    help="覆盖率低于这个百分比就返回 1（默认不检查）")
    ap.add_argument("--suites", default="calc,storage,hekili",
                    help="只跑其中几套，逗号分隔")
    args = ap.parse_args()

    if _run([sys.executable, "-m", "coverage", "--version"]).returncode != 0:
        print("缺少 coverage。安装：pip install -r requirements-dev.txt")
        return 2

    data = ROOT / ".coverage"
    if data.exists():
        data.unlink()          # 每次从零开始，否则旧数据会混进来

    wanted = {s.strip() for s in args.suites.split(",") if s.strip()}
    sources = sorted({pkg for name in wanted for pkg in SOURCE_MAP.get(name, ())})
    if not sources:
        print(f"没有可量的包：{args.suites}")
        return 2
    source_arg = ",".join(sources)

    ran, skipped = [], []
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")

    for name, test_dir, needs_qt in SUITES:
        if name not in wanted:
            continue
        if needs_qt and not _has_pyside():
            skipped.append(f"{name}（没装 PySide6）")
            continue

        cmd = [sys.executable, "-m", "coverage", "run",
               f"--source={source_arg}", "--omit=*/tests/*", "-a"]
        if args.branch:
            cmd.append("--branch")
        cmd += ["-m", "unittest", "discover", "-s", test_dir, "-p", "test_*.py"]

        got = _run(cmd, env=env if needs_qt else None)
        if got.returncode != 0:
            print(f"✗ {name} 测试未通过：\n{got.stderr[-2000:]}")
            return got.returncode
        ran.append(name)
        # unittest 把结果写到 stderr（"Ran 65 tests"），只挑这一行显示
        for line in got.stderr.splitlines():
            if line.startswith("Ran "):
                print(f"  {name:<8}{line}")

    if skipped:
        print("跳过：" + "、".join(skipped))
    if not ran:
        print("一套测试都没跑成")
        return 2

    print()
    report = _run([sys.executable, "-m", "coverage", "report", "-m"])
    print(report.stdout.rstrip())
    if report.stderr.strip():
        print(report.stderr.strip())

    if args.html:
        _run([sys.executable, "-m", "coverage", "html", "-d", "htmlcov"])
        print(f"\nHTML 报告：{ROOT / 'htmlcov' / 'index.html'}")
    if args.xml:
        _run([sys.executable, "-m", "coverage", "xml"])
        print(f"\nCobertura XML：{ROOT / 'coverage.xml'}")

    if args.fail_under is not None:
        # coverage report 的最后一行形如 "TOTAL  2542  1520  40%"
        total = 0.0
        for line in report.stdout.splitlines():
            if line.startswith("TOTAL"):
                total = float(line.split()[-1].rstrip("%"))
        if total < args.fail_under:
            print(f"\n覆盖率 {total:.0f}% 低于阈值 {args.fail_under:.0f}%")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
