"""
轴格式转换：编辑器 / 契约 / 运行时，三边互转。

为什么需要它
------------
同一套轴，三个模块要三种形状：

```
编辑器导出  {char, type, action, motion, label}          平铺，无切人信息
运行时需要  {type, desc, custom_icon, next_char} × 两段   无倍率，有图标
```

以前靠人手抄。抄的时候会丢字段、会忘了改 `next_char`，而且**不报错**。

现在三边都走 `storage.contracts.Routine`：转换只做"形状"的事，
不猜业务（倍率怎么算、图标怎么选都有明确规则）。

图标从哪来
----------
`contracts.ICON_PREFIX`，不是 `hekili/config.json` ——
让 axis 去读 hekili 的配置就违反了"模块不互引"。两份表有一致性测试盯着。
"""

from __future__ import annotations

from storage.contracts import ActionRef, Routine, RoutineStep, infer_next_char

#: 类型的默认中文名，转换时给 `desc` 兜底。人写的 desc 不会被覆盖。
TYPE_CN = {
    "basic": "普攻",
    "heavy": "重击",
    "skill": "共鸣技能",
    "ult": "共鸣解放",
    "echo": "声骸技能",
    "jump": "跳跃",
    "dodge": "闪避",
    "execution": "处决",
    "intro": "变奏",
}


def _aliases_of(raw) -> tuple[str, ...]:
    """
    简称统一成"按槽位 1..3 排的元组"。

    运行时剧本里是 `{"1": "爱", "2": "琳", "3": "莫"}`（dict），
    编辑器里可能给列表。**当成 list 直接 `tuple()` 会得到 `("1","2","3")`**——
    静默错，界面上显示的会是槽位号（"1"）而不是简称（"爱"）。
    """
    if isinstance(raw, dict):
        out = ["", "", ""]
        for key, value in raw.items():
            try:
                idx = int(key) - 1
            except (TypeError, ValueError):
                continue
            if 0 <= idx < 3:
                out[idx] = str(value)
        return tuple(out)
    return tuple(str(x) for x in (raw or ()))


def _aliases_to_dict(aliases: tuple[str, ...]) -> dict:
    return {str(i): a for i, a in enumerate(aliases, start=1) if a}


def _slot_of(team: tuple[str, ...], name: str) -> int | None:
    """角色名 → 槽位（1 起）。找不到返回 None。"""
    for i, member in enumerate(team, start=1):
        if member and member == name:
            return i
    return None


def from_editor(payload: dict) -> Routine:
    """
    编辑器导出的 JSON → Routine。

    编辑器只有平铺的 steps，没有"从哪循环"。`loop_from` 默认 0
    （整条都当循环）—— 调用方要么显式传，要么事后 `replace(loop_from=n)`。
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


def to_runtime(routine: Routine) -> dict:
    """
    Routine → 运行时剧本（`hekili` 现在读的格式）。

    两段切分是这里产生的：`steps[:loop_from]` 是 opener，其余是 loop。
    `loop_from=0` 时 opener 为空 —— 纯循环轴。
    """
    def step_dict(s: RoutineStep) -> dict:
        out: dict = {
            "type": s.ref.type,
            "desc": s.desc or TYPE_CN.get(s.ref.type, s.ref.type),
            "custom_icon": s.icon,
        }
        if s.next_char is not None:
            out["next_char"] = s.next_char
        if s.duration_ms is not None:
            out["duration_ms"] = s.duration_ms
        if s.expected_events:
            out["expected_events"] = list(s.expected_events)
        return out

    return {
        "name": routine.name,
        "team_config": {str(i): n for i, n in enumerate(routine.team, start=1) if n},
        "team_aliases": _aliases_to_dict(routine.aliases),
        "initial_char_index": routine.initial_char,
        "opener_script": [step_dict(s) for s in routine.opener],
        "loop_script": [step_dict(s) for s in routine.loop],
    }


def from_runtime(payload: dict) -> Routine:
    """
    运行时剧本 → Routine。

    现有剧本（`hekili/configs/routines/*.json`）走这条路进契约层 ——
    迁移时不用手抄，也不会因为字段名不同而对不上。

    运行时剧本**不带库内动作名**（只有 type + desc），所以 `ref.action` 是空的。
    要补需要查库（`按角色 + type + variant` 反推），那是账本的事，不是转换的事。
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

    team_index = {name: i for i, name in enumerate(team, start=1) if name}

    def build(items: list[dict]) -> list[RoutineStep]:
        out = []
        for item in items or []:
            atype = item.get("type") or "basic"
            # 剧本里没有角色名，只有 next_char 指向"下一步是谁"。
            # 当前步的角色由**上一步的 next_char** 决定，所以先占位、事后回填。
            out.append(RoutineStep(
                ref=ActionRef(character="", type=atype),
                desc=str(item.get("desc") or TYPE_CN.get(atype, atype)),
                next_char=item.get("next_char"),
                custom_icon=str(item.get("custom_icon") or ""),
                duration_ms=item.get("duration_ms"),
                expected_events=tuple(item.get("expected_events") or ()),
            ))
        return out

    steps = build(payload.get("opener_script") or []) + build(payload.get("loop_script") or [])
    loop_from = len(payload.get("opener_script") or [])

    # 回填角色：第 0 步是 initial_char，之后每步 = 上一步的 next_char（没有就沿用）
    current = int(payload.get("initial_char_index") or 1)
    filled: list[RoutineStep] = []
    for i, s in enumerate(steps):
        name = next((n for n, slot in team_index.items() if slot == current), "")
        filled.append(RoutineStep(
            ref=ActionRef(character=name, action=s.ref.action,
                          type=s.ref.type, variant=s.ref.variant, motion=s.ref.motion),
            desc=s.desc, next_char=s.next_char, custom_icon=s.custom_icon,
            duration_ms=s.duration_ms, expected_events=s.expected_events,
        ))
        if s.next_char:
            current = s.next_char

    return Routine(
        name=str(payload.get("name") or "未命名"),
        team=tuple(team),
        steps=tuple(filled),
        loop_from=loop_from,
        initial_char=int(payload.get("initial_char_index") or 1),
        aliases=_aliases_of(payload.get("team_aliases")),
    )
