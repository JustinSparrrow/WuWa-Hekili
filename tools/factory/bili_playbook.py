"""
把一个 UP 主的鸣潮攻略视频批量抓成文字稿（`data/combat/playbook/_raw/`），可选入库。

为什么要"批量 + 带日期"
----------------------
作者的要求是「时间最近的游戏理解覆盖久远的」。这句话落到实现上就是两条：
  1. 每份稿子必须带**视频发布时间**（不是抓取时间）—— 抓取时间只说明我什么时候下的
  2. 同一角色多份稿子时按发布时间取最新，旧的不删（留 `_archive/`，因为"旧"有时是对的）

视频的两种取文字方式（按优先级自动选）
------------------------------------
  caption  官方 AI 字幕。有就用，最省事也最准
  asr      没有字幕 → 下音频 → 本地 faster-whisper 转写（约 0.25 倍实时）
           术语一定错，别直接信，按 `playbook/README.md` 的校正规则过一遍

用法
----
    # 1) 先只列清单，确认要抓哪些（不发一次下载请求）
    python tools/factory/bili_playbook.py --mid 6014992 --keyword 鸣潮 --mode list

    # 2) 抓最近 10 部有字幕的
    python tools/factory/bili_playbook.py --mid 6014992 --limit 10

    # 3) 没字幕的也抓（下音频转写，慢）
    python tools/factory/bili_playbook.py --mid 6014992 --limit 3 --asr

    # 4) 抓完写入数据库索引（playbook 表）
    python tools/factory/bili_playbook.py --mid 6014992 --limit 10 --db

    # 5) 全量跑（角色攻略优先，可随时 Ctrl-C，再跑同一条命令会从断点续）
    python tools/factory/bili_playbook.py --mid 6014992 --limit 0 --asr --db --char-only

续跑靠 `_meta.json` + `_raw/` 双判：两份都在才算抓过。所以中断不会重跑已经出稿的，
也不会漏掉"跑到一半被杀"的那一部。

前置：本机装好 Edge，且跑过一次 `python tools/_private/bili_captions.py --login`
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools", "_private"))

from asr import PROMPT as ASR_PROMPT                          # noqa: E402
from bili_captions import mixin_key, open_ctx, sign          # noqa: E402

PLAYBOOK = os.path.join(ROOT, "data", "combat", "playbook")
RAW = os.path.join(PLAYBOOK, "_raw")
META = os.path.join(PLAYBOOK, "_meta.json")
INDEX = os.path.join(PLAYBOOK, "_index.json")
AUDIO = os.path.join(ROOT, ".workbuddy", "tmp")

#: 标题里出现这些词就不抓 —— 不是攻略，抓了只是浪费转写时间
SKIP_WORDS = ("鉴赏", "抽卡", "直播回放", "前瞻", "杂谈", "剪辑", "混剪", "二创",
              "剧情", "EP", "MV", "壁纸", "表情包")

#: 单字角色名（椿 / 心）后面跟这些词，才算真的在讲这个角色。
#: 只靠 `in` 匹配单字名会命中「核心」「中心」「心头好」。
GUIDE_WORDS = ("攻略", "解析", "养成", "手法", "教学", "配队", "值得抽", "抽取建议")


def _slug(s: str, limit: int = 30) -> str:
    s = re.sub(r"[【】\[\]（）()《》/\\.:：?？!！|*\"<>]", "", s)
    s = re.sub(r"\s+", "", s)
    return s[:limit]


def _date(ts: int | None) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d") if ts else ""


class Bili:
    """一个页面 + 签名，所有请求都走它。避免每个函数各拿一份 wbi key。"""

    def __init__(self, ctx, page):
        self.ctx, self.page = ctx, page
        nav = self.get("https://api.bilibili.com/x/web-interface/nav")
        d = nav.get("data") or {}
        if not d.get("isLogin"):
            raise SystemExit("未登录。先跑：python tools/_private/bili_captions.py --login")
        self.uname = d.get("uname")
        self.mixin = mixin_key(d["wbi_img"]["img_url"], d["wbi_img"]["sub_url"])

    def get(self, url: str) -> dict:
        return json.loads(self.page.evaluate(
            "async u => { const r = await fetch(u, {credentials:'include'});"
            " return await r.text(); }", url))

    def signed(self, path: str, params: dict) -> dict:
        return self.get(f"{path}?{sign(params, self.mixin)}")

    def list_videos(self, mid: str, pages: int | None = None) -> list[dict]:
        """拉全部投稿（每页 30 条）。3061 个投稿约 103 页，2~3 分钟。"""
        out, pn, total = [], 1, None
        while True:
            r = self.signed("https://api.bilibili.com/x/space/wbi/arc/search",
                            {"mid": mid, "ps": 30, "pn": pn,
                             "order": "pubdate", "platform": "web"})
            if r.get("code") != 0:
                print(f"  第 {pn} 页失败：{r.get('message')}")
                break
            data = r.get("data") or {}
            page = data.get("page") or {}
            total = total or page.get("count") or 0
            vlist = ((data.get("list") or {}).get("vlist") or [])
            if not vlist:
                break
            out.extend(vlist)
            print(f"  已取 {len(out)}/{total}", end="\r", flush=True)
            if pages and pn >= pages:
                break
            if len(out) >= total:
                break
            pn += 1
            time.sleep(0.35)                     # 别把接口打急
        print(f"\n  共 {len(out)} 条投稿")
        return out


def pick_videos(videos: list[dict], args) -> list[dict]:
    rows = []
    for v in videos:
        title = v.get("title") or ""
        if args.keyword and args.keyword not in title:
            continue
        if any(w in title for w in SKIP_WORDS) and not args.all:
            continue
        day = _date(v.get("created"))
        if args.since and day < args.since:
            continue
        if args.until and day > args.until:
            continue
        rows.append({
            "bvid": v["bvid"],
            "title": title,
            "published_at": day,
            "duration_s": v.get("length", ""),
            "play": v.get("play"),
            "author": v.get("author"),
            "mid": v.get("mid"),
        })
    rows.sort(key=lambda r: r["published_at"], reverse=True)
    return rows


def download_audio(bili: Bili, aid: int, cid: int, out: str) -> bool:
    r = bili.get(f"https://api.bilibili.com/x/player/playurl?avid={aid}&cid={cid}"
                 f"&fnval=16&fnver=0&fourk=1")
    aud = ((r.get("data") or {}).get("dash") or {}).get("audio") or []
    if not aud:
        return False
    a = max(aud, key=lambda x: x.get("bandwidth") or 0)
    p = subprocess.run(["curl", "-s", "-m", "600", "-A", "Mozilla/5.0",
                        "-H", "Referer: https://www.bilibili.com/",
                        "-o", out, "-w", "%{http_code}", a["baseUrl"]],
                       capture_output=True, text=True)
    return p.stdout.strip() == "200" and os.path.exists(out) and os.path.getsize(out) > 10000


def _apply_range(rows: list[dict], args) -> list[dict]:
    """按日期区间过滤（缓存里的条目已带 published_at）。保持倒序。"""
    out = [r for r in rows
           if (not args.since or r["published_at"] >= args.since)
           and (not args.until or r["published_at"] <= args.until)]
    out.sort(key=lambda r: r["published_at"], reverse=True)
    return out


def _load_index(mid: str, keyword: str) -> list[dict] | None:
    """读 `_index.json` 缓存。mid / 关键词对不上就不用 —— 换个人还沿用旧清单是灾难。"""
    if not os.path.exists(INDEX):
        return None
    try:
        d = json.load(open(INDEX, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if str(d.get("mid")) != str(mid) or d.get("keyword") != keyword:
        return None
    return d.get("videos") or None


def character_in(title: str) -> str | None:
    """标题里出现库内角色名就记下来（用于"这角色有哪些攻略档"）。

    两处必须归一，否则会漏：
      1. **间隔号**：库里的正式名是「陆·赫斯」，标题里写「陆赫斯」——直接 in 撞不上
      2. **单字名**：库里真有「椿」「漂」这种一字名，用 in 会命中「核心」「中心」，
         所以单字名只认「标题以它开头/结尾」的整词位置
    从长到短匹配，避免"莉莉"命中"莉莉丝"。
    """
    try:
        from modules.storage import dao
    except Exception:
        return None

    flat = title.replace("·", "").replace("・", "")
    body = re.sub(r"^【[^】]*】", "", flat)          # 去掉「【鸣潮】」这种前缀再判开头
    hits = []
    for c in dao.list_characters():
        name = c.name_cn or ""
        if not name:
            continue
        plain = name.replace("·", "").replace("・", "")
        if len(plain) >= 2:
            if plain in flat:
                hits.append(name)
        elif body.startswith(plain) or any(f"{plain}{w}" in flat for w in GUIDE_WORDS):
            hits.append(name)
    return max(hits, key=len) if hits else None


def _already_done(meta: dict, bvid: str) -> bool:
    """这份稿子之前抓过没有。**必须同时看 meta 和 raw 文件**：
    只查 meta 会漏掉"写到一半被 Ctrl-C"的（meta 是最后一步才写）。

    `raw` 有两种形态：常规是一条字符串；莉莉那种手工合稿是**字符串列表**。
    """
    for rec in meta.values():
        if not (isinstance(rec, dict) and rec.get("bvid") == bvid):
            continue
        rel = rec.get("raw") or ""
        rels = rel if isinstance(rel, list) else [rel]
        return bool(rels) and all(r and os.path.exists(os.path.join(PLAYBOOK, r))
                                  for r in rels)
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mid", default="", help="UP 主的 mid（棉被 = 6014992）")
    ap.add_argument("--from-bv", default="", help="从某个视频反查 UP 主")
    ap.add_argument("--keyword", default="鸣潮", help="标题必须包含（默认 鸣潮，空字符串=不过滤）")
    ap.add_argument("--since", default="", help="起始日期 YYYY-MM-DD")
    ap.add_argument("--until", default="", help="结束日期 YYYY-MM-DD")
    ap.add_argument("--limit", type=int, default=10,
                    help="最多抓几部（list 模式不限；0 = 不限，配合续跑用）")
    ap.add_argument("--mode", choices=("list", "fetch"), default="fetch")
    ap.add_argument("--asr", action="store_true", help="没字幕时下音频转写（慢）")
    ap.add_argument("--model", default="small")
    ap.add_argument("--beam", type=int, default=1,
                    help="beam_size。1=贪心（快一倍），5=准一点但很慢")
    ap.add_argument("--threads", type=int, default=12, help="转写线程数")
    ap.add_argument("--all", action="store_true", help="不跳过鉴赏/前瞻等非攻略标题")
    ap.add_argument("--char-only", action="store_true",
                    help="只抓标题能对上库内角色的（真·角色攻略；总览/活动/杂谈剔掉）")
    ap.add_argument("--force", action="store_true",
                    help="已抓过的也重抓（默认续跑：meta 里有的跳过）")
    ap.add_argument("--db", action="store_true", help="写入 playbook 表")
    ap.add_argument("--pages", type=int, default=0, help="只拉前 N 页投稿（0=全部）")
    ap.add_argument("--refresh", action="store_true",
                    help="忽略 _index.json 缓存，重新拉投稿列表（3061 条约 80 秒）")
    args = ap.parse_args()

    from playwright.sync_api import sync_playwright

    os.makedirs(RAW, exist_ok=True)
    with sync_playwright() as pw:
        ctx = open_ctx(pw, headless=True)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto("https://www.bilibili.com/", wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(700)
            bili = Bili(ctx, page)
            print(f"登录：{bili.uname}")

            mid = args.mid
            if not mid and args.from_bv:
                v = bili.get(f"https://api.bilibili.com/x/web-interface/view"
                             f"?bvid={args.from_bv}")["data"]
                mid, up = v["owner"]["mid"], v["owner"]["name"]
                print(f"UP：{up} (mid={mid})")
            if not mid:
                raise SystemExit("需要 --mid 或 --from-bv")

            cached = _load_index(mid, args.keyword) if not args.refresh else None
            if cached is not None:
                # 缓存里是**已通过关键词/跳过词过滤**的全集，但日期区间是每次调用才定的，
                # 必须重新过一遍 —— 否则 `--since` 静默失效，抓回一堆不想要的旧视频。
                picked = _apply_range(cached, args)
                print(f"用缓存清单（{INDEX}），--refresh 可重拉")
            else:
                videos = bili.list_videos(mid, args.pages or None)
                picked = pick_videos(videos, args)
            print(f"命中 {len(picked)} 部（关键词「{args.keyword}」"
                  f"{'，自 ' + args.since if args.since else ''}）")

            if args.mode == "list":
                with open(INDEX, "w", encoding="utf-8") as f:
                    json.dump({"mid": mid, "keyword": args.keyword,
                               "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
                               "videos": picked}, f, ensure_ascii=False, indent=2)
                for r in picked[:30]:
                    print(f"  {r['published_at']}  {r['bvid']}  {r['title'][:44]}")
                named = [r for r in picked if character_in(r["title"])]
                print(f"…清单已写 {INDEX}"
                      f"（{len(picked)} 部，其中 {len(named)} 部标题能对上库内角色）")
                return 0

            meta = json.load(open(META, encoding="utf-8")) if os.path.exists(META) else {}

            queue = picked
            if args.char_only:
                queue = [r for r in picked if character_in(r["title"])]
                print(f"只抓能对上角色的：{len(queue)} / {len(picked)} 部")

            model = None
            done = skipped = 0
            for rec in queue:
                if args.limit and done >= args.limit:
                    break
                bvid = rec["bvid"]
                if not args.force and _already_done(meta, bvid):
                    skipped += 1
                    continue
                view = bili.get(f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}")
                if view.get("code") != 0:
                    print(f"  跳过 {bvid}（{view.get('message')}）")
                    continue
                info = view["data"]
                print(f"\n[{done + 1}/{len(queue)}"
                      f"{'，已跳过 ' + str(skipped) if skipped else ''}] "
                      f"{info['pubdate'] and _date(info['pubdate'])} {info['title'][:40]}")

                texts, kind, used_model = [], "", ""
                for p in info.get("pages") or [{"cid": info["cid"], "page": 1}]:
                    qs = sign({"aid": info["aid"], "cid": p["cid"], "bvid": bvid}, bili.mixin)
                    pl = bili.get(f"https://api.bilibili.com/x/player/wbi/v2?{qs}")
                    subs = (((pl.get("data") or {}).get("subtitle") or {})
                            .get("subtitles") or [])
                    if subs:
                        s = subs[0]
                        url = s["subtitle_url"]
                        if url.startswith("//"):
                            url = "https:" + url
                        body = ctx.request.get(
                            url, headers={"Referer": "https://www.bilibili.com/"}
                        ).json().get("body") or []
                        if body:
                            texts.append("\n".join(
                                f"[{int(b['from']) // 60:02d}:{b['from'] % 60:05.2f}] "
                                f"{b['content'].strip()}"
                                for b in body if b.get("content", "").strip()))
                            kind = "caption"
                            print(f"    P{p.get('page', 1)} 字幕 {len(body)} 句")
                            continue
                    if not args.asr:
                        print(f"    P{p.get('page', 1)} 无字幕（加 --asr 可转写）")
                        continue
                    tmp = os.path.join(AUDIO, f"{bvid}_{p['cid']}.m4a")
                    if not download_audio(bili, info["aid"], p["cid"], tmp):
                        print(f"    P{p.get('page', 1)} 音频下载失败")
                        continue
                    if model is None:
                        os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
                        from faster_whisper import WhisperModel
                        print(f"    加载模型 {args.model}…", flush=True)
                        model = WhisperModel(args.model, device="cpu",
                                             compute_type="int8",
                                             cpu_threads=args.threads)
                    lines = transcribe_audio(model, tmp, args.beam)
                    if lines:
                        texts.append("\n".join(lines))
                        kind, used_model = "asr", args.model
                        print(f"    P{p.get('page', 1)} 转写 {len(lines)} 句")
                    os.remove(tmp)

                if not texts:
                    print("    两个分 P 都没拿到文字，跳过")
                    continue

                text = "\n\n".join(texts)
                raw_name = f"{bvid}.{_slug(info['title'])}.{kind or 'none'}.txt"
                raw_path = os.path.join(RAW, raw_name)
                with open(raw_path, "w", encoding="utf-8") as f:
                    f.write(text)
                done += 1

                key = character_in(info["title"]) or bvid
                meta[key] = {
                    "cn": key,
                    "bvid": bvid,
                    "title": info["title"],
                    "author": info["owner"]["name"],
                    "source": f"https://www.bilibili.com/video/{bvid}/",
                    "published_at": _date(info.get("pubdate")),
                    "fetched_at": dt.datetime.now().isoformat(timespec="seconds"),
                    "duration_s": info.get("duration"),
                    "text_kind": kind,
                    "asr_model": used_model,
                    "chars": len(text),
                    "raw": os.path.relpath(raw_path, PLAYBOOK).replace("\\", "/"),
                }
                with open(META, "w", encoding="utf-8") as f:
                    json.dump(meta, f, ensure_ascii=False, indent=2)

                if args.db:
                    from modules.storage import dao
                    dao.upsert_playbook(
                        bvid=bvid, title=info["title"], author=info["owner"]["name"],
                        published_at=_date(info.get("pubdate")),
                        duration_s=info.get("duration") or 0,
                        character_key=key if key != bvid else None,
                        kind="video", source_url=f"https://www.bilibili.com/video/{bvid}/",
                        path=os.path.relpath(raw_path, ROOT).replace("\\", "/"),
                        char_count=len(text), text_kind=kind, asr_model=used_model)
                    print("    已入库")

            print(f"\n完成 {done} 部。原文在 {RAW}")
            return 0 if done else 1
        finally:
            ctx.close()


def transcribe_audio(model, path: str, beam: int = 1) -> list[str]:
    """
    解码自己来（av19 与 faster-whisper 内置解码不兼容，见 asr.py 注释）。

    `beam_size` 默认 1（贪心）。实测 beam=5 在 15 分钟的攻略口播上要 0.45 倍实时，
    64 部就要 8 小时；贪心大约快一倍，而我们要的是"他说了什么"，不是逐字稿 ——
    术语本来就靠人工校正表，多这点精度换不来什么。
    """
    from asr import decode_mono16k
    segs, _ = model.transcribe(decode_mono16k(path), language="zh", beam_size=beam,
                               vad_filter=True, initial_prompt=ASR_PROMPT)
    return [f"[{int(s.start) // 60:02d}:{s.start % 60:05.2f}] {s.text.strip()}"
            for s in segs if s.text.strip()]


if __name__ == "__main__":
    sys.exit(main())
