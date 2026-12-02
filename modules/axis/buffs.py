"""
角色实战 Buff 模板提取：为合轴沙盘提供「谁触发、给谁、持续几秒、切人消不消失」。

数据来源（全自动，结合玩家账号 `user.db` 同步的共鸣链/武器/声骸套装）
----------------------------------------------------------------------
1. 延奏技能（`outro`）：变奏切出本角色时触发，重点标注「切换角色则提前结束」
2. 技能 / 共鸣解放 / 共鸣回路 / 变奏描述中的持续 Buff（大招全队增伤、回路增幅等）
3. 固有技能（`passive`）：常驻解锁的触发类 Buff
4. 共鸣链（`chain`）：按 `user.db` 已解锁阶数过滤（未同步则默认 0 链）
5. 武器与声骸套装（来自 `user.db` 实际穿戴装备）：如轻云出月 5 件、隐世回光 5 件、
   逆光跃彩之约 5 件、星构寻辉之环 5 件等

原则
----
- 只提取「在时间轴上有触发意义」的 Buff（有持续时间或延奏/全队增益），不把纯静态常驻面板噪音塞进时间轴。
- 每条 Buff 带 `enabled: True`，玩家可在沙盘设置里按需开关或新增自定义 Buff。
"""

from __future__ import annotations

import re
from functools import lru_cache

from modules.axis import forte as F
from modules.calc.sources import buff_parse as bp
from modules.calc.sources import chain as CH
from modules.calc.sources import effects as E
from modules.calc.sources import outro as O
from modules.calc.sources import passive as PA
from modules.storage import dao

_CLEAR_ON_SWAP_RE = re.compile(
    r"切换(?:至)?(?:其他)?角色(?:时|后)?(?:则|将|会)?(?:提前)?(?:结束|消失|清除|移除|退出)"
)

_DURATION_RE = re.compile(r"持续\s*(\d+(?:\.\d+)?)\s*秒")

# 触发动作识别（优先级从明确到泛用）
_TRIGGER_PATTERNS = (
    ("outro", ("施放延奏", "使用延奏", "延奏技能后", "延奏技能时")),
    ("execution", ("谐度破坏", "处决", "震谐·干涉", "集谐·干涉")),
    ("intro", ("施放变奏", "使用变奏", "变奏技能后", "变奏技能时", "变奏入场")),
    ("ult", ("施放共鸣解放", "使用共鸣解放", "共鸣解放时", "共鸣解放后")),
    ("echo", ("施放声骸", "使用声骸", "声骸技能时", "声骸技能后")),
    ("heavy", ("施放重击", "使用重击", "重击命中", "重击后", "重击时", "蓄力")),
    ("skill", ("施放共鸣技能", "使用共鸣技能", "共鸣技能时", "共鸣技能后", "共鸣技能命中")),
    ("basic", ("普攻命中", "施放普攻", "第5段普攻", "第4段普攻", "第3段普攻")),
)


def _detect_trigger(text: str, default: str) -> str:
    for trig, words in _TRIGGER_PATTERNS:
        if any(w in text for w in words):
            return trig
    return default


def _summarize_buffs(buffs: list[bp.Buff]) -> str:
    """把同一来源的多条乘区压缩成简明中文摘要（如「全伤加深15% · 解放加深25%」）。"""
    parts: list[str] = []
    seen: set[str] = set()
    for b in buffs:
        if not b.is_multiplier or b.value is None or b.variant == "upgraded":
            continue
        zone_cn = E.ZONE_CN.get(b.zone, b.zone)
        cond = []
        if b.element:
            cond.append(b.element)
        if b.damage_type:
            dt = b.damage_type.replace("伤害", "")
            # 过滤主语误截残留（如「近队伍中所有角色」「所有标记目标受到」）
            if not any(w in dt for w in ("队伍", "所有角色", "角色", "附近", "目标", "受到", "处于", "所有")):
                cond.append(dt)
        prefix = "".join(cond)
        unit = "点" if b.zone in ("tuneBreakBoost", "tuneStrainLayer", "unisonBoonLayer") else "%"
        s = f"{prefix}{zone_cn}+{b.value:g}{unit}"
        if s not in seen:
            seen.add(s)
            parts.append(s)
    return " · ".join(parts[:3])


