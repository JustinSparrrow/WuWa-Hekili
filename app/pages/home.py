"""
首页：一个入口页，不承载任何重业务。

上面回答"我上次打的是哪个轴"，中间给两个模块入口，下面展示本地数据状态、
版本检查与游戏数据包热更新入口（自动后台检查，不阻塞启动）。
"""

from __future__ import annotations

import webbrowser

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QVBoxLayout, QWidget)

from app.page import Page
from app.ui.card import Card
from app.ui.page_widgets import AvatarRow, ModuleTile, h1, hint, muted
from app.update_checker import (
    DataPackInfo,
    UpdateCheckResult,
    check_updates,
    download_and_apply_datapack,
    local_data_version,
)
from app.version import APP_VERSION, RELEASES_PAGE
from modules.hekili import api as hekili_api


class _CheckThread(QThread):
    """后台静默查 GitHub Releases，避免阻塞主窗口启动。"""

    done = Signal(object)

    def run(self) -> None:
        self.done.emit(check_updates())


class _DataPackThread(QThread):
    """后台下载并热更游戏数据包。"""

    progress = Signal(str)
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, info: DataPackInfo, parent=None):
        super().__init__(parent)
        self._info = info

    def run(self) -> None:
        try:
            res = download_and_apply_datapack(
                self._info, on_progress=self.progress.emit
            )
            self.done.emit(res)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


