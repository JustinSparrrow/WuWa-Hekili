"""
主窗口：左侧导航 + 右侧页面容器。

它只做三件事，不碰任何业务
--------------------------
1. 把 `Page` 装进 `QStackedWidget`，按 key 切换
2. 统一画页面标题（三个模块的标题因此永远一个字号）
3. 转发两个全局动作：切主题 / 退出

业务全部在页面里，页面再往下调模块的 `api`。
所以在这个文件里搜不到 `hekili` / `calc` / `axis` 的 import —— 这是有意的。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFontMetricsF, QPainter
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QStackedWidget,
                               QVBoxLayout, QWidget)

import app.ui.theme as theme
from app.nav import NavRail
from app.page import Page
from app.ui.frame import GlassWindow
from modules.hekili.utils.config_manager import config

# 内容区尺寸（不含外阴影）。宽一点是因为配装页要放表格。
CONTENT_W = 1120
CONTENT_H = 720


class PageHeader(QWidget):
    """
    页面标题区：大标题 + 一句说明。

    自绘而不是两个 QLabel：QLabel 的行高受 QSS 和字体 fallback 影响，
    中英文混排时上下留白会飘。这里按 `QFontMetricsF.height()` 精确排，
    和 `ui/frame.py` 的标题栏是同一套做法。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._title = ""
        self._subtitle = ""
        self.setFixedHeight(74)

    def set_page(self, title: str, subtitle: str) -> None:
        self._title = title or ""
        self._subtitle = subtitle or ""
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        f_title = theme.font(21, 600, 0.3)
        h_title = QFontMetricsF(f_title).height()
        f_sub = theme.font(11.5, 400, 0.4)
        h_sub = QFontMetricsF(f_sub).height()

        gap = 3
        total = h_title + gap + h_sub
        y = (self.height() - total) / 2.0

        p.setFont(f_title)
        p.setPen(theme.rgba(theme.IVORY, 0.96))
        p.drawText(QRectF(0, y, self.width(), h_title),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._title)

        if self._subtitle:
            p.setFont(f_sub)
            p.setPen(theme.rgba(theme.TEXT_FAINT, 0.85))
            p.drawText(QRectF(0, y + h_title + gap, self.width(), h_sub),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       self._subtitle)
        p.end()


class MainWindow(GlassWindow):
    """程序主窗口。页面通过 `register()` 注册，`navigate()` 切换。"""

    def __init__(self):
        super().__init__("WUWA HEKILI", CONTENT_W, CONTENT_H,
                         subtitle="鸣潮 · 连招提示与配装计算")
        self.setStyleSheet(theme.window_qss())

        self._pages: dict[str, Page] = {}
        self._current = ""

        # 外壳自己排版：左导航贴着边，右内容留内边距。
        # GlassWindow 默认给了 20px 四边距，这里改掉 —— 导航栏需要顶到边缘。
        self.body_layout.setContentsMargins(8, 2, 14, 14)
        self.body_layout.setSpacing(0)

        root = QHBoxLayout()
        root.setSpacing(0)
        self.body_layout.addLayout(root)

        self.rail = NavRail()
        self.rail.navigate.connect(self.navigate)
        self.rail.action.connect(self._on_action)
        root.addWidget(self.rail)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(26, 2, 8, 6)
        right_layout.setSpacing(6)
        root.addWidget(right, 1)

        self.header = PageHeader()
        right_layout.addWidget(self.header)

        self.stack = QStackedWidget()
        right_layout.addWidget(self.stack, 1)
        self._right_layout = right_layout

    # ------------------------------------------------------------ 装配

    def register(self, key: str, page: Page, nav_title: str, nav_desc: str) -> None:
        """
        注册一个页面。

        导航文字和页面标题分开传：导航里要短（"连招提示"），
        页面标题可以长一点、带一句解释。合成一个字段就得二选一。
        """
        self._pages[key] = page
        self.stack.addWidget(page)
        self.rail.add_page(key, nav_title, nav_desc)

    def finish(self, start_key: str) -> None:
        """页面全注册完后调用：补齐导航底部动作项，并切到首页。"""
        self.rail.finish()
        self.navigate(start_key)

    # ------------------------------------------------------------ 切换

    def navigate(self, key: str) -> None:
        page = self._pages.get(key)
        if page is None:
            return

        if self._current and self._current in self._pages:
            self._pages[self._current].on_hide()

        self._current = key
        self.rail.set_active(key)
        self.stack.setCurrentWidget(page)
        self.header.set_page(page.title, page.subtitle)
        # 切回来要看到最新数据（可能刚在别处新建了轴）
        page.on_show()

    # ------------------------------------------------------------ 动作

    def _on_action(self, key: str) -> None:
        if key == "theme":
            theme.apply("light" if theme.is_dark() else "dark")
            # 不落盘的话重启会回到旧主题 —— 设置窗和悬浮窗都存了，唯独这里漏了，
            # 所以"从侧边栏切换"和"从设置里切换"体验不一样，很难察觉。
            config.update_setting("settings.theme", theme.current())
        elif key == "quit":
            self.close()

    def closeEvent(self, event):
        QApplication.quit()
        super().closeEvent(event)
