"""
跨模块的数据契约：统一描述一条战斗轴的纯数据模型与全局动作常量。

`hekili` / `axis` / `calc` 均从此模块读取 `Routine` / `RoutineStep` / `ActionRef`
及共享常量（`ACTION_TYPES` / `SWITCH_TYPES` / `TYPE_CN` / `SLOT_HINT` / `DEFAULT_DURATIONS_MS`），
不含 SQL、IO 或业务逻辑。
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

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
    #: 库里那条动作的**技能页签**（`basic` / `forte` / `skill` …）。
    #:
    #: 为什么不能从 `type` 推：`type` 是"按哪个键"，`slot` 是"升在哪个页签"，
    #: 两者不是一一对应（重击升在 basic 页签、位势转换升在 forte 页签）。
    #: 沙盘把实测参数按 `slot|动作名` 存进 `observed_value`，推错的直接后果是
    #: **填了占场时长但打开轴不生效**，而且不报错。
    slot: str = ""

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
    #: 这一步对**自定义资源**的增减：`(("焰光", -40), ("光噪", 2))`。
    #:
    #: 用元组对而不是 dict：`RoutineStep` 是 frozen 的，dict 不可哈希，
    #: 以后谁把它塞进 set / 当缓存键会炸在很怪的地方。
    #: 运行时**不读**它（Director 只认按键），存着是为了沙盘回读和往返保真。
    resources: tuple[tuple[str, float], ...] = ()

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
    #: **合轴沙盘的轴级配置**：充能效率、自定义资源（焰光/光噪）和触发规则。
    #:
    #: 为什么不塞进 `observed_value`：那些是"动作的物理属性"，量一次所有轴共用；
    #: 而充能效率、资源定义是"我这套配置下的假设"，换条轴就该换一套。
    #: 运行时完全忽略这个键 —— 它只影响沙盘怎么算账。
    sandbox: dict = field(default_factory=dict)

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
    为切人步（`intro` / `swap`）补全 `next_char`（指向接替者自身槽位，与 `Director` 匹配一致）。
    非切人步不补；缺少切人步的角色切换由 `missing_switch_steps` 拦截。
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

#: 动作类型 → 数据库 `skill.slot` 槽位提示（避免同名动作跨槽匹配错）。
SLOT_HINT = {
    "basic": "basic",
    "heavy": "basic",
    "skill": "skill",
    "ult": "ult",
    "execution": "forte",
    "intro": "intro",
    "swap": "intro",
}

#: 动作类型默认占位时长（毫秒）。未读取用户手感配置时的全项目唯一兜底表。
DEFAULT_DURATIONS_MS = {
    "basic": 290,
    "heavy": 700,
    "skill": 520,
    "ult": 1100,
    "echo": 520,
    "execution": 600,
    "intro": 500,
    "swap": 250,
    "jump": 280,
    "dodge": 320,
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
        # 技能页签：沙盘按 `slot|动作名` 查实测参数，丢了就查不到（静默）。
        if s.ref.slot:
            out["slot"] = s.ref.slot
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
        # 资源事件（焰光 -40）运行时用不上，但**必须写**：
        # 不写的话"编辑器 → 保存 → 再打开"就把玩家填的账本清空了，
        # 而界面上一切正常，只是焰光条全变 0。
        if s.resources:
            out["resources"] = {name: value for name, value in s.resources}
        return out

    out = {
        "name": routine.name,
        "team_config": {str(i): n for i, n in enumerate(routine.team, start=1) if n},
        "team_aliases": _aliases_to_dict(routine.aliases),
        "initial_char_index": routine.initial_char,
        "opener_script": [step_dict(s) for s in routine.opener],
        "loop_script": [step_dict(s) for s in routine.loop],
    }
    # 沙盘配置跟着剧本走。运行时不认这个键，但**换个人复用它就靠它**。
    if routine.sandbox:
        out["sandbox"] = routine.sandbox
    return out


def _resources_of(raw) -> tuple[tuple[str, float], ...]:
    """
    `{"焰光": -40}` / `[["焰光", -40]]` → `(("焰光", -40.0),)`。

    两种都收：JSON 里写对象更好读，但列表对顺序稳定。数值转不了就跳过 ——
    一个填坏的格子不该让整条轴读不进来。
    """
    if isinstance(raw, dict):
        pairs = list(raw.items())
    elif isinstance(raw, (list, tuple)):
        pairs = [(p[0], p[1]) for p in raw
                 if isinstance(p, (list, tuple)) and len(p) >= 2]
    else:
        return ()
    out = []
    for name, value in pairs:
        try:
            out.append((str(name), float(value)))
        except (TypeError, ValueError):
            continue
    return tuple(out)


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
                              motion=float(item.get("motion") or 0.0),
                              slot=str(item.get("slot") or "")),
                desc=str(item.get("desc") or TYPE_CN.get(atype, atype)),
                next_char=item.get("next_char"),
                custom_icon=str(item.get("custom_icon") or ""),
                duration_ms=item.get("duration_ms"),
                expected_events=tuple(item.get("expected_events") or ()),
                flags=frozenset(f for f in KNOWN_FLAGS if item.get(f)),
                resources=_resources_of(item.get("resources")),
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
                          type=s.ref.type, variant=s.ref.variant,
                          motion=s.ref.motion, slot=s.ref.slot),
            desc=s.desc, next_char=s.next_char, custom_icon=s.custom_icon,
            duration_ms=s.duration_ms, expected_events=s.expected_events,
            flags=s.flags, resources=s.resources,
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
        sandbox=dict(payload.get("sandbox") or {}),
    )
