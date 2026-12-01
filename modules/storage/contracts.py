"""
跨模块的数据契约：一套轴长什么样。

为什么单独一层
--------------
`hekili` / `axis` / `calc` 三个业务模块**互相不 import**（见 docs/design-decisions）。
但"一条轴"这个东西三个都要读：

    axis  排出来  →  Routine
    calc  算伤害  →  读 Routine.steps[].ref.action
    hekili 跑提示  →  读 Routine.steps[].ref.type / next_char

以前它们各读各的：编辑器导出 `{char, action, label}`，运行时剧本是
`{type, desc, custom_icon, next_char}`，中间靠人手抄。**同一个东西三种形状**，
加一个字段要改三处，漏一处不报错、只是那个字段静默丢失。

所以把"轴"定义成这里的纯数据，三个模块都 import 这一层。
依赖方向没变（三模块 → storage 本来就允许），只是把"跨表概念"也放进 storage。

为什么不是 `contracts/` 独立包
------------------------------
那会让依赖图多一层"谁都能 import 它"，而 storage 已经是这个位置了 ——
再开一个只会让人犹豫"这个该放哪"。

这个文件里**没有 SQL、没有 IO、没有业务判断**，只有数据形状和两三个转换方法。
"""

from __future__ import annotations

from dataclasses import dataclass, replace

#: 剧本里允许的动作类型。和 `hekili` 的判定逻辑一一对应。
#:
#: `intro` / `swap` 都是切人，区别在**协奏能量**：
#:
#:     intro  协奏切人：满 100 协奏时按切人键，前人打延奏（-100）+ 本人变奏（+10）
#:     swap   裸切    ：协奏不满时按切人键，没有延奏也没有变奏，不耗不回
#:
#: 两者**物理上是同一个键**（`intro_2`），所以一次按键只推进一格 ——
#: 这正是不能把切人拆成 `outro` + `intro` 两步的原因：玩家只按了一下，
#: 拆成两步会让提示要求连推两格，实战根本跟不上。
ACTION_TYPES = ("basic", "heavy", "skill", "ult", "echo",
                "jump", "dodge", "execution", "intro", "swap")

#: 两种切人。**切人步的 `character` 是"切到谁"（接替者），
#: `next_char` 也是接替者的槽位 —— 两步信息指向同一个人。**
#:
#: 这条约定不是随手定的：`Director._key_matches()` 在**切人步自身**上读
#: `next_char` 去匹配按键（`intro_2`），`_commit_current()` 也在这一步更新
#: 在场角色。把 `next_char` 挂到**前一步**（"角色变了所以上一步带 next_char"）
#: 看着对称，实际会让切人步变成 `intro_None`，运行时**永远等不到那个键**。
SWITCH_TYPES = ("intro", "swap")

#: 类型的默认图标前缀（运行时要 `{prefix}.png` 或 `{prefix}_{variant}.png`）。
#:
#: 这份表**和 `hekili/config.json` 的 `assets.default_filename` 必须一致** ——
#: 有测试盯着（`test_icon_map_matches_config`）。放两份是没办法：
#: 让 axis 去读 hekili 的配置就违反了"模块不互引"。
#:
#: 注意 `basic` 和 `heavy` **共用 `normal` 前缀**：剧本里 `heavy` 的图标是
#: `normal_2.png` / `normal_4.png`，不是 `heavy_*.png`。这是游戏里重击也算
#: 普攻段数的表现，不是笔误。
ICON_PREFIX = {
    "basic": "normal",
    "heavy": "normal",
    "skill": "skill",
    "execution": "skill",
    "ult": "liberation",
    "echo": "echo",
    "intro": "avatar",
    "swap": "avatar",       # 裸切也是"切到谁"，图标同样是头像
    "jump": "jump",
    "dodge": "dodge",
}

