"""
攻略档体检：谁有稿、稿子讲全了没有、库和攻略对不上的是哪些。

为什么要有这个
--------------
抓 60 部视频不难，难的是之后判断"这堆稿子里谁能用"。不体检就会按**文件数**自欺：
60 个 txt 看着很丰收，能用的可能只有 20 个 —— 剩下的是转写糊了、讲的不是这个角色、
或者标题里的角色库里根本没有。

为什么不拿"招式名命中率"当质量指标
--------------------------------
试过：拿库里的技能名（「坠于幻梦摇篮」）和伤害条目名去稿子里撞，结果**全是 0%**。
原因是两层：
  1. 口播不说全名，说"先放个技能、然后普攻三下"
  2. ASR 把专有名词写得面目全非（「幻梦调和」→「换梦调和」）
所以专有名词命中只能当"能不能直接喂给编译器"的信号（caption 稿会明显高），
不能当"内容好不好"的指标。

这里改用**机制词**：形态 / 变奏 / 共鸣效率 / 打断 / 免死 / 取消后摇 …… 这一组
是口播一定会说的，也是"这招怎么用"的真正内容。数它讲到了几个，比数招式名稳。

四项检查
--------
1. **覆盖**：库里 61 个角色，有成品（`<角色>.md`）、有原稿、完全没有
2. **内容**：每份稿命中了多少个机制点；同一角色的多份稿差在哪（差集）
3. **新旧**：排序键是 `published_at`（视频发布日），不是 `fetched_at`
4. **缺口**：标题像角色攻略、但库内对不上任何人（版本领先于数据）

用法
----
    python tools/checks/playbook_audit.py            # 控制台摘要
    python tools/checks/playbook_audit.py --write    # 另存 calc/out/playbook_audit.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from storage import dao                                          # noqa: E402

PLAYBOOK = os.path.join(ROOT, "data", "combat", "playbook")
META = os.path.join(PLAYBOOK, "_meta.json")
INDEX = os.path.join(PLAYBOOK, "_index.json")
OUT = os.path.join(ROOT, "calc", "out", "playbook_audit.md")

#: 标题里带这些词才当成"攻略"参与缺口统计（其余是活动/杂谈/演示）
GUIDE_HINTS = ("攻略", "解析", "养成", "手法", "教学", "配队")

#: 机制词表：口播一定会说到、且决定"这招怎么用"的话。
#: 按组归类是为了出报告时能说"这份讲全了，那份缺循环和取消"。
MECHANISMS: dict[str, tuple[str, ...]] = {
    "形态/模态": ("形态", "模态", "同奏", "声骸"),
    "资源条": ("回路", "能量", "共鸣效率", "充能", "协奏", "能量条", "消耗"),
    "循环": ("循环", "起手", "轴", "一轮", "接上", "顺序", "合轴", "双变奏"),
    "切人": ("变奏", "延奏", "切人", "入场", "出场"),
    "取消/后摇": ("取消", "后摇", "打断", "硬直", "闪避取消", "预输入"),
    "生存": ("治疗", "护盾", "减伤", "抗打断", "免死", "回血", "奶"),
    "配装": ("专武", "武器", "词条", "共鸣链", "套装", "声骸搭配", "主词条", "副词条"),
    "数值": ("暴击", "暴伤", "攻击力", "生命", "防御", "倍率", "增伤", "加深"),
}


def _json(path: str, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def _read(rel: str) -> str:
    path = os.path.join(PLAYBOOK, rel)
    if not os.path.exists(path):
        return ""
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _mech_hits(text: str) -> set[str]:
    """命中的机制组名。一组命中一个词就算讲到了这组。"""
    return {group for group, words in MECHANISMS.items()
            if any(w in text for w in words)}


def collect() -> dict:
    meta = _json(META, {})
    index = (_json(INDEX, {}) or {}).get("videos") or []
    chars = dao.list_characters()
    known = {c.name_cn for c in chars}

    rows = []
    for r in meta.values():
        if not (isinstance(r, dict) and r.get("bvid")):
            continue
        raw = r.get("raw")
        raws = raw if isinstance(raw, list) else ([raw] if raw else [])
        text = "\n".join(_read(x) for x in raws)
        char = r.get("cn") or ""
        rows.append({
            "char": char, "bvid": r.get("bvid"), "title": r.get("title") or "",
            "published_at": r.get("published_at") or "",
            "kind": r.get("text_kind") or "",
            "chars": r.get("chars") or len(text),
            "mech": _mech_hits(text),
            "raws": raws,
        })

    linked = [r for r in rows if r["char"] in known]
    stray = [r for r in rows if r["char"] not in known]
    # 没有 bvid 的条目：手工稿或早期从英文 wiki 抓的原文（Phoebe/Zani 那两份）。
    # 它们的 meta 里没有 raw 字段，路径得靠 "<英文键>.txt" 猜，所以不进统计，只报个数。
    loose = [k for k, v in meta.items()
             if isinstance(v, dict) and not v.get("bvid")]

    by_char: dict[str, list[dict]] = {}
    for r in linked:
        by_char.setdefault(r["char"], []).append(r)
    for v in by_char.values():
        v.sort(key=lambda x: x["published_at"], reverse=True)   # 最新在前

    finished = {os.path.splitext(f)[0] for f in os.listdir(PLAYBOOK)
                if f.endswith(".md") and not f.startswith(("_", "README"))}

    known_flat = [n.replace("·", "") for n in known]
    gaps = []
    for v in index:
        t = v.get("title") or ""
        if not any(h in t for h in GUIDE_HINTS):
            continue
        flat = t.replace("·", "")
        if any(n in flat for n in known_flat):
            continue
        gaps.append({"published_at": v.get("published_at") or "",
                     "bvid": v.get("bvid"), "title": t})

    return {"rows": rows, "linked": linked, "stray": stray, "by_char": by_char,
            "loose": loose,
            "finished": finished, "chars": chars, "index_n": len(index),
            "gaps": gaps, "generated": dt.datetime.now().isoformat(timespec="seconds")}


def render(data: dict) -> str:
    by_char, finished = data["by_char"], data["finished"]
    chars, linked = data["chars"], data["linked"]
    total_groups = len(MECHANISMS)

    L = [f"# 攻略档体检（{data['generated']}）", "", "## 总览", "",
         f"- 清单 {data['index_n']} 部视频；已抓原稿 {len(data['rows'])} 份，"
         f"其中 {len(data['linked'])} 份能对上库内角色，覆盖 {len(by_char)} 个角色",
         f"- 成品 md {len(finished)} 份；库内 {len(chars)} 个角色里**没有原稿** "
         f"{sum(1 for c in chars if c.name_cn not in by_char)} 个",
         f"- 机制词表 {total_groups} 组（形态/资源/循环/切人/取消/生存/配装/数值）",
         "- 不统计「招式名命中」：两份稿实测都是 0/N —— 口播和字幕都不说招式全名"
         "（「先放个技能」而不是「坠于幻梦摇篮」），这个数只反映文体，不反映质量", ""]

    if data["loose"]:
        L.insert(-1, f"- 另有 {len(data['loose'])} 份**无视频来源**的原文"
                      f"（{'、'.join(data['loose'])}）：英文 wiki 的轮换步骤，"
                      f"不是中文口播稿，不进机制统计")

    L += ["## 按角色（同一角色最新一份在最上面）", "",
          "| 角色 | 档 | 最新发布 | 字数 | 机制组 | 成品 | 最新标题 |",
          "|---|---|---|---|---|---|---|"]
    for name in sorted(by_char, key=lambda n: (-len(by_char[n]), n)):
        vs = by_char[name]
        top = vs[0]
        L.append(f"| {name} | {len(vs)} | {top['published_at']} | {top['chars']} | "
                 f"{len(top['mech'])}/{total_groups} | "
                 f"{'✓' if name in finished else ''} | {top['title'][:26]} |")
    L.append("")

    multi = {n: v for n, v in by_char.items() if len(v) > 1}
    if multi:
        L += [f"## 同一角色多份稿的比对（{len(multi)} 个角色）", "",
              "差集 = 老稿讲了、最新稿没讲的机制组。老稿不删是因为**有时它才是对的**，"
              "但整理成品时以最新为主、差的这些回去翻老稿。", ""]
        for name, vs in sorted(multi.items(), key=lambda kv: -len(kv[1])):
            top, rest = vs[0], vs[1:]
            others = set().union(*(r["mech"] for r in rest))
            gap = others - top["mech"]
            extra = top["mech"] - others
            L.append(f"- **{name}**（{len(vs)} 档）：最新 {top['published_at']} 讲 "
                     f"{len(top['mech'])} 组"
                     + (f"，老稿独有：{'、'.join(sorted(gap))}" if gap else "")
                     + (f"；最新独有：{'、'.join(sorted(extra))}" if extra else ""))
        L.append("")

    missing = [c for c in chars if c.name_cn not in by_char]
    L += [f"## 库里没有原稿的角色（{len(missing)}）", ""]
    L.append("、".join(f"{c.name_cn}({c.element or '?'})"
                       for c in sorted(missing, key=lambda c: c.name_cn)) or "（无）")
    L.append("")

    if data["stray"]:
        L += [f"## 抓到了但挂不上库内角色（{len(data['stray'])}）", "",
              "`_meta.json` 的键是 bvid 而不是角色名 —— 说明标题没撞上任何角色。"
              "这些稿子要么讲的是活动/演示，要么角色还没进库。", ""]
        for r in data["stray"]:
            L.append(f"- {r['published_at']}　{r['chars']} 字　{r['title'][:46]}")
        L.append("")

    if data["gaps"]:
        L += [f"## 标题像角色攻略、库里查无此人（{len(data['gaps'])}）", "",
              "版本领先于数据。这些视频抓下来也挂不到角色上，但可以提前知道要补谁。", ""]
        for g in sorted(data["gaps"], key=lambda x: x["published_at"], reverse=True):
            L.append(f"- {g['published_at']}　{g['title'][:50]}")
        L.append("")

    thin = [r for r in linked if len(r["mech"]) <= 2]
    if thin:
        L += [f"## 机制组 ≤ 2（{len(thin)} 份，多半是短演示或转写糊了）", ""]
        for r in sorted(thin, key=lambda x: len(x["mech"])):
            L.append(f"- {r['char']}　{len(r['mech'])} 组　{r['chars']} 字　{r['title'][:38]}")
        L.append("")

    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="另存 calc/out/playbook_audit.md")
    args = ap.parse_args()

    data = collect()
    text = render(data)
    print(text)
    if args.write:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"\n已写 {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
