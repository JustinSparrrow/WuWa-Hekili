"""
鸣潮 wiki 技能文本抓取器 —— 补 nanoka 配表里「有模板没数值」的缺口。

为什么需要它
------------
`data/combat/characters/*.json` 里延奏技能的 desc 是带占位符的模板：

    "desc": "下一位登场角色普攻伤害加深{0}，效果持续{1}秒…",
    "params": []          ← 空数组

`params` 空不是我们入库丢了，解包源里就没有。全项目统计 178 个技能是这种情况
（延奏 57 / 固有技能 114 / 谐度破坏 7）。乘区结构能从模板推出来，数值推不出来。

而库街区 wiki 是编辑者照着游戏手填的，**数值直接写在文本里**：

    "队伍中的角色全伤害加深25%，持续30秒。"

这反而是更好解析的形态 —— 不用查参数表，`calc/buff_parse.py` 的
`text_buffs()` 直接就能吃。

接口怎么来的
------------
wiki.kurobbs.com 是 React SPA，直接 GET 只能拿到 12KB 空壳。但它在
`/resource/wiki/prod/assets/index-*.js`（1.6MB bundle）里把所有后端路径都写死了，
从里面扒出来的两个读接口：

    POST /wiki/core/catalogue/item/getPage
         catalogueId=1105&page=1&limit=100   → 67 个共鸣者（含 entryId）

    POST /wiki/core/catalogue/item/getEntryDetail
         id=<entryId>                        → 单条正文，291KB

两个必须注意的点：

1. **参数用 form 编码，不是 JSON**。用 JSON 传会返回 `code:500 系统异常`，
   看着像接口不存在，其实只是格式不对。
2. **必须带 `wiki_type: 9` 头**（9 = 鸣潮）。不加也能通，但返回的是通用结构。
3. 同一套 `/wiki/core/entry/*` 路径要登录（"访问令牌不能为空"），
   但 `/wiki/core/catalogue/item/*` 是公开的 —— 只走后者。

页面结构
--------
`content.modules` 是模块列表，技能在「角色养成」下的 `tabs-component`：

    module[1] 角色养成
      components[0] title="技能介绍"
        tabs: 常态攻击 / 共鸣技能 / 共鸣回路 / 共鸣解放 / 变奏技能 / 延奏技能 / 谐度破坏

**按 tab 的 title 找，不按索引** —— 角色之间 tab 数量不一致，新角色甚至整页是空的
（安娜、露希尔目前只有基础资料，属正常，记 skipped 不算失败）。

顺带存的字段
------------
同一次请求里能拿到的东西都存下来，以后要用不必再抓 67 × 291KB 一遍：
- 共鸣链（components[1]）
- 技能突破材料（components[3]，含「生命提升 1.80%」这类技能树属性节点）
- 各等级突破数值（module[0] 的「角色统计」，含 `生命提升 0%（12%）`）

用法
----
    python -m pipelines.factory.wiki_outro_fetcher            # 全量抓，已有则跳过
    python -m pipelines.factory.wiki_outro_fetcher --force    # 重新抓
    python -m pipelines.factory.wiki_outro_fetcher --only 莉莉 散华
"""

from __future__ import annotations

import argparse
import html as H
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

API = "https://api.kurobbs.com"
CATALOGUE_CONSONATOR = 1105          # 目录页「共鸣者」
WIKI_TYPE = "9"                      # 9 = 鸣潮
OUT = os.path.join(ROOT, "data", "combat", "wiki_skills.json")

# 要留全文的 tab
SKILL_TABS = ("常态攻击", "共鸣技能", "共鸣回路", "共鸣解放",
              "变奏技能", "延奏技能", "谐度破坏")


def _log(msg: str) -> None:
    print(msg, flush=True)


def api_post(path: str, data: str, timeout: int = 60) -> dict:
    """
    form 编码 POST。用 curl 子进程而不是 urllib —— 和 nanoka 那边同一个理由：
    服务端会挑客户端，curl 稳定。这里不走 netfetch 是因为那份代码是给
    GET + 静态文件写的（带版本探测、并发落盘），接口 POST 的语义对不上。
    """
    r = subprocess.run(
        ["curl", "-s", "--max-time", str(timeout), "-X", "POST", API + path,
         "-H", "Content-Type: application/x-www-form-urlencoded",
         "-H", f"wiki_type: {WIKI_TYPE}",
         "-H", "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
         "-d", data],
        capture_output=True,
    )
    if r.returncode != 0:
        raise RuntimeError(f"curl 退出码 {r.returncode}（超时或被杀）")
    body = r.stdout.decode("utf-8", "replace")
    d = json.loads(body)
    if d.get("code") != 200:
        raise RuntimeError(f"接口错误 {d.get('code')}: {d.get('msg')}")
    return d["data"]


