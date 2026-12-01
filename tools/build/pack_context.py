"""
把仓库打包成"喂给外部 AI 的上下文文件"。

为什么需要
----------
外部对话（Gemini / Claude 网页版）没法遍历本地仓库，只能一次读一两个文件。
逐个贴的话，对面看不到全局，给出的重构建议必然是错的 —— 它不知道
`storage/contracts.py` 已经统一了编辑器格式和运行时剧本，
就会建议你再写一层转换。

所以先压成 1~2 个纯文本，一次性拖进对话框。

包怎么分
--------
不是按目录分，是按**"回答什么问题需要什么"**分：

    code  程序（py / sql / bat / json 示例）  → 重构编辑器、改模拟器
    docs  人写的文档（默认不含 changelog）    → 理解"为什么这么设计"
    all   code + docs

**changelog 默认不进包**：54 个文件 290 KB，讲的是「历史上改过什么」，
不是「现在是什么」。塞进去只会挤掉真正要看的东西（`--with-changelog` 才带）。

排除规则
--------
| 排掉 | 为什么 |
|---|---|
| `data/` | 数据库、图标、录像。二进制，AI 读不了 |
| `.workbuddy/` | 本地状态，**里面有登录 token** |
| `tools/_private/` | 依赖外部服务，而且**文档规矩是不点外部仓库名** |
| `logs/`、`calc/out/` | 运行产物 |

用法
----
    python tools/build/pack_context.py                    # code 包
    python tools/build/pack_context.py --group all        # 代码 + 文档
    python tools/build/pack_context.py --max-bytes 500000 # 每卷 500 KB
    python tools/build/pack_context.py --with-changelog   # 连历史记录一起带
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# 向上找含 main.py 的那一级 = 仓库根。不数目录层数（挪目录会静默指错）。
ROOT = Path(__file__).resolve().parent
while not (ROOT / "main.py").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent

#: 落 `out/` 而不是 `calc/out/`：这个包的内容跨所有模块，
#: 放在 calc 目录下会让人以为"只打了 calc"。`out/` 是全项目的生成物落点。
OUT_DIR = ROOT / "out" / "context"

#: 收哪些扩展名。二进制一律不进 —— AI 读 base64 是纯浪费。
EXTS = {".py", ".sql", ".md", ".json", ".bat", ".mmd", ".txt", ".cfg", ".toml"}

#: 整个目录跳过（按目录名匹配，任意层级）
SKIP_DIRS = {"__pycache__", ".git", ".workbuddy", "logs", "_private",
             "video", "_raw", "node_modules", ".venv", "venv"}

#: 按仓库相对路径前缀跳过
SKIP_PREFIX = ("data/", "calc/out/", "tools/_private/", ".workbuddy/")

#: 打包范围。键是 --group 的取值。
#:
#: `core` 是**手挑的**，不是"某个目录"——判据是"重构排轴编辑器 / 写模拟器时
#: 必须看到的那些"。塞进报表、审计、测试、界面绘制只会挤占上下文，
#: 对面还得花力气分辨哪些是主线。
#:
#: 具体留下：契约（storage/contracts 决定三个模块怎么读同一条轴）、
#: 编辑器全链路（axis → shell 接线）、时序状态机（hekili/core/director）、
#: 伤害链（calc/core + calc/sources）、以及讲「为什么」的那几份文档。
GROUPS = {
    "core": [
        "main.py", "build.bat",
        # 编辑器那条链 + 它要读的契约。抓数据的 pipelines/ 有 160+ KB，
        # 跟改编辑器、写模拟器没关系，塞进去纯占地方
        "modules/axis/__init__.py", "modules/axis/README.md",
        "modules/axis/editor.py", "modules/axis/serve.py",
        "modules/axis/convert.py", "modules/axis/timeline.py",
        "modules/storage",
        "app",
        "modules/hekili/__init__.py", "modules/hekili/api.py", "modules/hekili/controller.py",
        "modules/hekili/core", "modules/hekili/utils",
        "data/config.json", "data/configs/routines",
        "modules/calc/__init__.py", "modules/calc/core", "modules/calc/sources",
        "modules/calc/analysis/__init__.py", "modules/calc/analysis/damage.py",
        # 这条测试钉住了"编辑器格式 ⇄ 运行时"的全部语义，比读实现更快看清约定
        "tests/calc/test_convert.py",
        "docs/README.md", "docs/project-structure.md", "docs/design-decisions.md",
        "docs/damage-formula.md", "docs/routine-syntax.md",
        "docs/gaps-assessment.md", "docs/open-questions.md",
        "docs/combat-db-design.md",
    ],
    "code": ["main.py", "build.bat", "app", "modules", "pipelines"],
    "docs": ["docs"],
}
GROUPS["all"] = GROUPS["code"] + GROUPS["docs"]

#: 写进目录说明的一句话。故意粗糙 —— 精确的描述会随代码变，这句不会。
GROUPS_DESC = {
    "core": "编辑器全链路 + 契约 + 时序状态机 + 伤害链 + 讲决策的文档",
    "code": "全部程序文件（含抓取 / 账号 / 报表 / 测试）",
    "docs": "人写的文档，不含 changelog",
    "all": "全部程序文件 + 文档",
}

#: 单文件超过这个大小就不进包（一般是生成物或数据快照）
MAX_FILE = 400 * 1024


#: 脱敏表。项目规矩是「不点外部仓库名」—— 那些名字只该待在
#: `tools/_private/`（不入库）。**默认不脱敏**：这是给 AI 看的私密上下文，
#: 换成代号它就看不懂"对拍对象是谁"了。要贴到公开场合时加 `--scrub`。
#:
#: 顺序有讲究：长的先替，否则 `@wutheringtools/formulas` 会被 `wutheringtools` 先吃掉。
SCRUB = [
    ("@wutheringtools/formulas", "WT 公式库"),
    ("wutheringtools.com/info/formulas", "WT 公式页"),
    ("wutheringtools", "WT"),
    ("coconut_parity.py", "cc_parity.py"),
    ("CoconutCore", "CC"),
    ("WuwaLAB", "WL 站点"),
    ("wuwalab.com", "WL 站点"),
    ("wuwalab", "WL"),
]


def scrub(text: str) -> str:
    for a, b in SCRUB:
        text = text.replace(a, b)
    return text


def _read(path: Path) -> str | None:
    """
    读文本。**按 utf-8 → gbk 依次尝试**。

    `build.bat` 是 GBK（cmd 用 936 解析，UTF-8 会把中文注释当命令执行），
    直接 utf-8 读会乱码；反过来对 .py 用 gbk 又会炸。两种都试最省事。
    """
    for enc in ("utf-8", "gbk"):
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
        except OSError:
            return None
    return None


def collect(roots: list[str], *, with_changelog: bool = False,
            do_scrub: bool = False) -> list[tuple[str, str]]:
    """返回 [(相对路径, 内容)]，按路径排序。"""
    out: list[tuple[str, str]] = []
    for root in roots:
        base = ROOT / root
        if base.is_file():
            text = _read(base)
            if text is not None:
                out.append((root, scrub(text) if do_scrub else text))
            continue
        if not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for name in sorted(filenames):
                full = Path(dirpath) / name
                rel = full.relative_to(ROOT).as_posix()
                if rel.startswith(SKIP_PREFIX):
                    continue
                if not with_changelog and rel.startswith("docs/changelog/"):
                    continue
                if full.suffix.lower() not in EXTS:
                    continue
                try:
                    if full.stat().st_size > MAX_FILE:
                        continue
                except OSError:
                    continue
                text = _read(full)
                if text is not None:
                    out.append((rel, scrub(text) if do_scrub else text))
    out.sort(key=lambda x: x[0])
    return out


def tree_of(files: list[tuple[str, str]]) -> str:
    """
    目录树。让 AI 先看到"有哪些文件"，再往下读内容 ——
    没有树，它读到一个孤立文件也不知道还有什么。
    """
    lines: list[str] = []
    seen: set[str] = set()
    for rel, _ in files:
        parts = rel.split("/")
        for i in range(len(parts) - 1):
            d = "/".join(parts[: i + 1])
            if d not in seen:
                seen.add(d)
                lines.append("  " * i + parts[i] + "/")
        lines.append("  " * (len(parts) - 1) + parts[-1])
    return "\n".join(lines)


def est_tokens(files: list[tuple[str, str]]) -> int:
    """
    粗估 token：中文一字约 1 token 但占 3 字节，英文一字符约 0.25 token。

    按"字节 / 2.6"折算成 token 数，只用来判断"这一卷会不会超"，
    不追求准确 —— 差 20% 不影响决策。
    """
    return int(sum(len(t.encode("utf-8")) for _, t in files) / 2.6)


def render_part(part: list[tuple[str, str]], *, group: str, idx: int, total: int,
                tree: str, grand: list[tuple[str, str]]) -> str:
    head = [
        f"# WuWa_Hekili — {group} 上下文（第 {idx}/{total} 卷）",
        "",
        "《鸣潮》连招提示悬浮窗 + 配装计算。纯输入监听，不读改游戏内存。",
        "",
        "## 怎么读这个文件",
        "",
        "每个文件用 `==== FILE: <路径> ====` 分隔，路径相对仓库根。",
        "代码里的注释是中文的，**而且大量注释写的是「为什么」不是「是什么」** —— "
        "很多看起来奇怪的写法都是踩过坑之后改的，动之前先读注释。",
        "",
    ]
    if total > 1:
        head += [
            f"⚠ 这是分卷文件之一（共 {total} 卷）。本卷包含 {len(part)} 个文件，",
            f"另有 {len(grand) - len(part)} 个在其它卷里 —— "
            "分析跨文件的调用关系时，如果找不到某个模块，先确认它在不在本卷。",
            "",
        ]
    head += [
        "## 本卷文件清单",
        "",
        "```",
        tree if total == 1 else "\n".join(rel for rel, _ in part),
        "```",
        "",
        f"规模：{len(part)} 个文件，约 {sum(len(t) for _, t in part) // 1024} KB，"
        f"粗估 {est_tokens(part) // 1000} K tokens。",
        "",
        "---",
        "",
    ]

    body: list[str] = []
    for rel, text in part:
        body.append(f"==== FILE: {rel} ====")
        body.append(text if text.endswith("\n") else text + "\n")
    return "\n".join(head) + "\n".join(body)


def split(files: list[tuple[str, str]], max_bytes: int) -> list[list[tuple[str, str]]]:
    """按文件装箱，不切断单个文件（切断的代码没法读）。"""
    parts: list[list[tuple[str, str]]] = [[]]
    size = 0
    for rel, text in files:
        n = len(text.encode("utf-8")) + len(rel) + 20
        if parts[-1] and size + n > max_bytes:
            parts.append([])
            size = 0
        parts[-1].append((rel, text))
        size += n
    return [p for p in parts if p]


def write_readme(out_dir: Path) -> Path:
    """
    目录说明。**脚本生成而不是手写**：手写的那个下次清空目录就没了，
    而且体积数字会过期。

    扫目录而不是只写「这次生成的」—— 分两次跑（先 core 后 docs）时，
    只写本次的会把上一次的条目从说明里抹掉，看起来像文件不存在。
    """
    rows = [(p.name, p.stat().st_size) for p in sorted(out_dir.glob("*.md"))
            if p.name != "README.md"]
    total = sum(n for _, n in rows)
    lines = [
        "# 给外部 AI 看的上下文包",
        "",
        "由 `python tools/build/pack_context.py` 生成，**别手改**（下次跑会覆盖）。",
        "",
        f"共 {len(rows)} 个文件，{total / 1024:.0f} KB。",
        "",
        "| 文件 | 内容 | 规模 | 粗估 token |",
        "|---|---|---|---|",
    ]
    for name, n in rows:
        desc = GROUPS_DESC.get(name.split(".md")[0].split("-")[0], "")
        # 中文一字约 3 字节，按 2.6 折算；只用来判断「塞不塞得下」，不求准
        lines.append(f"| `{name}` | {desc} | {n / 1024:.0f} KB | 约 {int(n / 2.6) // 1000} K |")
    lines += [
        "",
        "## 怎么用",
        "",
        "1. 打开对方的对话框，**先把文件拖进去**，再写问题。",
        "   顺序反了的话，它已经按「你没给代码」回答了，拖进去也改不回来。",
        "2. 问具体的事，别问「帮我看看代码」。有效的问法长这样：",
        "",
        "> 读 `axis/editor.py` 和 `axis/serve.py`。现在保存走 HTTP POST，",
        "> 转成运行时剧本在 `storage/contracts.py`。我想把时长（现在是 JS 里的",
        "> `DUR` 占位表）换成从库里查，同时不改运行时的闸门口径。",
        "> 指出这个改动会牵动哪几个文件，以及有哪些地方会静默出错。",
        "",
        "3. 它给方案之后，**先让它指出「这个方案会在哪一步静默失败」** ——",
        "   这个项目的坑几乎都是「不报错但结果是错的」，见 `docs/design-decisions.md`。",
        "",
        "## 包是怎么分的",
        "",
        "- `core`：改排轴编辑器、写模拟器要看的全部代码 + 讲「为什么」的文档。",
        "  抓数据的 `factory/`（131 KB）、账号的 `kurobbs/`（33 KB）、",
        "  报表 `calc/render/` 都没进来。",
        "- `docs`：人写的文档，**不含 changelog**。changelog 是「历史上改过什么」，",
        "  54 个文件 290 KB，塞进去只会挤掉真正要看的东西（`--with-changelog` 才带）。",
        "",
        "两个都贴 ≈ 32 万 token，要 1M 上下文那一档的模型；",
        "只贴 `core` 是 27 万，小一号的模型也能吃。",
        "",
        "## 排掉了什么",
        "",
        "| 排掉 | 为什么 |",
        "|---|---|",
        "| `data/` | 数据库、图标、录像，二进制读不了 |",
        "| `.workbuddy/` | 本地状态，**里面有登录 token** |",
        "| `tools/_private/` | 依赖外部服务，而且项目规矩是不点外部仓库名 |",
        "| `docs/changelog/` | 历史记录，不是现状 |",
        "",
        "## 重新生成",
        "",
        "```bash",
        "python tools/build/pack_context.py --group core --max-bytes 900000",
        "python tools/build/pack_context.py --group docs --max-bytes 900000",
        "python tools/build/pack_context.py --group code   # 全量代码，会分多卷",
        "python tools/build/pack_context.py --group core --scrub  # 替掉第三方项目名",
        "```",
        "",
        "**这两个文件里有对拍参照项目的名字**（`CC` / `WT` / `WL`）。项目规矩是"
        "「不点外部仓库名」—— 私聊用没关系，要贴到论坛或公开仓库时先加 `--scrub` 重生成。",
        "",
    ]
    path = out_dir / "README.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python tools/build/pack_context.py",
                                 description="把仓库打包成喂给外部 AI 的上下文文件")
    ap.add_argument("--group", choices=sorted(GROUPS), default="code",
                    help="打哪个包（默认 code）")
    ap.add_argument("--max-bytes", type=int, default=600_000,
                    help="每卷上限（字节），默认 600KB；超了自动分卷")
    ap.add_argument("--scrub", action="store_true",
                    help="替掉第三方项目名（要发公开场合时用）")
    ap.add_argument("--with-changelog", action="store_true",
                    help="连 docs/changelog 一起带（54 个文件 290KB，通常不需要）")
    ap.add_argument("--out-dir", default=str(OUT_DIR))
    args = ap.parse_args(argv)

    files = collect(GROUPS[args.group], with_changelog=args.with_changelog,
                    do_scrub=args.scrub)
    if not files:
        print("什么都没收到，检查 --group 和目录是否存在", file=sys.stderr)
        return 1

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tree = tree_of(files)
    parts = split(files, args.max_bytes)

    written: list[tuple[str, int, int]] = []
    for i, part in enumerate(parts, start=1):
        name = f"{args.group}-{i}.md" if len(parts) > 1 else f"{args.group}.md"
        page = render_part(part, group=args.group, idx=i, total=len(parts),
                           tree=tree, grand=files)
        path = out_dir / name
        path.write_text(page, encoding="utf-8")
        n = len(page.encode("utf-8"))
        written.append((name, len(part), n))

    total_kb = sum(n for _, _, n in written) / 1024
    print(f"范围 {args.group}：{len(files)} 个文件，{total_kb:.0f} KB，"
          f"粗估 {est_tokens(files) // 1000} K tokens → {out_dir}")
    for name, count, n in written:
        print(f"  {name}  {count} 个文件  {n / 1024:.0f} KB")
    if len(parts) > 1:
        print("分了多卷：一次贴一卷，或者告诉对方「先看第 1 卷，需要时再要第 2 卷」")

    readme = write_readme(out_dir)
    print(f"  {readme.name}  说明")
    return 0


if __name__ == "__main__":
    sys.exit(main())