#: 剧本里的布尔标记。它们改变**行为**（不是展示）：
#:
#: - `parallel`：这一步可以和上一步同时进行（蓄力中放声骸）。
#:   丢了它，运行时的第二条时间轴直接关掉 —— 而且**不会报错**，只是提示变慢。
#: - `hold`：要长按。
#: - `uncancellable`：不可打断，闸门要等到播完。
#: - `force_general`：强制走通用动作表，不按角色特化。
#:
#: 用集合而不是四个 bool 字段：加新标记时不用改数据结构。
KNOWN_FLAGS = ("parallel", "hold", "uncancellable", "force_general")

#: `hekili/config.json` 里那张表。用于一致性检查，不参与转换。
CONFIG_DEFAULT_FILENAME = {
    "basic": "normal",
    "heavy": "heavy",
    "skill": "skill",
    "ult": "liberation",
    "jump": "jump",
    "dodge": "dodge",
    "execution": "skill",
    "intro": "avatar",
    "swap": "avatar",
    "echo": "echo",
}


def icon_for(action_type: str, variant="") -> str:
    """
    动作 → 图标文件名。**只在没有 `custom_icon` 时兜底**。

    `variant` 是字符串（`"2"` / `"heavy"` / `"forte"`），而且**和图标没有算术关系**：

    ```
    basic   + "2"     → normal_3.png     ← 不是 normal_2
    heavy   + "heavy" → normal_2.png / normal_4.png
    execution + "forte" → skill.png
    ```

    所以剧本里 `custom_icon` 是**独立存的**，不从 variant 推。
    这个函数只在手写剧本漏了图标时给个合理默认。
    """
    prefix = ICON_PREFIX.get(action_type, "normal")
    text = str(variant or "").strip()
    if text.isdigit() and int(text) > 0:
        return f"{prefix}_{text}.png"
    return f"{prefix}.png"


@dataclass(frozen=True)
class ActionRef:
    """
    指向"库里的哪一个动作"。

    `action` 是**库内动作名**（`普攻·爱弥斯第三段伤害`），可以空 ——
    空了就退化成"只看类型"，也就是老剧本那种模糊映射。
    有了它，账本不用猜倍率，算伤害和实战提示读的是同一个东西。
    """

    character: str
    action: str = ""
    type: str = "basic"
    #: 原样保留剧本里的字符串（`"2"` / `"heavy"` / `"forte"`），不转 int ——
    #: 它不是"第几段"，是"选哪套动作表"，而且和图标没有算术关系。
    variant: str = ""
    motion: float = 0.0

    def __post_init__(self):
        if self.type not in ACTION_TYPES:
            raise ValueError(f"未知动作类型 {self.type!r}，只认 {ACTION_TYPES}")


@dataclass(frozen=True)
class RoutineStep:
    """一步。既能喂给运行时（type/icon/next_char），也能喂给账本（action/motion）。"""

    ref: ActionRef
    desc: str = ""
    #: 这一步之后切到哪个槽位（1 起）。None = 不切人。
    next_char: int | None = None
    custom_icon: str = ""
    #: 显式覆盖时长（毫秒）。None = 用角色/类型默认。
    duration_ms: int | None = None
    #: 非按键事件（`tune_break` / `aero_erosion_tick`）。剧本里不写按键，
    #: 由引擎按规则插入 —— 现在只占位，还没有消费方。
    expected_events: tuple[str, ...] = ()
    #: 布尔标记子集，见 `KNOWN_FLAGS`。
    flags: frozenset[str] = frozenset()

    @property
    def icon(self) -> str:
        return self.custom_icon or icon_for(self.ref.type, self.ref.variant)