def strip_html(raw: str | None) -> str:
    """HTML → 纯文本。`<br>` 转行，其余标签剥掉，实体反转义。"""
    if not raw:
        return ""
    s = re.sub(r"<br\s*/?>", "\n", raw)
    s = re.sub(r"</p>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = H.unescape(s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def find_tabs(content: dict, title: str) -> list[dict]:
    """按组件 title 取 tab 列表。找不到返回空。"""
    for mod in content.get("modules") or []:
        for comp in mod.get("components") or []:
            if (comp.get("title") or "").strip() == title:
                return comp.get("tabs") or []
    return []


def icon_of(raw_html: str) -> str | None:
    m = re.search(r'src="([^"]+)"', raw_html or "")
    return m.group(1) if m else None


def parse_character(entry: dict) -> dict:
    """
    一条 wiki 词条 → 我们要的结构。

    空页面（只有基础资料）返回 `{"empty": True}`，由调用方记 skipped。
    """
    content = entry.get("content") or {}
    name = entry.get("name") or ""
    out: dict = {
        "name": name,
        "entry_id": entry.get("id"),
        "online_version": entry.get("onlineVersion"),
        "tabs": {},
        "empty": True,
    }

    tabs = find_tabs(content, "技能介绍")
    for tab in tabs:
        title = (tab.get("title") or "").strip()
        if title not in SKILL_TABS:
            continue
        raw = tab.get("content") or ""
        text = strip_html(raw)
        if not text:
            continue
        out["tabs"][title] = text
        if title == "延奏技能":
            out["outro"] = text
            out["outro_icon"] = icon_of(raw)

    # 共鸣链
    chains = {}
    for comp in (m for mod in content.get("modules") or []
                 for m in mod.get("components") or []):
        if (comp.get("title") or "").strip() == "共鸣链":
            raw = comp.get("content") or ""
            text = strip_html(raw)
            if text:
                chains["text"] = text
                chains["raw_html"] = raw[:4000]
    if chains:
        out["chains"] = chains

    # 技能树属性节点（「生命提升 1.80%」这类）—— 之前算面板纠结的那个口径
    nodes = []
    for tab in find_tabs(content, "技能突破材料"):
        txt = strip_html(tab.get("content"))
        for m in re.finditer(r"(攻击|生命|防御|暴击|暴伤|治疗效果)[^\n]{0,10}?提升\s*([\d.]+)%", txt):
            nodes.append({"stat": m.group(1), "value": float(m.group(2)),
                          "tab": (tab.get("title") or "").strip()})
    if nodes:
        out["trait_nodes"] = nodes

    out["empty"] = not out["tabs"]
    return out


def fetch_one(entry_id: str, name: str) -> dict:
    d = api_post("/wiki/core/catalogue/item/getEntryDetail", f"id={entry_id}")
    return parse_character(d)


def main() -> None:
    ap = argparse.ArgumentParser(description="抓取鸣潮 wiki 的角色技能文本")
    ap.add_argument("--force", action="store_true", help="重新抓已有条目")
    ap.add_argument("--only", nargs="*", default=None, help="只抓指定角色名")
    ap.add_argument("--workers", type=int, default=4, help="并发数（默认 4）")
    args = ap.parse_args()

    _log("拉取共鸣者目录…")
    page = api_post("/wiki/core/catalogue/item/getPage",
                    f"catalogueId={CATALOGUE_CONSONATOR}&page=1&limit=200")
    # 分页信息在 data.results 下：records / total / size / pages
    page = page.get("results", page)
    records = page["records"]
    _log(f"目录 {len(records)} 个角色（total={page.get('total')}）")

    existing = {}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            existing = json.load(f)
        _log(f"已有 {len(existing)} 条")

    todo = []
    for rec in records:
        name = rec.get("name") or ""
        eid = rec.get("entryId") or (rec.get("content") or {}).get("linkId")
        if not eid:
            continue
        if args.only and name not in args.only:
            continue
        if not args.force and name in existing and existing[name].get("tabs"):
            continue
        todo.append((name, str(eid)))

    if not todo:
        _log("没有需要抓的（用 --force 重抓）")
        return
    _log(f"待抓 {len(todo)} 个，并发 {args.workers}\n")

    ok = skipped = failed = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(fetch_one, eid, name): name for name, eid in todo}
        for i, fut in enumerate(as_completed(futs), 1):
            name = futs[fut]
            try:
                rec = fut.result()
            except Exception as e:
                failed += 1
                _log(f"[{i}/{len(todo)}] {name:<10} 失败：{e}")
                continue
            if rec.get("empty"):
                skipped += 1
                _log(f"[{i}/{len(todo)}] {name:<10} 跳过（页面还没填内容）")
            else:
                existing[name] = rec
                ok += 1
                n = len(rec["tabs"])
                _log(f"[{i}/{len(todo)}] {name:<10} {n} 个技能页"
                     f"{'  ✓延奏' if rec.get('outro') else '  ✗无延奏'}")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(existing, f, ensure_ascii=False, indent=1)

    _log(f"\n成功 {ok} / 跳过 {skipped} / 失败 {failed}"
         f"，用时 {time.time() - t0:.0f}s")
    _log(f"写入 {OUT}（{os.path.getsize(OUT) / 1024:.0f} KB，共 {len(existing)} 条）")

    has_outro = sum(1 for v in existing.values() if v.get("outro"))
    _log(f"其中含延奏文本：{has_outro} / {len(existing)}")


if __name__ == "__main__":
    main()
