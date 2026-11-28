"""
伤害计算：把配表数字算成面板 / 期望伤害。

依赖方向（只允许朝下）：calc -> storage。calc 不 import axis / hekili。

这一层只做"算"，不做"展示"和"决策"：
- 算出来的东西写进库（calc_result）或者被 report 渲染成页面
- axis 判断一条轴好不好，读的是这里的产出，不是调这里的函数
"""

from .panel import BASE_CRIT_DMG, BASE_CRIT_RATE, Panel, compute_panel, panel_for

__all__ = ["Panel", "compute_panel", "panel_for", "BASE_CRIT_RATE", "BASE_CRIT_DMG"]
