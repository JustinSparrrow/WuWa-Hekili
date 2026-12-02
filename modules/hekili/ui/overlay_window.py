"""
游戏内悬浮窗：Hekili 风格的极简横向技能队列（仅保留 4 个技能格）。

视觉结构（自左向右）
------------------
    [历史]  [  当前  ]  [下一个]  [未来]
"""

from __future__ import annotations

from PySide6.QtCore import (QEasingCurve, QParallelAnimationGroup, QPoint,
                            QPropertyAnimation, QRect, QRectF, Qt, Signal)
from PySide6.QtGui import QAction, QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QMainWindow, QMenu, QWidget

import app.ui.theme as theme
from app.ui.widgets import ActionWidget, get_cached_pixmap
from modules.hekili.utils.character_meta import name_cn
from modules.hekili.utils.config_manager import config

# ============================================================ 尺寸常量
MARGIN = 20              # 四周留白，给右侧新格滑入与当前格柔光留空间
CONTENT_W, CONTENT_H = 260, 92

# 四个技能格相对内容区左上角的几何
GEO_HIS = QRect(0, 24, 44, 44)
GEO_CUR = QRect(50, 0, 92, 92)
GEO_NXT = QRect(150, 16, 60, 60)
GEO_FUT = QRect(216, 24, 44, 44)

# 静止态的格子透明度：由近到远逐级压低
OP_HIS, OP_CUR, OP_NXT, OP_FUT = 0.45, 1.0, 0.85, 0.60
OP_IDLE = 0.84       # 未激活时整体亮度


