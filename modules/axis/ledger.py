"""
轴伤害账本：把一条剧本逐步骤翻成「打了哪个动作、多少倍率、折多少伤害」。

位置说明
--------
原位于 `tools/checks/axis_ledger.py`，现将核心计算逻辑沉入 `modules/axis/ledger.py`，
`tools/checks/axis_ledger.py` 只保留薄 CLI 入口 —— 这样排轴编辑器本地服务（`serve.py`）
和自动化测试可以直接复用同一份账本逻辑，不必反向 import `tools/`。

口径
----
- 裸装（无武器无声骸）、`enemy=None`（不计防御抗性，只看相对）、不含队友延奏
- 跳过 `jump` / `dodge` / `swap` / `echo`
- `opener_script` → `loop_script` 切换时保留在场角色（与 `Director` 一致）
"""

from __future__ import annotations

import difflib

from modules.calc.analysis import damage as D
from modules.calc.core.build import Build
from modules.calc.sources import action_type as AT
from modules.storage import dao
from modules.storage.contracts import SLOT_HINT, SWITCH_TYPES, to_runtime

#: (角色英文名, 动作类型, variant) -> 老剧本兜底动作名（带 `?` 表示待复核）
ACTION_MAP: dict[str, dict[tuple[str, str], list[str]]] = {
    "Aemeath": {
        ("basic", ""): ["普攻·爱弥斯第一段伤害", "普攻·爱弥斯第二段伤害",
                        "普攻·爱弥斯第三段伤害", "普攻·爱弥斯第四段伤害"],
        ("heavy", "heavy"): ["重击·爱弥斯·一段蓄力伤害?"],
        ("skill", "2"): ["合击·突刺·兵装融合伤害?"],
        ("skill", "3"): ["合击·突刺·启明之音伤害?"],
        ("skill", "4"): ["合击·突刺·启明之音伤害?"],
        ("ult", ""): ["星辉破界而来·过载伤害"],
        ("ult", "2"): ["星辉破界而来·终结伤害"],
        ("execution", "forte"): ["光翼共奏·登台伤害?"],
    },
    "Lynae": {
        ("basic", ""): ["普攻第一段伤害", "普攻第二段伤害", "普攻第三段伤害"],
        ("basic", "2"): ["绮彩巡游·普攻第一段伤害", "绮彩巡游·普攻第二段伤害"],
        ("heavy", "heavy"): ["绮彩巡游·地面重击伤害?"],
        ("skill", ""): ["琳奈式创想伤害?"],
        ("ult", ""): ["爆炸喷涂伤害"],
    },
    "Mornye": {
        ("basic", ""): ["普攻第一段伤害", "普攻第二段伤害",
                        "普攻第三段伤害", "普攻第四段伤害"],
        ("basic", "2"): ["普攻·广域观测模式第一段伤害", "普攻·广域观测模式第二段伤害",
                         "普攻·广域观测模式第三段伤害"],
        ("heavy", "heavy"): ["重击伤害?"],
        ("skill", "2"): ["分布式阵列伤害?"],
        ("ult", "2"): ["技能伤害"],
    },
}

#: 老剧本未填 `action` 时的变奏兜底
INTRO_MAP = {
    "Aemeath": "以旋律穿越长空伤害?",
    "Lynae": "来点儿颜色瞧瞧！伤害",
    "Mornye": "技能伤害?",
}

_DECLARED: dict[str, dict[str, tuple[str, ...]]] = {}
_UNIT: dict[tuple, float | None] = {}


def _lookup(character: str, action_type: str, variant, stage: int) -> tuple[str | None, str]:
    """返回 (label, 置信度)。置信度：ok / guess / unmapped。"""
    table = ACTION_MAP.get(character, {})
    key = (action_type, "" if variant in (None, "") else str(variant))
    labels = table.get(key)
    if not labels:
        return None, "unmapped"
    label = labels[min(stage - 1, len(labels) - 1)]
    return label, ("guess" if label.endswith("?") else "ok")


def declared_for(character: str) -> dict[str, tuple[str, ...]]:
    """角色技能描述里的伤害归属声明表（带进程级缓存）。"""
    if character not in _DECLARED:
        _DECLARED[character] = AT.declared_types(character)
    return _DECLARED[character]