@dataclass(frozen=True)
class Routine:
    """
    一条完整的轴。

    **`steps` 是一个平铺列表 + `loop_from`**，不是 opener/loop 两段。
    两段的写法里，"循环从哪开始"是隐式的（第二个数组的头部），
    编辑器没法表达、转换器没法校验。平铺 + 显式下标才是一个事实源。

    `team` 是三个槽位（1 起），空串表示这个位置没人。
    """

    name: str
    team: tuple[str, ...] = ("", "", "")
    steps: tuple[RoutineStep, ...] = ()
    #: 从第几步开始循环（0 起）。等于 len(steps) 表示不循环。
    loop_from: int = 0
    #: 起手在场的槽位（1 起）。
    initial_char: int = 1
    #: 槽位简称（"爱"/"琳"/"莫"），按槽位 1..3 排。运行时那侧是 `{"1": "爱", ...}`。
    aliases: tuple[str, ...] = ()

    def __post_init__(self):
        if self.loop_from < 0:
            raise ValueError("loop_from 不能为负")
        if self.loop_from > len(self.steps):
            raise ValueError(f"loop_from={self.loop_from} 超过步数 {len(self.steps)}")

    @property
    def opener(self) -> tuple[RoutineStep, ...]:
        return self.steps[:self.loop_from]

    @property
    def loop(self) -> tuple[RoutineStep, ...]:
        return self.steps[self.loop_from:]

    def with_steps(self, steps) -> "Routine":
        return replace(self, steps=tuple(steps))


def infer_next_char(steps: list[RoutineStep], team_index: dict[str, int]) -> list[RoutineStep]:
    """
    补 `next_char`：**切人步指向自己**，非切人步不补。

    编辑器只表达"这一步是谁的动作"，切人步的 `character` 已经是接替者，
    所以 `next_char` 就是它自己的槽位 —— 和 `Director` 读的位置一致。

    早期版本用的是"连续两步角色不同，前一步带 next_char"，看着对称，
    实际把 `next_char` 挂在了前一步的 `basic` 上。`Director` 在切人步自身
    找不到 `next_char`，就去等一个 `intro_None` 的键 —— **实战里永久卡死**，
    而且导出 JSON 里字段齐全，看起来完全正常。

    非切人步后面角色变了（玩家漏拖切人步）：这里**不补**。
    补了也没用（Director 不认），反而是"看着有、跑起来不动"的陷阱。
    这种情况由 `convert.from_editor` 报错，让用户在编辑器里补一步切人。
    """
    out: list[RoutineStep] = []
    for step in steps:
        if step.ref.type not in SWITCH_TYPES:
            out.append(step)
            continue
        here = team_index.get(step.ref.character)
        if here and step.next_char != here:
            out.append(replace(step, next_char=here))
        else:
            out.append(step)
    return out


def missing_switch_steps(steps: list[RoutineStep],
                         team_index: dict[str, int]) -> list[int]:
    """
    找出"角色变了但没经过切人步"的位置，返回**后一步**的下标。

    这种轴跑起来会静止在旧角色上（Director 只认切人步的 next_char），
    但它不报错 —— 所以要在写进运行时之前拦住。
    """
    bad: list[int] = []
    for i in range(len(steps) - 1):
        here = team_index.get(steps[i].ref.character)
        there = team_index.get(steps[i + 1].ref.character)
        if here and there and here != there \
                and steps[i + 1].ref.type not in SWITCH_TYPES:
            bad.append(i + 1)
    return bad


#: 类型的默认中文名。转换时给 `desc` 兜底，人写的不覆盖。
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
    "swap": "切人",
}


