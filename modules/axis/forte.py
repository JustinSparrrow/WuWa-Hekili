"""
角色共鸣回路（Forte Circuit）槽位与规则提取器（面向全角色，数据驱动）。

数据来源
--------
1. `data/combat/resources.json`：人工核对过的高精度资源规则（优先合并）
2. `data/combat/wiki_skills.json` 的「共鸣回路」页签：按通用中文模式提取资源名、上限、
   明确写明数值的获取/消耗规则，以及随时间每秒回复速率（只取官方原文写明的数值，
   原文未标具体点数的仅保留获取提示，不虚构数字）。
"""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache

from modules.calc.core import resources as RES
from modules.calc.sources import passive as PA

# 非战斗/探索/异常状态类词条，不作为角色共鸣回路槽显示
_IGNORE_GAUGES = frozenset({
    "流溢辉光", "动能储备", "光噪效应", "风蚀效应", "聚爆效应", "虚湮效应",
    "霜渐效应", "电磁效应", "偏谐值", "震谐·偏移", "集谐·偏移", "震谐·干涉",
    "集谐·干涉", "谐度破坏", "烈阳余烬",
})

_UNIT_RE = r"(?:点|层|发|声|枚|格|丝|段|颗|个|瓣|朵|柄|羽|弦|音)?"

_CAP_INLINE_RE = re.compile(
    rf"【([^】]{{1,10}})】[^。\n]{{0,18}}?上限(?:为|是)?\s*(\d+(?:\.\d+)?)\s*({_UNIT_RE})"
)
_CAP_MOST_RE = re.compile(
    rf"最多(?:可)?(?:拥有|持有|储存|积累|积攒|叠加)\s*(\d+(?:\.\d+)?)\s*({_UNIT_RE})[^。\n]{{0,10}}?【([^】]{{1,10}})】"
)
_CAP_HEAD_RE = re.compile(rf"^\s*上限(?:为|是)?\s*(\d+(?:\.\d+)?)\s*({_UNIT_RE})")
_RATE_SEC_RE = re.compile(r"每秒(?:持续)?(?:获得|回复)\s*(\d+(?:\.\d+)?)\s*(%|点|层)?")

_TRIGGER_TYPES = (
    ("intro", ("变奏技能", "变奏入场")),
    ("ult", ("共鸣解放",)),
    ("skill", ("共鸣技能",)),
    ("echo", ("声骸技能",)),
    ("heavy", ("重击",)),
    ("dodge", ("闪避反击", "成功闪避", "极限闪避")),
    ("basic", ("常态攻击", "空中攻击", "普攻")),
)


@lru_cache(maxsize=1)
def _load_wiki_by_cn() -> dict[str, dict]:
    """进程级缓存 `wiki_skills.json`，按数据库规范角色中文名索引。"""
    if not os.path.exists(PA.SRC):
        return {}
    try:
        with open(PA.SRC, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}
    out: dict[str, dict] = {}
    for wk, rec in raw.items():
        cn = PA._db_name(wk)
        if cn and cn not in out:
            out[cn] = rec
    return out


def wiki_tabs_for(char_cn: str) -> dict[str, str]:
    """供 `axis/buffs.py` 与本模块共用，避免重复读盘。"""
    rec = _load_wiki_by_cn().get(char_cn) or {}
    return rec.get("tabs") or {}


def _clean_text(text: str | None) -> str:
    return re.sub(r"<[^>]+>", "", text or "")


