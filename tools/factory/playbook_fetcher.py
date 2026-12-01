"""
抓角色玩法（轮换 / 思路）原文，存成 `data/combat/playbook/<英文名>.txt`.

为什么不用视频
--------------
作者最初的设想是"把攻略视频学下来"。但模型不能被视频训练（这条路早验证过：
`chat` 不收视频、官方素材剪辑过不能数帧），而一部 20 分钟视频转成文字约万字，
60 个角色就是几百部 —— 成本远高于收益。

真正的问题不是"视频还是文字"，是**谁已经把玩法整理成可读的分步描述**。
Prydwen 的每个角色页有一节 `Rotation & How to play`：明确的步骤列表、
前置条件（"At S6"、"requires Phoebe + Spectro Rover"）、以及**更新日期**。
这正是我们要的结构，而且是免费的。

为什么必须用 Playwright
-----------------------
`curl` 直接请求一律 403（Cloudflare 只放真浏览器）。就算过了，正文也藏在
`GAMEPLAY AND TEAMS` 这个**标签页**里 —— 不点开只拿到 6.5k 字的目录壳。
所以：真浏览器 → 点标签 → 滚动触发懒加载 → 取正文 → 切出 Rotation 那一节。

"新的覆盖旧的"
--------------
每份原文都带 `Last updated` 日期，一起写进文件名旁边的 `.meta.json`。
同一角色以后抓到的更新版本会覆盖原文，但旧版留档到 `_archive/` ——
这样"为什么这角色打法变了"能回答，而不是被悄悄改掉。

用法
----
    python tools/factory/playbook_fetcher.py --char 赞妮,菲比
    python tools/factory/playbook_fetcher.py --all
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from modules.storage import dao                                     # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT_DIR = os.path.join(ROOT, "data", "combat", "playbook")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
BASE = "https://prydwen.gg/wuthering-waves/characters/{slug}/"


def slug_of(name_en: str) -> str:
    """`Rover: Spectro` -> `rover-spectro`；`Xiangli Yao` -> `xiangli-yao`。"""
    s = name_en.lower().replace(":", "").replace(" ", "-")
    return re.sub(r"-+", "-", s).strip("-")


def extract(text: str) -> tuple[str, str]:
    """切出 Rotation 那一节，返回 (正文, 更新日期)。"""
    m = re.search(r"Last updated:\s*([0-9]{1,2}/\w+/[0-9]{4})", text)
    updated = m.group(1) if m else ""
    i = text.find("Rotation & How to play")
    if i < 0:
        return "", updated
    body = text[i:]
    # 到下一个大节为止（Prydwen 的节标题都是大写单词）
    j = re.search(r"\n(?:TEAMS|TEAM COMPOSITIONS|SYNERGIES|CALCULATIONS)\b", body[i:i + 20000])
    if j:
        body = body[:i + j.start()] if False else body[:j.start()]
    return body.strip(), updated


def fetch_one(page, name_en: str) -> tuple[str, str] | None:
    slug = slug_of(name_en)
    page.goto(BASE.format(slug=slug), wait_until="load", timeout=60000)
    if "Best Build Guide" not in page.title():
        return None
    try:
        page.get_by_text("GAMEPLAY AND TEAMS", exact=False).first.click(timeout=8000)
    except Exception:
        pass
    page.wait_for_timeout(1800)
    for _ in range(8):                     # 懒加载：滚到底再取
        page.mouse.wheel(0, 1600)
        page.wait_for_timeout(250)
    return extract(page.inner_text("body"))


def main() -> int:
    ap = argparse.ArgumentParser(description="抓角色玩法原文")
    ap.add_argument("--char", help="中文名，逗号分隔")
    ap.add_argument("--all", action="store_true", help="全部角色")
    ap.add_argument("--limit", type=int, help="只做前 N 个（试跑用）")
    args = ap.parse_args()

    chars = [c for c in dao.list_characters() if c.name_en]
    if args.char:
        want = {x.strip() for x in args.char.split(",")}
        chars = [c for c in chars if c.name_cn in want]
    if args.limit:
        chars = chars[:args.limit]
    if not chars:
        print("没有要处理的角色")
        return 1

    from playwright.sync_api import sync_playwright

    os.makedirs(OUT_DIR, exist_ok=True)
    meta_path = os.path.join(OUT_DIR, "_meta.json")
    meta = json.load(open(meta_path, encoding="utf-8")) if os.path.exists(meta_path) else {}

    ok = miss = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(user_agent=UA, viewport={"width": 1400, "height": 1000})
        for c in chars:
            en = c.name_en.split(":")[0].strip()
            try:
                got = fetch_one(page, c.name_en)
            except Exception as e:
                print(f"  {c.name_cn:<10} 抓取异常：{type(e).__name__}")
                miss += 1
                continue
            if not got or not got[0]:
                print(f"  {c.name_cn:<10} 页面没有轮换段（slug={slug_of(c.name_en)}）")
                miss += 1
                continue
            body, updated = got
            dst = os.path.join(OUT_DIR, f"{en}.txt")
            if os.path.exists(dst) and meta.get(en, {}).get("updated") == updated:
                print(f"  {c.name_cn:<10} 未更新（{updated}）")
                continue
            if os.path.exists(dst):
                arch = os.path.join(OUT_DIR, "_archive")
                os.makedirs(arch, exist_ok=True)
                os.replace(dst, os.path.join(arch, f"{en}-{meta.get(en, {}).get('updated', 'old')}.txt"))
            with open(dst, "w", encoding="utf-8") as f:
                f.write(body)
            meta[en] = {"cn": c.name_cn, "slug": slug_of(c.name_en),
                        "updated": updated, "chars": len(body)}
            ok += 1
            print(f"  {c.name_cn:<10} OK {len(body)} 字（更新于 {updated}）")
        browser.close()

    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(f"\n成功 {ok} / 没抓到 {miss}；输出 {OUT_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
