"""
剧本选择窗：列出 configs/routines/ 下所有连招流程。

两个入口：
    启动流程     把 json 路径发给主控，进入实战提示
    查看 / 修改  把路径发给流程编辑器，回填后可改图重存

每一行除了文件名，还显示两条轴各有多少步 —— 选轴时最想知道的就是
"这条轴有多长、要不要练"，而不是文件名里那几个字。
"""

from __future__ import annotations

import json
import os

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QPushButton, QStyle,
                               QStyledItemDelegate, QVBoxLayout, QWidget)

import hekili.ui.theme as theme
from hekili.ui.frame import GlassWindow
from hekili.utils.logger import log
from hekili.utils.paths import project_root

_META_ROLE = Qt.ItemDataRole.UserRole + 1


class _RoutineDelegate(QStyledItemDelegate):
    """自绘列表项：轴名一行、步数一行，选中时整行淡金底。"""

    def sizeHint(self, option, index):
        return QSize(0, 54)

    def paint(self, painter: QPainter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(option.rect).adjusted(2, 2, -2, -2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        if selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.rgba(theme.GOLD, 0.13))
            painter.drawPath(theme.squircle(rect, 11))
            painter.setPen(QPen(theme.rgba(theme.GOLD, 0.35), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(theme.squircle(rect, 11))
        elif hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.rgba(theme.DIVIDER, 0.04 if theme.is_dark() else 0.05))
            painter.drawPath(theme.squircle(rect, 11))

        name = index.data(Qt.ItemDataRole.DisplayRole) or ""
        meta = index.data(_META_ROLE) or ""

        name_font = theme.font(13, 600)
        painter.setFont(name_font)
        painter.setPen(theme.rgba(theme.GOLD if selected else theme.IVORY, 0.95))
        painter.drawText(rect.adjusted(14, 6, -14, -26),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         theme.elide(name, name_font, rect.width() - 30))

        painter.setFont(theme.font(10, 400, 0.4))
        painter.setPen(theme.rgba(theme.IVORY, 0.40))
        painter.drawText(rect.adjusted(14, 26, -14, -6),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, meta)

        # 选中项左侧一颗青点，比整行高亮更克制
        if selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.rgba(theme.CYAN, 0.9))
            painter.drawEllipse(QRectF(rect.left() + 5, rect.center().y() - 2, 4, 4))

        painter.restore()


class RoutineSelector(GlassWindow):
    """
    剧本选择窗。

    - routine_selected(path) 让主控启动
    - edit_requested(path)   打开编辑器回填
    """

    routine_selected = Signal(str)
    edit_requested = Signal(str)

    CONTENT_W = 450
    CONTENT_H = 432

    def __init__(self):
        super().__init__("流程选择", self.CONTENT_W, self.CONTENT_H,
                         subtitle="挑一条轴，进入实战提示")
        self.setStyleSheet(theme.window_qss())

        self._routines_dir = os.path.join(str(project_root()), "configs", "routines")

        self.list_widget = QListWidget()
        self.list_widget.setItemDelegate(_RoutineDelegate(self.list_widget))
        self.list_widget.setMouseTracking(True)
        self.list_widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list_widget.setVerticalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list_widget.itemDoubleClicked.connect(lambda _: self.on_start_clicked())
        self.body_layout.addWidget(self.list_widget, 1)

        self.empty_label = QLabel("configs/routines 里还没有剧本。\n先去「流程上传」写一条。")
        self.empty_label.setObjectName("Hint")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body_layout.addWidget(self.empty_label)

        foot = QWidget()
        foot_layout = QHBoxLayout(foot)
        foot_layout.setContentsMargins(0, 4, 0, 0)
        foot_layout.setSpacing(10)

        self.btn_edit = QPushButton("查看 / 修改")
        self.btn_edit.setMinimumSize(QSize(108, 34))
        self.btn_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_edit.clicked.connect(self.on_edit_clicked)
        foot_layout.addWidget(self.btn_edit)

        foot_layout.addStretch(1)

        self.btn_start = QPushButton("启动流程")
        self.btn_start.setObjectName("Primary")
        self.btn_start.setMinimumSize(QSize(120, 34))
        self.btn_start.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start.clicked.connect(self.on_start_clicked)
        foot_layout.addWidget(self.btn_start)

        self.body_layout.addWidget(foot)

        self.refresh_list()

    # ------------------------------------------------------------ 数据

    def showEvent(self, event):
        """每次显示都重新读一次，新建/导入的剧本立刻可见。"""
        self.refresh_list()
        super().showEvent(event)

    def refresh_list(self):
        """
        从**数据库**列剧本。

        以前是 `os.listdir`。改成查 `routine` 表的理由：
        - 文件名的字典序就是展示顺序，想按"最近用的"排只能改文件名
        - 元数据（几步、什么队）要打开每个文件才知道，列表一多就卡
        - 打包后 `configs/` 可能装在只读目录

        库里读不到（老版本没这张表 / 打包漏库）时**退回扫目录**，
        不让选择窗变成空白。
        """
        self.list_widget.clear()

        routines = []
        try:
            from storage import dao
            routines = dao.list_routines()
        except Exception as e:                    # noqa: BLE001
            log.warning(f"读库失败，退回扫目录: {e}")

        if routines:
            for r in routines:
                item = QListWidgetItem(r.name)
                desc = self._describe_routine(r)
                # 状态标记放副标题尾部：停用 / 过时都不拦着启动，
                # 但得让人一眼看见为什么它排在后面
                flag = []
                if not r.is_active:
                    flag.append("已停用")
                try:
                    from storage import dao
                    h = dao.check_routine(r)
                    if not h.ok:
                        # 带上第一条原因：「可能过时」太笼统，
                        # 用户要知道是缺角色还是脚本是空的
                        why = h.reasons()
                        flag.append(f"可能过时：{why[0]}" if why else "可能过时")
                except Exception:                 # noqa: BLE001
                    pass
                if flag:
                    desc = f"{desc}  ·  [{'/'.join(flag)}]" if desc != "—" else f"[{'/'.join(flag)}]"
                item.setData(_META_ROLE, desc)
                item.setData(Qt.ItemDataRole.UserRole, r.name)
                self.list_widget.addItem(item)
        elif os.path.isdir(self._routines_dir):
            for filename in sorted(f for f in os.listdir(self._routines_dir)
                                   if f.endswith(".json")):
                item = QListWidgetItem(os.path.splitext(filename)[0])
                item.setData(_META_ROLE,
                             self._describe(os.path.join(self._routines_dir, filename)))
                item.setData(Qt.ItemDataRole.UserRole, filename)
                self.list_widget.addItem(item)

        has_items = self.list_widget.count() > 0
        self.list_widget.setVisible(has_items)
        self.empty_label.setVisible(not has_items)
        if has_items:
            self.list_widget.setCurrentRow(0)

    @staticmethod
    def _describe_routine(r) -> str:
        """
        从库里的元数据拼副标题，**不打开文件**。

        步数一律走 `dao.count_axes` —— 以前这里自己 `len(raw["opener_script"])`，
        手写轴（只有 `original_*` 文本）会显示成 0 步，和库里存的 `step_count` 对不上。
        """
        try:
            from storage import dao
            opener, loop = dao.count_axes(r.raw)
        except Exception:                         # noqa: BLE001
            opener = loop = 0
        parts = []
        if opener or loop:
            parts.append(f"启动 {opener} 步")
            parts.append(f"循环 {loop} 步")
        elif r.step_count:
            parts.append(f"{r.step_count} 步")
        team = " / ".join(v for v in (r.team or {}).values() if v)
        if team:
            parts.append(team)
        return "  ·  ".join(parts) if parts else "—"

    @staticmethod
    def _describe(path: str) -> str:
        """库读不到时的兜底：读文件，步数同样走 `dao.count_axes`。"""
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            from storage import dao
            opener, loop = dao.count_axes(data)
            team = " / ".join(data.get("team_config", {}).values())
            parts = [f"启动 {opener} 步", f"循环 {loop} 步"]
            if team:
                parts.append(team)
            return "  ·  ".join(parts)
        except Exception:                         # noqa: BLE001
            return "读取失败"

    # ------------------------------------------------------------ 交互

    def _current_path(self):
        """
        当前选中的剧本 → 文件路径。

        优先用 `configs/routines/` 里的原文件（用户可能正在编辑器里改它）。
        原文件不在（打包后只读目录、或者轴是下载进来的只有库里有），
        就把库里的 `raw_json` 导出到临时文件 —— 保持"传路径给下游"的接口不变，
        `start_execution` / `_preflight` / director 一行都不用动。
        """
        item = self.list_widget.currentItem()
        if item is None:
            return None
        key = item.data(Qt.ItemDataRole.UserRole)

        # 1. 原文件
        candidate = os.path.join(self._routines_dir, key)
        if os.path.exists(candidate):
            return candidate

        # 2. 老路径：key 就是文件名
        try:
            from storage import dao
            r = dao.get_routine(key)
        except Exception:                         # noqa: BLE001
            r = None
        if r is None:
            return candidate                       # 交给下游报错，比这里静默返回 None 好

        if r.file_name:
            p = os.path.join(self._routines_dir, r.file_name)
            if os.path.exists(p):
                return p

        return self._export(r)

    @staticmethod
    def _export(r) -> str:
        """把库里的剧本写成临时 JSON，返回路径。"""
        import tempfile
        fd, path = tempfile.mkstemp(suffix=".json", prefix="hekili_routine_")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(r.raw, f, ensure_ascii=False, indent=2)
        log.debug(f"从库导出剧本到临时文件: {path}")
        return path

    def on_start_clicked(self):
        path = self._current_path()
        if path:
            self.routine_selected.emit(path)
            self.close()

    def on_edit_clicked(self):
        path = self._current_path()
        if path:
            self.edit_requested.emit(path)
            self.close()