def _duration_ms_of(buffs: list[bp.Buff], text: str) -> int:
    for b in buffs:
        if b.duration and b.duration > 0:
            return int(round(b.duration * 1000))
    m = _DURATION_RE.search(text or "")
    if m:
        return int(round(float(m.group(1)) * 1000))
    return 0


def _clear_on_swap(text: str, *, is_outro_next: bool = False) -> bool:
    if _CLEAR_ON_SWAP_RE.search(text or ""):
        return True
    # 鸣潮绝大多数「给下一个登场角色」的延奏 Buff 都在切走时结束，除非原文明确写「全队/附近队伍」
    if is_outro_next and ("附近队伍" not in text and "队伍中" not in text):
        return True
    return False


def _clean_text(text: str | None) -> str:
    return re.sub(r"<[^>]+>", "", text or "")


@lru_cache(maxsize=1)
def _outro_by_char() -> dict[str, object]:
    return {o.character: o for o in O.load_all()}


def _skill_para_buffs(char_cn: str, conn) -> list[dict]:
    """从角色的大招 / 技能 / 回路 / 变奏文本里提取显式带持续时间的团队/自身 Buff。"""
    del conn
    out: list[dict] = []
    wiki_tabs = F.wiki_tabs_for(char_cn)

    tab_slot = [
        ("共鸣解放", "ult", "大招"),
        ("共鸣技能", "skill", "共鸣技能"),
        ("共鸣回路", "forte", "共鸣回路"),
        ("变奏技能", "intro", "变奏"),
    ]
    for tab_name, slot, slot_cn in tab_slot:
        text = _clean_text(wiki_tabs.get(tab_name) or "")
        if not text:
            continue
        # 截掉「分支强化：固有技能」与「等级/技能数据」后面，避免和 passive 重复
        cut = re.search(r"分支强化\s*[：:]|\n\s*(?:等级|技能数据)\s*\n", text)
        if cut:
            text = text[:cut.start()]
        for idx, para in enumerate(re.split(r"\n\s*\n", text)):
            para = para.strip()
            if not para or ("持续" not in para and "上限" not in para):
                continue
            lines = [ln.strip() for ln in para.splitlines() if ln.strip()]
            heading = lines[0] if lines and len(lines[0]) <= 18 and not lines[0].endswith("。") else slot_cn

            # 比例转化型全队增伤（如莫宁【干涉标记】：共鸣效率超100%部分按比例转全队增伤上限40%，由处决/谐度破坏触发）
            m_cap = re.search(
                r"(?:附近队伍中所有角色|队伍中(?:所有)?角色)[^。]*?(?:伤害提升|暴击伤害提升|攻击提升)[^。]*?上限\s*(\d+(?:\.\d+)?)\s*%",
                para,
            )
            if m_cap and ("谐度破坏" in para or "干涉" in para or "标记" in para or "持续" in para):
                cap_v = float(m_cap.group(1))
                dur_ms = _duration_ms_of([], para)
                if dur_ms <= 0 and heading != slot_cn:
                    m_d = re.search(rf"附加{re.escape(heading)}[，,]?\s*持续\s*(\d+(?:\.\d+)?)\s*秒", text)
                    if m_d:
                        dur_ms = int(round(float(m_d.group(1)) * 1000))
                if dur_ms >= 3000:
                    stat_cn = "暴伤" if "暴击伤害" in m_cap.group(0) else ("攻击%" if "攻击" in m_cap.group(0) else "全队增伤")
                    trig = "execution" if ("谐度破坏" in para or "干涉" in para or ("谐度破坏" in text and heading in text)) else _detect_trigger(para, slot)
                    out.append({
                        "id": f"sk:{slot}:cap:{idx}",
                        "name": f"{slot_cn}·{heading}" if heading != slot_cn else slot_cn,
                        "summary": f"{stat_cn}+{cap_v:g}%（上限）",
                        "source": "skill",
                        "trigger": trig,
                        "trigger_action": "",
                        "scope": "team",
                        "duration_ms": dur_ms,
                        "clear_on_swap": _clear_on_swap(para),
                        "enabled": True,
                    })
                    continue

            if "持续" not in para:
                continue
            buffs = [b for b in bp.inline_buffs(para) if b.is_multiplier and b.value is not None]
            if not buffs:
                continue
            dur_ms = _duration_ms_of(buffs, para)
            if dur_ms < 3000:
                continue
            summary = _summarize_buffs(buffs)
            if not summary:
                continue
            # 若段首是具体招式名（如「普攻·视觉冲击」），按招式名触发；否则按槽位类型触发
            trig = _detect_trigger(para, "ult" if slot == "ult" else ("intro" if slot == "intro" else "skill"))
            trig_action = heading if (slot == "forte" and heading != slot_cn and len(heading) >= 2) else ""
            scope = buffs[0].scope
            if any(b.scope == "team" for b in buffs):
                scope = "team"
            elif any(b.scope == "next" for b in buffs):
                scope = "next"
            out.append({
                "id": f"sk:{slot}:{idx}",
                "name": f"{slot_cn}·{heading}" if heading != slot_cn else slot_cn,
                "summary": summary,
                "source": "skill",
                "trigger": "action" if trig_action else trig,
                "trigger_action": trig_action,
                "scope": scope,
                "duration_ms": dur_ms,
                "clear_on_swap": _clear_on_swap(para),
                "enabled": True,
            })
    return out


