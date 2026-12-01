"""
首页：一个入口页，不承载任何功能。

上面回答"我上次打的是哪个轴"，下面给两个模块的入口。
**不做导航** —— 导航在左侧常驻栏里，首页再放一遍会让人以为有两套。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QVBoxLayout, QWidget)

from modules.hekili import api as hekili_api
from app.page import Page
from app.ui.page_widgets import AvatarRow, ModuleTile, h1, hint, muted
from app.ui.card import Card


class HomePage(Page):
    title = "开始"
    subtitle = "上次用的轴，以及两个模块的入口"

    #: 点了某张入口卡，交给外壳去切页
    open_module = Signal(str)
    #: 首页直接开打：带剧本路径，外壳负责切页 + 启动
    start_routine = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)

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

        # ---------------- 数据状态 ----------------
        # 不是为了好看：这几个数回答的是"我的库是不是空的/是不是没导进来"。
        # 数据没接上时的表现是"能点但点进去什么都没有"，比报错更难查。
        self._stats_card = Card(padding=14, spacing=6)
        self._stats_card.body.addWidget(h1("数据"))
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
            return

        self._hero_title.setText("上次使用")
        self._name.setText(r["name"])
        self._steps.setText(f"启动轴 {r['opener']} 步  ·  循环轴 {r['loop']} 步"
                            f"  ·  {' / '.join(r['team'])}")
        self._empty_hint.hide()
        self._btn_continue.setEnabled(True)
        self._avatars_layout.addWidget(AvatarRow(r["team"][:3], 64))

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
                   "icon": "skill_icon", "routine": "routine"}
        for key, table in mapping.items():
            n = inv.get(table)
            self._stat_labels[key].setText(f"{n:,}" if isinstance(n, int) else "—")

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
