"""
鸣潮武器数据抓取器 —— 把解包镜像里的武器数值与特效抽成可计算的库。

为什么武器要单独一个脚本
------------------------
接口规律跟角色完全一样（索引 + zh 单条详情），但**数据结构没有一处重叠**：
角色是 skill_trees 里的技能参数，武器是 stats 里的属性数组 + effect 的
自然语言模板 + param 的精炼档位。硬塞进 combat_fetcher 会让那个 640 行的
文件再多 300 行，且两边改动互不影响，分开更清楚。

数据在哪
--------
    {NANOKA}/ww/<版本>/weapon.json          134 条索引（只有基础信息，没特效）
    {NANOKA}/ww/<版本>/zh/weapon/<id>.json   单把武器全量（中文，30KB）

索引给的是**满级白值 + 副属性名 + 风味文本**，真正的特效在详情里：

    effect_name  "承天之祐"
    effect       "全属性伤害加成提升{0}。施放变奏技能时，自身获得【岁蕴】，"
                 "使共鸣技能伤害加成提升{1}，持续{2}秒。..."
    param        [["12%","15%","18%","21%","24%"],   ← {0} 的五档精炼
                  ["24%","30%","36%","42%","48%"],   ← {1}
                  ["12","12","12","12","12"],        ← {2}
                  ...]
    stats        {"6": {"90": [{"name":"ATK","value":587.5,"is_percent":false},
                               {"name":"Crit. Rate","value":2430.0,"is_percent":true}]}}

三个必须记住的数值约定
----------------------
1. **is_percent=true 的 value 是万分比**。满级暴击 2430.0 意思是 24.30%，
   要除以 100。直接当 2430% 用会把伤害算到天上去。
2. **stats 的外层键是突破阶段**（0-6），不是等级。0 段是 1-20 级，
   6 段是 80-90 级。取满级要 stats["6"]["90"]。
3. **param 是"占位符 → 五档值"**（行是占位符，列是精炼），
   不是"精炼 → 各参数"。写反了会让每把武器的精炼成长看起来都不对。

特效为什么只存原文不强行结构化
------------------------------
"全属性伤害加成提升12%" 这种能轻松拆成 (stat, value, duration)。
但同一批武器里有 "施放变奏技能时，自身获得【岁蕴】，使共鸣技能伤害加成
提升24%，持续12秒" —— 条件、触发方式、状态名、叠层规则全在里面。
53 把五星 × 5 精炼，硬解析一定会错，而且错了没人能发现（数值看着很合理）。

所以这一层只做"忠实记录"：原文 + 参数 + 五档展开文本。
结构化留给后面专门的 effect 表，那里会有 source_text 兜底和人工校对。

用法
----
    python axis/factory/weapon_fetcher.py --list            # 只看索引
    python axis/factory/weapon_fetcher.py --limit 3         # 先试 3 把
    python axis/factory/weapon_fetcher.py --weapon 时和岁稔  # 只抓一把
    python axis/factory/weapon_fetcher.py                   # 全量（已抓的跳过）
    python axis/factory/weapon_fetcher.py --overwrite       # 重抓
    python axis/factory/weapon_fetcher.py --rebuild         # 只重跑抽取，不联网
    python axis/factory/weapon_fetcher.py --show 时和岁稔    # 看落库结果
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
# 独立运行：就地向上找到项目根（含 main.py）并加入 import 路径。
_root = HERE
while True:
    _root = os.path.dirname(_root)
    if os.path.exists(os.path.join(_root, "main.py")) or _root == os.path.dirname(_root):
        break
sys.path.insert(0, _root)

sys.path.insert(0, HERE)
# 网络层、版本探测、文本清洗都复用角色抓取器，不重复实现
from combat_fetcher import (CDN, HEADERS, WEAPON_MAP, clean_text,           # noqa: E402
                            detect_version, fetch_json)

AXIS_DIR = os.path.dirname(HERE)
OUT_DIR = os.path.join(AXIS_DIR, "data", "combat")
RAW_DIR = os.path.join(OUT_DIR, "_raw", "weapons")   # 与角色的 _raw/<id>.json 分开
WEAPON_DIR = os.path.join(OUT_DIR, "weapons")
INDEX_JSON = os.path.join(OUT_DIR, "weapons_index.json")

# 并发度。为什么必须并发：单个连接实测被限到 ~90-170 B/s，
# 30KB 一个文件要 3 分钟；但服务端是按连接限速而不是按 IP 限总量，
# 8 个并发实测 60 秒能拿 5 个完整文件，等于快 10 倍。
# 再往上加收益递减，而且容易触发封禁，6 是试出来的平衡点。
WORKERS = 6
PER_TIMEOUT = 60       # 单请求上限（秒）。够慢速连接传完 30KB，又不至于卡死整批
ROUNDS = 3             # 整批重试轮数

# 占位符 {0} {1} ... —— 详情里的模板用这个，不是 printf 的 %s
_SLOT_RE = re.compile(r"\{(\d+)\}")


# ---------------------------------------------------------------- 并发下载

class NotFound(Exception):
    """详情页 404：低星武器（1★训练武器）在镜像里没有详情，只能降级用索引。"""


def _curl_one(url: str) -> bytes:
    """单次 curl。失败抛异常，由上层决定重试。"""
    exe = shutil.which("curl")
    if not exe:
        raise RuntimeError("系统里没有 curl")
    with tempfile.NamedTemporaryFile(delete=False, suffix=".curl") as tf:
        tmp = tf.name
    try:
        proc = subprocess.run(
            [exe, "-s", "-m", str(PER_TIMEOUT), "--compressed",
             "-A", HEADERS["User-Agent"],
             "-H", f"Referer: {HEADERS['Referer']}",
             "-o", tmp, "-w", "%{http_code}", url],
            capture_output=True,
        )
        code = proc.stdout.decode("ascii", "replace").strip()
        body = b""
        if os.path.exists(tmp):
            with open(tmp, "rb") as f:
                body = f.read()
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass

    if code == "404":
        raise NotFound(url)
    # 退出码非 0 说明传输被截断，此时 http_code 往往仍是 200（响应头早到了）
    if proc.returncode != 0 or code != "200" or not body:
        raise RuntimeError(f"curl exit{proc.returncode}/http{code or '000'}")
    return body


def fetch_batch(items: list, save_dir: str | None = None,
                workers: int = WORKERS, rounds: int = ROUNDS) -> dict:
    """
    并发抓一批 URL，返回 {key: 解析后的 JSON 或 None（404）}。

    每完成一条立刻写盘（save_dir 给了的话）—— 限速环境下整批可能要跑十几分钟，
    等全部跑完才落盘意味着中途任何中断都白干。边下边存，重跑时靠断点续传接上。

    分轮次是为了不浪费：第一轮里失败的几条会被打到下一轮重跑，
    而成功的不会重复下载。限速断连很随机，重跑通常就过了。
    """
    if save_dir:
        os.makedirs(save_dir, exist_ok=True)

    result = {}
    pending = list(items)
    total = len(items)
    done_n = 0

    for rnd in range(1, rounds + 1):
        if not pending:
            break
        if rnd > 1:
            print(f"  第 {rnd} 轮重试 {len(pending)} 条…", flush=True)
        failed = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_curl_one, u): (k, u) for k, u in pending}
            for fut in as_completed(futures):
                key, url = futures[fut]
                done_n += 1
                try:
                    data = json.loads(fut.result().decode("utf-8"))
                    result[key] = data
                    if save_dir:
                        with open(os.path.join(save_dir, f"{key}.json"), "w",
                                  encoding="utf-8") as f:
                            json.dump(data, f, ensure_ascii=False)
                    print(f"  [{done_n}/{total}] {key} ok", flush=True)
                except NotFound:
                    result[key] = None          # 404 是确定结果，不再重试
                    print(f"  [{done_n}/{total}] {key} 404（无详情页）", flush=True)
                except Exception as exc:        # noqa: BLE001
                    failed.append((key, url))
                    print(f"  [{done_n}/{total}] {key} 失败 {type(exc).__name__}", flush=True)
        pending = failed
    for key, _ in pending:
        print(f"  !! {key} 反复失败，本轮跳过", flush=True)
    return result


# ---------------------------------------------------------------- 抽取

def _sub_of(stats_90: list | None) -> tuple:
    """
    从满级属性数组里拆出 (白值攻击, 副属性名, 副属性值, 副属性是否百分比)。

    **按位置取，不按名字取**：数组第一项永远是基础攻击，第二项是副属性。
    按名字会踩两个坑：zh 版叫"攻击"、en 版叫 "ATK"，写死哪个另一半就废；
    而且 1★ 武器的副属性也叫"攻击"，靠名字根本分不出哪个是白值。

    百分比有两种表示法，必须分开换算：
      is_ratio=true   小数比   0.1147  -> 11.47%   （乘 100）
      is_percent=true 万分比   2430.0  -> 24.30%   （除 100）
    混了会把 24.3% 的暴击写成 2430%，或者把 11.47% 的攻击写成 0.11%。
    """
    if not stats_90:
        return None, None, None, None

    atk = stats_90[0].get("value")
    if len(stats_90) < 2:
        return atk, None, None, None

    sub = stats_90[1]
    name = sub.get("name")
    val = sub.get("value")
    if val is None:
        return atk, name, None, None
    if sub.get("is_ratio"):
        return atk, name, round(val * 100, 4), 1
    if sub.get("is_percent"):
        return atk, name, round(val / 100, 4), 1
    return atk, name, val, 0


def _refine_rows(param: list | None) -> list:
    """
    把 param（占位符 → 五档值）摊平成 [(精炼, 槽位, 文本, 数值)]。

    数值解析失败的保留 None，文本永远保留 —— 原文是最可靠的。
    """
    rows = []
    for slot, values in enumerate(param or []):
        if not isinstance(values, list):
            continue
        for i, raw in enumerate(values):
            refine = i + 1
            text = str(raw).strip()
            num = None
            m = re.match(r"^([\d.]+)%?$", text)
            if m:
                try:
                    num = float(m.group(1))
                except ValueError:
                    num = None
            rows.append((refine, slot, text, num))
    return rows


def render_effect(template: str | None, param: list | None, refine: int) -> str:
    """
    把模板里的 {0}{1}... 换成第 refine 档的值，得到这一精炼的完整特效文本。

    渲染放在这里而不是入库时，是因为模板和参数都可能被修正，
    展开文本只是派生物 —— 但 --show 需要它，界面也需要它。
    """
    if not template:
        return ""
    def sub(m):
        slot = int(m.group(1))
        try:
            return str(param[slot][refine - 1])
        except (IndexError, TypeError):
            return m.group(0)          # 参数缺失就原样留着，别吞占位符
    return _SLOT_RE.sub(sub, template)


def extract(idx_rec: dict, detail: dict | None, version: str) -> dict:
    """索引 + 详情 -> 落库结构。详情缺失时降级用索引里的字段。"""
    detail = detail or {}
    game_id = str(detail.get("id") or idx_rec.get("id") or "")
    stats = detail.get("stats") or {}
    stats_90 = ((stats.get("6") or {}).get("90")) or None
    atk, sub_name, sub_value, sub_pct = _sub_of(stats_90)

    param = detail.get("param")
    effect_text = clean_text(detail.get("effect")) or None

    # "投影·xxx"（id 80xxxxxx）是武器外观皮肤，不是真武器：stats 空、effect 空、
    # 没有精炼参数。它们能装备但没有数值，入伤害计算会把白值算成 0。
    # 标记出来让上层能过滤，而不是直接丢掉 —— 武器图鉴里仍然要显示。
    is_cosmetic = not stats_90 and not effect_text and not param

    return {
        "game_id": game_id,
        "name_cn": detail.get("name") or idx_rec.get("zh") or game_id,
        "name_en": idx_rec.get("en"),
        "rarity": detail.get("rarity") or idx_rec.get("rank"),
        "weapon_type": WEAPON_MAP.get(detail.get("type") or idx_rec.get("type")),
        "icon": idx_rec.get("icon") or detail.get("icon"),
        "desc": clean_text(idx_rec.get("desc")),
        "effect_name": clean_text(detail.get("effect_name")),
        "effect_text": effect_text,
        # 索引里的 atk 是四舍五入过的整数，详情是精确值，优先详情
        "max_atk": atk if atk is not None else idx_rec.get("atk"),
        "sub_stat": sub_name or idx_rec.get("sub"),
        "sub_value_max": sub_value,
        "sub_is_percent": sub_pct,
        "is_cosmetic": 1 if is_cosmetic else 0,
        "param": param or [],
        "refines": [
            {"refine": r, "slot": s, "value_text": t, "value": v}
            for r, s, t, v in _refine_rows(param)
        ],
        "source": {"version": version, "has_detail": bool(detail),
                   "fetched_at": datetime.now().isoformat(timespec="seconds")},
    }


# ---------------------------------------------------------------- 落库

def save_one(obj: dict, keep_raw: bool, raw: dict | None) -> None:
    os.makedirs(WEAPON_DIR, exist_ok=True)
    path = os.path.join(WEAPON_DIR, f"{obj['name_cn']}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)

    if keep_raw and raw is not None:
        os.makedirs(RAW_DIR, exist_ok=True)
        with open(os.path.join(RAW_DIR, f"{obj['game_id']}.json"), "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False)


def write_index(objs: list, version: str) -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    payload = {
        "source": "static.nanoka.cc",
        "version": version,
        "lang": "zh",
        "count": len(objs),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "weapons": {
            o["game_id"]: {
                "name_cn": o["name_cn"],
                "name_en": o["name_en"],
                "rarity": o["rarity"],
                "type": o["weapon_type"],
                "max_atk": o["max_atk"],
                "sub_stat": o["sub_stat"],
                "effect_name": o["effect_name"],
                "file": f"weapons/{o['name_cn']}.json",
            }
            for o in objs
        },
    }
    with open(INDEX_JSON, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- 命令

def load_weapon_index(version: str, refresh: bool = False) -> dict:
    """
    索引 75KB，在限速环境下要几分钟。抓到一次就缓存下来，
    除非显式 --overwrite（换版本时用）否则不再重复下载。
    """
    cache = os.path.join(OUT_DIR, "_raw", "_weapons.json")
    if not refresh and os.path.exists(cache):
        with open(cache, encoding="utf-8") as f:
            data = json.load(f)
        print(f"用缓存索引（{len(data)} 把）：{cache}")
        return data
    print("下载武器索引…")
    data = fetch_json(f"{CDN}/ww/{version}/weapon.json")
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return data


def cmd_list(version: str) -> None:
    idx = load_weapon_index(version)
    rows = sorted(idx.items(), key=lambda kv: (kv[1].get("rank") or 0, kv[0]), reverse=True)
    print(f"线上版本 {version}，共 {len(rows)} 把武器\n")
    print(f"{'id':>9}  {'中文名':<14}{'英文名':<28}{'稀有':>3}  {'类型':<6}{'满级ATK':>8}  副属性")
    print("-" * 96)
    for wid, v in rows:
        print(f"{wid:>9}  {str(v.get('zh'))[:14]:<14}{str(v.get('en'))[:28]:<28}"
              f"{v.get('rank') or 0:>3}★ {WEAPON_MAP.get(v.get('type'), '?'):<6}"
              f"{str(v.get('atk') or '-'):>8}  {v.get('sub') or '-'}")


def cmd_fetch(version: str, limit: int | None, only: str | None,
              overwrite: bool, keep_raw: bool, min_rarity: int) -> None:
    idx = load_weapon_index(version, refresh=overwrite)

    targets = sorted(idx.items(), key=lambda kv: int(kv[0]))
    if only:
        targets = [t for t in targets if only in (t[1].get("zh") or "") or only == t[0]]
        if not targets:
            print(f"索引里没有匹配 {only!r} 的武器")
            return
    if min_rarity > 1:
        before = len(targets)
        targets = [t for t in targets if (t[1].get("rank") or 0) >= min_rarity]
        print(f"星级过滤：{before} 把 -> {len(targets)} 把（只看 {min_rarity}★ 以上）")
    if limit:
        targets = targets[:limit]

    # 已有抽取结果（断点续传的基础）
    objs = {}
    if not overwrite and os.path.isdir(WEAPON_DIR):
        for fn in os.listdir(WEAPON_DIR):
            if fn.endswith(".json"):
                with open(os.path.join(WEAPON_DIR, fn), encoding="utf-8") as f:
                    o = json.load(f)
                if (o.get("rarity") or 0) >= min_rarity:
                    objs[o["game_id"]] = o

    # 分成"有原始缓存 / 需要下载"两组
    cached, to_fetch = [], []
    for wid, meta in targets:
        raw_path = os.path.join(RAW_DIR, f"{wid}.json")
        if not overwrite and os.path.exists(raw_path):
            cached.append((wid, meta, raw_path))
        else:
            to_fetch.append((wid, meta))

    print(f"共 {len(targets)} 把：缓存 {len(cached)}，待下载 {len(to_fetch)}"
          f"（并发 {WORKERS}，单请求上限 {PER_TIMEOUT}s）")

    # 先落缓存的那批
    for wid, meta, path in cached:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        obj = extract(meta, raw, version)
        save_one(obj, keep_raw=False, raw=None)
        objs[obj["game_id"]] = obj
    if cached:
        print(f"  已从缓存抽取 {len(cached)} 把")

    # 再批量下载
    ok = skipped = failed = 0
    failures = []
    t0 = time.time()
    if to_fetch:
        payload = fetch_batch(
            [(wid, f"{CDN}/ww/{version}/zh/weapon/{wid}.json") for wid, _ in to_fetch],
            save_dir=RAW_DIR if keep_raw else None,
        )
        for i, (wid, meta) in enumerate(to_fetch, 1):
            label = meta.get("zh") or wid
            detail = payload.get(wid)
            if wid not in payload:
                failed += 1
                failures.append((wid, label, "下载反复失败"))
                print(f"[{i}/{len(to_fetch)}] {label:<14} 失败：下载反复失败")
                continue
            if detail is None:
                # 404：低星武器镜像里没有详情，用索引降级（有白值/副属性/风味文本，无特效）
                obj = extract(meta, None, version)
                save_one(obj, keep_raw=False, raw=None)
                objs[obj["game_id"]] = obj
                skipped += 1
                print(f"[{i}/{len(to_fetch)}] {label:<14} 无详情页，按索引降级")
                continue
            obj = extract(meta, detail, version)
            # 原始 JSON 已经在 fetch_batch 里落过盘了，这里不再重复写
            save_one(obj, keep_raw=False, raw=None)
            objs[obj["game_id"]] = obj
            ok += 1
            print(f"[{i}/{len(to_fetch)}] {label:<14} {obj['rarity']}★ "
                  f"{obj['weapon_type'] or '?':<5} ATK {str(obj['max_atk']):<7} "
                  f"{obj['sub_stat'] or '-':<12} {obj['effect_name'] or '无特效'}")

    ordered = sorted(objs.values(), key=lambda o: (o["rarity"] or 0, o["game_id"]), reverse=True)
    write_index(ordered, version)
    dt = time.time() - t0
    print(f"\n完成：新增 {ok}，缓存/降级 {skipped + len(cached)}，失败 {failed}，"
          f"下载用时 {dt:.0f}s")
    print(f"索引：{INDEX_JSON}（{len(ordered)} 把）")
    if failures:
        print("\n失败清单（重跑同一条命令会自动补）：")
        for wid, label, err in failures:
            print(f"  {wid} {label}: {err}")


def cmd_rebuild(version: str) -> None:
    """不联网，只用 _raw/weapons 缓存重抽。schema 改了靠这个迭代。"""
    if not os.path.isdir(RAW_DIR):
        print(f"没有原始缓存：{RAW_DIR}\n先用不带 --rebuild 的命令抓一次。")
        return
    idx_path = os.path.join(OUT_DIR, "_raw", "_weapons.json")
    meta_by_id = {}
    if os.path.exists(idx_path):
        with open(idx_path, encoding="utf-8") as f:
            meta_by_id = json.load(f)

    files = sorted(f for f in os.listdir(RAW_DIR) if f.endswith(".json"))
    objs = []
    for i, fn in enumerate(files, 1):
        with open(os.path.join(RAW_DIR, fn), encoding="utf-8") as f:
            raw = json.load(f)
        wid = fn[:-5]
        obj = extract(meta_by_id.get(wid, {}), raw, version)
        save_one(obj, keep_raw=False, raw=None)
        objs.append(obj)
        print(f"[{i}/{len(files)}] {obj['name_cn']:<14} {obj['rarity']}★ "
              f"{obj['sub_stat'] or '-':<12} {obj['effect_name'] or '无特效'}")
    write_index(objs, version)
    print(f"\n重建完成：{len(objs)} 把武器")


def cmd_show(name: str) -> None:
    path = os.path.join(WEAPON_DIR, f"{name}.json")
    if not os.path.exists(path):
        # 允许按 id 查
        if name.isdigit() and os.path.exists(os.path.join(RAW_DIR, f"{name}.json")):
            with open(os.path.join(RAW_DIR, f"{name}.json"), encoding="utf-8") as f:
                raw = json.load(f)
            obj = extract({}, raw, "?")
        else:
            print(f"没找到 {path}")
            return
    else:
        with open(path, encoding="utf-8") as f:
            obj = json.load(f)

    print(f"═══ {obj['name_cn']} / {obj['name_en']} ═══")
    print(f"  id {obj['game_id']} · {obj['rarity']}★ · {obj['weapon_type']}")
    print(f"  满级 ATK {obj['max_atk']} · {obj['sub_stat']} "
          f"{obj['sub_value_max']}{'%' if obj['sub_is_percent'] else ''}")
    print(f"\n  特效「{obj['effect_name'] or '-'}」")
    if not obj["effect_text"]:
        print("    （无特效文本）")
    else:
        for refine in (1, 5):
            print(f"    精炼{refine}: {render_effect(obj['effect_text'], obj['param'], refine)}")
    print(f"\n  精炼参数（{obj['param'] and len(obj['param'])} 个占位符）")
    for slot, values in enumerate(obj.get("param") or []):
        print(f"    {{{slot}}}: {' / '.join(str(v) for v in values)}")


def main() -> None:
    ap = argparse.ArgumentParser(description="抓取鸣潮武器数值与特效")
    ap.add_argument("--list", action="store_true", help="只列出线上索引")
    ap.add_argument("--limit", type=int, help="只抓前 N 把（试跑用）")
    ap.add_argument("--min-rarity", type=int, default=4, metavar="N",
                    help="只看 N 星以上（默认 4，低星武器没有特效，写轴用不上）")
    ap.add_argument("--weapon", metavar="中文名或id", help="只抓指定武器")
    ap.add_argument("--overwrite", action="store_true", help="重抓已存在的")
    ap.add_argument("--keep-raw", action="store_true", default=True, help="保存原始 JSON（默认开）")
    ap.add_argument("--no-raw", dest="keep_raw", action="store_false", help="不存原始 JSON")
    ap.add_argument("--rebuild", action="store_true", help="只用缓存重抽，不联网")
    ap.add_argument("--show", metavar="中文名", help="打印已落库的武器摘要")
    ap.add_argument("--version", dest="version", help="手动指定版本号（默认自动探测）")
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
        cmd_fetch(version, args.limit, args.weapon, args.overwrite,
                  args.keep_raw, args.min_rarity)


if __name__ == "__main__":
    main()
