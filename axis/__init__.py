"""
axis — 战斗轴模拟模块

和 `hekili`（实时提示悬浮窗）是两个独立模块，只共享 `tools/` 里的开发工装。

职责边界：

    hekili/    照着剧本提示"下一步按哪个键"——它不判断剧本对不对
    axis/      判断"这条轴能不能打出来、打多少"——它不负责提示

**抓取和建库不在这里**。`factory/`（配表抓取 → combat.db）和 `kurobbs/`
（玩家账号 → user.db）v3.47 已移到仓库顶层 —— 它们和"轴"没关系，
当初放进来是历史遗留。这个模块只剩：编辑器（editor/serve）、
格式转换（convert）、时间轴预览（timeline）。

现在的状态（v3.15）：

    data/combat.db        22 表 4 视图；61 角色 / 98 武器 / 187 声骸 / 549 技能
    data/combat/_raw/     解包 JSON 原文（等级曲线的唯一原料，**不是缓存**）
    timeline.py           剧本 + 时长表 → 时间轴网页
    editor.py             单页排轴编辑器（配队 / 拖拽 / 循环起点 / 导出）
    serve.py              编辑器的本地服务 —— 页面「保存到项目」的那条路
    convert.py            编辑器格式 ⇄ 契约 ⇄ 运行时剧本

**编辑器是主入口**。`hekili` 那边的「新建轴 / 编辑这条轴」在 v3.32 之后
都开这个网页（`shell/axis_editor.py`），不再用黑话对话框 ——
那边拖的是库里的具体动作，带倍率，而且导出的就是运行时剧本。

还没有的：模拟器本体。它要回答的是"这一步此刻打得出来吗"——判据是
协奏能量够不够、CD 到没到、形态前置做了没有，**不是**动作时长。
（v3.9 试过拿社区帧数据填时长，那条路整体回退；现在时长只当闸门参数用，
轴总长不再是指标。）

steps → DSL 那层转换已经有了（`convert.py`）：编辑器导出的 `{char, action}`
经 `storage.contracts.to_runtime` 补出 `next_char` 和两段切分。
**转换只在 Python 里做一份**，网页不自己拼运行时剧本。

模块内不 import hekili 的界面层（ui/），只允许用 utils 里不依赖 Qt 的部分
（paths / logger / config_manager）。理由和 core 不 import ui 一样：
模拟要能脱离窗口单测。
"""
