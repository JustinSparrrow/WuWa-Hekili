"""
左侧导航栏。

为什么自己画而不是用 QListWidget
-------------------------------
要的是三件原生列表做起来很别扭的事：
    · 选中时左侧一条 3px 金色短竖条（不占布局，画在边缘）
    · 悬停整行淡入暖底，和启动器里的入口行同一套观感
    · 每项两行（名字 + 一句说明），行高由内容决定而非系统 padding

导航项**不持有页面**，只发 key。装配关系全在 `main_window` 里，
这样加一个模块只需要往 `NAV_ITEMS` 加一条 + 注册一个页面。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QVBoxLayout, QWidget

import app.ui.theme as theme

RAIL_W = 208
ITEM_H = 58


class NavItem(QWidget):
    """导航栏里的一行。"""

    clicked = Signal(str)          # key

    def __init__(self, key: str, title: str, desc: str, parent=None):
        super().__init__(parent)
        self.key = key
        self._title = title
        self._desc = desc
        self._hover = 0.0
        self._active = False
        self.setFixedHeight(ITEM_H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    # ------------------------------------------------------------ 状态

    def set_active(self, active: bool) -> None:
        if self._active == active:
            return
        self._active = active
        self.update()

    # ------------------------------------------------------------ 事件

    def enterEvent(self, event):
        self._hover = 1.0
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = 0.0
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.clicked.emit(self.key)
        super().mouseReleaseEvent(event)

    # ------------------------------------------------------------ 绘制

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        hover = max(self._hover, 1.0 if self._active else 0.0)

        if hover > 0.01:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.rgba(theme.GOLD, 0.11 * hover))
            p.drawPath(theme.squircle(rect, 10))

        # 选中：左边缘一条短竖条。画在卡片外侧，不挤占文字宽度
        if self._active:
            bar = QRectF(rect.left() - 1, rect.center().y() - 11, 3, 22)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.rgba(theme.GOLD, 0.92))
            p.drawPath(theme.squircle(bar, 1.5))

        title_color = theme.IVORY if self._active else theme.TEXT_DIM
        p.setFont(theme.font(13.5, 600 if self._active else 500, 0.2))
        p.setPen(theme.rgba(title_color, 0.98 if self._active else 0.72 + 0.2 * self._hover))
        p.drawText(QRectF(rect.left() + 16, rect.top() + 10, rect.width() - 26, 18),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._title)

        p.setFont(theme.font(10.5, 400, 0.2))
        p.setPen(theme.rgba(theme.TEXT_FAINT,
                            0.85 if self._active else 0.55 + 0.25 * self._hover))
        p.drawText(QRectF(rect.left() + 16, rect.top() + 29, rect.width() - 26, 16),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._desc)
        p.end()


class NavRail(QWidget):
    """
    整条导航栏：上面一组页面项，底部一组操作项。

    底部那组（主题 / 退出）**不参与选中态** —— 它们是动作不是页面，
    点完还留在原地，给它加高亮会让人以为切到了别处。
    """

    navigate = Signal(str)
    action = Signal(str)           # theme / quit

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(RAIL_W)
        self._items: dict[str, NavItem] = {}
        self._order: list[str] = []

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(6, 6, 10, 10)
        self._layout.setSpacing(2)

        self._action_layout = QVBoxLayout()
        self._action_layout.setSpacing(2)

    # ------------------------------------------------------------ 装配

    def add_page(self, key: str, title: str, desc: str) -> NavItem:
        item = NavItem(key, title, desc, self)
        item.clicked.connect(self.navigate.emit)
        self._layout.addWidget(item)
        self._items[key] = item
        self._order.append(key)
        return item

    def finish(self) -> None:
        """页面项加完之后调用，把动作项和弹簧压到底部。"""
        self._layout.addStretch(1)
        self._layout.addLayout(self._action_layout)

        for key, title, desc in (("theme", "切换主题", "夜间 / 日间"),
                                 ("quit", "退出", "关闭程序")):
            item = NavItem(key, title, desc, self)
            item.clicked.connect(self.action.emit)
            self._action_layout.addWidget(item)

    # ------------------------------------------------------------ 状态

    def set_active(self, key: str) -> None:
        for k, item in self._items.items():
            item.set_active(k == key)

    def paintEvent(self, event):
        """右边缘一条细分隔线，把导航和内容区分开。"""
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(theme.rgba(theme.DIVIDER, 0.055 if theme.is_dark() else 0.09), 1.0))
        p.drawLine(self.width() - 1, 8, self.width() - 1, self.height() - 8)
        p.end()
