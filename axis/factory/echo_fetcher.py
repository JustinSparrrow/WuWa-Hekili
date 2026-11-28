"""
鸣潮声骸数据抓取器 —— 声骸本体、套装、套装效果、所属关系。

数据在哪
--------
    {NANOKA}/ww/<版本>/echo.json            187 条索引（只有名字和所属套装 id）
    {NANOKA}/ww/<版本>/zh/echo/<id>.json     单条详情（约 3KB，很小）

详情里的 `group` 是关键 —— **套装效果不在单独的接口里，而是内嵌在每个
声骸的 group 字段中**：

    group: {
      "3": {
        "id": 3, "name": "彻空冥雷", "icon": "...", "color": "FFFFFF00",
        "set": {
          "2": {"desc": "导电伤害提升10%",       "param": ["10%"]},
          "5": {"desc": "使用重击或共鸣技能时…", "param": ["15%", "15"]}
        }
      },
      "7": { "id": 7, "name": "隐世回光", ... }
    }

一个声骸可以同时属于多个套装（group 是个字典），所以：
- 声骸 → 套装 是多对多，要单独一张关系表
- 套装信息在每个成员身上都重复一份，抓完要按 id 聚合去重

配表里没有的东西
----------------
**没有 cost，也没有主词条/副词条池。**

cost 只能从「轻波级/巨浪级/怒涛级/海啸级」这套强度名换算，而那是游戏规则
不是数据。所以这里留一张常量表（INTENSITY_COST），入库时写成
`echo_intensity` 表，人工可以改而不用动代码。

主副词条池同理，是全局规则，等伤害计算要用了再手工补 —— 那时才知道
需要精确到哪一档。

套装效果的 desc 与武器特效不同
------------------------------
武器特效是模板（`攻击提升{0}`），声骸套装的 desc 里**数值已经填好了**
（"导电伤害提升10%"），param 是另外拆出来的干净数字。所以不需要渲染，
原文直接用，param 用来做计算。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
_root = HERE
while True:
    _root = os.path.dirname(_root)
    if os.path.exists(os.path.join(_root, "main.py")) or _root == os.path.dirname(_root):
        break
sys.path.insert(0, _root)
sys.path.insert(0, HERE)

from combat_fetcher import clean_text                        # noqa: E402
from netfetch import CDN, detect_version, fetch_batch, fetch_json   # noqa: E402
from storage import data_dir as db_data_dir, render_template  # noqa: E402

OUT_DIR = os.path.join(str(db_data_dir()), "combat")
RAW_DIR = os.path.join(OUT_DIR, "_raw", "echoes")
ECHO_DIR = os.path.join(OUT_DIR, "echoes")
SETS_JSON = os.path.join(ECHO_DIR, "_sets.json")
INDEX_JSON = os.path.join(OUT_DIR, "echoes_index.json")
INDEX_CACHE = os.path.join(OUT_DIR, "_raw", "_echoes.json")

# 强度 -> cost。这是游戏规则，不在配表里。
# 轻波级 1C、巨浪级 3C、怒涛级 4C、海啸级 4C。
# 部分声骸的 intensity 字段是空的（配表缺失），那种就留 NULL 不要猜。
INTENSITY_COST = {
    "轻波级": 1,
    "巨浪级": 3,
    "怒涛级": 4,
    "海啸级": 4,
}


# ---------------------------------------------------------------- 索引

def load_echo_index(version: str, refresh: bool = False) -> dict:
    if not refresh and os.path.exists(INDEX_CACHE):
        with open(INDEX_CACHE, encoding="utf-8") as f:
            data = json.load(f)
        print(f"用缓存索引（{len(data)} 条）：{INDEX_CACHE}")
        return data
    print("下载声骸索引…")
    data = fetch_json(f"{CDN}/ww/{version}/echo.json")
    os.makedirs(os.path.dirname(INDEX_CACHE), exist_ok=True)
    with open(INDEX_CACHE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return data


# ---------------------------------------------------------------- 抽取

def extract_sets(detail: dict) -> list:
    """
    把详情里的 group 摊成套装列表。

    group 的键是字符串 id，值里 set 的键是件数（"2"/"5"）。
    一个声骸可能同时属于两三个套装，全都要留。
    """
    out = []
    for gid, g in (detail.get("group") or {}).items():
        effects = []
        for pieces, eff in sorted((g.get("set") or {}).items(), key=lambda kv: int(kv[0])):
            try:
                n = int(pieces)
            except ValueError:
                continue
            effects.append({
                "pieces": n,
                "desc": clean_text(eff.get("desc")),
                "params": eff.get("param") or [],
            })
        out.append({
            "id": int(g.get("id") or gid),
            "name": clean_text(g.get("name")),
            "icon": g.get("icon"),
            "color": g.get("color"),
            "effects": effects,
        })
    return out


def transpose_params(param: list | None) -> list:
    """
    声骸的 param 是「行 = 档位，列 = 占位符」，和武器正好相反：
        武器  param[占位符][精炼档]   →  [[12%,15%,18%,21%,24%], [24%,30%,...]]
        声骸  param[档位][占位符]     →  [["64.05%","109.80%","12.00%",...], ...]

    这里转成「占位符 → 各档值」，让上层能统一用 render_template()，
    不用记两套索引方式。原始结构留在 _raw，不会丢。

    顺手把长度补齐：有的档位少填几个值，不补会让 `{5}` 渲染成 KeyError。
    """
    if not param:
        return []
    rows = [r for r in param if isinstance(r, list)]
    if not rows:
        return []
    n_slots = max(len(r) for r in rows)
    return [[r[i] if i < len(r) else None for r in rows] for i in range(n_slots)]


def extract(idx_rec: dict, detail: dict | None, version: str) -> dict:
    """索引 + 详情 -> 落库结构。详情缺失时降级用索引。"""
    detail = detail or {}
    game_id = str(detail.get("id") or idx_rec.get("id") or "")
    skill = detail.get("skill") or {}
    intensity = clean_text(detail.get("intensity")) or None
    raw_param = skill.get("param") or []

    return {
        "game_id": game_id,
        "name_cn": detail.get("name") or idx_rec.get("zh") or game_id,
        "name_en": idx_rec.get("en"),
        "code": detail.get("code") or idx_rec.get("code"),
        "category": clean_text(detail.get("type")),
        "intensity": intensity,
        "intensity_code": detail.get("intensity_code"),
        "cost": INTENSITY_COST.get(intensity),
        "place": clean_text(detail.get("place")),
        "icon": detail.get("icon") or idx_rec.get("icon"),
        "skill_desc": clean_text(skill.get("desc")),
        # 已转置：skill_params[占位符][档位]，可直接喂 render_template
        "skill_params": transpose_params(raw_param),
        "skill_param_rows": len(raw_param),   # 有几档（配表给 5 档，含义待确认）
        "skill_icon": skill.get("icon"),
        "damage": skill.get("damage") or {},
        "rarity": detail.get("rarity") or idx_rec.get("rank"),
        "monster_info": str(detail.get("monster_info") or ""),
        "sets": extract_sets(detail),
        "source": {"version": version, "has_detail": bool(detail),
                   "fetched_at": datetime.now().isoformat(timespec="seconds")},
    }


# ---------------------------------------------------------------- 落库

def save_one(obj: dict) -> None:
    os.makedirs(ECHO_DIR, exist_ok=True)
    path = os.path.join(ECHO_DIR, f"{obj['name_cn']}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def aggregate_sets(objs: list) -> dict:
    """
    按 id 聚合套装。同一个套装会在每个成员声骸里重复出现，
    这里做去重，顺便统计每个套装有多少声骸能用。
    """
    sets: dict = {}
    for o in objs:
        for s in o.get("sets") or []:
            sid = s["id"]
            rec = sets.setdefault(sid, {
                "id": sid, "name": s["name"], "icon": s.get("icon"),
                "color": s.get("color"), "effects": s.get("effects") or [],
                "echo_count": 0,
            })
            rec["echo_count"] += 1
            if not rec.get("effects") and s.get("effects"):
                rec["effects"] = s["effects"]
    return sets


def write_sets(sets: dict) -> None:
    os.makedirs(ECHO_DIR, exist_ok=True)
    with open(SETS_JSON, "w", encoding="utf-8") as f:
        json.dump({str(k): v for k, v in sorted(sets.items())}, f, ensure_ascii=False, indent=1)


def write_index(objs: list, version: str) -> None:
    payload = {
        "source": "static.nanoka.cc",
        "version": version,
        "lang": "zh",
        "count": len(objs),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "echoes": {
            o["game_id"]: {
                "name_cn": o["name_cn"],
                "code": o["code"],
                "cost": o["cost"],
                "intensity": o["intensity"],
                "sets": [s["name"] for s in o.get("sets") or []],
                "file": f"echoes/{o['name_cn']}.json",
            }
            for o in objs
        },
    }
    with open(INDEX_JSON, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- 命令

def cmd_list(version: str) -> None:
    idx = load_echo_index(version)
    rows = sorted(idx.items(), key=lambda kv: (kv[1].get("code") or "", int(kv[0])))
    print(f"线上版本 {version}，共 {len(rows)} 个声骸\n")
    print(f"{'id':>11}  {'名称':<18}{'代号':<7}{'英文名':<26}所属套装")
    print("-" * 96)
    for eid, v in rows:
        print(f"{eid:>11}  {str(v.get('zh'))[:18]:<18}{str(v.get('code') or '-'):<7}"
              f"{str(v.get('en'))[:26]:<26}{v.get('group') or '-'}")


def cmd_fetch(version: str, limit: int | None, only: str | None,
              overwrite: bool, min_cost: int | None) -> None:
    idx = load_echo_index(version, refresh=overwrite)
    targets = sorted(idx.items(), key=lambda kv: int(kv[0]))
    if only:
        targets = [t for t in targets if only in (t[1].get("zh") or "") or only == t[0]]
        if not targets:
            print(f"索引里没有匹配 {only!r} 的声骸")
            return
    if limit:
        targets = targets[:limit]

    # 已有抽取结果
    objs: dict = {}
    if not overwrite and os.path.isdir(ECHO_DIR):
        for fn in os.listdir(ECHO_DIR):
            if fn.endswith(".json") and not fn.startswith("_"):
                with open(os.path.join(ECHO_DIR, fn), encoding="utf-8") as f:
                    o = json.load(f)
                objs[o["game_id"]] = o

    cached, to_fetch = [], []
    for eid, meta in targets:
        raw_path = os.path.join(RAW_DIR, f"{eid}.json")
        if not overwrite and os.path.exists(raw_path):
            cached.append((eid, meta, raw_path))
        else:
            to_fetch.append((eid, meta))

    print(f"共 {len(targets)} 个：缓存 {len(cached)}，待下载 {len(to_fetch)}")

    for eid, meta, path in cached:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        obj = extract(meta, raw, version)
        save_one(obj)
        objs[obj["game_id"]] = obj
    if cached:
        print(f"  已从缓存抽取 {len(cached)} 个")

    ok = degraded = failed = 0
    failures = []
    t0 = time.time()
    if to_fetch:
        payload = fetch_batch(
            [(eid, f"{CDN}/ww/{version}/zh/echo/{eid}.json") for eid, _ in to_fetch],
            save_dir=RAW_DIR,
        )
        for i, (eid, meta) in enumerate(to_fetch, 1):
            label = meta.get("zh") or eid
            detail = payload.get(eid)
            if eid not in payload:
                failed += 1
                failures.append((eid, label, "下载反复失败"))
                print(f"[{i}/{len(to_fetch)}] {label:<18} 失败")
                continue
            if detail is None:
                obj = extract(meta, None, version)
                save_one(obj)
                objs[obj["game_id"]] = obj
                degraded += 1
                print(f"[{i}/{len(to_fetch)}] {label:<18} 无详情，按索引降级")
                continue
            obj = extract(meta, detail, version)
            save_one(obj)
            objs[obj["game_id"]] = obj
            ok += 1
            cost = f"{obj['cost']}C" if obj["cost"] else "?"
            print(f"[{i}/{len(to_fetch)}] {label:<18} {cost:<3} "
                  f"{obj['intensity'] or '-':<5} {len(obj['sets'])} 套装")

    ordered = sorted(objs.values(), key=lambda o: (o.get("cost") or 0, o.get("name_cn") or ""))
    if min_cost:
        before = len(ordered)
        ordered = [o for o in ordered if (o.get("cost") or 0) >= min_cost]
        print(f"cost 过滤：{before} -> {len(ordered)}")

    sets = aggregate_sets(ordered)
    write_sets(sets)
    write_index(ordered, version)

    dt = time.time() - t0
    print(f"\n完成：新增 {ok}，降级 {degraded}，失败 {failed}，用时 {dt:.0f}s")
    print(f"声骸索引：{INDEX_JSON}（{len(ordered)} 个）")
    print(f"套装：{SETS_JSON}（{len(sets)} 套）")
    if failures:
        print("\n失败清单（重跑同一条命令会自动补）：")
        for eid, label, err in failures:
            print(f"  {eid} {label}: {err}")


def cmd_rebuild(version: str) -> None:
    if not os.path.isdir(RAW_DIR):
        print(f"没有原始缓存：{RAW_DIR}")
        return
    meta_by_id = {}
    if os.path.exists(INDEX_CACHE):
        with open(INDEX_CACHE, encoding="utf-8") as f:
            meta_by_id = json.load(f)

    files = sorted(f for f in os.listdir(RAW_DIR) if f.endswith(".json"))
    objs = []
    for i, fn in enumerate(files, 1):
        with open(os.path.join(RAW_DIR, fn), encoding="utf-8") as f:
            raw = json.load(f)
        obj = extract(meta_by_id.get(fn[:-5], {}), raw, version)
        save_one(obj)
        objs.append(obj)
        print(f"[{i}/{len(files)}] {obj['name_cn']:<18} "
              f"{('' + str(obj['cost']) + 'C') if obj['cost'] else '?C':<4}"
              f"{len(obj['sets'])} 套装")
    sets = aggregate_sets(objs)
    write_sets(sets)
    write_index(objs, version)
    print(f"\n重建完成：{len(objs)} 个声骸，{len(sets)} 个套装")


def cmd_show(name: str) -> None:
    path = os.path.join(ECHO_DIR, f"{name}.json")
    if not os.path.exists(path):
        print(f"没找到 {path}")
        return
    with open(path, encoding="utf-8") as f:
        o = json.load(f)
    print(f"═══ {o['name_cn']} / {o['name_en']} ═══")
    print(f"  id {o['game_id']} · {o['code']} · {o['category']} · "
          f"{o['intensity'] or '强度未知'} · cost {o['cost'] or '?'} · {o['place']}")
    print(f"  可用星级：{o['rarity']}")
    print(f"\n  声骸技能（{o.get('skill_param_rows') or 0} 档）")
    tiers = o.get("skill_param_rows") or 0
    for tier in range(1, tiers + 1):
        text = render_template(o.get("skill_desc"), o.get("skill_params"), tier)
        for line in (text or "").split("\n"):
            print(f"    [{tier}] {line}")
    print(f"\n  所属套装（{len(o['sets'])} 个）")
    for s in o["sets"]:
        print(f"    [{s['id']}] {s['name']}")
        for e in s["effects"]:
            print(f"        {e['pieces']} 件：{e['desc']}")


def main() -> None:
    ap = argparse.ArgumentParser(description="抓取鸣潮声骸、套装与套装效果")
    ap.add_argument("--list", action="store_true", help="只列线上索引")
    ap.add_argument("--limit", type=int, help="只抓前 N 个")
    ap.add_argument("--echo", metavar="中文名或id", help="只抓指定声骸")
    ap.add_argument("--min-cost", type=int, metavar="N", help="只看 cost >= N 的（写轴通常只要 3C/4C）")
    ap.add_argument("--overwrite", action="store_true", help="重抓已存在的")
    ap.add_argument("--rebuild", action="store_true", help="只用缓存重抽，不联网")
    ap.add_argument("--show", metavar="中文名", help="打印已落库的声骸摘要")
    ap.add_argument("--version", dest="version", help="手动指定版本号")
    args = ap.parse_args()

    if args.show:
        cmd_show(args.show)
        return

    version = args.version or detect_version()
    print(f"nanoka 版本 {version}")

    if args.rebuild:
        cmd_rebuild(version)
    elif args.list:
        cmd_list(version)
    else:
        cmd_fetch(version, args.limit, args.echo, args.overwrite, args.min_cost)


if __name__ == "__main__":
    main()