def extract_char_buffs(char_cn: str, user_profile: dict | None = None,
                       conn=None) -> list[dict]:
    """提取一个角色在合轴沙盘里可追踪的全部 Buff 模板。"""
    out: list[dict] = []
    seen_sig: set[tuple] = set()

    def _add(item: dict) -> None:
        sig = (item["source"], item["trigger"], item["trigger_action"], item["summary"])
        if sig in seen_sig or not item.get("summary"):
            return
        seen_sig.add(sig)
        out.append(item)

    # 1) 延奏技能（outro）
    o = _outro_by_char().get(char_cn)
    if o is not None:
        gains = [b for b in o.gains if not b.conditional]
        summary = _summarize_buffs(gains)
        if summary:
            dur_ms = _duration_ms_of(gains, o.text) or 14000
            scope = o.scope
            if scope == "self" and any(b.scope != "self" for b in gains):
                scope = next(b.scope for b in gains if b.scope != "self")
            _add({
                "id": f"outro:{o.title}",
                "name": f"延奏·{o.title or '延奏'}",
                "summary": summary,
                "source": "outro",
                "trigger": "outro",
                "trigger_action": "",
                "scope": scope,
                "duration_ms": dur_ms,
                "clear_on_swap": _clear_on_swap(o.text, is_outro_next=(scope == "next")),
                "enabled": True,
            })

    # 2) 大招 / 技能 / 回路持续 Buff
    for item in _skill_para_buffs(char_cn, conn):
        _add(item)

    # 3) 固有技能（带持续时间的触发 Buff）
    for p in PA.for_character(char_cn):
        gains = [b for b in p.gains if not b.conditional]
        dur_ms = _duration_ms_of(gains, p.text)
        summary = _summarize_buffs(gains)
        if not summary or dur_ms <= 0:
            continue
        scope = next((b.scope for b in gains if b.scope != "self"), "self")
        _add({
            "id": f"passive:{p.name}",
            "name": f"固有·{p.name}",
            "summary": summary,
            "source": "passive",
            "trigger": _detect_trigger(p.text, "skill"),
            "trigger_action": "",
            "scope": scope,
            "duration_ms": dur_ms,
            "clear_on_swap": _clear_on_swap(p.text),
            "enabled": True,
        })

    # 4) 共鸣链（按 user.db 已解锁阶数过滤）
    unlocked_chain = int((user_profile or {}).get("chain") or 0)
    if unlocked_chain > 0:
        for c in CH.load(char_cn):
            if c.level > unlocked_chain:
                continue
            gains = [b for b in c.gains if not b.conditional]
            dur_ms = _duration_ms_of(gains, c.text)
            summary = _summarize_buffs(gains)
            if not summary or dur_ms <= 0:
                continue
            scope = next((b.scope for b in gains if b.scope != "self"), "self")
            _add({
                "id": f"chain:{c.level}",
                "name": f"{c.level}链·{c.name}",
                "summary": summary,
                "source": "chain",
                "trigger": _detect_trigger(c.text, "skill"),
                "trigger_action": "",
                "scope": scope,
                "duration_ms": dur_ms,
                "clear_on_swap": _clear_on_swap(c.text),
                "enabled": True,
            })

    # 5) 账号已穿戴武器 & 声骸套装（来自 user.db）
    if user_profile:
        wname = user_profile.get("weapon") or ""
        wref = int(user_profile.get("weapon_refine") or 1)
        if wname:
            w = dao.get_weapon(wname, conn=conn)
            if w and w.effect_text:
                wbuffs = [b for b in bp.weapon_buffs(w, wref)
                          if b.is_multiplier and b.value is not None and not b.conditional]
                dur_ms = _duration_ms_of(wbuffs, w.effect_text)
                summary = _summarize_buffs(wbuffs)
                if summary and dur_ms > 0:
                    scope = next((b.scope for b in wbuffs if b.scope != "self"), "self")
                    _add({
                        "id": f"weapon:{w.name_cn}",
                        "name": f"武器·{w.name_cn}",
                        "summary": summary,
                        "source": "weapon",
                        "trigger": _detect_trigger(w.effect_text, "skill"),
                        "trigger_action": "",
                        "scope": scope,
                        "duration_ms": dur_ms,
                        "clear_on_swap": _clear_on_swap(w.effect_text),
                        "enabled": True,
                    })

        for set_name, count in (user_profile.get("sets") or {}).items():
            for eff in dao.echo_set_effects(set_name, conn=conn):
                if eff.pieces > count:
                    continue
                rendered = dao.render_flat(eff.desc, eff.params)
                sbuffs = [b for b in bp.inline_buffs(rendered)
                          if b.is_multiplier and b.value is not None and not b.conditional]
                dur_ms = _duration_ms_of(sbuffs, rendered)
                summary = _summarize_buffs(sbuffs)
                if not summary or dur_ms <= 0:
                    continue
                scope = next((b.scope for b in sbuffs if b.scope != "self"), "self")
                _add({
                    "id": f"set:{set_name}:{eff.pieces}",
                    "name": f"套装·{set_name}({eff.pieces}件)",
                    "summary": summary,
                    "source": "echo_set",
                    "trigger": _detect_trigger(rendered, "outro" if scope == "next" else "skill"),
                    "trigger_action": "",
                    "scope": scope,
                    "duration_ms": dur_ms,
                    "clear_on_swap": _clear_on_swap(rendered),
                    "enabled": True,
                })

        # 6) 账号已装备主声骸技能的持续 Buff（如无常凶鹭、无归的谬误、海维夏等）
        me_name = user_profile.get("main_echo") or ""
        me_desc = _clean_text(user_profile.get("main_echo_desc") or "")
        if me_name and me_desc and "持续" in me_desc:
            ebuffs = [b for b in bp.inline_buffs(me_desc)
                      if b.is_multiplier and b.value is not None and not b.conditional]
            dur_ms = _duration_ms_of(ebuffs, me_desc)
            summary = _summarize_buffs(ebuffs)
            if summary and dur_ms >= 3000:
                scope = next((b.scope for b in ebuffs if b.scope != "self"), "self")
                trig = "outro" if ("延奏" in me_desc and scope == "next") else "echo"
                _add({
                    "id": f"echo:{me_name}",
                    "name": f"声骸·{me_name}",
                    "summary": summary,
                    "source": "echo",
                    "trigger": trig,
                    "trigger_action": "",
                    "scope": scope,
                    "duration_ms": dur_ms,
                    "clear_on_swap": _clear_on_swap(me_desc),
                    "enabled": True,
                })

    return out
