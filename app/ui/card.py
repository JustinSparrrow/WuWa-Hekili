"""
分组卡片。

为什么需要它
------------
页面里的「最近使用的轴」「配装参数」「计算结果」都是"一坨相关的东西"。
不加一层承托，控件会像浮在半空，读不出哪些属于一组 ——
这也是 `start_menu.py` 当初给入口行画承托卡片的原因，同一个道理。

只用很淡的一层底 + 细边，不用 QGroupBox：后者的标题线框太重，
和这套玻璃材质放在一起会出现两层框。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QVBoxLayout, QWidget

import app.ui.theme as theme


class Card(QWidget):
    """带圆角底色的容器，内容往 `self.body` 里塞。"""

    def __init__(self, parent: QWidget | None = None, *,
                 radius: float = 14, padding: int = 16, spacing: int = 10):
        super().__init__(parent)
        self._radius = radius

        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(padding, padding, padding, padding)
        self.body.setSpacing(spacing)

        # 卡片底色是运行时从 theme 读的，主题一换要重绘一次
        theme.bus.changed.connect(self.update)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.rgba(theme.CARD_BG, 0.035 if theme.is_dark() else 0.045))
        p.drawPath(theme.squircle(rect, self._radius))

        p.setPen(QPen(theme.rgba(theme.CARD_BORDER,
                                 0.06 if theme.is_dark() else 0.09), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(theme.squircle(rect, self._radius))
        p.end()
