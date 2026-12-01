"""
轴伤害账本：把一条剧本逐步骤翻成"打了哪个动作、多少倍率、折多少伤害"。

为什么需要它
------------
`calc` 能回答"这套配装打多少"，但回答不了"**这条轴**打多少" —— 中间隔着一层
"剧本第 N 步到底是哪个动作"。这一层不打通，"收益最高的轴"就只能靠手感。

为什么映射要写成显式表
----------------------
剧本里的 `variant` 是**作者选图标时留下的编号**，不是游戏里的段号：
`skill v=2` 到底是「启明之音」还是「兵装融合」，从数据里推不出来。
按顺序自动配（第 2 个图标配第 2 条倍率）在双形态角色上必然错位，
而且错得**看起来很正常** —— 倍率数量级差不多。

所以这里是一张人写的表，每行都能被复核；拿不准的标 `?`，打印时单独列出来。

伤害怎么折
----------
复用 `calc.analysis.damage.compute`，**不另写公式**：

    per100 = compute(build, motion=100, damage_type=伤害类型).total

`per100` 是"这个角色每 100% 倍率打多少"。于是某一步的伤害 = per100 × 倍率/100。
这样面板/暴击/增伤/加深只算一次，逐动作乘倍率即可。

口径（故意选的，不是漏了）
--------------------------
- **裸装**（无武器无声骸）：三个角色一视同仁，比较的是"动作选择"而不是"谁配装好"
- **敌人=None**：防御/抗性记 1.0，只看相对差异（和 `compare` 同一个约定）
- **不算队友延奏加成**：那是组队维度，先固定为 0，免得把"谁拐谁"混进"轴排得好不好"
- **不算声骸技能**：声骸是玩家装备，不属于角色动作
- **不算延奏伤害**：库里没有 outro 槽的倍率（只有 17 个角色延奏带伤害）

用法
----
    python tools/checks/axis_ledger.py hekili/configs/routines/爱琳莫轮椅轴.json
    python tools/checks/axis_ledger.py <轴.json> --json
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from modules.calc.analysis import damage as D
from modules.calc.sources import action_type as AT                       # noqa: E402
from modules.calc.core.build import Build                            # noqa: E402
from modules.storage import dao                                      # noqa: E402

#: (角色, 动作类型, variant) -> 该组动作的 label，按段序排列。
#:
#: 只在**这一步确实会用到**的组合上填；没填的组合打印成「未映射」而不是猜。
#: `?` 结尾表示"我按图标顺序判断的，没把握，请核"。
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

#: 动作类型 -> 库里应该在哪个槽位。查的时候带上，避免同名标签串槽
#: （莫宁的变奏和大招都叫「技能伤害」，不带槽位会取错）。
SLOT_HINT = {
    "basic": "basic", "heavy": "basic", "skill": "skill",
    "ult": "ult", "execution": "forte", "intro": "intro",
}

#: 切人那一步的伤害是**接替者**的变奏技能（延奏由切出的人放，库里没有 outro 倍率）。
INTRO_MAP = {
    "Aemeath": "以旋律穿越长空伤害?",
    "Lynae": "来点儿颜色瞧瞧！伤害",
    "Mornye": "技能伤害?",
}


def _lookup(character: str, action_type: str, variant, stage: int) -> tuple[str | None, str]:
    """返回 (label, 置信度)。置信度：ok / guess / unmapped。"""
    table = ACTION_MAP.get(character, {})
    key = (action_type, "" if variant in (None, "") else str(variant))
    labels = table.get(key)
    if not labels:
        return None, "unmapped"
    label = labels[min(stage - 1, len(labels) - 1)]
    return label, ("guess" if label.endswith("?") else "ok")


_DECLARED: dict[str, dict[str, str]] = {}


def declared_for(character: str) -> dict[str, str]:
    """
    这个角色"某一招算什么伤害类型"的**声明表**（来自技能描述）。

    为什么要查它：名字只说明按了哪个键。卡提希娅的共鸣技能写着"视为普攻伤害"，
    爱弥斯的重击写着"该技能伤害为共鸣解放伤害"——按名字判全错，而且看不出来。
    """
    if character not in _DECLARED:
        _DECLARED[character] = AT.declared_types(character)
    return _DECLARED[character]




def per100_table(characters: list[str]) -> dict[tuple[str, str | None], float]:
    """
    每个 (角色, 伤害类型) 一条"每 100% 倍率打多少"的系数。

    同角色同类型算一次就够 —— 倍率是线性的，逐动作乘上去即可。
    """
    out: dict[tuple[str, str | None], float] = {}
    for ch in characters:
        build = Build(character=ch)
        if not build.is_available():
            continue
        for dt in (None, "普攻", "重击", "共鸣技能", "共鸣解放", "变奏技能", "声骸技能"):
            r = D.compute(build, motion=100.0, damage_type=dt)
            if r is not None:
                # 用未取整的 raw：这一步的系数会被倍率放大几十上百倍，
                # 拿显示值（1 位小数）去乘，12000% 的招式能差 6 点。
                out[(ch, dt)] = r.raw
    return out


def ledger(raw: dict) -> list[dict]:
    """
    把一条轴翻成明细行。返回的每行都能拿去核对。

    动作名来源有两条，**显式优先**：
      1. 步骤里写了 `action`（剧本 `a2[夏弥尔之星第一段伤害]` / 编辑器导出）→ conf=ok
      2. 没写 → 查 `ACTION_MAP`，回来带 `?` 的是 guess（当前 90 步里 27 步这样）

    剧本里的 `team_config` 用**英文名**（和 assets 目录一致），而 `dao` / `Build`
    认的是**中文名**。这层转换必须在一处做完 —— 混着传的症状是"库里找不到"，
    看着像数据缺失，其实是名字对不上。
    """
    team_en = {str(k): str(v) for k, v in (raw.get("team_config") or {}).items()}
    to_cn = {}
    for en in set(team_en.values()):
        ch = dao.get_character_by_en(en)
        to_cn[en] = ch.name_cn if ch else en
    start_en = team_en.get(str(raw.get("initial_char_index", 1)), "")

    actions = {}
    rows: list[dict] = []
    for script_key in ("opener_script", "loop_script"):
        script = raw.get(script_key)
        if not isinstance(script, list):
            continue
        cur_en = start_en
        cur = to_cn.get(start_en, start_en)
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

            row = {"script": script_key, "idx": i, "char": cur, "type": t,
                   "variant": v, "stage": stage, "label": None, "conf": "unmapped",
                   "motion": None, "damage": None}

            if t == "jump":
                row["conf"] = "skipped"          # 跳跃没伤害
            elif t == "echo":
                row["conf"] = "skipped"          # 声骸技能看玩家装备，不属角色动作
                row["label"] = "声骸技能（不计）"
            else:
                if t == "intro":
                    # 切人这一步打的是接替者的变奏，角色归属也要跟着换
                    explicit = (step.get("action") or "").strip()
                    if explicit:
                        label, conf = explicit, "ok"
                    else:
                        label, conf = INTRO_MAP.get(in_en), "guess"
                    owner_cn = in_cn
                else:
                    # 剧本里写了 [动作名] 就直接用，不再靠映射表猜；
                    # 没写的（现在 27 步）还是走 _lookup，出来带 `?` 标 guess
                    explicit = (step.get("action") or "").strip()
                    if explicit:
                        label, conf = explicit, "ok"
                    else:
                        label, conf = _lookup(cur_en, t, v, stage)
                    owner_cn = cur
                row["char"] = owner_cn
                if label:
                    clean = label.rstrip("?")
                    hint = SLOT_HINT.get(t)
                    ck = (owner_cn, clean, hint)
                    if ck not in actions:
                        found = dao.find_actions(owner_cn, slot=hint,
                                                 label_like=clean, kind="dmg")
                        if not found:
                            # 双形态角色的动作会挂到"另一个形态"的槽里：
                            # 爱弥斯的机甲普攻/重击/空中全在 skill 槽（共赴长航）下，
                            # 但这一步的 type 是 basic/heavy。按槽查不到就放开再查一次。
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
                        row["type"] = types[0] if types else None
                        row["motion"] = act.effective or 0.0
                        row["hits"] = act.hits or 1
                        if any(AT.is_pixie(x) for x in types):
                            # 偏谐走另一条公式（敌人系数为基值，不吃增伤/双暴），
                            # 由 compute 内部路由。这里只标出来，方便汇总时分开看。
                            row["conf"] = "pixie"

            if nxt is not None:
                cur_en, cur = in_en, in_cn
            rows.append(row)
    return rows


_UNIT: dict[tuple, float | None] = {}


def _unit_damage(r: dict) -> float | None:
    """
    这一步"每 100% 倍率"的伤害。

    **按动作名算，不是按伤害类型算。** 有些加成点名到招式
    （「重击·爱弥斯造成的伤害加深 200%」），而这一招的声明类型是共鸣解放 ——
    只按类型查表，那条加成就永远命中不了，两步重击各少算 3 倍。
    """
    from modules.calc.analysis import damage as D
    from modules.calc.core.build import Build

    tags = set(r.get("types") or ())
    if r.get("dtype"):
        tags.add(r["dtype"])
    label = (r.get("label") or "").rstrip("?")
    # 「额外倍率」是 `motion + 额外×段数`，**不是线性的**，
    # 所以不能像以前那样"算每 100% 再乘倍率" —— 必须拿真实倍率和段数算。
    motion = float(r.get("motion") or 0.0)
    hits = int(r.get("hits") or 1)
    key = (r["char"], tuple(sorted(tags)) or None, label or None, motion, hits)
    if key not in _UNIT:
        res = D.compute(Build(character=r["char"]), motion=motion, hits=hits,
                        damage_type=(tags or None), action=label or None)
        _UNIT[key] = res.raw if res is not None else None
    return _UNIT[key]


def summarize(rows: list[dict], per100: dict | None = None) -> dict:
    """
    按轴、按角色汇总。

    `per100` 保留成可选参数只是为了兼容老调用 —— 现在逐行按动作名重算，
    因为同一种伤害类型下，不同招式的加成可能不同（点名到招式的那些）。
    """
    out: dict = {"scripts": {}, "by_char": {}}
    for r in rows:
        if r["motion"] is not None:
            r["damage"] = _unit_damage(r)
        s = out["scripts"].setdefault(r["script"], {"damage": 0.0, "steps": 0, "mapped": 0})
        s["steps"] += 1
        if r["damage"] is not None:
            s["mapped"] += 1
            s["damage"] += r["damage"]
        c = out["by_char"].setdefault(r["char"], {"damage": 0.0, "steps": 0, "motion": 0.0})
        c["steps"] += 1
        if r["damage"] is not None:
            c["damage"] += r["damage"]
            c["motion"] += r["motion"]
    return out


def review(raw: dict) -> list[dict]:
    """
    把"猜出来的"步骤按 (角色, type, variant, 名字) 归并，再去库里找同槽位候选。

    为什么归并：27 步其实只有十来种，逐条看等于把同一个判断重复六遍。
    """
    rows = ledger(raw)
    groups: dict[tuple, dict] = {}
    for r in rows:
        if r["conf"] not in ("guess", "unmapped"):
            continue
        key = (r["char"], r["type"], str(r["variant"] or ""), r["label"])
        g = groups.setdefault(key, {"char": r["char"], "type": r["type"],
                                    "variant": r["variant"], "label": r["label"],
                                    "where": []})
        g["where"].append(f"{r['script'][:6]}#{r['idx']}")

    out = []
    for g in groups.values():
        hint = SLOT_HINT.get(g["type"], g["type"])
        g["slot"] = hint
        g["cands"] = dao.find_actions(g["char"], slot=hint, kind="dmg")
        clean = (g["label"] or "").rstrip("?")
        g["exact"] = any(c.label == clean for c in g["cands"])
        out.append(g)

    # 同一个名字被两个变体指到 —— 双形态角色最容易出这种错
    shared: dict[tuple, set] = {}
    for r in rows:
        if r["conf"] in ("guess", "unmapped") and r["label"]:
            shared.setdefault((r["char"], r["label"].rstrip("?")), set()).add(
                str(r["variant"] or ""))
    for g in out:
        g["shared_variants"] = sorted(
            shared.get((g["char"], (g["label"] or "").rstrip("?")), set()))
    return out


#: 同一个槽位里混着别的动作族（basic 槽里既有普攻也有重击/空中/闪避），
#: 判"有没有选错"时只看同族，不然 18 条候选全是噪音。
_FAMILY_SKIP = ("普攻", "重击", "空中", "闪避", "震谐")


def _family(cands: list, atype: str) -> list:
    if atype == "heavy":
        return [c for c in cands if "重击" in c.label]
    if atype == "skill":
        return [c for c in cands if not any(w in c.label for w in _FAMILY_SKIP)]
    return cands


def _rank(cands: list, label: str) -> list:
    """按名字相似度排，让人一眼看到最可能的那条（同槽位动辄十几条）。"""
    import difflib
    clean = (label or "").rstrip("?")
    return sorted(cands, key=lambda c: -difflib.SequenceMatcher(None, clean, c.label).ratio())


def _fmt_cands(cands: list, limit: int = 4) -> str:
    items = [f"{c.label}（{c.effective:.1f}%×{c.hits}）" for c in cands[:limit]]
    more = f"；…同槽位共 {len(cands)} 条" if len(cands) > limit else ""
    return ("；".join(items) + more) if items else "（该槽位没有伤害条目）"


def print_review(groups: list[dict]) -> None:
    total_steps = sum(len(g["where"]) for g in groups)
    print(f"# 待确认动作对照表（{total_steps} 步 / {len(groups)} 种）\n")
    print("候选按**名字相似度**排序，不是按倍率。倍率只用来判断「这两个是不是同一招」。\n")
    print("| 轴#步 | 角色 | 类型·变体 | 账本用的名字 | 库里同槽位候选（倍率×段数） | 判断 | 建议 |")
    print("|---|---|---|---|---|---|---|")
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
        print(f"| {where} | {g['char']} | {kind} | {g['label']} | "
              f"{_fmt_cands(ranked)} | {judge} | {advice} |")
    print()


def main() -> int:
    ap = argparse.ArgumentParser(description="轴伤害账本")
    ap.add_argument("routine", help="剧本 JSON 路径")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--review", action="store_true",
                    help="只打印待确认动作的对照表（Markdown，拿去人工过一遍）")
    ap.add_argument("--resources", action="store_true",
                    help="打印每一步的资源余额（只记账，**不参与伤害**）")
    args = ap.parse_args()

    with open(args.routine, encoding="utf-8") as f:
        raw = json.load(f)

    if args.review:
        print_review(review(raw))
        return 0

    rows = ledger(raw)
    chars = sorted({r["char"] for r in rows})
    per100 = per100_table(chars)
    total = summarize(rows, per100)

    if args.json:
        print(json.dumps({"rows": rows, "summary": total,
                          "per100": {f"{k[0]}|{k[1]}": v for k, v in per100.items()}},
                         ensure_ascii=False, indent=2))
        return 0

    if args.resources:
        from modules.calc.core import resources as RES
        steps = [(r["char"], (r["label"] or "").rstrip("?")) for r in rows]
        sim = RES.simulate(steps)
        print(f"轴：{os.path.basename(args.routine)}   资源余额流（不参与伤害）\n")
        print(RES.report(sim))
        warns = [w for r in sim for w in r.warnings]
        print(f"\n警告 {len(warns)} 条")
        return 0

    print(f"轴：{os.path.basename(args.routine)}   角色：{', '.join(chars)}\n")
    print("每 100% 倍率的伤害（裸装、不计防御抗性、不含队友加成）")
    for (ch, dt), v in sorted(per100.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        print(f"  {ch:<8} {str(dt or '无类型'):<6} {v:8.1f}")

    for script in ("opener_script", "loop_script"):
        block = [r for r in rows if r["script"] == script]
        if not block:
            continue
        print(f"\n{'=' * 66}\n{script}（{len(block)} 步）")
        print(f"{'#':>2} {'角色':<8} {'动作':<26} {'倍率':>7} {'伤害':>9}  备注")
        for r in block:
            note = {"guess": "?", "unmapped": "未映射"}.get(r["conf"], "")
            label = (r["label"] or "-")[:24]
            mo = f"{r['motion']:.1f}" if r["motion"] is not None else "-"
            dmg = f"{r['damage']:.0f}" if r["damage"] is not None else "-"
            print(f"{r['idx']:>2} {r['char']:<8} {label:<26} {mo:>7} {dmg:>9}  {note}")

    print(f"\n{'=' * 66}\n汇总")
    for script, s in total["scripts"].items():
        print(f"  {script:<14} {s['mapped']:>2}/{s['steps']:>2} 步可算   {s['damage']:>10.0f}")
    print("  按角色：")
    for ch, c in sorted(total["by_char"].items(), key=lambda kv: -kv[1]["damage"]):
        print(f"    {ch:<8} {c['steps']:>2} 步  倍率合计 {c['motion']:>7.1f}%   {c['damage']:>10.0f}")

    guesses = [r for r in rows if r["conf"] in ("guess", "unmapped")]
    if guesses:
        print(f"\n有 {len(guesses)} 步是我判断的或没对上（表里的 `?` / 未映射），要核：")
        for r in guesses[:12]:
            print(f"  {r['script'][:6]}#{r['idx']:<2} {r['char']:<8} {r['type']:<9} "
                  f"v={str(r['variant']):<6} -> {r['label']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
