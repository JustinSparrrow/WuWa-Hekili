"""
axis — 战斗轴模拟模块

和 `hekili`（实时提示悬浮窗）是两个独立模块，只共享 `tools/` 里的开发工装。

职责边界：

    hekili/    照着剧本提示"下一步按哪个键"——它不判断剧本对不对
    axis/      判断"这条轴能不能打出来、打多少"——它不负责提示

现在的状态（v3.15）：

    data/combat.db        22 表 6 视图；61 角色 / 98 武器 / 187 声骸 / 549 技能
    data/combat/_raw/     解包 JSON 原文（等级曲线的唯一原料，**不是缓存**）
    factory/              抓取与建库脚本
    kurobbs/              账号数据（库街区）→ data/user.db
    timeline.py           剧本 + 时长表 → 时间轴网页
    editor.py             单页排轴编辑器（配队 / 拖拽 / 导出 JSON）

还没有的：模拟器本体。它要回答的是"这一步此刻打得出来吗"——判据是
协奏能量够不够、CD 到没到、形态前置做了没有，**不是**动作时长。
（v3.9 试过拿社区帧数据填时长，那条路整体回退；现在时长只当闸门参数用，
轴总长不再是指标。）

另一个缺口是 steps → DSL：编辑器导出的 `{char, action, label}` 和运行时
`opener_script` 要的 `next_char` + `desc/variant/custom_icon` 之间差一层转换。

模块内不 import hekili 的界面层（ui/），只允许用 utils 里不依赖 Qt 的部分
（paths / logger / config_manager）。理由和 core 不 import ui 一样：
模拟要能脱离窗口单测。
"""
