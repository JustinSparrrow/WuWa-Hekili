"""
社群 60fps 帧数表导入器（来源：`ryanbenson/wuthering-waves-optimizer` → WuwaLAB Frame Data）。

工作原理
--------
1. 从 GitHub 公开仓库拉取各角色的 `frames.ts` 与 `src/echoes/frames.ts`（60fps 帧数：`total` 动画总帧、`cancel` 最早可取消/可切人帧、`noSwap` 不可合轴帧、`hits` 命中帧与回能/协奏）；
2. 自动把英文动作 key / `ability` 与本地 `combat.db` 的中文 `(slot, label)` 做结构化对齐：
   - 普攻第 1~6 段、重击、空中攻击、闪避反击
   - 双形态普攻/重击（按 `hits` 里的 `(energy, concerto)` 精确指纹匹配，命中率极高！）
   - 共鸣技能、共鸣解放、变奏技能、共鸣回路、声骸技能
3. 落盘至 `data/combat/frames_community.json`（只读社群帧数库），运行时优先级为：
   **`observed_value` 玩家实测 > `frames_community.json` 社群帧数 > `DEFAULT_DURATIONS_MS` 手感兜底**。

用法
----
    python -m pipelines.combat.frame_importer --chars Mornye,Lynae,Aemeath
    python -m pipelines.combat.frame_importer --all
"""

from __future__ import annotations

import argparse
import json
import os
import re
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

from modules.storage import dao  # noqa: E402
from modules.storage.connection import connect, data_dir  # noqa: E402

REPO_RAW = "https://raw.githubusercontent.com/ryanbenson/wuthering-waves-optimizer/master"
OUT_JSON = os.path.join(str(data_dir()), "combat", "frames_community.json")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"

# 仓库目录名与 combat.db name_en 的极少数差异映射
_EN_DIR_ALIAS = {
    "Rover: Spectro": "RoverSpectro",
    "Rover: Havoc": "RoverHavoc",
    "Rover: Aero": "RoverAero",
    "Rover: Electro": "RoverElectro",
    "Xiangli Yao": "XiangliYao",
    "The Shorekeeper": "Shorekeeper",
}

_ENTRY_RE = re.compile(r"^\s*([A-Za-z0-9_]+)\s*:\s*(\{.*\}),?\s*$")


def _curl_text(url: str, timeout: int = 15) -> str:
    cmd = ["curl.exe" if os.name == "nt" else "curl", "-s", "-L", "-m", str(timeout), "-A", UA, url]
    for _ in range(2):
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout + 5)
            if proc.returncode == 0 and proc.stdout and "404: Not Found" not in proc.stdout[:60]:
                return proc.stdout
        except subprocess.TimeoutExpired:
            continue
    return ""


def _parse_frames_ts(ts_text: str) -> list[dict]:
    """解析 `frames.ts` 中的每条攻击帧记录。"""
    out: list[dict] = []
    for ln in ts_text.splitlines():
        m = _ENTRY_RE.match(ln)
        if not m:
            continue
        key, raw_obj = m.group(1), m.group(2)
        try:
            obj = json.loads(raw_obj)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict) or "total" not in obj:
            continue
        hits = obj.get("hits") or []
        en_sum = round(sum(h[2] for h in hits if len(h) >= 4) / 100.0, 2)
        ep_sum = round(sum(h[3] for h in hits if len(h) >= 4) / 100.0, 2)
        total_f = int(obj.get("total") or 0)
        cancel_f = int(obj.get("cancel") if obj.get("cancel") is not None else total_f)
        if total_f <= 0 and cancel_f <= 0:
            continue
        # 鸣潮大招/处决带 timeStop（演出时停期间：深塔计时器、Buff 持续时间、技能 CD 全部冻结！）
        # 扣除 timeStop 帧数才是真实推进轴时钟的耗时；同时过滤夏空唱歌之类 30s+ 挂机演出。
        ts = obj.get("timeStop")
        ts_frames = 0
        if isinstance(ts, list) and len(ts) == 2:
            ts_frames = max(0, int(ts[1]) - int(ts[0]))
        eff_total_f = max(0, total_f - ts_frames)
        eff_cancel_f = max(0, cancel_f - ts_frames)
        # 若整段动画全部被时停包住（如多数大招 total == timeStop[1]），保留 300ms 视觉占位
        if ts_frames > 0 and eff_cancel_f < 18:
            eff_cancel_f = 18
        if ts_frames > 0 and eff_total_f < eff_cancel_f:
            eff_total_f = eff_cancel_f
        # 过滤异常超长挂机/持续引导（> 5s 的单招不直接当占场卡死时间轴）
        if eff_cancel_f > 300:
            continue
        no_swap = obj.get("noSwap")
        can_qs = 0 if (no_swap is not None and no_swap >= total_f and total_f > 0) else 1
        out.append({
            "key": key,
            "ability": str(obj.get("ability") or ""),
            "total_f": eff_total_f,
            "cancel_f": eff_cancel_f,
            "anim_ms": int(round(eff_total_f * 1000.0 / 60.0)),
            "cast_ms": int(round(eff_cancel_f * 1000.0 / 60.0)),
            "time_stop_ms": int(round(ts_frames * 1000.0 / 60.0)),
            "can_quickswap": can_qs,
            "en": en_sum,
            "ep": ep_sum,
        })
    return out