def per100_table(characters: list[str]) -> dict[tuple[str, str | None], float]:
    """每个 (角色, 伤害类型) 的「每 100% 倍率」期望伤害参考表。"""
    out: dict[tuple[str, str | None], float] = {}
    for ch in characters:
        build = Build(character=ch)
        if not build.is_available():
            continue
        for dt in (None, "普攻", "重击", "共鸣技能", "共鸣解放", "变奏技能", "声骸技能"):
            r = D.compute(build, motion=100.0, damage_type=dt)
            if r is not None:
                out[(ch, dt)] = r.raw
    return out


def ledger(raw: dict) -> list[dict]:
    """
    把一条运行时剧本翻成逐步骤伤害明细行。

    字段约定：
    - `action_type`: 原始按键类型（basic / heavy / skill / ult / intro / swap / ...），绝不被覆盖
    - `type`:        为兼容旧调用保留，等于 `action_type`
    - `dtype`:       伤害类别（普攻 / 重击 / 共鸣解放 / ...）
    - `types`:       特殊类型列表（效应 / 偏谐）
    - `special_type`: 主特殊类型（原被误塞进 `type` 导致 `review()` 与打印崩溃）
    """
    team_en = {str(k): str(v) for k, v in (raw.get("team_config") or {}).items()}
    to_cn = {}
    for en in set(team_en.values()):
        ch = dao.get_character_by_en(en)
        to_cn[en] = ch.name_cn if ch else en
    start_en = team_en.get(str(raw.get("initial_char_index", 1)), "")

    actions: dict[tuple, object] = {}
    rows: list[dict] = []
    # 与 Director 一致：opener 结束进 loop 时保留在场角色，不重置回 initial_char_index
    cur_en = start_en
    cur = to_cn.get(start_en, start_en)

    for script_key in ("opener_script", "loop_script"):
        script = raw.get(script_key)
        if not isinstance(script, list):
            continue
        run_key, stage = None, 1
        for i, step in enumerate(script):
            if not isinstance(step, dict):
                continue
            t, v = step.get("type"), step.get("variant")
            key = (t, v)
            stage = stage + 1 if (key == run_key and t == "basic") else 1
            run_key = key

            nxt = step.get("next_char")
            in_en = team_en.get(str(nxt), cur_en) if nxt is not None else cur_en
            in_cn = to_cn.get(in_en, in_en)

            row = {
                "script": script_key,
                "idx": i,
                "char": cur,
                "action_type": t,
                "type": t,
                "variant": v,
                "stage": stage,
                "label": None,
                "conf": "unmapped",
                "motion": None,
                "damage": None,
                "dtype": None,
                "types": [],
                "special_type": None,
            }

            if t in ("jump", "dodge"):
                row["conf"] = "skipped"
                row["label"] = "跳跃（不计）" if t == "jump" else "闪避（不计）"
            elif t == "swap":
                row["char"] = in_cn
                row["conf"] = "skipped"
                row["label"] = "裸切（无变奏）"
            elif t == "echo":
                row["conf"] = "skipped"
                row["label"] = "声骸技能（不计）"
            else:
                explicit = (step.get("action") or "").strip()
                if t == "intro":
                    label, conf = (explicit, "ok") if explicit else (INTRO_MAP.get(in_en), "guess")
                    owner_cn = in_cn
                else:
                    label, conf = (explicit, "ok") if explicit else _lookup(cur_en, t, v, stage)
                    owner_cn = cur
                row["char"] = owner_cn
                if label:
                    clean = label.rstrip("?")
                    hint = SLOT_HINT.get(t)
                    ck = (owner_cn, clean, hint)
                    if ck not in actions:
                        found = dao.find_actions(owner_cn, slot=hint, label_like=clean, kind="dmg")
                        if not found:
                            found = dao.find_actions(owner_cn, label_like=clean, kind="dmg")
                        actions[ck] = found[0] if found else None
                    act = actions[ck]
                    row["label"] = label
                    if act is None:
                        row["conf"] = "unmapped"
                        row["label"] = label + "（库里找不到）"
                    else:
                        row["conf"] = "guess" if label.endswith("?") else conf
                        row["slot"] = act.slot
                        decl = declared_for(owner_cn)
                        row["dtype"] = AT.category_of(clean, act.slot, decl)
                        types = AT.types_of(clean, decl)
                        row["types"] = list(types)
                        row["special_type"] = types[0] if types else None
                        row["motion"] = act.effective or 0.0
                        row["hits"] = act.hits or 1
                        if any(AT.is_pixie(x) for x in types):
                            row["conf"] = "pixie"

            if nxt is not None or t in SWITCH_TYPES:
                cur_en, cur = in_en, in_cn
            rows.append(row)
    return rows


