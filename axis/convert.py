"""
编辑器格式 ⇄ 契约。

运行时那侧的转换在 `storage/contracts.py`（纯数据形状，`hekili` 也能直接用，
不必 import axis）。这里**重新导出** `to_runtime` / `from_runtime`，
只是让调用方不必关心它放在哪一层。

为什么需要转换器
----------------
同一套轴，三个模块要三种形状：

```
编辑器导出  {char, type, action, motion, label}          平铺，无切人信息
运行时需要  {type, desc, custom_icon, next_char} × 两段   无倍率，有图标
```

以前靠人手抄。抄的时候会丢字段、会忘了改 `next_char`，而且**不报错**。

命令行
------
    python -m axis.convert 编辑器导出.json --loop-from 49 -o 运行时.json
    python -m axis.convert 运行时剧本.json --to editor -o 回编辑器.json

`--loop-from` 要显式给（除非整条都循环）：编辑器不知道从哪开始循环，
猜错了整条轴的切分会全错，而运行时不会报错、只是提示顺序不对。
"""

from __future__ import annotations

import argparse
import json
import sys

from storage.contracts import (TYPE_CN, ActionRef, Routine, RoutineStep,  # noqa: F401
                               _aliases_of, from_runtime, infer_next_char,
                               to_runtime)  # noqa: F401


def from_editor(payload: dict) -> Routine:
    """
    编辑器导出的 JSON → Routine。

    编辑器只有平铺的 steps，没有"从哪循环"。`loop_from` 默认 0
    （整条都当循环）—— 调用方要么显式传，要么事后用 `--loop-from` 指定。
    """
    raw_team = payload.get("team_config") or {}
    team = ["", "", ""]
    for key, name in raw_team.items():
        try:
            idx = int(key) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= idx < 3:
            team[idx] = str(name)

    steps: list[RoutineStep] = []
    for item in payload.get("steps") or []:
        atype = item.get("type") or "basic"
        steps.append(RoutineStep(
            ref=ActionRef(
                character=str(item.get("char") or ""),
                action=str(item.get("action") or ""),
                type=atype,
                motion=float(item.get("motion") or 0.0),
            ),
            desc=str(item.get("label") or item.get("desc") or TYPE_CN.get(atype, atype)),
            custom_icon=str(item.get("custom_icon") or ""),
        ))

    team_index = {name: i for i, name in enumerate(team, start=1) if name}
    steps = infer_next_char(steps, team_index)

    return Routine(
        name=str(payload.get("name") or "新轴"),
        team=tuple(team),
        steps=tuple(steps),
        loop_from=int(payload.get("loop_from") or 0),
        initial_char=int(payload.get("initial_char") or 1),
        aliases=_aliases_of(payload.get("aliases")),
    )


def to_editor(routine: Routine) -> dict:
    """Routine → 编辑器能读回来的 JSON（`from_editor` 的逆）。"""
    return {
        "editor": 1,
        "name": routine.name,
        "loop_from": routine.loop_from,
        "initial_char": routine.initial_char,
        "team_config": {str(i): n for i, n in enumerate(routine.team, start=1) if n},
        "steps": [
            {
                "char": s.ref.character,
                "type": s.ref.type,
                "action": s.ref.action,
                "motion": s.ref.motion,
                "label": s.desc,
                **({"custom_icon": s.custom_icon} if s.custom_icon else {}),
            }
            for s in routine.steps
        ],
    }


def detect(payload: dict) -> str:
    """看出来的是哪种格式。`opener_script` 是运行时的标志，`steps` 是编辑器的。"""
    if "opener_script" in payload or "loop_script" in payload:
        return "runtime"
    if "steps" in payload:
        return "editor"
    raise ValueError("认不出这个格式：既没有 opener_script，也没有 steps")


def load(path: str) -> Routine:
    with open(path, encoding="utf-8") as f:
        payload = json.load(f)
    kind = detect(payload)
    return from_runtime(payload) if kind == "runtime" else from_editor(payload)


def _with(routine: Routine, **kw) -> Routine:
    """改几个字段、其余照抄。`Routine` 是 frozen 的，不能就地改。"""
    base = dict(name=routine.name, team=routine.team, steps=routine.steps,
                loop_from=routine.loop_from, initial_char=routine.initial_char,
                aliases=routine.aliases)
    base.update(kw)
    return Routine(**base)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m axis.convert",
        description="轴格式转换：编辑器 ⇄ 契约 ⇄ 运行时")
    ap.add_argument("input", help="输入 JSON（编辑器导出或运行时剧本，自动识别）")
    ap.add_argument("-o", "--out", help="输出路径，默认打印到 stdout")
    ap.add_argument("--to", choices=("runtime", "editor"), default="runtime",
                    help="输出成哪种格式（默认运行时）")
    ap.add_argument("--loop-from", type=int, default=None,
                    help="从第几步开始循环（0 起）。不传就用输入里的值；"
                         "编辑器导出没有这个值、默认 0（整条都循环）")
    ap.add_argument("--name", default=None, help="覆盖轴名")
    args = ap.parse_args(argv)

    try:
        routine = load(args.input)
    except (OSError, ValueError, json.JSONDecodeError) as e:
        print(f"读不了 {args.input}：{e}", file=sys.stderr)
        return 1

    if args.loop_from is not None:
        try:
            routine = _with(routine, loop_from=args.loop_from)
        except ValueError as e:
            print(f"--loop-from 不合法：{e}", file=sys.stderr)
            return 1
    if args.name:
        routine = _with(routine, name=args.name)

    payload = to_runtime(routine) if args.to == "runtime" else to_editor(routine)
    text = json.dumps(payload, ensure_ascii=False, indent=2)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print(f"已写出 {args.out}（{len(routine.steps)} 步，"
              f"opener {len(routine.opener)} / loop {len(routine.loop)}）")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
