"""
批量抓取声骸图标（按 `combat.db` 的 `echo.icon` 字段，零猜测）。

数据来源
--------
`combat.db` 的 `echo` 表全部 187 条记录均自带官方解包图标路径，如：
  - `/Game/Aki/UI/UIResources/Common/Image/IconMonsterHead/T_IconMonsterHead_34022_UI.T_IconMonsterHead_34022_UI`
  - `/Game/Aki/UI/UIResources/Common/Image/IconMonsterGoods/T_IconMonsterGoods_011_UI.T_IconMonsterGoods_011_UI`

映射到 CDN：
  `https://static.nanoka.cc/assets/ww/UIResources/Common/Image/<subdir>/<stem>.webp`

输出路径
--------
`data/icons/echoes/<game_id>.png`（与 `user.db` 中 `phantomId` 一一对应），
并同步输出 `data/icons/echoes/_index.json`（`{name_cn: game_id}`）供按名查找。

用法
----
    python -m pipelines.assets.echo_icon_fetcher --list
    python -m pipelines.assets.echo_icon_fetcher --limit 10
    python -m pipelines.assets.echo_icon_fetcher
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
_root = HERE
while not os.path.exists(os.path.join(_root, "main.py")) and _root != os.path.dirname(_root):
    _root = os.path.dirname(_root)
if _root not in sys.path:
    sys.path.insert(0, _root)

from modules.storage.connection import connect, echo_icons_dir  # noqa: E402

CDN = "https://static.nanoka.cc/assets/ww"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
OUT_DIR = str(echo_icons_dir())
WORKERS = 4
TIMEOUT = 25


def _icon_to_url(raw_icon: str) -> str:
    """`/Game/Aki/UI/UIResources/.../T_Foo.T_Foo` → `https://static.nanoka.cc/assets/ww/UIResources/.../T_Foo.webp`"""
    p = (raw_icon or "").strip().split(".")[0]
    for prefix in ("/Game/Aki/UI/", "/Game/Aki/"):
        if p.startswith(prefix):
            p = p[len(prefix):]
            break
    if not p:
        return ""
    return f"{CDN}/{p}.webp"


def list_echo_icons(retry_only: bool = False) -> list[tuple[str, str, str]]:
    """返回 `[(game_id, name_cn, raw_icon), ...]`。"""
    conn = connect(readonly=True)
    try:
        rows = [
            (str(r["game_id"]), str(r["name_cn"]), str(r["icon"]))
            for r in conn.execute(
                "SELECT game_id, name_cn, icon FROM echo "
                "WHERE dataset_id = (SELECT MAX(id) FROM dataset) "
                "  AND game_id IS NOT NULL AND icon IS NOT NULL AND icon != '' "
                "ORDER BY game_id"
            )
        ]
    finally:
        conn.close()
    if retry_only:
        rows = [x for x in rows if not os.path.exists(os.path.join(OUT_DIR, f"{x[0]}.png"))]
    return rows


def fetch_one(item: tuple[str, str, str]) -> tuple[str, str, str]:
    gid, name_cn, raw_icon = item
    target = os.path.join(OUT_DIR, f"{gid}.png")
    if os.path.exists(target) and os.path.getsize(target) > 200:
        return gid, name_cn, "skip"

    url = _icon_to_url(raw_icon)
    if not url:
        return gid, name_cn, "空路径"

    tmp = target + ".webp"
    try:
        for attempt in range(3):
            try:
                proc = subprocess.run(
                    ["curl.exe" if os.name == "nt" else "curl",
                     "-s", "-m", str(TIMEOUT), "-A", UA, "-o", tmp, url],
                    capture_output=True, timeout=TIMEOUT + 10,
                )
            except subprocess.TimeoutExpired:
                continue
            if proc.returncode != 0:
                time.sleep(1.2 * (attempt + 1))
                continue
            if not os.path.exists(tmp) or os.path.getsize(tmp) < 200:
                return gid, name_cn, "空文件(404)"
            try:
                from PIL import Image
                with Image.open(tmp) as im:
                    im = im.convert("RGBA")
                    im.thumbnail((128, 128))
                    im.save(target, "PNG", optimize=True)
            except Exception as e:                # noqa: BLE001
                return gid, name_cn, f"解码失败: {e}"
            finally:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            return gid, name_cn, "ok"
        return gid, name_cn, "下载超时"
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def write_index(items: list[tuple[str, str, str]]) -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    idx = {name_cn: gid for gid, name_cn, _ in items if os.path.isfile(os.path.join(OUT_DIR, f"{gid}.png"))}
    with open(os.path.join(OUT_DIR, "_index.json"), "w", encoding="utf-8") as f:
        json.dump(idx, f, ensure_ascii=False, indent=2)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="批量抓取 187 个声骸图标至 data/icons/echoes/")
    ap.add_argument("--list", action="store_true", help="只列出待抓取清单")
    ap.add_argument("--limit", type=int, default=0, help="只抓前 N 张")
    ap.add_argument("--retry", action="store_true", help="只补本地缺失的")
    args = ap.parse_args(argv)

    all_items = list_echo_icons(retry_only=False)
    items = list_echo_icons(retry_only=args.retry)
    if args.limit:
        items = items[: args.limit]

    print(f"声骸图标待处理 {len(items)} 张 → {OUT_DIR}")
    if args.list:
        for gid, nm, ic in items[:20]:
            print(f"  {gid:<10} {nm:<14} {_icon_to_url(ic)}")
        return 0

    os.makedirs(OUT_DIR, exist_ok=True)
    t0 = time.time()
    stats = {"ok": 0, "skip": 0}
    failed: list[tuple[str, str, str]] = []

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for i, (gid, nm, status) in enumerate(ex.map(fetch_one, items), 1):
            if status in stats:
                stats[status] += 1
            else:
                failed.append((gid, nm, status))
            if i % 40 == 0 or i == len(items):
                print(f"  {i}/{len(items)}  成功 {stats['ok']}  跳过 {stats['skip']}  "
                      f"失败 {len(failed)}  ({time.time() - t0:.1f}s)", flush=True)

    write_index(all_items)
    print(f"完成：成功 {stats['ok']} / 跳过 {stats['skip']} / 失败 {len(failed)}，耗时 {time.time() - t0:.1f}s")
    for gid, nm, why in failed[:15]:
        print(f"  失败: {gid} {nm} ← {why}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