def _build_for(char_cn: str, user_profiles: dict[str, dict] | None) -> Build:
    """按裸装或玩家账号同步练度（共鸣链 / 武器 / 声骸套装）构造 `Build`。"""
    if not user_profiles or char_cn not in user_profiles:
        return Build(character=char_cn)
    up = user_profiles[char_cn]
    sets = up.get("sets") or {}
    # 挑件数最多的主套装（若 5 件或 3 件套装）
    main_set = ""
    main_pieces = 0
    for sn, cnt in sets.items():
        if cnt > main_pieces:
            main_set, main_pieces = sn, cnt
    echo_plan = None
    if main_set and main_pieces >= 2:
        try:
            from modules.calc.sources.echo import standard_plan
            echo_plan = standard_plan(main_set)
        except Exception:                        # noqa: BLE001
            echo_plan = None
    return Build(
        character=char_cn,
        weapon=up.get("weapon") or None,
        refine=int(up.get("weapon_refine") or 1),
        chain=int(up.get("chain") or 0),
        echo=echo_plan,
    )


def _unit_damage(r: dict, *, user_profiles: dict[str, dict] | None = None) -> float | None:
    tags = set(r.get("types") or ())
    if r.get("dtype"):
        tags.add(r["dtype"])
    label = (r.get("label") or "").rstrip("?")
    motion = float(r.get("motion") or 0.0)
    hits = int(r.get("hits") or 1)
    mode = "acct" if user_profiles else "bare"
    if mode == "bare":
        key = (mode, r["char"], tuple(sorted(tags)) or None, label or None, motion, hits)
        if key not in _UNIT:
            res = D.compute(Build(character=r["char"]), motion=motion, hits=hits,
                            damage_type=(tags or None), action=label or None)
            _UNIT[key] = res.raw if res is not None else None
        return _UNIT[key]

    build = _build_for(r["char"], user_profiles)
    res = D.compute(build, motion=motion, hits=hits,
                    damage_type=(tags or None), action=label or None)
    return res.raw if res is not None else None


def summarize(rows: list[dict], per100: dict | None = None, *,
              user_profiles: dict[str, dict] | None = None) -> dict:
    """按轴、按角色汇总伤害与倍率。`per100` 保留为可选兼容参数。"""
    del per100
    out: dict = {"scripts": {}, "by_char": {}, "total_damage": 0.0}
    for r in rows:
        if r["motion"] is not None:
            r["damage"] = _unit_damage(r, user_profiles=user_profiles)
        s = out["scripts"].setdefault(r["script"], {"damage": 0.0, "steps": 0, "mapped": 0})
        s["steps"] += 1
        if r["damage"] is not None:
            s["mapped"] += 1
            s["damage"] += r["damage"]
            out["total_damage"] += r["damage"]
        c = out["by_char"].setdefault(r["char"], {"damage": 0.0, "steps": 0, "motion": 0.0})
        c["steps"] += 1
        if r["damage"] is not None:
            c["damage"] += r["damage"]
            c["motion"] += r["motion"]
    return out


def ledger_for_editor(editor_payload: dict, *, use_account: bool = False) -> dict:
    """供排轴编辑器 `/api/ledger` 使用：接收编辑器 JSON，返回汇总与按步明细。"""
    from modules.axis import convert

    routine = convert.from_editor(editor_payload)
    runtime = to_runtime(routine)
    rows = ledger(runtime)
    profiles = dao.load_user_profiles() if use_account else None
    summary = summarize(rows, user_profiles=profiles)
    return {
        "name": routine.name,
        "mode": "account" if use_account else "bare",
        "summary": summary,
        "rows": rows,
        "unmapped": sum(1 for r in rows if r["conf"] in ("guess", "unmapped")),
    }


