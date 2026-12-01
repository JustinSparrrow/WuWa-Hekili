"""
抓角色头像：从库街区 wiki 的角色列表取立绘，裁成方形存进 `data/icons/`.

为什么走 wiki 而不是贴图镜像
--------------------------
`static.nanoka.cc` 那套（`icon_fetcher.py` 用的）**只有技能图标，没有头像** ——
`SkillIcon<code>/SP_Icon<code><后缀>.webp` 全是没有脸的几何图标。
`api.encore.moe` 有立绘（`IconRolePile`），但只覆盖一部分角色，其余是真 404。

库街区 wiki 的角色列表接口一次返回 67 个共鸣者，每项带 `content.contentUrl`
（`prod-alicdn-community.kurobbs.com` 上的 240×320 竖版立绘）。这是目前
**覆盖最全**的一条：67/67 都有图。

为什么裁而不直接用
------------------
240×320 是竖版立绘（大头到腰）。头像格子是方的，所以取上方正方形再缩到 128。
顶部留 0 偏移 —— 立绘头顶本来就贴近上沿。

用法
----
    python tools/factory/avatar_fetcher.py            # 缺的才抓
    python tools/factory/avatar_fetcher.py --force    # 全部重抓
    python tools/factory/avatar_fetcher.py --dry-run  # 只列名单
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from modules.storage import dao                                     # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ICON_DIR = os.path.join(ROOT, "data", "icons", "characters")

API = "https://api.kurobbs.com/wiki/core/catalogue/item/getPage"
CATALOGUE = 1105          # 1105 = 共鸣者
SIZE = 128


def list_characters() -> list[tuple[str, str]]:
    """wiki 列表 -> [(中文名, 立绘 URL)]。参数必须 form 编码且带 wiki_type: 9。"""
    data = urllib.parse.urlencode({"catalogueId": CATALOGUE, "page": 1, "limit": 200}).encode()
    req = urllib.request.Request(API, data=data, headers={
        "wiki_type": "9",
        "User-Agent": "Mozilla/5.0",
        "Content-Type": "application/x-www-form-urlencoded",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        payload = json.load(r)
    if payload.get("code") != 200:
        raise RuntimeError(f"wiki 返回 code={payload.get('code')} {payload.get('msg')}")
    out = []
    for rec in payload["data"]["results"]["records"]:
        url = (rec.get("content") or {}).get("contentUrl") or ""
        if url:
            out.append((rec["name"], url))
    return out


def download(url: str, dst: str) -> str:
    """curl 子进程下载 —— urllib 对这类 CDN 会被 TLS 指纹挡掉。"""
    r = subprocess.run(["curl", "-s", "--compressed", "-m", "60", "-o", dst,
                        "-w", "%{http_code}", url], capture_output=True, text=True)
    code = (r.stdout or "").strip()
    if r.returncode != 0 or code != "200":
        raise RuntimeError(f"HTTP {code}（curl {r.returncode}）")
    return dst


def crop_square(src: str, dst: str, size: int = SIZE) -> None:
    from PIL import Image
    im = Image.open(src).convert("RGBA")
    # 立绘四周有大片透明边，先按内容裁掉，否则缩进头像格子会变成"小人站中间"
    box = im.getbbox()
    if box:
        im = im.crop(box)
    w, h = im.size
    side = min(w, h)
    left = (w - side) // 2
    im = im.crop((left, 0, left + side, side)).resize((size, size), Image.LANCZOS)
    im.save(dst, "PNG", optimize=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="抓角色头像")
    ap.add_argument("--force", action="store_true", help="已有也重抓")
    ap.add_argument("--dry-run", action="store_true", help="只打印名单")
    args = ap.parse_args()

    pairs = list_characters()
    print(f"wiki 返回 {len(pairs)} 个角色")

    by_cn = {c.name_cn: c for c in dao.list_characters()}
    tmp = os.path.join(ROOT, ".workbuddy", "tmp")
    os.makedirs(tmp, exist_ok=True)
    raw_path = os.path.join(tmp, "avatar_raw.png")

    ok = skip = fail = 0
    for cn, url in pairs:
        # wiki 把漂泊者拆成「漂泊者-男-衍射」这种，库里是「漂泊者·衍射」，
        # 而且四个形态的 name_en 都是 `Rover: X` —— 落到同一个 `Rover/` 目录。
        # 所以按前缀认，取第一张（女版通常排在前面）。
        if cn.startswith("漂泊者"):
            en = "Rover"
            out = os.path.join(ICON_DIR, en, "character", "avatar.png")
            if os.path.exists(out) and not args.force:
                skip += 1
                continue
            if not args.dry_run:
                try:
                    download(url, raw_path)
                    os.makedirs(os.path.dirname(out), exist_ok=True)
                    crop_square(raw_path, out)
                    ok += 1
                    print(f"  {cn:<10} OK (Rover)")
                except Exception as e:
                    fail += 1
                    print(f"  {cn:<10} 失败：{e}")
            continue

        ch = by_cn.get(cn)
        if ch is None or not ch.name_en:
            print(f"  {cn:<10} 库里没有这个角色，跳过")
            fail += 1
            continue
        # 漂泊者形态的 name_en 带冒号（`Rover: Spectro`），目录名不能带
        en = ch.name_en.split(":")[0].strip()
        out_dir = os.path.join(ICON_DIR, en, "character")
        out = os.path.join(out_dir, "avatar.png")
        if os.path.exists(out) and not args.force:
            skip += 1
            continue
        if args.dry_run:
            print(f"  {cn:<10} -> {en}")
            ok += 1
            continue
        try:
            download(url, raw_path)
            os.makedirs(out_dir, exist_ok=True)
            crop_square(raw_path, out)
            ok += 1
            print(f"  {cn:<10} OK {os.path.getsize(out)//1024}KB")
        except Exception as e:
            fail += 1
            print(f"  {cn:<10} 失败：{e}")
        time.sleep(0.25)          # CDN 是社区资源，别打太快

    print(f"\n成功 {ok} / 已有 {skip} / 失败 {fail}")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
