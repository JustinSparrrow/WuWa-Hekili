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
ACTION_TYPES = ("basic", "heavy", "skill", "ult", "echo",
                "jump", "dodge", "execution", "intro")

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
    "jump": "jump",
    "dodge": "dodge",
}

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
    "echo": "echo",
}


def icon_for(action_type: str, variant: int = 0) -> str:
    """
    动作 → 图标文件名。

    `variant` 是图标编号（不是"第几段"的语义，虽然通常一致）：
    `basic` + 0 → `normal.png`；`basic` + 3 → `normal_3.png`。
    """
    prefix = ICON_PREFIX.get(action_type, "normal")
    return f"{prefix}.png" if variant <= 0 else f"{prefix}_{variant}.png"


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
    variant: int = 0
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
    按"下一步是谁"补 `next_char`。

    编辑器只知道每一步是哪個角色，不知道"这一步之后要切人"——
    但这两件事是一回事：**连续两步角色不同，前一步就必须带 next_char**。

    最后一步不补（没有下一步可切）。同角色连续动作也不补。
    """
    out: list[RoutineStep] = []
    for i, step in enumerate(steps):
        if step.next_char is not None or i + 1 >= len(steps):
            out.append(step)
            continue
        here = team_index.get(step.ref.character)
        there = team_index.get(steps[i + 1].ref.character)
        if here and there and here != there:
            out.append(replace(step, next_char=there))
        else:
            out.append(step)
    return out
