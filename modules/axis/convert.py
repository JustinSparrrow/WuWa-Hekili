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
    python -m modules.axis.convert 编辑器导出.json --loop-from 49 -o 运行时.json
    python -m modules.axis.convert 运行时剧本.json --to editor -o 回编辑器.json

`--loop-from` 要显式给（除非整条都循环）：编辑器不知道从哪开始循环，
猜错了整条轴的切分会全错，而运行时不会报错、只是提示顺序不对。
"""

from __future__ import annotations

import argparse
import json
import sys

from modules.storage.contracts import (TYPE_CN, KNOWN_FLAGS, ActionRef, Routine,  # noqa: F401
                               RoutineStep, _aliases_of, _resources_of,
                               from_runtime, infer_next_char, missing_switch_steps,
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
        duration = item.get("duration_ms")
        steps.append(RoutineStep(
            ref=ActionRef(
                character=str(item.get("char") or ""),
                action=str(item.get("action") or ""),
                type=atype,
                # `variant` 是"选哪套动作表"（`"2"` / `"heavy"` / `"forte"`），
                # 不是段号。不转字符串会在写库时崩在 int('heavy') 上。
                variant=str(item.get("variant") or ""),
                motion=float(item.get("motion") or 0.0),
                # 页签必须回读：沙盘按 `slot|动作名` 查实测参数，
                # 丢了就"填了占场也不生效"，而且不报错。
                slot=str(item.get("slot") or ""),
            ),
            desc=str(item.get("label") or item.get("desc") or TYPE_CN.get(atype, atype)),
            custom_icon=str(item.get("custom_icon") or ""),
            duration_ms=int(duration) if duration not in (None, "") else None,
            expected_events=tuple(item.get("expected_events") or ()),
            flags=frozenset(f for f in KNOWN_FLAGS if item.get(f)),
            resources=_resources_of(item.get("resources")),
        ))

    team_index = {name: i for i, name in enumerate(team, start=1) if name}
    # 角色变了却没有切人步 —— 运行时不会报错，只会**停在旧角色上不动**。
    # 在写进运行时之前拦住，比事后查"为什么提示不走了"便宜得多。
    missing = missing_switch_steps(steps, team_index)
    if missing:
        where = "、".join(f"第 {i + 1} 步" for i in missing[:5])
        raise ValueError(
            f"{where} 换了角色但没有切人步。请在编辑器里补一步"
            "「变奏」或「裸切」，否则运行时不会切过去。")

    steps = infer_next_char(steps, team_index)

    return Routine(
        name=str(payload.get("name") or "新轴"),
        team=tuple(team),
        steps=tuple(steps),
        loop_from=int(payload.get("loop_from") or 0),
        initial_char=int(payload.get("initial_char") or 1),
        aliases=_aliases_of(payload.get("aliases")),
        sandbox=dict(payload.get("sandbox") or {}),
    )


def _motion_of(step, motions: dict, names: dict) -> tuple[float, bool]:
    """
    这一步的倍率 **和它到底绑没绑上库里的动作**。

    查库要用**中文名** —— 库里的 `v_action.character` 是 `爱弥斯`，
    而编辑器/剧本里存的是 `Aemeath`。直接拿英文名查会静默返回空，
    表现为"倍率全是 0"，看起来像数据没导进去。

    第二个返回值是"绑没绑上"。黑话时代的轴只存 `action="技能伤害"` 这种
    废话，库里查不到 —— 这时候倍率 0 **不是**"这招没伤害"，而是"不知道是哪招"。
    编辑器要把这两种情况分开显示，否则用户会以为资源/伤害算漏了。
    """
    if step.ref.motion:
        return step.ref.motion, True       # 编辑器拖出来的，一定绑上了
    if not step.ref.action or not step.ref.character:
        return 0.0, False
    if not names:
        try:
            from modules.storage import dao
            names.update({c.name_en: c.name_cn for c in dao.list_characters() if c.name_en})
        except Exception:                     # noqa: BLE001
            pass
    cn = names.get(step.ref.character)
    if not cn:
        return 0.0, False
    if cn not in motions:
        try:
            from modules.storage import dao
            motions[cn] = {a.label: round(a.effective, 2)
                           for a in dao.find_actions(cn, kind="dmg") if a.effective}
        except Exception:                     # noqa: BLE001
            motions[cn] = {}                  # 库读不到不影响导出，只是没有倍率
    if step.ref.action in motions[cn]:
        return motions[cn][step.ref.action], True
    return 0.0, False


def _editor_step(step, motions: dict, names: dict) -> dict:
    motion, bound = _motion_of(step, motions, names)
    return {
        "char": step.ref.character,
        "slot": step.ref.slot,
        "type": step.ref.type,
        "action": step.ref.action,
        "motion": motion,
        "bound": bound,
        "label": step.desc,
        **({"variant": step.ref.variant} if step.ref.variant else {}),
        "custom_icon": step.custom_icon,
        **({"duration_ms": step.duration_ms} if step.duration_ms is not None else {}),
        **({"expected_events": list(step.expected_events)} if step.expected_events else {}),
        **({"resources": {n: v for n, v in step.resources}} if step.resources else {}),
        **{f: True for f in step.flags},
    }


def to_editor(routine: Routine) -> dict:
    """
    Routine → 编辑器能读回来的 JSON（`from_editor` 的逆）。

    **必须逐字段写全**。少写一个，打开老轴再保存就会静默丢掉它：
    丢 `parallel` 会让运行时的第二条时间轴整个关掉、提示变慢；
    丢 `variant` 会让图标退回通用图；丢 `aliases` 会让悬浮窗显示槽位号
    而不是"爱/琳/莫"。这三种都不报错，只是打起来不对劲。
    """
    motions: dict = {}
    names: dict = {}
    return {
        "editor": 1,
        "name": routine.name,
        "loop_from": routine.loop_from,
        "initial_char": routine.initial_char,
        "team_config": {str(i): n for i, n in enumerate(routine.team, start=1) if n},
        "aliases": {str(i): a for i, a in enumerate(routine.aliases, start=1) if a},
        "sandbox": dict(routine.sandbox or {}),
        "steps": [_editor_step(s, motions, names) for s in routine.steps],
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
                aliases=routine.aliases,
                # `sandbox` 必须带上：CLI 加 `--loop-from` 时用它重建 Routine，
                # 漏一个字段就是"改个循环起点，充能效率和自定义资源全没了"。
                sandbox=routine.sandbox)
    base.update(kw)
    return Routine(**base)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m modules.axis.convert",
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