def review(raw: dict) -> list[dict]:
    """把待复核（guess/unmapped）步骤归并，查出库内同槽位候选。"""
    rows = ledger(raw)
    groups: dict[tuple, dict] = {}
    for r in rows:
        if r["conf"] not in ("guess", "unmapped"):
            continue
        atype = r["action_type"]
        key = (r["char"], atype, str(r["variant"] or ""), r["label"])
        g = groups.setdefault(key, {
            "char": r["char"], "type": atype,
            "variant": r["variant"], "label": r["label"], "where": [],
        })
        g["where"].append(f"{r['script'][:6]}#{r['idx']}")

    out = []
    for g in groups.values():
        hint = SLOT_HINT.get(g["type"], g["type"])
        g["slot"] = hint
        g["cands"] = dao.find_actions(g["char"], slot=hint, kind="dmg")
        clean = (g["label"] or "").rstrip("?")
        g["exact"] = any(c.label == clean for c in g["cands"])
        out.append(g)

    shared: dict[tuple, set] = {}
    for r in rows:
        if r["conf"] in ("guess", "unmapped") and r["label"]:
            shared.setdefault((r["char"], r["label"].rstrip("?")), set()).add(
                str(r["variant"] or ""))
    for g in out:
        g["shared_variants"] = sorted(
            shared.get((g["char"], (g["label"] or "").rstrip("?")), set()))
    return out


_FAMILY_SKIP = ("普攻", "重击", "空中", "闪避", "震谐")


def _family(cands: list, atype: str) -> list:
    if atype == "heavy":
        return [c for c in cands if "重击" in c.label]
    if atype == "skill":
        return [c for c in cands if not any(w in c.label for w in _FAMILY_SKIP)]
    return cands


def _rank(cands: list, label: str) -> list:
    clean = (label or "").rstrip("?")
    return sorted(cands, key=lambda c: -difflib.SequenceMatcher(None, clean, c.label).ratio())


def _fmt_cands(cands: list, limit: int = 4) -> str:
    items = [f"{c.label}（{c.effective:.1f}%×{c.hits}）" for c in cands[:limit]]
    more = f"；…同槽位共 {len(cands)} 条" if len(cands) > limit else ""
    return ("；".join(items) + more) if items else "（该槽位没有伤害条目）"


def format_review(groups: list[dict]) -> str:
    total_steps = sum(len(g["where"]) for g in groups)
    lines = [
        f"# 待确认动作对照表（{total_steps} 步 / {len(groups)} 种）\n",
        "候选按**名字相似度**排序，不是按倍率。倍率只用来判断「这两个是不是同一招」。\n",
        "| 轴#步 | 角色 | 类型·变体 | 账本用的名字 | 库里同槽位候选（倍率×段数） | 判断 | 建议 |",
        "|---|---|---|---|---|---|---|",
    ]
    for g in groups:
        where = "、".join(g["where"])
        kind = f"{g['type']}" + (f"·v{g['variant']}" if g["variant"] else "")
        clean = (g["label"] or "").rstrip("?")
        fam = _family(g["cands"], g["type"])
        ranked = _rank(fam or g["cands"], g["label"])
        if not g["exact"]:
            judge, advice = "✗ 该槽位没有这个名字", "从候选里挑一条，或回去确认这一步到底是什么动作"
        elif len(fam) == 1:
            judge, advice = "✓ 同类只有这一条", f"落 `{clean}`"
        else:
            judge = f"⚠ 同类 {len(fam)} 条（同槽位共 {len(g['cands'])} 条）"
            advice = f"名字对得上就先落 `{clean}`；若有更合理的从候选里挑"
        if len(g["shared_variants"]) > 1:
            vs = "/".join("v" + x if x else "无变体" for x in g["shared_variants"])
            judge += f"；**{vs} 撞同一个动作**"
            advice = "这几步在游戏里不是同一招，**至少要改掉一个**"
        lines.append(
            f"| {where} | {g['char']} | {kind} | {g['label']} | "
            f"{_fmt_cands(ranked)} | {judge} | {advice} |"
        )
    return "\n".join(lines) + "\n"
