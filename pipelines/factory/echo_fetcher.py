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
import re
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
from modules.storage import data_dir as db_data_dir, render_template  # noqa: E402

OUT_DIR = os.path.join(str(db_data_dir()), "combat")
RAW_DIR = os.path.join(OUT_DIR, "_raw", "echoes")
ECHO_DIR = os.path.join(OUT_DIR, "echoes")
SETS_JSON = os.path.join(ECHO_DIR, "_sets.json")
INDEX_JSON = os.path.join(OUT_DIR, "echoes_index.json")
INDEX_CACHE = os.path.join(OUT_DIR, "_raw", "_echoes.json")

# 魔物数据：配表里 140 个声骸的 intensity/type/place 是空字符串（不是抓漏），
# 但魔物的 desc 里写着"危险度隶属于轻波级"——从那边把强度拿回来。
MON_INDEX = os.path.join(OUT_DIR, "_raw", "_monsters.json")
MON_DIR = os.path.join(OUT_DIR, "_raw", "monsters")
# 补全结果单独存一个文件，不写回配表原文：这样 --rebuild 也能读到，
# 而且能和"解包源给的值"区分开（source 字段留着追溯）。
META_FIX = os.path.join(OUT_DIR, "_raw", "_echo_meta_fix.json")

# 强度 -> cost。这是游戏规则，不在配表里。
# 轻波级 1C、巨浪级 3C、怒涛级 4C、海啸级 4C。
# 部分声骸的 intensity 字段是空的（配表缺失），那种就留 NULL 不要猜。
INTENSITY_COST = {
    "轻波级": 1,
    "巨浪级": 3,
    "怒涛级": 4,
    "海啸级": 4,
}

# 魔物 rank -> (强度名, cost)。
# 实测对应关系（拿 47 个有解包值的声骸对拍）：
#   rank=1 → 22 个轻波级(1C) + 4 个巨浪级(3C)
#   rank=2 → 13 个巨浪级(3C)，零例外
#   rank=3 → 6 怒涛级 + 1 海啸级（都是 4C）
#   rank=4 → 1 个海啸级(4C)
# rank=1 里那 4 个例外全是**棱镜系列**（N11~N14），游戏里是 3C 但怪物等级只有 1，
# 所以按 code 前缀单独判，不能一竿子按 rank=1 算成 1C。
RANK_INTENSITY = {1: ("轻波级", 1), 2: ("巨浪级", 3),
                  3: ("怒涛级", 4), 4: ("海啸级", 4)}

# 棱镜系列：3C 声骸，但怪物 rank 是 1
_PRISM_CODE = re.compile(r"^N1\d")

# 魔物描述里的危险度，比如"…危险度隶属于轻波级。"
_DESC_INTENSITY = re.compile(r"危险度隶属于(\S+?级)")

_META_FIX_CACHE: dict | None = None