def _aliases_of(raw) -> tuple[str, ...]:
    """
    简称统一成"按槽位 1..3 排的元组"。

    运行时剧本里是 `{"1": "爱", "2": "琳", "3": "莫"}`（dict），
    编辑器里可能给列表。**当成 list 直接 `tuple()` 会得到 `("1","2","3")`** ——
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


def to_runtime(routine: Routine) -> dict:
    """
    Routine → 运行时剧本（`hekili` 现在读的格式）。

    放这里而不是 `axis/convert.py`：这是**纯数据形状转换**，没有业务判断。
    放 axis 的话 `hekili` 要用它就得 import axis —— 违反"模块不互引"。

    两段切分是这里产生的：`steps[:loop_from]` 是 opener，其余是 loop。
    `loop_from=0` 时 opener 为空 —— 纯循环轴。
    """
    def step_dict(s: RoutineStep) -> dict:
        out: dict = {
            "type": s.ref.type,
            "desc": s.desc or TYPE_CN.get(s.ref.type, s.ref.type),
        }
        # **只写用户真选过的图**，不兜底成 `icon_for()`，也没有就不写这个键。
        #
        # 兜底会把每一步都塞一个"猜出来的文件名"（`normal.png` / `dodge.png`），
        # 那是旧图库时代按后缀猜的，多半不存在。后果有两层：
        #   ① 运行时 `AssetManager` 看到 custom_icon 非空就**跳过 skill.icon**，
        #      于是官方图（`SP_IconAimisiB1`）永远用不上，退回猜名字；
        #   ② 体检报"custom_icon 不存在"，把一条好轴判成坏轴。
        # 空着不写，运行时按 type 去查 `skill.icon` 才是对的。
        if s.custom_icon:
            out["custom_icon"] = s.custom_icon
        if s.ref.action:
            out["action"] = s.ref.action
        if s.ref.variant:
            out["variant"] = s.ref.variant
        # `motion` 运行时**不读**（它只管按键和图标），存在这里纯粹为了往返保真：
        # 编辑器打开一条轴再存回去，倍率不能悄悄清零 —— 账本会算成 0 伤害，
        # 而界面上一切正常。
        if s.ref.motion:
            out["motion"] = s.ref.motion
        if s.next_char is not None:
            out["next_char"] = s.next_char
        if s.duration_ms is not None:
            out["duration_ms"] = s.duration_ms
        for flag in KNOWN_FLAGS:
            if flag in s.flags:
                out[flag] = True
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
    要补需要查库（按角色 + type + variant 反推），那是账本的事，不是转换的事。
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
            out.append(RoutineStep(
                ref=ActionRef(character="", type=atype,
                              action=str(item.get("action") or ""),
                              variant=str(item.get("variant") or ""),
                              motion=float(item.get("motion") or 0.0)),
                desc=str(item.get("desc") or TYPE_CN.get(atype, atype)),
                next_char=item.get("next_char"),
                custom_icon=str(item.get("custom_icon") or ""),
                duration_ms=item.get("duration_ms"),
                expected_events=tuple(item.get("expected_events") or ()),
                flags=frozenset(f for f in KNOWN_FLAGS if item.get(f)),
            ))
        return out

    steps = build(payload.get("opener_script") or []) + build(payload.get("loop_script") or [])
    loop_from = len(payload.get("opener_script") or [])

    # 回填角色：第 0 步是 initial_char，之后每步 = 上一步的 next_char（没有就沿用）
    current = int(payload.get("initial_char_index") or 1)
    filled: list[RoutineStep] = []
    for s in steps:
        # **先更新、再填角色**：切人步描述的是"切到谁"，所以这一步的
        # `character` 就是 `next_char` 指向的人（接替者）。
        # 反过来（先填后更新）会把切人步挂到切出去的那个旧角色身上 ——
        # 编辑器导入时图标/协奏/伤害全都归错人，而且一眼看不出来。
        if s.ref.type in SWITCH_TYPES and s.next_char:
            current = s.next_char
        name = next((n for n, slot in team_index.items() if slot == current), "")
        filled.append(RoutineStep(
            ref=ActionRef(character=name, action=s.ref.action,
                          type=s.ref.type, variant=s.ref.variant, motion=s.ref.motion),
            desc=s.desc, next_char=s.next_char, custom_icon=s.custom_icon,
            duration_ms=s.duration_ms, expected_events=s.expected_events,
            flags=s.flags,
        ))
        # 非切人步上的 next_char **不参与角色推进**：Director 根本不读它，
        # 跟着它切会让后面所有步都归错人。

    return Routine(
        name=str(payload.get("name") or "未命名"),
        team=tuple(team),
        steps=tuple(filled),
        loop_from=loop_from,
        initial_char=int(payload.get("initial_char_index") or 1),
        aliases=_aliases_of(payload.get("team_aliases")),
    )