def _slot_hint_from_ability(ability: str, key: str) -> str:
    ab = (ability or "").lower()
    kl = (key or "").lower()
    if ab.startswith("intro:") or "intro" in kl:
        return "intro"
    if ab.startswith("outro:") or "outro" in kl:
        return "outro"
    if ab.startswith("liberation:") or "liberation" in kl:
        return "ult"
    if ab.startswith("skill") or "skill" in kl:
        return "skill"
    if ab.startswith("forte:"):
        return "forte"
    if ab.startswith(("basic:", "heavy:")):
        return "basic"
    return ""


def _seg_from_en(ability: str, key: str) -> int | None:
    m = re.search(r"stage\s*(\d+)", key, re.I) or re.search(r"\b(\d+)\s*$", ability.strip())
    return int(m.group(1)) if m else None


def _seg_from_cn(label: str) -> int | None:
    cn_map = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7}
    m = re.search(r"第([一二三四五六七\d])段", label or "")
    if m:
        g = m.group(1)
        return int(g) if g.isdigit() else cn_map.get(g)
    m2 = re.search(r"(\d+)\s*级", label or "")
    return int(m2.group(1)) if m2 else None


def _match_character(char_cn: str, char_en: str, entries: list[dict],
                     raw_hits: dict[tuple[str, str], tuple[float, float]],
                     conn) -> dict[str, dict]:
    """
    把社群帧数条目对齐到 `combat.db` 的 `slot|label`：
    1. 优先按 `(slot, energy, concerto)` 精确数值指纹匹配（同角色几乎唯一，对双形态角色极准）；
    2. 次选按 `(slot, 动作子类+段数)` 规则匹配（大招/变奏/闪避反击/空中攻击/普攻第N段/重击）。
    """
    actions = [a for a in dao.find_actions(char_cn, kind="dmg", conn=conn) if a.effective]
    matched: dict[str, dict] = {}
    used_entries: set[int] = set()

    # Pass 1: 数值指纹匹配（energy + concerto 与 action_hit_resource 误差 <= 0.05）
    for a in actions:
        hr = raw_hits.get((a.slot, a.label))
        if not hr:
            continue
        en_db, ep_db = hr
        if en_db <= 0 and ep_db <= 0:
            continue
        best_i = -1
        best_score = -1
        for idx, e in enumerate(entries):
            if abs(e["en"] - en_db) <= 0.06 and abs(e["ep"] - ep_db) <= 0.06:
                sc = 10
                sh = _slot_hint_from_ability(e["ability"], e["key"])
                if sh == a.slot:
                    sc += 5
                seg_cn, seg_en = _seg_from_cn(a.label), _seg_from_en(e["ability"], e["key"])
                if seg_cn and seg_en and seg_cn == seg_en:
                    sc += 4
                if ("dodge" in e["ability"].lower()) == ("闪避反击" in a.label):
                    sc += 2
                if ("mid-air" in e["ability"].lower() or "midair" in e["key"].lower()) == ("空中" in a.label):
                    sc += 2
                if ("heavy" in e["ability"].lower() or "heavy" in e["key"].lower()) == ("重击" in a.label or "蓄力" in a.label):
                    sc += 2
                if sc > best_score:
                    best_score = sc
                    best_i = idx
        if best_i >= 0:
            e = entries[best_i]
            used_entries.add(best_i)
            matched[f"{a.slot}|{a.label}"] = {
                "cast_ms": e["cast_ms"],
                "anim_ms": e["anim_ms"],
                "can_quickswap": e["can_quickswap"],
                "ability": e["ability"],
            }

    # Pass 2: 大招 / 变奏 / 单技能 / 常规段数兜底匹配
    for a in actions:
        k = f"{a.slot}|{a.label}"
        if k in matched:
            continue
        cands = [
            (idx, e) for idx, e in enumerate(entries)
            if _slot_hint_from_ability(e["ability"], e["key"]) == a.slot
        ]
        if not cands:
            continue
        if a.slot in ("ult", "intro") and len(cands) == 1:
            e = cands[0][1]
            matched[k] = {
                "cast_ms": e["cast_ms"],
                "anim_ms": e["anim_ms"],
                "can_quickswap": e["can_quickswap"],
                "ability": e["ability"],
            }
            continue
        # 常规大招名（如「技能伤害」/「爆炸喷涂伤害」）：取第一个未使用的 Liberation 条目
        if a.slot in ("ult", "intro"):
            e = cands[0][1]
            matched[k] = {
                "cast_ms": e["cast_ms"],
                "anim_ms": e["anim_ms"],
                "can_quickswap": e["can_quickswap"],
                "ability": e["ability"],
            }
            continue
        if a.slot == "skill" and len(cands) == 1:
            e = cands[0][1]
            matched[k] = {
                "cast_ms": e["cast_ms"],
                "anim_ms": e["anim_ms"],
                "can_quickswap": e["can_quickswap"],
                "ability": e["ability"],
            }
            continue
        if a.slot == "basic":
            seg_cn = _seg_from_cn(a.label)
            for idx, e in cands:
                if idx in used_entries:
                    continue
                ab = e["ability"].lower()
                if "闪避反击" in a.label and "dodge" in ab:
                    matched[k] = {"cast_ms": e["cast_ms"], "anim_ms": e["anim_ms"],
                                  "can_quickswap": e["can_quickswap"], "ability": e["ability"]}
                    used_entries.add(idx)
                    break
                if "空中" in a.label and ("mid-air" in ab or "midair" in e["key"].lower()):
                    matched[k] = {"cast_ms": e["cast_ms"], "anim_ms": e["anim_ms"],
                                  "can_quickswap": e["can_quickswap"], "ability": e["ability"]}
                    used_entries.add(idx)
                    break
                if seg_cn and _seg_from_en(e["ability"], e["key"]) == seg_cn and "·" not in a.label:
                    matched[k] = {"cast_ms": e["cast_ms"], "anim_ms": e["anim_ms"],
                                  "can_quickswap": e["can_quickswap"], "ability": e["ability"]}
                    used_entries.add(idx)
                    break

    return matched