def load_meta_fix() -> dict:
    """补全表 {echo_id: {intensity, cost, source}}，由 --fix-meta 生成。"""
    global _META_FIX_CACHE
    if _META_FIX_CACHE is None:
        try:
            with open(META_FIX, encoding="utf-8") as f:
                _META_FIX_CACHE = json.load(f)
        except (OSError, json.JSONDecodeError):
            _META_FIX_CACHE = {}
    return _META_FIX_CACHE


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
    raw_param = skill.get("param") or []

    intensity = clean_text(detail.get("intensity")) or None
    cost = INTENSITY_COST.get(intensity)
    cost_source = "datamine" if intensity else None
    if not intensity:
        # 配表这块是空的，用 --fix-meta 从魔物描述/同 code 组补出来的值
        fix = load_meta_fix().get(game_id) or {}
        intensity = fix.get("intensity")
        cost = fix.get("cost")
        cost_source = fix.get("source")

    return {
        "game_id": game_id,
        "name_cn": detail.get("name") or idx_rec.get("zh") or game_id,
        "name_en": idx_rec.get("en"),
        "code": detail.get("code") or idx_rec.get("code"),
        "category": clean_text(detail.get("type")),
        "intensity": intensity,
        "intensity_code": detail.get("intensity_code"),
        "cost": cost,
        "cost_source": cost_source,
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


def cmd_fetch_monsters(version: str, overwrite: bool = False) -> None:
    """
    抓魔物索引 + 魔物详情。

    为什么要抓魔物：声骸配表里 140 个的 intensity/type/place 是空字符串，
    而**魔物**那边的 desc 写着"危险度隶属于轻波级"——强度是 cost 的唯一来源，
    没有它就算不出这套配装吃多少 cost。
    """
    os.makedirs(MON_DIR, exist_ok=True)
    if os.path.exists(MON_INDEX) and not overwrite:
        with open(MON_INDEX, encoding="utf-8") as f:
            idx = json.load(f)
        print(f"魔物索引用缓存：{len(idx)} 条")
    else:
        idx = fetch_json(f"{CDN}/ww/{version}/monster.json")
        with open(MON_INDEX, "w", encoding="utf-8") as f:
            json.dump(idx, f, ensure_ascii=False, indent=1)
        print(f"魔物索引：{len(idx)} 条")

    todo = []
    for mid in sorted(idx, key=lambda x: int(x)):
        if not overwrite and os.path.exists(os.path.join(MON_DIR, f"{mid}.json")):
            continue
        todo.append((mid, f"{CDN}/ww/{version}/zh/monster/{mid}.json"))

    print(f"待下载 {len(todo)} 条（已有 {len(idx) - len(todo)} 条缓存）")
    got = fetch_batch(todo, save_dir=MON_DIR) if todo else {}
    ok = sum(1 for v in got.values() if v)
    print(f"完成：成功 {ok}，失败 {len(todo) - ok}")


def cmd_fix_meta(version: str) -> None:
    """
    补全配表缺失的 intensity / cost，结果写 META_FIX。

    三条线索，实际覆盖情况按实测数据说话：

    1. `desc`（魔物文案）—— "危险度隶属于轻波级"。官方原文最准，
       但**只有 9/140 个怪写了这句**，绝大多数怪的描述是纯文学描写。
    2. 同 code 的其它声骸 —— code 是怪物编号，梦魇版和原版共用同一个 code
       （H22- 既是侏侏鸵也是梦魇·侏侏鸵），强度必然一致。实测 21/24 组吻合。
    3. monster.rank —— 真正的主力，140 个里能覆盖 131 个。
       1→1C / 2→3C / 3→4C / 4→4C，唯一例外是棱镜系列（N1x）：
       游戏里是 3C 声骸但怪物 rank 只有 1，单独判。

    每条都记 source，入库存进 echo.cost_source，将来查错能知道是猜的。
    """
    if not os.path.exists(MON_INDEX):
        print(f"没有魔物索引：{MON_INDEX}\n先跑 --fetch-monsters")
        return

    with open(MON_INDEX, encoding="utf-8") as f:
        mon_idx = json.load(f)
    with open(INDEX_CACHE, encoding="utf-8") as f:
        echo_idx = json.load(f)

    # echo_id -> (monster_id, monster 记录)
    # 注意 monster.json 的 value 里**没有 id**，id 是 key —— 别拿 m.get("id")
    echo2mon = {}
    for mid, m in mon_idx.items():
        eid = str(m.get("echo") or "")
        if eid:
            echo2mon.setdefault(eid, (mid, m))

    # 先把详情读一遍：知道哪些已知、code 后面查同组用
    details = {}
    for eid in echo_idx:
        p = os.path.join(RAW_DIR, f"{eid}.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                details[eid] = json.load(f)

    known = {eid: clean_text(d.get("intensity"))
             for eid, d in details.items() if clean_text(d.get("intensity"))}

    # 同 code 组里已知的强度
    code_known: dict[str, str] = {}
    for eid, inten in known.items():
        code = (details[eid].get("code") or "").strip()
        if code:
            code_known.setdefault(code, inten)

    fix: dict[str, dict] = {}
    stats = {"desc": 0, "same_code": 0, "rank": 0, "unresolved": 0}

    for eid, d in details.items():
        if eid in known:
            continue
        intensity = cost = source = None

        # ① 魔物 desc
        mid, mon = echo2mon.get(eid, (None, {}))
        mp = os.path.join(MON_DIR, f"{mid}.json") if mid else ""
        if mp and os.path.exists(mp):
            with open(mp, encoding="utf-8") as f:
                m = json.load(f)
            hit = _DESC_INTENSITY.search(m.get("desc") or "")
            if hit and hit.group(1) in INTENSITY_COST:
                intensity = hit.group(1)
                source = "desc"

        # ② 同 code 组
        if not intensity:
            code = (d.get("code") or "").strip()
            if code and code in code_known:
                intensity = code_known[code]
                source = "same_code"

        # ③ rank（含棱镜例外）
        if not intensity:
            rank = mon.get("rank")
            code = (d.get("code") or "").strip()
            if rank == 1 and _PRISM_CODE.match(code):
                intensity, cost = "巨浪级", 3
            elif rank in RANK_INTENSITY:
                intensity, cost = RANK_INTENSITY[rank]
            if intensity:
                source = "rank"

        if source:
            fix[eid] = {"intensity": intensity,
                        "cost": cost if cost is not None else INTENSITY_COST.get(intensity),
                        "source": source}
            stats[source] += 1
        else:
            stats["unresolved"] += 1

    with open(META_FIX, "w", encoding="utf-8") as f:
        json.dump(fix, f, ensure_ascii=False, indent=1)

    print(f"补全 {len(fix)} 个：desc {stats['desc']} / 同 code {stats['same_code']} "
          f"/ rank 兜底 {stats['rank']} / 仍未解决 {stats['unresolved']}")
    print(f"写入 {META_FIX}")
    print("\n下一步：--rebuild 重新抽取（会读这份补全表）")

    left = [(details[e].get("name"), echo2mon.get(e, (None, {}))[1].get("rank"))
            for e in details if e not in known and e not in fix]
    if left:
        print(f"\n仍未解决 {len(left)} 个（需要手工核对）：")
        for name, rank in left:
            print(f"  {name}  rank={rank}")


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
    src = o.get("cost_source")
    if src and src != "datamine":
        hint = {"desc": "从魔物描述补的", "same_code": "按同 code 推定",
                "rank": "按魔物 rank 推定（最不可靠）"}.get(src, src)
        print(f"  ⚠ cost 不是解包值：{hint}")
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
    ap.add_argument("--fetch-monsters", action="store_true",
                    help="抓魔物详情（补 cost 的前置，需要联网）")
    ap.add_argument("--fix-meta", action="store_true",
                    help="从魔物描述补全缺失的强度/cost，再跑 --rebuild 生效")
    ap.add_argument("--show", metavar="中文名", help="打印已落库的声骸摘要")
    ap.add_argument("--version", dest="version", help="手动指定版本号")
    args = ap.parse_args()

    if args.show:
        cmd_show(args.show)
        return

    version = args.version or detect_version()
    print(f"nanoka 版本 {version}")

    if args.fetch_monsters:
        cmd_fetch_monsters(version, args.overwrite)
    elif args.fix_meta:
        cmd_fix_meta(version)
    elif args.rebuild:
        cmd_rebuild(version)
    elif args.list:
        cmd_list(version)
    else:
        cmd_fetch(version, args.limit, args.echo, args.overwrite, args.min_cost)


if __name__ == "__main__":
    main()