def _detect_rule_match(clause: str, fallback_heading: str = "") -> tuple[str, str] | None:
    """
    从一句规则里提取触发目标 `(match_type, match_value)`：
    - `('action', '具体招式名')`：点名了特定招式（如 `光翼共奏`、`普攻·幻光折跃`、`第3段普攻`）
    - `('type', 'intro'|'ult'|'skill'|'heavy'|'basic'|'dodge'|'echo')`：泛指某一按键类型
    """
    # 1) 第 N 段普攻
    m_seg = re.search(r"(?:普攻)?第\s*([一二三四五六七\d])\s*段(?:普攻)?", clause)
    if m_seg:
        num_map = {"1": "一", "2": "二", "3": "三", "4": "四", "5": "五", "6": "六", "7": "七"}
        cn_n = num_map.get(m_seg.group(1), m_seg.group(1))
        return "action", f"第{cn_n}段"

    # 1.5) 空中攻击 / 闪避反击属于具体动作，不要泛化成 basic / dodge
    if "空中攻击" in clause:
        return "action", "空中攻击"
    if "闪避反击" in clause:
        return "action", "闪避反击"

    # 2) 点名具体技能名（如「施放普攻·视觉冲击」「施放共鸣技能光翼共奏」「施放重击·位势转换」）
    m_named = re.search(
        r"(?:施放|使用)(?:普攻|重击|空中攻击|闪避反击|共鸣技能|共鸣解放|变奏技能|共鸣回路)?[·・]?([\u4e00-\u9fa5·！!]{2,12}?)(?:命中|后|时|期间|并|，|、|可)",
        clause,
    )
    if m_named:
        nm = m_named.group(1).strip("·・ ")
        generic = {
            "普攻", "重击", "空中攻击", "闪避反击", "共鸣技能", "共鸣解放",
            "变奏技能", "声骸技能", "该技能", "上述技能", "特定技能", "闪避",
        }
        if nm and nm not in generic and not nm.startswith(("第", "一", "二", "三", "四")):
            return "action", nm

    # 3) 泛指技能类型
    for tkey, words in _TRIGGER_TYPES:
        if any(w in clause for w in words):
            return "type", tkey

    # 4) 「施放该技能 / 施放时」回退到段首招式标题
    if fallback_heading and ("施放" in clause or "命中" in clause):
        clean_h = fallback_heading.replace("共鸣技能·", "").replace("共鸣解放·", "").strip()
        if 2 <= len(clean_h) <= 14 and "规则" not in clean_h and "状态" not in clean_h:
            return "action", clean_h

    return None


