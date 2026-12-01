"""
按 `skill.icon` 抓技能图标 —— 取代「猜后缀」的那套。

为什么重写
----------
`icon_fetcher.py` 按 `SP_Icon<代号><后缀>` 猜路径（A1..A6 普攻、Y 技能、
C 解放、D 回路、QTE 变奏、T 延奏）。**猜错了一大片**：

    skill 槽（共赴长航）  实际是 B1，脚本当"形态变化"跳过了
    forte 槽（为寂静赋形）实际是 Y，脚本给了 skill 的图
    常态攻击            实际是通用库 `SkillIconNor/SP_IconNorKnife`，
                        脚本却拿 `A1..A4` 当"普攻 1~4 段"（那四张是别的图）

解包原文 `skill_trees[].skill.icon` 里**每个技能都写着完整路径**，
`combat.db` 的 `skill.icon` 现在存的就是它（`SkillIconAimisi/SP_IconAimisiB1`）。
这个脚本只做一件事：照着这个字段下载，不猜任何东西。

输出
----
    data/icons/_rebuild/skills/<资源名>.png      扁平，因为 437 个唯一图标零重名

**先建后删**：抓完不删旧目录。等抽检确认对得上，再整个替换 ——
一步删掉再抓，中途限速失败就是零图，编辑器/悬浮窗/素材工坊全空白。

用法
----
    python tools/factory/icon_refetch.py --list        # 只看要抓多少、缺什么
    python tools/factory/icon_refetch.py --limit 10    # 先试 10 张
    python tools/factory/icon_refetch.py               # 全量（已存在的跳过）
    python tools/factory/icon_refetch.py --retry       # 只补上次失败的
"""

from __future__ import annotations

import argparse
import io
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
_root = HERE
while not os.path.exists(os.path.join(_root, "main.py")) and _root != os.path.dirname(_root):
    _root = os.path.dirname(_root)
sys.path.insert(0, _root)

from modules.storage.connection import connect, data_dir               # noqa: E402

#: 和 `icon_fetcher.py` 用的是同一个 CDN，路径末尾拼 `<相对路径>.webp`
CDN = "https://static.nanoka.cc/assets/ww/UIResources/Common/Atlas/SkillIcon"

#: 解包站对空 UA 返回 403
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"

OUT_DIR = os.path.join(str(data_dir()), "icons", "_rebuild", "skills")

#: 并发数。限速是**按连接**算的，6 个能快一个数量级；
#: 再高容易被掐，而重试比少开几个线程贵得多。
WORKERS = 3
TIMEOUT = 40


def list_icons(retry_only: bool = False) -> list[str]:
    """库里所有唯一图标路径（`SkillIconAimisi/SP_IconAimisiB1`）。"""
    conn = connect(readonly=True)
    try:
        rows = [r["icon"] for r in conn.execute(
            "SELECT DISTINCT icon FROM skill WHERE icon IS NOT NULL AND icon != '' "
            "ORDER BY icon")]
    finally:
        conn.close()
    if retry_only:
        rows = [r for r in rows if not os.path.exists(_target(r))]
    return rows


def _target(icon: str) -> str:
    """
    落盘路径：扁平到 `skills/<资源名>.png`。

    437 个唯一图标里**没有一个重名**（`SP_IconNorKnife` 只在 `SkillIconNor/` 下），
    所以不需要保留目录层级 —— 查询时 `icon` 字段取末段就能对上。
    """
    return os.path.join(OUT_DIR, icon.rsplit("/", 1)[-1] + ".png")


def fetch_one(icon: str) -> tuple[str, str]:
    """
    下载一张。返回 `(icon, 状态)`，状态是 `ok` / `skip` / 错误原因。

    **用 curl 子进程而不是 urllib**：`static.nanoka.cc` 对 urllib 的 TLS 指纹
    限速，实测 100% 超时。curl 正常。
    """
    target = _target(icon)
    # 只看 .png：中转的 .webp 残留不代表这张抓好了
    if os.path.exists(target) and os.path.getsize(target) > 0:
        return icon, "skip"

    url = f"{CDN}/{icon}.webp"
    tmp = target + ".webp"
    try:
        for attempt in range(3):
            try:
                proc = subprocess.run(
                    ["curl", "-s", "-m", str(TIMEOUT), "-A", UA, "-o", tmp, url],
                    capture_output=True, timeout=TIMEOUT + 10)
            except subprocess.TimeoutExpired:
                continue
            if proc.returncode != 0:
                # `-m` 掐断时 http_code 仍是 200，只能看 returncode（28/143 = 超时）。
                # CDN 对同一 IP 的高频请求限速，隔一下再试通常就过了。
                time.sleep(1.5 * (attempt + 1))
                continue
            if not os.path.exists(tmp) or os.path.getsize(tmp) < 200:
                return icon, "空文件（多半是 404）"
            try:
                from PIL import Image
                with Image.open(tmp) as im:
                    im.convert("RGBA").save(target, "PNG")
            except Exception as e:                # noqa: BLE001
                return icon, f"解码失败: {e}"
            return icon, "ok"
        return icon, "curl 三次都超时"
    finally:
        # **不删 `.webp` 中转文件**：批量 `os.remove` 会触发环境的安全删除拦截
        # （一次删 50 个就要求人工确认），脚本会直接崩在半路。
        # 反正整个 `_rebuild/` 是临时目录、已被 gitignore，最后一起清掉就行。
        pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="按 skill.icon 抓技能图标")
    ap.add_argument("--list", action="store_true", help="只列计划，不下载")
    ap.add_argument("--limit", type=int, default=0, help="只抓前 N 张（试水用）")
    ap.add_argument("--retry", action="store_true", help="只补本地还没有的")
    args = ap.parse_args(argv)

    icons = list_icons(retry_only=args.retry)
    if args.limit:
        icons = icons[: args.limit]

    print(f"要抓 {len(icons)} 张 → {OUT_DIR}")
    if args.list:
        for icon in icons[:20]:
            print("  ", icon)
        if len(icons) > 20:
            print(f"   …… 还有 {len(icons) - 20} 张")
        return 0

    os.makedirs(OUT_DIR, exist_ok=True)
    started = time.time()
    stats = {"ok": 0, "skip": 0}
    failed: list[tuple[str, str]] = []

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for i, (icon, status) in enumerate(ex.map(fetch_one, icons), 1):
            if status in stats:
                stats[status] += 1
            else:
                failed.append((icon, status))
            if i % 40 == 0 or i == len(icons):
                print(f"  {i}/{len(icons)}  成功 {stats['ok']}  跳过 {stats['skip']}  "
                      f"失败 {len(failed)}  ({time.time() - started:.0f}s)", flush=True)

    print(f"\n完成：成功 {stats['ok']} / 跳过 {stats['skip']} / 失败 {len(failed)}，"
          f"耗时 {time.time() - started:.0f}s")
    if failed:
        print("失败清单（重跑 `--retry` 可补）：")
        for icon, why in failed[:15]:
            print(f"  {icon}  ← {why}")
        if len(failed) > 15:
            print(f"  …… 还有 {len(failed) - 15} 条")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