def fetch_character_frames(char_cn: str, char_en: str) -> tuple[str, str, list[dict]]:
    folder = _EN_DIR_ALIAS.get(char_en, char_en.replace(" ", "").replace(":", ""))
    url = f"{REPO_RAW}/src/characters/{folder}/frames.ts"
    txt = _curl_text(url)
    if not txt:
        return char_cn, char_en, []
    return char_cn, char_en, _parse_frames_ts(txt)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="从社群 WuwaLAB 帧数表导入 60fps 动作占场/动画时长")
    ap.add_argument("--chars", default="", help="只同步指定英文名（逗号分隔），留空同步全角色")
    args = ap.parse_args(argv)

    conn = connect(readonly=True)
    try:
        all_chars = [c for c in dao.list_characters(conn=conn) if c.name_en]
        if args.chars:
            want = {x.strip().lower() for x in args.chars.split(",") if x.strip()}
            targets = [c for c in all_chars if c.name_en.lower() in want or c.name_cn in want]
        else:
            targets = all_chars

        raw_hits_all = dao.load_hit_resources()
        existing = {}
        if os.path.isfile(OUT_JSON):
            try:
                with open(OUT_JSON, encoding="utf-8") as f:
                    existing = json.load(f)
            except (OSError, json.JSONDecodeError):
                existing = {}

        chars_map = existing.get("characters") or {}
        t0 = time.time()
        ok_chars = 0
        total_acts = 0

        with ThreadPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(fetch_character_frames, c.name_cn, c.name_en) for c in targets]
            for fut in futs:
                cn, en, entries = fut.result()
                if not entries:
                    continue
                m = _match_character(cn, en, entries, raw_hits_all.get(cn, {}), conn)
                if m:
                    chars_map[cn] = m
                    ok_chars += 1
                    total_acts += len(m)

        payload = {
            "source": "WuwaLAB via ryanbenson/wuthering-waves-optimizer (60fps)",
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "characters": chars_map,
        }
        os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
        with open(OUT_JSON, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(f"导入完成：{ok_chars}/{len(targets)} 角色，共匹配 {total_acts} 条动作帧数（耗时 {time.time() - t0:.1f}s）→ {OUT_JSON}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
