"""
Page — 嵌在外壳内容区里的页面基类。

页面不是窗口
------------
没有边框、没有标题栏、不能拖动 —— 它只是内容区里的一块矩形。
**标题由外壳统一画**（`main_window.PageHeader`），页面自己不画，
否则三个模块的标题字号、间距、颜色会各写各的，一眼看出是拼的。

页面要做的只有两件事：
    · 往 `self.body` 里塞控件
    · 在 `on_show()` 里刷新会变的数据（轴列表 / 角色列表 / 数据库读数）
"""

from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget


class Page(QWidget):
    """所有模块页面的基类。"""

    #: 外壳标题栏显示的名字
    title = "页面"
    #: 标题下面那行说明，空字符串就不画
    subtitle = ""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(14)

    # ------------------------------------------------------------ 生命周期

    def on_show(self) -> None:
        """
        切进这个页面时调用。

        刷新写在这里而不是 `__init__`：页面只构造一次，
        之后用户可能在别处改了数据（新建轴、导入了新角色），
        每次切回来都该看到最新的。
        """

    def on_hide(self) -> None:
        """切走时调用。默认什么都不做 —— 有定时器/线程的页面在这里停掉。"""
