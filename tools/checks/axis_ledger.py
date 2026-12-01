"""
轴伤害账本 CLI 入口（薄壳）。

核心计算逻辑已沉入 `modules/axis/ledger.py`，供 CLI 与排轴编辑器 `/api/ledger` 共用。

用法：
    python tools/checks/axis_ledger.py data/configs/routines/爱琳莫轮椅轴.json
    python tools/checks/axis_ledger.py <轴.json> --json
    python tools/checks/axis_ledger.py <轴.json> --review
    python tools/checks/axis_ledger.py <轴.json> --resources
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from modules.axis.ledger import (                                      # noqa: E402, F401
    ACTION_MAP,
    INTRO_MAP,
    SLOT_HINT,
    declared_for,
    format_review,
    ledger,
    per100_table,
    review,
    summarize,
)


def print_review(groups: list[dict]) -> None:
    print(format_review(groups))


def main() -> int:
    ap = argparse.ArgumentParser(description="轴伤害账本")
    ap.add_argument("routine", help="剧本 JSON 路径")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--review", action="store_true",
                    help="只打印待确认动作的对照表（Markdown）")
    ap.add_argument("--resources", action="store_true",
                    help="打印每一步的资源余额（只记账，不参与伤害）")
    args = ap.parse_args()

    with open(args.routine, encoding="utf-8") as f:
        raw = json.load(f)

    if args.review:
        print_review(review(raw))
        return 0

    rows = ledger(raw)
    chars = sorted({r["char"] for r in rows})
    per100 = per100_table(chars)
    total = summarize(rows)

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
            atype = str(r.get("action_type") or "-")
            print(f"  {r['script'][:6]}#{r['idx']:<2} {r['char']:<8} {atype:<9} "
                  f"v={str(r['variant']):<6} -> {r['label']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
