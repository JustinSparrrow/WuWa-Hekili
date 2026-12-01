"""
连招提示（hekili）的模块页面。

页面负责"挑哪条轴、看它的状态"，真正的战斗链路在 `hekili.controller`。
两者用信号解耦：页面只喊"要打这个"，起不起、什么时候起由外壳决定。

**编辑轴走网页**（`shell.axis_editor` → `axis.serve`）：本地起一个只监听
127.0.0.1 的服务，浏览器里排轴、存回 `configs/routines/`，存完这个页面刷新。
以前那个黑话对话框（`hekili/ui/routine_uploader.py`）已经不用了 ——
它只能敲字母，看不到倍率，也表达不了"具体是哪一招"。

剩下的独立窗口（悬浮窗 / 按键设置 / 素材工坊）仍然留在 `hekili/ui/`：
它们的显示时机跟着模块内部状态走，屏幕位置也是固定的，
塞进这个页面反而会挤变形。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPushButton)

from modules.hekili import api as hekili_api
from modules.hekili.controller import HekiliController
from app.bridges import axis_editor
from app.page import Page
from app.ui.page_widgets import h1, hint, muted
from app.ui.card import Card

ROLE_NAME = Qt.ItemDataRole.UserRole


def _nice_time(iso: str | None) -> str:
    """
    `2026-10-25T04:33:34` → `2026-10-25 04:33`。

    库里存的是 `isoformat(timespec="seconds")`，直接显示那个 `T` 很难读；
    秒对"这条轴什么时候改的"也没有信息量。
    """
    if not iso:
        return "—"
    return iso.replace("T", " ")[:16]


class HekiliPage(Page):
    title = "连招提示"
    subtitle = "选一条轴进入实战；按键时逐格提示下一步"

    #: 请求开打（带剧本文件路径），由外壳接住
    start_routine = Signal(str)

    def __init__(self, controller: HekiliController, parent=None):
        super().__init__(parent)
        self._controller = controller
        self._routines: list = []

        row = QHBoxLayout()
        row.setSpacing(14)

        # ---------------- 左：轴列表 ----------------
        left = Card(padding=14, spacing=8)
        head = QHBoxLayout()
        head.addWidget(h1("我的轴"))
        head.addStretch(1)
        self._btn_new = QPushButton("新建轴")
        self._btn_new.clicked.connect(self._on_new)
        head.addWidget(self._btn_new)
        left.body.addLayout(head)

        self._list = QListWidget()
        self._list.setMinimumWidth(360)
        self._list.currentItemChanged.connect(lambda *_: self._refresh_detail())
        self._list.itemDoubleClicked.connect(lambda *_: self._on_start())
        left.body.addWidget(self._list, 1)

        left.body.addWidget(hint("双击直接开始；停用的轴排在后面，不会自动开打。"))
        row.addWidget(left, 3)

        # ---------------- 右：详情 + 操作 ----------------
        right = Card(padding=16, spacing=10)
        self._detail_name = QLabel("")
        self._detail_name.setObjectName("H1")
        self._detail_meta = muted("")
        self._detail_state = hint("")
        right.body.addWidget(self._detail_name)
        right.body.addWidget(self._detail_meta)
        right.body.addWidget(self._detail_state)

        self._btn_start = QPushButton("开始实战")
        self._btn_start.setObjectName("Primary")
        self._btn_start.setMinimumHeight(38)
        self._btn_start.clicked.connect(self._on_start)
        right.body.addSpacing(4)
        right.body.addWidget(self._btn_start)

        self._btn_edit = QPushButton("编辑这条轴")
        self._btn_edit.clicked.connect(self._on_edit)
        right.body.addWidget(self._btn_edit)
        right.body.addWidget(hint("编辑在浏览器里进行：拖具体动作、看得见倍率，"
                                  "存完自动回到这个列表"))

        self._btn_toggle = QPushButton("停用")
        self._btn_toggle.clicked.connect(self._on_toggle)
        right.body.addWidget(self._btn_toggle)

        right.body.addSpacing(8)
        right.body.addWidget(hint("以下不常用，单独开窗口"))
        self._btn_settings = QPushButton("按键绑定")
        self._btn_settings.clicked.connect(self._controller.show_settings)
        right.body.addWidget(self._btn_settings)

        self._factory_win = None
        self._btn_factory = QPushButton("素材工坊")
        self._btn_factory.clicked.connect(self._on_open_factory)
        right.body.addWidget(self._btn_factory)

        right.body.addStretch(1)
        row.addWidget(right, 2)

        self.body.addLayout(row)

    # ------------------------------------------------------------ 刷新

    def on_show(self) -> None:
        """
        每次切进来重新读库 —— 可能刚在编辑器里存了一条新轴。

        先跑一次磁盘 → 库的同步：用户可能在资源管理器里直接删/改了 JSON，
        那才是剧本的唯一事实源，库只是索引。
        """
        hekili_api.sync_routines()
        current = self._current_name()
        self._routines = hekili_api.list_routines()
        self._list.blockSignals(True)
        self._list.clear()

        for r in self._routines:
            item = QListWidgetItem(self._label_for(r))
            item.setData(ROLE_NAME, r.name)
            self._list.addItem(item)

        self._list.blockSignals(False)

        # 尽量停在原来那条上；找不到了就选第一条
        target = 0
        for i in range(self._list.count()):
            if self._list.item(i).data(ROLE_NAME) == current:
                target = i
                break
        if self._list.count():
            self._list.setCurrentRow(target)
        self._refresh_detail()

    def _label_for(self, r) -> str:
        """一行列表文字：名字 + 状态后缀。"""
        flags = []
        if not getattr(r, "is_active", True):
            flags.append("已停用")
        h = hekili_api.routine_health(r)
        if not h.ok:
            why = h.reasons()
            flags.append(f"可能过时：{why[0]}" if why else "可能过时")
        suffix = f"   [{'/'.join(flags)}]" if flags else ""
        return f"{r.name}{suffix}"

    def _current_name(self) -> str | None:
        item = self._list.currentItem()
        return item.data(ROLE_NAME) if item else None

    def _current(self):
        name = self._current_name()
        return next((r for r in self._routines if r.name == name), None)

    def _refresh_detail(self) -> None:
        r = self._current()
        has = r is not None
        for btn in (self._btn_start, self._btn_edit, self._btn_toggle):
            btn.setEnabled(has)

        if not has:
            self._detail_name.setText("还没有选中")
            self._detail_meta.setText("左边列表是空的？点「新建」写第一条。")
            self._detail_state.setText("")
            return

        try:
            from modules.storage import dao
            opener, loop = dao.count_axes(r.raw)
        except Exception:                          # noqa: BLE001
            opener = loop = 0

        team = " / ".join(v for v in (r.team or {}).values() if v)
        self._detail_name.setText(r.name)
        self._detail_meta.setText(
            f"启动轴 {opener} 步  ·  循环轴 {loop} 步\n"
            f"队伍：{team or '（未配置）'}\n"
            f"最近修改：{_nice_time(r.updated_at)}")

        h = hekili_api.routine_health(r)
        problems = h.reasons()
        # 不用 ✓ / ⚠ 这类符号：字体不保证有字形，缺字时会变成方块
        self._detail_state.setText("；".join(problems) if problems else "没有发现问题")
        self._btn_toggle.setText("启用" if not getattr(r, "is_active", True) else "停用")

    # ------------------------------------------------------------ 操作

    def _on_start(self):
        r = self._current()
        if r is None:
            return
        path = hekili_api.resolve_routine_path(r.name)
        if not path:
            return
        self.start_routine.emit(path)

    def _on_edit(self):
        r = self._current()
        if r is None:
            return
        # 用网页排轴编辑器，不是老的黑话对话框：
        # 那里能拖具体动作、看得见倍率和循环起点，导出的就是运行时剧本。
        axis_editor.open_editor(r.name)

    def _on_new(self):
        axis_editor.open_editor()

    def _on_toggle(self):
        r = self._current()
        if r is None:
            return
        hekili_api.set_active(r.name, not getattr(r, "is_active", True))
        self.on_show()

    def _on_open_factory(self):
        """按需打开素材工坊（数据生产层窗口由外壳装配，不让 hekili 反向依赖 pipelines）。"""
        if self._factory_win is None:
            from pipelines.assets.window import AssetFactoryWindow
            from app.ui.widgets import clear_pixmap_cache
            self._factory_win = AssetFactoryWindow()

            def _refresh(_rel_path: str):
                clear_pixmap_cache()
                self._controller.invalidate_icons()

            self._factory_win.icon_saved.connect(_refresh)
        self._factory_win.show()
