"""
配装计算（calc）的模块页面。

**这里只做入口，不做计算界面**
------------------------------
拉表的真正价值在网页里：面板拿什么算的、每把武器差多少、六段技能各多少伤害，
都是表格。用 Qt 重画一遍等于把 `calc/render/report.py` 再实现一次，
而且以后改样式要改两处。

所以这一页只有：选角色 → 打开网页。
网页里有武器下拉框，换武器是 JS 本地重算，不用回来再点一次。

**不引入 QtWebEngine**：+100MB 只为了排版，而"打开浏览器"用户本来就有。
"""

from __future__ import annotations

import os

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QLabel,
                               QPushButton)

# 外壳直接调 render —— calc 没有门面文件。
# 这一页只用到"生成页 → 打开"这一个动作，包一层 api 只是多一个文件转发，
# 内部要改名字还得改两处。calc 是纯标准库，也不存在"延迟 import 省启动时间"。
from modules.report.atlas import write as write_atlas
from modules.report.report import write_character
from modules.hekili.utils.logger import log
from app.page import Page
from app.ui.page_widgets import h1, hint
from modules.storage import dao
from app.ui.card import Card


def _flush_ui() -> None:
    """
    把"正在生成…"的提示真正刷到屏幕上。

    生成是同步的（单角色 0.1s、对比页 0.5s），不刷的话点完按钮到浏览器弹出
    之间界面完全不动，体感像没反应 —— 尤其对比页那半秒。
    """
    app = QApplication.instance()
    if app is not None:
        app.processEvents()


def _abspath(path: str | None) -> str | None:
    """
    当前两个生成函数都返回绝对路径，这里再转一次是防御 ——
    `QUrl.fromLocalFile` 对相对路径会按"当前工作目录"解析，而从 exe 快捷方式
    启动时工作目录不一定是仓库根。以后谁改了落盘位置退回相对路径，
    症状是浏览器打开一个不存在的文件，而且不报错。
    """
    return os.path.abspath(path) if path else None


class CalcPage(Page):
    title = "配装计算"
    subtitle = "选角色 → 打开网页，面板与伤害明细都在浏览器里看"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._loaded = False
        self._chars: list = []

        row = QHBoxLayout()
        row.setSpacing(14)

        # ---------------- 左：选角色 ----------------
        left = Card(padding=18, spacing=10)
        left.body.addWidget(h1("选择角色"))

        self.cb_char = QComboBox()
        self.cb_char.currentTextChanged.connect(self._on_character_changed)
        left.body.addWidget(self.cb_char)

        # 一行小字：元素 · 武器类型 · 白值。
        # 选的时候能确认自己点的是谁，不用等网页打开才发现选错。
        self.lab_meta = QLabel("")
        self.lab_meta.setObjectName("Hint")
        left.body.addWidget(self.lab_meta)

        left.body.addSpacing(8)
        self.btn_open = QPushButton("打开网页")
        self.btn_open.setObjectName("Primary")
        self.btn_open.setMinimumHeight(40)
        self.btn_open.clicked.connect(self._on_open)
        left.body.addWidget(self.btn_open)

        self.btn_atlas = QPushButton("全部角色对比")
        self.btn_atlas.clicked.connect(self._on_open_atlas)
        left.body.addWidget(self.btn_atlas)

        self.lab_status = hint("")
        left.body.addWidget(self.lab_status)
        left.body.addStretch(1)
        row.addWidget(left, 2)

        # ---------------- 右：网页里有什么 ----------------
        # 这里写的每一条都必须是真的 —— 之前写"能看加深/防御拆解"，
        # 但 report.py 只到面板和倍率，那等于骗用户点开。
        right = Card(padding=18, spacing=10)
        right.body.addWidget(h1("网页里有什么"))
        for line in (
            "换武器 —— 每把武器的面板与相对差值，切换即时重算",
            "两套面板 —— 含 / 不含技能树属性，方便对照游戏里的数字",
            "查技能 —— 常态攻击、共鸣技能、解放、回路各段的倍率与段数",
            "看共鸣链 —— 1~6 阶的效果原文与数值",
        ):
            item = QLabel(f"·  {line}")
            item.setObjectName("Muted")
            item.setWordWrap(True)
            right.body.addWidget(item)

        right.body.addSpacing(6)
        right.body.addWidget(hint(
            "伤害链（增伤 / 加深 / 防御 / 抗性）目前在命令行里算：\n"
            "python -m modules.calc.cli 散华 --dmg --focus 普攻伤害"))
        right.body.addStretch(1)
        row.addWidget(right, 3)

        self.body.addLayout(row)
        # 两张卡片贴合内容高度，不要被拉满整页 —— 内容少时下方一大片空白
        # 会显得像"还没加载完"
        self.body.addStretch(1)

    # ------------------------------------------------------------ 数据

    def on_show(self) -> None:
        """第一次显示时灌角色列表。之后不重灌，避免用户选的被冲掉。"""
        if self._loaded:
            return
        self._chars = dao.list_characters()
        names = [c.name_cn for c in self._chars]

        self.cb_char.blockSignals(True)
        self.cb_char.addItems(names)
        self.cb_char.blockSignals(False)

        self._loaded = True
        if names:
            self.cb_char.setCurrentIndex(0)
            self._on_character_changed(names[0])

    def _current_char(self):
        name = self.cb_char.currentText()
        return next((c for c in self._chars if c.name_cn == name), None)

    def _on_character_changed(self, name: str) -> None:
        ch = self._current_char()
        if ch is None:
            self.lab_meta.setText("")
            return
        self.lab_meta.setText(
            f"{ch.element or '?'} · {ch.weapon_type or '?'} · "
            f"{'★' * (ch.rarity or 0)} · 白值攻击 {ch.atk_90 or 0:.0f}")

    # ------------------------------------------------------------ 动作

    def _run(self, button: QPushButton, busy_text: str,
             fn, done_text: str) -> None:
        """
        点了按钮 → 显示进度 → 生成 → 打开浏览器。

        两个按钮只差"调哪个生成函数、提示写什么"，所以共用一个流程，
        避免各写一份 try/finally（漏一个就是按钮永久禁用、或者异常冒到
        Qt 事件循环里）。
        """
        button.setEnabled(False)
        self.lab_status.setText(busy_text)
        _flush_ui()

        path: str | None = None
        try:
            path = fn()
        except Exception:                       # noqa: BLE001
            # 生成失败只需要"提示"和"按钮能再点"。异常不兜的话会冒到 Qt 事件
            # 循环里，而打包成 windowed 之后 stderr 是 None，traceback 直接丢。
            log.exception("生成页面失败：%s", done_text)
        finally:
            button.setEnabled(True)

        if not path:
            self.lab_status.setText("生成失败，看控制台日志")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        self.lab_status.setText(f"已在浏览器打开：{done_text}")

    def _on_open(self) -> None:
        name = self.cb_char.currentText()
        if not name:
            return
        self._run(self.btn_open, "正在生成…",
                  lambda: _abspath(write_character(name)), name)

    def _on_open_atlas(self) -> None:
        self._run(self.btn_atlas, "正在生成对比页…",
                  lambda: _abspath(write_atlas()), "全部角色对比")
