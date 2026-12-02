"""
全角色「协奏能量 / 共鸣能量」触发型回复特效提取器（武器 / 固有技能 / 已解锁共鸣链）。

背景
----
`action_hit_resource` 和 `skill_param` 只记录技能本身的命中协奏与面板固定协奏，
但实战中大量关键协奏/回能来自：
1. **已装备武器特效**（按 `user.db` 实际精炼等级 R1~R5 渲染，如异响空灵/奇幻变奏/行进序曲/星序协响/宙算仪轨/核熔星盘等）；
2. **固有技能（passive）**（如莫宁《蓝图》变奏+20协奏 & 广域普攻第3段+20协奏、仇远《且从容》+30协奏、折枝《点睛》延奏给下一人+15回能、莉莉《织梦的芬芳》变奏+10/重击+15协奏等）；
3. **已解锁共鸣链（chain <= 已同步链数）**（如散华4链大招+10回能、维里奈2链E+10协奏、守岸人3链大招+20协奏、莫宁3链E+25协奏等）。

每条特效统一结构化为：
```json
{
  "id": "passive:蓝图:1",
  "source": "passive" | "weapon" | "chain",
  "name": "固有·蓝图",
  "trigger_type": "action" | "intro" | "outro" | "ult" | "skill" | "heavy" | "basic" | "echo",
  "trigger_match": "普攻·广域观测模式第三段" | "",
  "resource": "concerto" | "energy",
  "amount": 20.0,
  "target": "self" | "next",
  "cooldown_ms": 20000,
  "summary": "施放普攻·广域观测模式第3段时，回复自身20点协奏能量（CD 20s）"
}
```
"""

from __future__ import annotations

import re

from modules.calc.sources import chain as CH
from modules.calc.sources import passive as PA
from modules.storage import dao

_NUM_TO_CN = {"1": "一", "2": "二", "3": "三", "4": "四", "5": "五", "6": "六", "7": "七"}

_GAIN_RE = re.compile(
    r"(?:额外)?(?:回复|获得|恢复)(?:自身|下一位登场角色|下一个登场角色)?\s*"
    r"(\d+(?:\.\d+)?)\s*点?\s*(协奏能量|协奏|共鸣能量)"
)

_CD_RE = re.compile(r"每\s*(\d+(?:\.\d+)?)\s*秒(?:可)?(?:触发|生效)\s*1\s*次")

# 带「每击败」「非战斗状态」「每消耗1点」的无法仅靠单步静态确定，跳过避免虚高
_SKIP_CLAUSE_RE = re.compile(r"每击败|非战斗状态|每消耗|每秒|持续期间|进入战斗状态|击败目标")

_TYPE_KEYWORDS = (
    ("outro", ("施放延奏", "使用延奏", "延奏技能后", "延奏技能时")),
    ("intro", ("施放变奏", "使用变奏", "变奏技能")),
    ("ult", ("施放共鸣解放", "使用共鸣解放", "共鸣解放")),
    ("echo", ("使用声骸技能", "施放声骸技能")),
    ("heavy", ("施放重击", "使用重击", "重击命中", "重击·")),
    ("skill", ("施放共鸣技能", "使用共鸣技能", "共鸣技能")),
    ("basic", ("普攻命中", "施放普攻", "常态攻击")),
)


def _normalize_seg(text: str) -> str:
    """把 `第3段` 统一转成 `第三段`（与 `combat.db` 中文招式名对齐）。"""
    return re.sub(
        r"第([1-7])段",
        lambda m: f"第{_NUM_TO_CN[m.group(1)]}段",
        text,
    )


def _extract_named_actions(prefix: str) -> list[str]:
    """
    从触发前缀子句中提取具体招式名列表（如 `普攻·广域观测模式第3段`、`共鸣技能·分布式阵列`）。
    若只是泛指「施放共鸣技能」「施放共鸣解放」则返回空列表，交由 `trigger_type` 匹配。
    """
    # 去掉前缀里的「施放」「使用」「的」
    out: list[str] = []
    # 1) 形如 `普攻·XXX第N段` / `重击·XXX` / `共鸣技能·XXX` / `变奏技能·XXX` / `共鸣解放·XXX`
    for m in re.finditer(
        r"(?:普攻|重击|空中攻击|闪避反击|共鸣技能|共鸣解放|变奏技能|共鸣回路)[·・]([\u4e00-\u9fa5·・0-9]+?)(?:时|后|命中|和|、|，|或|$)",
        prefix,
    ):
        nm = _normalize_seg(m.group(1).strip("·・ "))
        if len(nm) >= 2 and nm not in out:
            out.append(nm)
    if out:
        return out

    # 2) 无间隔点的具体招式名（如「答剑·忠烈死节在命中」「共鸣回路攻防转换命中」）
    for m in re.finditer(
        r"([\u4e00-\u9fa5]{2,6}[·・][\u4e00-\u9fa5]{2,8}?)(?:在|命中|时|后|，|、|或|$)",
        prefix,
    ):
        nm = _normalize_seg(m.group(1).strip("·・ ").rstrip("在"))
        if nm and nm not in out:
            out.append(nm)
    return out


def _detect_trigger_type(prefix: str) -> str:
    for tkey, words in _TYPE_KEYWORDS:
        if any(w in prefix for w in words):
            return tkey
    return ""


