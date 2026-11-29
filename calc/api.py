"""
calc 对外的门面。

**外壳只应该 import 这个文件**，不直接碰 `calc.core` / `sources` / `analysis` / `render`。
内部四层怎么挪、函数放哪个文件，外面不用跟着改。

这一层**越薄越好**：只暴露外壳真正要用的东西。加新功能时先想"这个能不能
只由 render 层组合出来"，再决定加不加 —— 门面一旦变成"什么都能拿"，
它就不再是边界，只是一层转发噪音。
"""

from __future__ import annotations

import os


# ---------------------------------------------------------------- 选项

def list_characters() -> list:
    """全部角色（按中文名排序）。给下拉框用。"""
    from storage import dao
    return dao.list_characters()


# ---------------------------------------------------------------- 生成页面

def make_character_page(character: str, weapon: str | None = None) -> str | None:
    """
    生成单个角色的拉表页，返回 HTML 绝对路径。失败返回 None。

    页面里自带武器下拉框，换武器是 JS 本地重算（数据已内嵌在 `wdata` 里），
    所以外壳不用为了"换一把武器"再生成一次。
    """
    from calc.render.report import write_character
    try:
        path = write_character(character, weapon)
    except Exception:                              # noqa: BLE001
        import traceback
        traceback.print_exc()
        return None
    return os.path.abspath(path) if path else None


def make_atlas_page() -> str | None:
    """
    生成「全部角色对比」页，返回绝对路径。

    这个页面是**自包含**的（不链接各角色页），单独打开就能用 ——
    不像入口页 `index.html` 那样依赖 61 个角色页都已生成。
    """
    from calc.render.atlas import write as write_atlas
    try:
        return os.path.abspath(write_atlas())
    except Exception:                              # noqa: BLE001
        import traceback
        traceback.print_exc()
        return None
