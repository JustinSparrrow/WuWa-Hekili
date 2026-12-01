"""
伤害计算：把配表数字算成面板 / 期望伤害。

依赖方向（只允许朝下）：

    cli  →  render  →  analysis  →  sources  →  core  →  storage

同一层内可以互相引用，**不允许反向**。core 是纯计算（公式、面板、配装模型），
不 import 任何数据来源；sources 负责"从文本/配表里把效果捞出来"；
analysis 做判断（哪套好、能打多少）；render 只负责排版。

calc 不 import axis / hekili —— 这两个是消费方，反过来依赖会成环。

**这里不放任何 re-export**（不写 `from .core.panel import Panel`）。
自用项目没有外部消费者需要"稳定的导入路径"，而 `calc.Panel` 与
`calc.core.panel.Panel` 并存就是同一个类型两个名字 —— 查代码时得先在
脑子里确认它们是不是一回事。要用 Panel 就直接写全路径。
"""