def _parse_rules_for_gauge(ft_text: str, gauge_name: str, max_val: float) -> tuple[list[dict], list[str], float]:
    """从共鸣回路全文中抽取某条资源的明确数值增减规则、文字提示与每秒自然回复率。"""
    rules: list[dict] = []
    hints: list[str] = []
    seen_rules: set[tuple] = set()
    rate_per_sec = 0.0

    def _add_rule(mt: str, mv: str, delta, note: str) -> None:
        sig = (mt, mv, delta)
        if sig in seen_rules:
            return
        seen_rules.add(sig)
        rules.append({"match_type": mt, "match": mv, "delta": delta, "note": note[:48]})

    for para in re.split(r"\n\s*\n", ft_text):
        para = para.strip()
        if not para or gauge_name not in para:
            continue
        lines = [ln.strip() for ln in para.splitlines() if ln.strip()]
        heading = lines[0] if lines and len(lines[0]) <= 18 and not lines[0].endswith("。") else ""

        for raw_ln in lines:
            if gauge_name not in raw_ln and not (heading and gauge_name in heading):
                continue
            if "上限" in raw_ln and "消耗" not in raw_ln and "获得" not in raw_ln and "回复" not in raw_ln:
                continue

            # 每秒自然回复（仅当明确写明「随时间持续获得，每秒获得 N 点」且无待机衰减）
            if "每秒" in raw_ln:
                if ("随时间" in raw_ln or "持续获得" in raw_ln) and "失去" not in para and "耐力" not in raw_ln:
                    ms = _RATE_SEC_RE.search(raw_ln)
                    if ms:
                        val = float(ms.group(1))
                        if ms.group(2) == "%":
                            val = round(max_val * val / 100.0, 2)
                        rate_per_sec = max(rate_per_sec, val)
                if len(hints) < 3 and "耐力" not in raw_ln and raw_ln not in hints:
                    hints.append(raw_ln[:90])
                continue

            # 按句号切句，只在同一句内匹配动作，避免把后句「短按普攻接第2段」串到前句
            for sent in re.split(r"[。；]", raw_ln):
                sent = sent.strip()
                if not sent or gauge_name not in sent:
                    continue
                # 跳过「每消耗1点」「每拥有1层」类倍率换算说明，它们不是消耗/获取动作
                if re.search(r"每(?:消耗|拥有|移除|溢出)\s*\d+", sent):
                    continue

                # 1) 消耗全部 / 所有
                m_all = re.search(rf"(?:消耗|移除)(?:所有|全部)[^，。]{{0,6}}?【?{re.escape(gauge_name)}】?", sent)
                if m_all:
                    pre = sent[:m_all.start()]
                    hit = _detect_rule_match(pre, heading)
                    if hit:
                        _add_rule(hit[0], hit[1], "all", sent)
                    continue

                # 2) 消耗分数（如「消耗1/3最大【流光】」）
                m_frac = re.search(rf"消耗\s*(\d+)\s*/\s*(\d+)\s*(?:最大|上限)?【?{re.escape(gauge_name)}】?", sent)
                if m_frac and max_val > 0:
                    amt = round(max_val * float(m_frac.group(1)) / float(m_frac.group(2)), 2)
                    pre = sent[:m_frac.start()]
                    hit = _detect_rule_match(pre, heading) if pre.strip() else (
                        _detect_rule_match("施放", heading) if heading else None
                    )
                    if hit:
                        _add_rule(hit[0], hit[1], -amt, sent)
                    continue

                # 3) 消耗具体点数
                m_spend = re.search(
                    rf"消耗(?:至多)?\s*(\d+(?:\.\d+)?)\s*{_UNIT_RE}【?{re.escape(gauge_name)}】?",
                    sent,
                )
                if m_spend:
                    amt = float(m_spend.group(1))
                    pre = sent[:m_spend.start()]
                    hit = _detect_rule_match(pre, heading) if pre.strip() else (
                        _detect_rule_match("施放", heading) if heading else None
                    )
                    if hit:
                        _add_rule(hit[0], hit[1], -amt, sent)
                    continue

                # 4) 获得 / 回复具体点数
                m_gain = re.search(
                    rf"(?:获得|回复|获取|积攒|提供)\s*(\d+(?:\.\d+)?)\s*{_UNIT_RE}【?{re.escape(gauge_name)}】?",
                    sent,
                )
                if not m_gain and heading and gauge_name in heading:
                    m_gain = re.search(rf"(?:获得|回复|获取)\s*(\d+(?:\.\d+)?)\s*{_UNIT_RE}", sent)
                if m_gain:
                    amt = float(m_gain.group(1))
                    prefix = sent[:m_gain.start()]
                    parts = re.split(r"[、，,或]", prefix)
                    matched_any = False
                    for part in parts:
                        hit = _detect_rule_match(part + "时", "")
                        if hit:
                            _add_rule(hit[0], hit[1], amt, sent)
                            matched_any = True
                    if not matched_any:
                        hit = _detect_rule_match(prefix, heading)
                        if hit:
                            _add_rule(hit[0], hit[1], amt, sent)
                    continue

                # 5) 原文写了获取途径但没给具体数字 → 保留为文字提示
                if any(k in sent for k in ("获得", "回复", "获取", "积攒")) and len(hints) < 3:
                    if sent not in hints:
                        hints.append(sent[:90])

    # 去重：若同 delta 既有「普攻·幻光折跃」又有「幻光折跃」，保留更短且不含重复的触发词
    deduped: list[dict] = []
    for r in rules:
        if r["match_type"] == "action" and any(
            o is not r and o["match_type"] == "action" and o["delta"] == r["delta"]
            and o["match"] in r["match"] and len(o["match"]) < len(r["match"])
            for o in rules
        ):
            continue
        deduped.append(r)

    return deduped, hints, rate_per_sec