class ParallelTrackWindow(QWidget):
    """
    并行轨小窗：只在剧本真出现"可同时按"支线时才显示在当前格上方。
    """

    MARGIN = 12
    PANEL_W, PANEL_H = 248, 56
    OFFSET_Y = -8       # 负数 = 浮在主窗上方

    def __init__(self, parent=None):
        super().__init__(
            parent,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFixedSize(self.PANEL_W + self.MARGIN * 2,
                          self.PANEL_H + self.MARGIN * 2)

        self._slot = {}
        self._icon_pm = None
        self._btn_pm = None
        self._plate = None
        self._theme_gen = -1

    def set_slot(self, slot):
        """填入支线那一步的数据。"""
        self._slot = slot or {}
        icon = self._slot.get("icon_path")
        btn = self._slot.get("btn_path")
        self._icon_pm = get_cached_pixmap(icon) if icon else None
        self._btn_pm = get_cached_pixmap(btn) if btn else None
        self.update()

    def _build_plate(self):
        dpr = self.devicePixelRatioF() or 1.0
        pm = QPixmap(int(self.width() * dpr), int(self.height() * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)

        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.MARGIN, self.MARGIN, self.PANEL_W, self.PANEL_H)
        theme.draw_panel(p, rect, radius=18, shadow_spread=10, shimmer=True)

        bar = QRectF(rect.left() + 13, rect.center().y() - 13, 3, 26)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.rgba(theme.CYAN, 0.85))
        p.drawPath(theme.squircle(bar, 1.5))
        p.end()

        self._plate = pm
        self._theme_gen = theme.generation()

    def paintEvent(self, event):
        if self._plate is None or self._theme_gen != theme.generation():
            self._build_plate()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.drawPixmap(0, 0, self._plate)

        rect = QRectF(self.MARGIN, self.MARGIN, self.PANEL_W, self.PANEL_H)

        # ---- 图标 ----
        icon_rect = QRectF(rect.left() + 26, rect.top() + 9, 38, 38)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.TILE_PLATE))
        p.drawPath(theme.squircle(icon_rect, 11))
        if self._icon_pm is not None and not self._icon_pm.isNull():
            p.save()
            p.setClipPath(theme.squircle(icon_rect, 11))
            scale = max(icon_rect.width() / self._icon_pm.width(),
                        icon_rect.height() / self._icon_pm.height())
            p.translate(icon_rect.center())
            p.scale(scale, scale)
            p.drawPixmap(-self._icon_pm.width() / 2, -self._icon_pm.height() / 2, self._icon_pm)
            p.restore()
        pen = QPen(theme.rgba(theme.CYAN, 0.55))
        pen.setWidthF(1.0)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(theme.squircle(icon_rect, 11))

        # ---- 标题 / 动作名 ----
        p.setFont(theme.font(10.5, 600, 1.2))
        p.setPen(theme.rgba(theme.CYAN, 0.80))
        p.drawText(QRectF(rect.left() + 74, rect.top() + 8, 120, 13),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "可同时按")

        desc = self._display_desc()
        p.setFont(theme.font(13.5, 600))
        p.setPen(QColor(theme.IVORY))
        p.drawText(QRectF(rect.left() + 74, rect.top() + 24, 110, 20),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   theme.elide(desc, theme.font(13, 600), 110))

        # ---- 按键帽 ----
        if self._btn_pm is not None and not self._btn_pm.isNull():
            k = 22.0
            krect = QRectF(rect.right() - 13 - k, rect.center().y() - k / 2, k, k)
            p.setBrush(theme.rgba("#05070A", 0.82))
            p.setPen(QPen(theme.rgba("#FFFFFF", 0.20), 1.0))
            p.drawPath(theme.squircle(krect, 7))
            inner = krect.adjusted(3.5, 3.5, -3.5, -3.5)
            p.save()
            scale = min(inner.width() / self._btn_pm.width(),
                        inner.height() / self._btn_pm.height())
            p.translate(inner.center())
            p.scale(scale, scale)
            p.drawPixmap(-self._btn_pm.width() / 2, -self._btn_pm.height() / 2, self._btn_pm)
            p.restore()

        p.end()

    def _display_desc(self):
        slot = self._slot
        desc = slot.get("desc", "") or ""
        if slot.get("type") in ("intro", "swap"):
            target = name_cn(slot.get("char_name", ""))
            if target:
                return f"切 · {target}"
        return desc

    def follow(self, main_window):
        """贴到主窗当前格上方；主窗太靠屏幕顶时改放到下方。"""
        anchor = main_window.pos() + QPoint(MARGIN + GEO_CUR.x() - 24,
                                            MARGIN + GEO_CUR.y())

        x = anchor.x()
        y = anchor.y() - self.height() + self.OFFSET_Y
        if y < 0:
            y = main_window.pos().y() + main_window.height() - MARGIN + 4

        screen = QApplication.screenAt(QPoint(x + self.width() // 2, y))
        if screen is not None:
            avail = screen.availableGeometry()
            x = max(avail.left() + 4, min(x, avail.right() - self.width() - 4))

        self.move(x, y)

    def showEvent(self, event):
        self._plate = None
        super().showEvent(event)


class HekiliOverlay(QMainWindow):
    """
    游戏内的极简透明悬浮窗（仅 4 个技能格）。

    推进时所有格子整体左移一档，最右侧补入新的一格，最左侧在历史位原地缩小淡出。
    """

    open_settings_signal = Signal()
    return_to_menu_signal = Signal()

    SLOT_COUNT = 4        # 屏幕上同时可见的格子数
    ANIM_MS = 240         # 滑动动画时长，越短越跟手

    def __init__(self):
        super().__init__()
        self.setWindowTitle("WuWa Hekili Overlay")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        self.setFixedSize(CONTENT_W + MARGIN * 2, CONTENT_H + MARGIN * 2)

        old_x = config.get("settings.window_x", 100)
        old_y = config.get("settings.window_y", 100)
        self.move(old_x, old_y)
        self._drag_pos = QPoint()

        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.show_context_menu)

        self.central_widget = QWidget()
        self.setCentralWidget(self.central_widget)

        self._active = False
        self._opacity = OP_IDLE

        self.widgets = []           # 当前在台上的格子：[历史, 当前, 下一个, 未来]
        self.exiting_widget = None  # 本轮淡出、待回收的格子
        self._pool = []             # 空闲格子池
        self.parallel_win = None    # 并行轨小窗（懒创建）

        self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_anim.setDuration(200)
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(self._opacity)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._setup_animation()
        theme.bus.changed.connect(self._on_theme_changed)

    # ============================================================ 动画对象池

    def _setup_animation(self):
        easing = QEasingCurve(QEasingCurve.Type.OutExpo)
        self._anim_group = QParallelAnimationGroup(self)
        self._animators = []

        for _ in range(self.SLOT_COUNT + 1):
            anim_geo = QPropertyAnimation(self._anim_group)
            anim_geo.setPropertyName(b"geometry")
            anim_geo.setDuration(self.ANIM_MS)
            anim_geo.setEasingCurve(easing)
            self._anim_group.addAnimation(anim_geo)

            anim_op = QPropertyAnimation(self._anim_group)
            anim_op.setPropertyName(b"opacity")
            anim_op.setDuration(self.ANIM_MS)
            anim_op.setEasingCurve(easing)
            self._anim_group.addAnimation(anim_op)

            self._animators.append((anim_geo, anim_op))

        self._anim_group.finished.connect(self._on_anim_finished)

    def _stop_anim(self):
        if self._anim_group.state() == QParallelAnimationGroup.State.Running:
            self._anim_group.stop()

    # ============================================================ 格子池

    def _take_widget(self):
        if self._pool:
            w = self._pool.pop()
        else:
            w = ActionWidget(self.central_widget)
        w.show()
        return w

    def _recycle_widget(self, widget):
        widget.hide()
        self._pool.append(widget)

    def _drop_exiting(self):
        if self.exiting_widget is not None:
            self._recycle_widget(self.exiting_widget)
            self.exiting_widget = None

    # ================================================================ 对外接口

    def update_ui(self, visual_data, is_advance=False, is_rollback=False,
                  parallel_slot=None, meta=None):
        """
        刷新悬浮窗。
        保留 meta 参数以兼容外部调用，极简版不再渲染右侧文字。
        """
        data = list(visual_data) if visual_data else []
        while len(data) < self.SLOT_COUNT:
            data.append({})

        self._stop_anim()
        self._drop_exiting()

        if not is_advance or is_rollback or len(self.widgets) < self.SLOT_COUNT:
            self._rebuild(data)
        else:
            self._slide(data)

        self._sync_parallel_track(parallel_slot)

    # ------------------------------------------------------------ 状态

    def set_active(self, active):
        """未激活时整体稍微压暗，激活后恢复全亮。"""
        active = bool(active)
        if active == self._active:
            return
        self._active = active
        self._opacity = 1.0 if active else OP_IDLE
        if self._fade_anim.state() == QPropertyAnimation.State.Running:
            self._fade_anim.setEndValue(self._opacity)
        else:
            self.setWindowOpacity(self._opacity)

    def play_activate(self):
        """激活瞬间：当前格放一圈金色波纹。"""
        if len(self.widgets) > 1:
            self.widgets[1].set_activated_style()

    def flash_reject(self, reason=""):
        if len(self.widgets) > 1:
            self.widgets[1].flash_reject(reason)

    def update_gate_progress(self, remain, total):
        if len(self.widgets) <= 1:
            return
        ratio = (remain / total) if total > 0 else 0.0
        self.widgets[1].set_gate_progress(ratio)

    # ------------------------------------------------------------ 瞬间重排

    def _rebuild(self, data):
        tiers = ("history", "current", "next", "far")
        geos = (GEO_HIS, GEO_CUR, GEO_NXT, GEO_FUT)
        ops = (OP_HIS, OP_CUR, OP_NXT, OP_FUT)

        while len(self.widgets) > self.SLOT_COUNT:
            self._recycle_widget(self.widgets.pop())

        for i in range(self.SLOT_COUNT):
            if i < len(self.widgets):
                w = self.widgets[i]
            else:
                w = self._take_widget()
                self.widgets.append(w)

            w.set_data(data[i])
            w.set_gate_progress(0.0)
            self._apply_geo(w, geos[i], ops[i])
            w.update_style(data[i].get("variant"), i == 1,
                           data[i].get("parallel_hint", False), tier=tiers[i])
            w.show()

    def _apply_geo(self, widget, geo: QRect, opacity: float):
        widget.setGeometry(geo.translated(MARGIN, MARGIN))
        widget.set_opacity(opacity)

    # -------------------------------------------------------------- 滑动动画

    def _slide(self, data):
        w_his = self.widgets[0]  # 原历史 -> 淡出
        w_out = self.widgets[1]  # 原当前 -> 变历史
        w_cur = self.widgets[2]  # 原下一个 -> 变当前
        w_nxt = self.widgets[3]  # 原未来 -> 变下一个

        w_fut = self._take_widget()
        w_fut.set_data(data[3])
        w_fut.update_style(data[3].get("variant"), False,
                           data[3].get("parallel_hint", False), tier="far")
        w_fut.setGeometry(QRect(GEO_FUT.x() + 10, GEO_FUT.y() - 4,
                                GEO_FUT.width() + 8, GEO_FUT.height() + 8)
                          .translated(MARGIN, MARGIN))
        w_fut.set_opacity(0.0)

        w_out.set_data(data[0])
        w_cur.set_data(data[1])
        w_nxt.set_data(data[2])
        w_out.update_style(data[0].get("variant"), False,
                           data[0].get("parallel_hint", False), tier="history")
        w_cur.update_style(data[1].get("variant"), True,
                           data[1].get("parallel_hint", False), tier="current")
        w_nxt.update_style(data[2].get("variant"), False,
                           data[2].get("parallel_hint", False), tier="next")

        for w in (w_out, w_cur, w_nxt, w_fut):
            w.set_gate_progress(0.0)

        self.exiting_widget = w_his
        self.widgets = [w_out, w_cur, w_nxt, w_fut]

        targets = [
            (w_his, GEO_HIS.adjusted(2, 2, -8, -8), 0.0),
            (w_out, GEO_HIS, OP_HIS),
            (w_cur, GEO_CUR, OP_CUR),
            (w_nxt, GEO_NXT, OP_NXT),
            (w_fut, GEO_FUT, OP_FUT),
        ]

        for (anim_geo, anim_op), (widget, end_geo, end_op) in zip(self._animators, targets):
            end_rect = QRect(end_geo).translated(MARGIN, MARGIN)

            anim_geo.setTargetObject(widget)
            anim_geo.setStartValue(widget.geometry())
            anim_geo.setEndValue(end_rect)

            anim_op.setTargetObject(widget)
            anim_op.setStartValue(widget.get_opacity())
            anim_op.setEndValue(end_op)

        self._anim_group.start()

    def _on_anim_finished(self):
        self._drop_exiting()

    # ============================================================ 主题

    def _on_theme_changed(self):
        if self.parallel_win is not None:
            self.parallel_win._plate = None
        for w in self.widgets:
            w.update()

    # ============================================================ 并行轨

    def _sync_parallel_track(self, slot):
        if not slot:
            self._hide_parallel_track()
            return

        if self.parallel_win is None:
            self.parallel_win = ParallelTrackWindow()

        self.parallel_win.set_slot(slot)
        self.parallel_win.follow(self)
        if not self.parallel_win.isVisible():
            self.parallel_win.show()

    def _hide_parallel_track(self):
        if self.parallel_win is not None and self.parallel_win.isVisible():
            self.parallel_win.hide()

    # ================================================================ 右键菜单

    def show_context_menu(self, pos):
        menu = QMenu(self)
        menu.setWindowFlags(menu.windowFlags()
                            | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.NoDropShadowWindowHint)
        menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        menu.setStyleSheet(theme.menu_qss())

        settings_action = QAction("按键设置", self)
        settings_action.triggered.connect(lambda: self.open_settings_signal.emit())
        menu.addAction(settings_action)

        day_action = QAction("日间模式", self)
        day_action.setCheckable(True)
        day_action.setChecked(theme.current() == "light")
        day_action.toggled.connect(self._toggle_day_mode)
        menu.addAction(day_action)

        return_action = QAction("停止并返回主菜单", self)
        return_action.triggered.connect(lambda: self.return_to_menu_signal.emit())
        menu.addAction(return_action)

        menu.addSeparator()

        exit_action = QAction("退出程序", self)
        exit_action.triggered.connect(QApplication.instance().quit)
        menu.addAction(exit_action)

        menu.exec(self.mapToGlobal(pos))

    def _toggle_day_mode(self, on: bool):
        theme.apply("light" if on else "dark")
        config.update_setting("settings.theme", theme.current())

    # ================================================================== 拖拽

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def moveEvent(self, event):
        super().moveEvent(event)
        if self.parallel_win is not None and self.parallel_win.isVisible():
            self.parallel_win.follow(self)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            current_pos = self.pos()
            config.update_settings({
                "settings.window_x": current_pos.x(),
                "settings.window_y": current_pos.y(),
            })
            event.accept()

    # ------------------------------------------------------------ 生命周期

    def _clamp_to_screen(self):
        screen = QApplication.screenAt(self.geometry().center()) or QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        x = max(avail.left() + 4, min(self.x(), avail.right() - self.width() - 4))
        y = max(avail.top() + 4, min(self.y(), avail.bottom() - self.height() - 4))
        if (x, y) != (self.x(), self.y()):
            self.move(x, y)

    def showEvent(self, event):
        self._clamp_to_screen()
        super().showEvent(event)

        self.setWindowOpacity(0.0)
        self._fade_anim.stop()
        self._fade_anim.setEndValue(self._opacity)
        self._fade_anim.start()

    def hideEvent(self, event):
        self._hide_parallel_track()
        super().hideEvent(event)

    def closeEvent(self, event):
        self._hide_parallel_track()
        if self.parallel_win is not None:
            self.parallel_win.deleteLater()
            self.parallel_win = None
        super().closeEvent(event)