class HomePage(Page):
    title = "开始"
    subtitle = "上次用的轴，以及两个模块的入口"

    #: 点了某张入口卡，交给外壳去切页
    open_module = Signal(str)
    #: 首页直接开打：带剧本路径，外壳负责切页 + 启动
    start_routine = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._check_thread: _CheckThread | None = None
        self._dp_thread: _DataPackThread | None = None
        self._checked_once = False
        self._last_result: UpdateCheckResult | None = None

        # ---------------- 新版本提醒条（发现新版时才显示） ----------------
        self._update_banner = Card(padding=12, spacing=6)
        banner_row = QHBoxLayout()
        banner_row.setSpacing(12)
        self._update_msg = QLabel("")
        self._update_msg.setObjectName("Gold")
        self._update_msg.setWordWrap(True)
        banner_row.addWidget(self._update_msg, 1)

        self._btn_open_release = QPushButton("前往下载")
        self._btn_open_release.setObjectName("Primary")
        self._btn_open_release.setFixedWidth(96)
        self._btn_open_release.clicked.connect(self._open_release_page)
        banner_row.addWidget(self._btn_open_release)

        self._btn_dismiss_banner = QPushButton("稍后")
        self._btn_dismiss_banner.setFlat(True)
        self._btn_dismiss_banner.setFixedWidth(56)
        self._btn_dismiss_banner.clicked.connect(self._update_banner.hide)
        banner_row.addWidget(self._btn_dismiss_banner)

        self._update_banner.body.addLayout(banner_row)
        self._update_banner.hide()
        self.body.addWidget(self._update_banner)

        # ---------------- 最近使用 ----------------
        self._hero = Card(padding=18, spacing=12)
        self._hero_title = QLabel("")
        self._hero_title.setObjectName("Gold")
        self._hero.body.addWidget(self._hero_title)

        row = QHBoxLayout()
        row.setSpacing(18)
        self._avatars_host = QWidget()
        self._avatars_layout = QVBoxLayout(self._avatars_host)
        self._avatars_layout.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self._avatars_host)

        info = QVBoxLayout()
        info.setSpacing(4)
        self._name = QLabel("")
        self._name.setObjectName("H1")
        self._steps = muted("")
        info.addStretch(1)
        info.addWidget(self._name)
        info.addWidget(self._steps)
        info.addStretch(1)
        row.addLayout(info, 1)

        self._btn_continue = QPushButton("继续实战")
        self._btn_continue.setObjectName("Primary")
        self._btn_continue.setFixedWidth(108)
        self._btn_continue.clicked.connect(self._on_continue)
        row.addWidget(self._btn_continue, 0, Qt.AlignmentFlag.AlignVCenter)

        self._empty_hint = hint("")
        self._hero.body.addWidget(self._empty_hint)
        self._hero.body.addLayout(row)
        self.body.addWidget(self._hero)

        # ---------------- 模块入口 ----------------
        tiles = QHBoxLayout()
        tiles.setSpacing(14)

        self._tile_hekili = ModuleTile(
            "连招提示", "挑一条轴，按键时逐格提示下一步该按什么。",
            tag="实战")
        self._tile_hekili.clicked.connect(lambda: self.open_module.emit("hekili"))

        self._tile_calc = ModuleTile(
            "配装计算", "选角色和武器，算面板、伤害和套装收益。",
            tag="计算")
        self._tile_calc.clicked.connect(lambda: self.open_module.emit("calc"))

        tiles.addWidget(self._tile_hekili, 1)
        tiles.addWidget(self._tile_calc, 1)
        self.body.addLayout(tiles)

        # ---------------- 数据状态 & 版本更新 ----------------
        # 不是为了好看：这几个数回答的是"我的库是不是空的/是不是没导进来"。
        self._stats_card = Card(padding=14, spacing=8)
        stats_head = QHBoxLayout()
        stats_head.setSpacing(10)
        stats_head.addWidget(h1("数据与版本"))
        self._ver_badge = hint("")
        self._ver_badge.setWordWrap(False)
        stats_head.addWidget(self._ver_badge)
        stats_head.addStretch(1)

        self._btn_hotfix_data = QPushButton("热更数据包")
        self._btn_hotfix_data.setObjectName("Primary")
        self._btn_hotfix_data.setVisible(False)
        self._btn_hotfix_data.clicked.connect(self._start_datapack_update)
        stats_head.addWidget(self._btn_hotfix_data)

        self._btn_check_update = QPushButton("检查更新")
        self._btn_check_update.clicked.connect(lambda: self._start_check(manual=True))
        stats_head.addWidget(self._btn_check_update)
        self._stats_card.body.addLayout(stats_head)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(28)
        self._stat_labels: dict[str, QLabel] = {}
        for key, name in (("char", "角色"), ("weapon", "武器"),
                          ("echo", "声骸"), ("icon", "图标"), ("routine", "轴")):
            col = QVBoxLayout()
            col.setSpacing(1)
            value = QLabel("—")
            value.setObjectName("H1")
            cap = QLabel(name)
            cap.setObjectName("Hint")
            col.addWidget(value)
            col.addWidget(cap)
            self._stat_labels[key] = value
            stats_row.addLayout(col)
        stats_row.addStretch(1)
        self._stats_card.body.addLayout(stats_row)

        self._update_status = hint("")
        self._update_status.setWordWrap(True)
        self._stats_card.body.addWidget(self._update_status)

        self.body.addWidget(self._stats_card)
        # 上下各留一份弹簧：内容少时整体居中，不会顶在上面留一大块空白
        self.body.addStretch(1)
        self.body.insertStretch(0, 1)

    # ------------------------------------------------------------ 刷新

    def on_show(self) -> None:
        self._refresh_stats()
        r = hekili_api.recent_routine()

        # 头像行每次重建：队伍可能换了，缓存反而会显示上一条轴的阵容
        while self._avatars_layout.count():
            item = self._avatars_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not r:
            self._hero_title.setText("还没有剧本")
            self._name.setText("先写一条轴")
            self._steps.setText("")
            self._empty_hint.setText("去「连招提示」新建一条，程序会把它变成时间轴。")
            self._empty_hint.show()
            self._btn_continue.setEnabled(False)
        else:
            self._hero_title.setText("上次使用")
            self._name.setText(r["name"])
            self._steps.setText(f"启动轴 {r['opener']} 步  ·  循环轴 {r['loop']} 步"
                                f"  ·  {' / '.join(r['team'])}")
            self._empty_hint.hide()
            self._btn_continue.setEnabled(True)
            self._avatars_layout.addWidget(AvatarRow(r["team"][:3], 64))

        # 首次展示时静默查一次更新（不影响启动速度，失败也不弹窗）
        if not self._checked_once:
            self._checked_once = True
            self._start_check(manual=False)

    # ------------------------------------------------------------ 交互

    def _refresh_stats(self) -> None:
        """
        库里有挂多少东西。

        直接用 `dao.inventory()`（表名 → 行数），不自己写 COUNT ——
        以后加表时这里自动就有数，不用同步改两处。
        """
        try:
            from modules.storage import dao
            inv = dao.inventory()
        except Exception:                          # noqa: BLE001
            inv = {}

        mapping = {"char": "character", "weapon": "weapon", "echo": "echo",
                   "routine": "routine"}
        for key, table in mapping.items():
            n = inv.get(table)
            self._stat_labels[key].setText(f"{n:,}" if isinstance(n, int) else "—")

        # 图标现已扁平化存放在 data/icons/{skills,avatars,general,echoes}/，
        # 不再依赖早年的 skill_icon 数据库表（该表为空会误显示 0）。
        icon_count = inv.get("skill_icon") or 0
        if not icon_count:
            try:
                from modules.storage.connection import icons_root
                root = icons_root()
                icon_count = sum(
                    1 for sub in ("skills", "avatars", "general", "echoes")
                    if (root / sub).is_dir()
                    for f in (root / sub).iterdir()
                    if f.is_file()
                )
            except Exception:                      # noqa: BLE001
                icon_count = 0
        self._stat_labels["icon"].setText(f"{icon_count:,}" if icon_count else "—")

        data_ver = local_data_version() or "—"
        self._ver_badge.setText(f"程序 v{APP_VERSION}  ·  游戏配表 {data_ver}")

    def _on_continue(self):
        r = hekili_api.recent_routine()
        if not r:
            return
        path = hekili_api.resolve_routine_path(r["name"])
        if not path:
            QMessageBox.warning(self, "找不到剧本",
                                f"库里没有「{r['name']}」的剧本内容。")
            return
        self.start_routine.emit(path)

    # ------------------------------------------------------------ 在线更新

    def _start_check(self, *, manual: bool) -> None:
        if self._check_thread is not None and self._check_thread.isRunning():
            return
        self._manual_check = manual
        self._btn_check_update.setEnabled(False)
        if manual:
            self._update_status.setText("正在连接 GitHub 检查程序与游戏数据版本…")
        t = _CheckThread(self)
        t.done.connect(self._on_check_done)
        t.start()
        self._check_thread = t

    def _on_check_done(self, res: UpdateCheckResult) -> None:
        self._btn_check_update.setEnabled(True)
        self._last_result = res

        if res.error:
            if getattr(self, "_manual_check", False):
                self._update_status.setText(f"{res.error}（可稍后重试，或直接访问 GitHub Releases）")
            return

        msgs: list[str] = []

        if res.app and res.app.has_update:
            self._update_msg.setText(
                f"发现程序新版本 v{res.app.latest}（当前 v{res.app.current}）"
                f"{' · ' + res.app.published_at if res.app.published_at else ''}"
            )
            self._update_banner.show()
            msgs.append(f"程序可升级至 v{res.app.latest}")
        else:
            self._update_banner.hide()

        if res.datapack and res.datapack.has_update:
            size_txt = f" ({res.datapack.size_bytes / 1024 / 1024:.1f} MB)" if res.datapack.size_bytes else ""
            self._btn_hotfix_data.setText(
                f"热更数据 v{res.datapack.remote_version}{size_txt}"
            )
            self._btn_hotfix_data.setVisible(True)
            msgs.append(f"游戏数据可热更至 {res.datapack.remote_version}")
        else:
            self._btn_hotfix_data.setVisible(False)

        if msgs:
            self._update_status.setText(" · ".join(msgs))
        elif getattr(self, "_manual_check", False):
            self._update_status.setText(
                f"当前已是最新版本（程序 v{APP_VERSION}，游戏配表 {local_data_version() or '—'}）。"
            )

    def _open_release_page(self) -> None:
        url = (
            self._last_result.app.url
            if self._last_result and self._last_result.app and self._last_result.app.url
            else RELEASES_PAGE
        )
        webbrowser.open(url)

    def _start_datapack_update(self) -> None:
        if not (self._last_result and self._last_result.datapack):
            return
        if self._dp_thread is not None and self._dp_thread.isRunning():
            return
        dp = self._last_result.datapack
        self._btn_hotfix_data.setEnabled(False)
        self._btn_check_update.setEnabled(False)
        self._update_status.setText(f"准备热更游戏数据包 {dp.remote_version}…")
        t = _DataPackThread(dp, self)
        t.progress.connect(self._update_status.setText)
        t.done.connect(self._on_datapack_done)
        t.failed.connect(self._on_datapack_failed)
        t.start()
        self._dp_thread = t

    def _on_datapack_done(self, info: dict) -> None:
        self._btn_hotfix_data.setEnabled(True)
        self._btn_check_update.setEnabled(True)
        self._btn_hotfix_data.setVisible(False)
        self._refresh_stats()
        # 顺手刷新本地沙盘缓存（若沙盘正在运行）
        try:
            from app.bridges import axis_editor
            axis_editor.invalidate()
        except Exception:  # noqa: BLE001
            pass
        ver = info.get("version") or "最新"
        self._update_status.setText(
            f"游戏数据已热更至 {ver}（更新 {info.get('applied', 0)} 个文件，已保留个人键位、轴与实测帧数）。"
        )

    def _on_datapack_failed(self, err: str) -> None:
        self._btn_hotfix_data.setEnabled(True)
        self._btn_check_update.setEnabled(True)
        self._update_status.setText(f"数据包热更失败：{err}")