def _from_resources_json(char_cn: str) -> list[dict]:
    """把 `data/combat/resources.json` 中已人工核准的定义转为沙盘共鸣回路槽格式。"""
    out: list[dict] = []
    for d in RES.load():
        if d.character != char_cn:
            continue
        rules: list[dict] = []
        for act, amt in d.gain.items():
            rules.append({"match_type": "action", "match": act, "delta": amt, "note": f"{act} +{amt:g}"})
        for act, amt in d.spend.items():
            delta = "all" if amt is None else -float(amt)
            rules.append({"match_type": "action", "match": act, "delta": delta,
                          "note": f"{act} {'清零' if amt is None else f'-{amt:g}'}"})
        out.append({
            "id": f"forte:{d.name}",
            "name": d.name,
            "max": d.max,
            "init": d.init,
            "unit": "",
            "scope": d.scope,
            "rate_per_sec": 0.0,
            "rules": rules,
            "hints": list(d.notes[:2]),
            "source": "config",
            "enabled": True,
        })
    return out


@lru_cache(maxsize=128)
def extract_forte_gauges(char_cn: str) -> tuple[dict, ...]:
    """提取一个角色的全部共鸣回路槽位定义（优先 `resources.json`，再用 `wiki_skills.json` 补全）。"""
    out = _from_resources_json(char_cn)
    known = {g["name"] for g in out}

    ft = _clean_text(wiki_tabs_for(char_cn).get("共鸣回路") or "")
    if not ft:
        return tuple(out)
    # 截掉「分支强化：固有技能」与「等级/技能数据」表
    cut = re.search(r"分支强化\s*[：:]|\n\s*(?:等级|技能数据)\s*\n", ft)
    if cut:
        ft = ft[:cut.start()]

    found: dict[str, tuple[float, str]] = {}

    # 1) 段首标题为 `【名】` 或 `名获取规则`，下一行写 `上限 N 点`
    for para in re.split(r"\n\s*\n", ft):
        lines = [ln.strip() for ln in para.splitlines() if ln.strip()]
        if len(lines) >= 2:
            h = lines[0]
            m_h = re.match(r"^【([^】]{1,10})】$", h) or re.match(r"^【?([\u4e00-\u9fa5·]{1,10})】?获取规则$", h)
            if m_h:
                gname = m_h.group(1)
                m_c = _CAP_HEAD_RE.match(lines[1])
                if m_c and gname not in _IGNORE_GAUGES:
                    found.setdefault(gname, (float(m_c.group(1)), m_c.group(2) or ""))

    # 2) 同行 `【名】上限 N 点` / `最多拥有 N 层【名】`
    for m in _CAP_INLINE_RE.finditer(ft):
        gname, cap, unit = m.group(1), float(m.group(2)), m.group(3) or ""
        if gname not in _IGNORE_GAUGES and cap > 0:
            found[gname] = (max(found.get(gname, (0.0, unit))[0], cap), unit)
    for m in _CAP_MOST_RE.finditer(ft):
        cap, unit, gname = float(m.group(1)), m.group(2) or "", m.group(3)
        if gname not in _IGNORE_GAUGES and cap > 0:
            found[gname] = (max(found.get(gname, (0.0, unit))[0], cap), unit)

    for gname, (cap, unit) in found.items():
        if gname in known:
            continue
        rules, hints, rate = _parse_rules_for_gauge(ft, gname, cap)
        out.append({
            "id": f"forte:{gname}",
            "name": gname,
            "max": cap,
            "init": 0.0,
            "unit": unit,
            "scope": "self",
            "rate_per_sec": rate,
            "rules": rules,
            "hints": hints,
            "source": "wiki",
            "enabled": True,
        })
        known.add(gname)

    return tuple(out)
