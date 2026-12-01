"""
外壳页面共用的小控件。

放这里的判据：**只服务"页面"，不服务独立窗口**。
`ui/widgets.py` 那套（技能格、图片缓存、编辑器行）是画战斗界面的，
外面用不上；这里的东西反过来，只在外壳里出现。
"""

from __future__ import annotations

import os

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QLabel, QWidget

import app.ui.theme as theme
from app.ui.widgets import get_cached_pixmap


# ---------------------------------------------------------------- 文字

def h1(text: str) -> QLabel:
    """卡片标题。样式来自 `theme.window_qss()` 里的 QLabel#H1。"""
    lab = QLabel(text)
    lab.setObjectName("H1")
    return lab


def muted(text: str) -> QLabel:
    """次要说明文字。"""
    lab = QLabel(text)
    lab.setObjectName("Muted")
    lab.setWordWrap(True)
    return lab


def hint(text: str) -> QLabel:
    """最弱的一级提示。"""
    lab = QLabel(text)
    lab.setObjectName("Hint")
    lab.setWordWrap(True)
    return lab


# ---------------------------------------------------------------- 头像

def avatar_pixmap(char_name: str, size: int):
    """
    取角色头像并裁成圆片（`data/icons/avatars/<英文名>.png`）。取不到返回 None。
    多形态角色名如 `Rover: Spectro` 先剥离冒号后段再查文件。
    """
    from modules.storage.connection import avatars_dir
    folder = (char_name or "").split(":")[0].strip()
    if not folder:
        return None
    root = str(avatars_dir())
    path = os.path.join(root, f"{folder}.png")
    if not os.path.isfile(path) and os.path.isdir(root):
        target = f"{folder}.png".lower()
        for fname in os.listdir(root):
            if fname.lower() == target:
                path = os.path.join(root, fname)
                break
    pm = get_cached_pixmap(path)
    if pm is None or pm.isNull():
        return None
    return theme.cover_pixmap(pm, size, radius=size / 2, zoom=1.16)


def element_of_char(char_name: str) -> str:
    """英文名 → 元素 key（给配色用）。查不到返回空串。"""
    try:
        from modules.storage import dao
        ch = dao.get_character_by_en(char_name)
        return theme.element_key(ch.element) if ch else ""
    except Exception:                             # noqa: BLE001
        return ""


class AvatarRow(QWidget):
    """一排重叠的圆形头像，每个带元素色弧。"""

    def __init__(self, names: list[str], size: int = 64, parent=None):
        super().__init__(parent)
        self._size = size
        self._overlap = 16
        self._items = [(n, avatar_pixmap(n, size), element_of_char(n)) for n in names]
        count = max(len(self._items), 1)
        self.setFixedSize(size + (count - 1) * (size - self._overlap), size)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        s, ov = self._size, self._overlap

        for i, (name, pm, element) in enumerate(self._items):
            x = i * (s - ov)
            circle = QRectF(x, 0, s, s)

            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.rgba(theme.TILE_PLATE, 0.95))
            p.drawEllipse(circle)

            if pm is not None:
                p.drawPixmap(circle.topLeft(), pm)

            p.setPen(QPen(theme.rgba(theme.GOLD, 0.5), 1.3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(circle.adjusted(0.5, 0.5, -0.5, -0.5))

            # 元素色弧：只画下半圈，轻量但一眼认得出属性
            if element:
                pen = QPen(theme.rgba(theme.element_color(element).name(), 0.9), 2.0)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.drawArc(circle.adjusted(-1.2, -1.2, 1.2, 1.2), 200 * 16, 140 * 16)
        p.end()


# ---------------------------------------------------------------- 入口卡

class ModuleTile(QWidget):
    """
    首页上的一张模块入口卡（大块、可点）。

    和导航栏的 `NavItem` 不是一回事：那个是常驻的竖向列表，
    这个是首页上的一次性"路过入口"，所以要更大、带一句解释、有悬停抬升感。
    """

    clicked = Signal()

    def __init__(self, title: str, desc: str, tag: str = "", parent=None):
        super().__init__(parent)
        self._title = title
        self._desc = desc
        self._tag = tag
        self._hover = 0.0
        self.setMinimumHeight(118)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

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
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        h = self._hover

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.rgba(theme.CARD_BG, (0.035 + 0.05 * h) if theme.is_dark()
                              else (0.045 + 0.05 * h)))
        p.drawPath(theme.squircle(rect, 16))

        p.setPen(QPen(theme.rgba(theme.CARD_BORDER,
                                 (0.06 + 0.16 * h) if theme.is_dark()
                                 else (0.09 + 0.14 * h)), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(theme.squircle(rect, 16))

        x = rect.left() + 20
        y = rect.top() + 20

        if self._tag:
            f_tag = theme.font(9.5, 600, 1.2)
            p.setFont(f_tag)
            p.setPen(theme.rgba(theme.GOLD, 0.72))
            p.drawText(QRectF(x, y, rect.width() - 40, 14),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       self._tag)
            y += 18

        f_title = theme.font(17, 600, 0.2)
        p.setFont(f_title)
        p.setPen(theme.rgba(theme.IVORY, 0.96))
        p.drawText(QRectF(x, y, rect.width() - 40, QFontMetricsF(f_title).height()),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._title)
        y += QFontMetricsF(f_title).height() + 6

        f_desc = theme.font(11, 400, 0.3)
        p.setFont(f_desc)
        p.setPen(theme.rgba(theme.TEXT_FAINT, 0.85))
        p.drawText(QRectF(x, y, rect.width() - 40, 34),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
                   | Qt.TextFlag.TextWordWrap,
                   self._desc)

        # 右下角箭头：悬停时右移 3px
        cx = rect.right() - 24 + 3 * h
        cy = rect.bottom() - 22
        pen = QPen(theme.rgba(theme.GOLD, 0.35 + 0.5 * h))
        pen.setWidthF(1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawLine(int(cx - 3), int(cy - 5), int(cx + 2), int(cy))
        p.drawLine(int(cx + 2), int(cy), int(cx - 3), int(cy + 5))
        p.end()