def _parse_text_triggers(text: str, *, source: str, name: str, id_prefix: str) -> list[dict]:
    """从一段中文技能/武器/固有/共鸣链文本中解析所有带 CD 的协奏/回能触发规则。"""
    if not text or ("协奏" not in text and "共鸣能量" not in text):
        return []
    # 截掉 wiki 固有页签后半段附带的「技能等级 Lv 1 ...」污染文本
    cut = re.search(r"技能等级\s+Lv\s*1", text)
    if cut:
        text = text[:cut.start()]

    out: list[dict] = []
    seen: set[tuple] = set()
    seq = 0

    for raw_sent in re.split(r"[。\n]", text):
        sent = raw_sent.strip()
        if not sent or _SKIP_CLAUSE_RE.search(sent):
            continue
        m_cd = _CD_RE.search(sent)
        cd_ms = int(round(float(m_cd.group(1)) * 1000)) if m_cd else 0

        matches = list(_GAIN_RE.finditer(sent))
        if not matches:
            continue

        # 触发条件位于第一个回复表达之前
        prefix = sent[:matches[0].start()]
        trig_type = _detect_trigger_type(prefix)
        named_acts = _extract_named_actions(prefix)

        # 如果变奏技能只点名了角色唯一的变奏名（如「变奏技能·归敛」），按 intro 类型匹配更稳妥
        if trig_type == "intro":
            named_acts = []
        elif trig_type == "outro":
            named_acts = []
        elif trig_type == "ult" and len(named_acts) == 1:
            # 单大招角色直接走 ult 类型，避免库里大招 label 是「技能伤害」对不上名字
            named_acts = []

        if not trig_type and not named_acts:
            continue

        target = "next" if ("下一位登场角色" in sent or "下一个登场角色" in sent) else "self"

        for m in matches:
            amt = float(m.group(1))
            res_kind = "concerto" if "协奏" in m.group(2) else "energy"
            if amt <= 0:
                continue

            if named_acts:
                for act_match in named_acts:
                    sig = (source, name, "action", act_match, res_kind, amt, target)
                    if sig in seen:
                        continue
                    seen.add(sig)
                    seq += 1
                    cd_txt = f"（CD {cd_ms // 1000}s）" if cd_ms else ""
                    res_cn = "协奏" if res_kind == "concerto" else "能量"
                    out.append({
                        "id": f"{id_prefix}:{seq}",
                        "source": source,
                        "name": name,
                        "trigger_type": "action",
                        "trigger_match": act_match,
                        "resource": res_kind,
                        "amount": amt,
                        "target": target,
                        "cooldown_ms": cd_ms,
                        "summary": f"{act_match} → {res_cn}+{amt:g}{cd_txt}",
                    })
            else:
                sig = (source, name, trig_type, "", res_kind, amt, target)
                if sig in seen:
                    continue
                seen.add(sig)
                seq += 1
                cd_txt = f"（CD {cd_ms // 1000}s）" if cd_ms else ""
                res_cn = "协奏" if res_kind == "concerto" else "能量"
                trig_cn = {
                    "intro": "变奏", "outro": "延奏", "ult": "共鸣解放",
                    "skill": "共鸣技能", "heavy": "重击", "basic": "普攻", "echo": "声骸",
                }.get(trig_type, trig_type)
                out.append({
                    "id": f"{id_prefix}:{seq}",
                    "source": source,
                    "name": name,
                    "trigger_type": trig_type,
                    "trigger_match": "",
                    "resource": res_kind,
                    "amount": amt,
                    "target": target,
                    "cooldown_ms": cd_ms,
                    "summary": f"施放{trig_cn} → {res_cn}+{amt:g}{cd_txt}",
                })

    return out


def extract_char_energy_triggers(
    char_cn: str,
    user_profile: dict | None = None,
    conn=None,
) -> list[dict]:
    """提取角色的全部协奏/回能触发特效（固有技能 + 已解锁共鸣链 + 已装备武器）。"""
    out: list[dict] = []

    # 1) 固有技能（全员常驻解锁）
    for p in PA.for_character(char_cn):
        out.extend(_parse_text_triggers(
            p.text,
            source="passive",
            name=f"固有·{p.name}",
            id_prefix=f"passive:{p.name}",
        ))

    # 2) 已解锁共鸣链（按 user.db 实际链数过滤）
    unlocked_chain = int((user_profile or {}).get("chain") or 0)
    if unlocked_chain > 0:
        for ch in CH.load(char_cn):
            if ch.level > unlocked_chain:
                continue
            out.extend(_parse_text_triggers(
                ch.text,
                source="chain",
                name=f"{ch.level}链·{ch.name}",
                id_prefix=f"chain:{ch.level}",
            ))

    # 3) 已装备武器特效（按 user.db 实际精炼等级 R1~R5 渲染）
    if user_profile and user_profile.get("weapon"):
        w = dao.get_weapon(user_profile["weapon"], conn=conn)
        if w is not None:
            ref = int(user_profile.get("weapon_refine") or 1)
            eff_txt = dao.weapon_effect(w, ref)
            out.extend(_parse_text_triggers(
                eff_txt,
                source="weapon",
                name=f"武器·{w.name_cn}(R{ref})",
                id_prefix=f"weapon:{w.name_cn}",
            ))

    return out
