"""
配装计算（calc）的模块页面。

为什么是"表单 + 网页"
--------------------
计算结果是**表格和对比**（面板拆解、每把武器的差距、每个乘区的来源），
用 Qt 控件重画一遍等于把 `calc/render/report.py` 那套 HTML 再实现一次，
而且以后改样式要改两处。

所以这里只做两件事：
    · 表单：选角色 / 武器 / 声骸 / 打法，给即时数字（不用开浏览器就能看）
    · 按钮：需要细看时生成完整 HTML，用系统浏览器打开

不用 QWebEngineView 嵌网页 —— 那会把打包体积抬高 100MB 以上，
而"打开浏览器"这件事用户本来就有。
"""

from __future__ import annotations

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QGridLayout,
                               QHBoxLayout, QLabel, QPushButton, QSpinBox,
                               QVBoxLayout)

import ui.theme as theme
from calc import api as calc_api
from shell.page import Page
from shell.widgets import h1, hint
from ui.card import Card

NO_ECHO = "（不配声骸）"
NO_FOCUS = "（不指定打法）"


class CalcPage(Page):
    title = "配装计算"
    subtitle = "面板与伤害期望；点「生成完整网页」看逐项拆解"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._loaded = False
        self._populating = False

        row = QHBoxLayout()
        row.setSpacing(14)

        # ---------------- 左：参数 ----------------
        left = Card(padding=16, spacing=8)
        left.body.addWidget(h1("参数"))

        self.cb_char = QComboBox()
        self.cb_char.currentTextChanged.connect(self._on_character_changed)
        left.body.addWidget(self._label("角色"))
        left.body.addWidget(self.cb_char)

        self.cb_weapon = QComboBox()
        self.cb_weapon.currentTextChanged.connect(lambda *_: self._auto_calc())
        left.body.addWidget(self._label("武器"))
        left.body.addWidget(self.cb_weapon)

        self.cb_echo = QComboBox()
        self.cb_echo.currentTextChanged.connect(lambda *_: self._auto_calc())
        left.body.addWidget(self._label("声骸套装"))
        left.body.addWidget(self.cb_echo)

        self.cb_focus = QComboBox()
        self.cb_focus.currentTextChanged.connect(lambda *_: self._auto_calc())
        left.body.addWidget(self._label("打法（看哪类技能）"))
        left.body.addWidget(self.cb_focus)

        # 倍率 / 链数：两个「标签在上、控件在下」的小列，
        # 不要横着排四个控件 —— 那样中文字段名会被挤成半行
        line = QHBoxLayout()
        line.setSpacing(12)

        col_motion = QVBoxLayout()
        col_motion.setSpacing(2)
        col_motion.addWidget(self._label("技能倍率"))
        self.sp_motion = QDoubleSpinBox()
        self.sp_motion.setRange(1, 9999)
        self.sp_motion.setValue(100)
        self.sp_motion.setSuffix(" %")
        self.sp_motion.setDecimals(0)
        self.sp_motion.valueChanged.connect(self._auto_calc)
        col_motion.addWidget(self.sp_motion)
        line.addLayout(col_motion, 1)

        col_chain = QVBoxLayout()
        col_chain.setSpacing(2)
        col_chain.addWidget(self._label("共鸣链"))
        self.sp_chain = QSpinBox()
        self.sp_chain.setRange(0, 6)
        self.sp_chain.setPrefix("第 ")
        self.sp_chain.setSuffix(" 链")
        self.sp_chain.valueChanged.connect(self._auto_calc)
        col_chain.addWidget(self.sp_chain)
        line.addLayout(col_chain, 1)

        left.body.addLayout(line)

        left.body.addSpacing(6)
        self.btn_calc = QPushButton("计算")
        self.btn_calc.setObjectName("Primary")
        self.btn_calc.setMinimumHeight(36)
        self.btn_calc.clicked.connect(self._on_calc)
        left.body.addWidget(self.btn_calc)

        self.btn_page = QPushButton("生成完整网页")
        self.btn_page.clicked.connect(self._on_make_page)
        left.body.addWidget(self.btn_page)

        left.body.addStretch(1)
        row.addWidget(left, 2)

        # ---------------- 右：结果 ----------------
        right = Card(padding=18, spacing=10)
        right.body.addWidget(h1("结果"))

        self.lab_total = QLabel("—")
        f = self.lab_total.font()
        f.setPointSizeF(30)
        self.lab_total.setFont(f)
        # 颜色不能写死成 #E8C88C：那是夜间主题的金色，
        # 日间主题下压在白底上几乎看不见。必须跟着 theme.GOLD 走，
        # 而且内联 QSS 不会自动换，主题一变要重新刷一次。
        self._apply_total_color()
        theme.bus.changed.connect(self._apply_total_color)
        right.body.addWidget(self.lab_total)
        right.body.addWidget(hint("期望伤害（含暴击期望、防御与抗性）"))

        # 明细用两列网格，不用空格对齐 —— 比例字体下空格宽度不等，
        # 中文标签 + 数字混排会歪得很明显
        self._rows_grid = QGridLayout()
        self._rows_grid.setHorizontalSpacing(16)
        self._rows_grid.setVerticalSpacing(5)
        self._rows_grid.setColumnStretch(0, 0)
        self._rows_grid.setColumnStretch(1, 1)
        right.body.addLayout(self._rows_grid)

        self.lab_note = hint("")
        right.body.addWidget(self.lab_note)
        right.body.addStretch(1)
        row.addWidget(right, 3)

        self.body.addLayout(row)

    # ------------------------------------------------------------ 小工具

    def _apply_total_color(self) -> None:
        """大数字的颜色跟着主题走（内联 QSS 不会自动跟随 palette）。"""
        self.lab_total.setStyleSheet(f"color: {theme.GOLD};")

    @staticmethod
    def _label(text: str) -> QLabel:
        lab = QLabel(text)
        lab.setObjectName("Hint")
        return lab

    # ------------------------------------------------------------ 数据

    def on_show(self) -> None:
        """第一次显示时灌选项。之后不重灌，避免用户选的被冲掉。"""
        if self._loaded:
            return

        # 灌选项期间把开关关掉：往 QComboBox 里 addItem 会触发 currentTextChanged，
        # 那时武器列表还没填完，会先白算一遍（还可能算出武器不匹配的错）
        self._populating = True

        self.cb_focus.addItem(NO_FOCUS)
        self.cb_focus.addItems(calc_api.damage_types())

        self.cb_echo.addItem(NO_ECHO)
        self.cb_echo.addItems(calc_api.list_echo_sets())

        names = [c.name_cn for c in calc_api.list_characters()]
        self.cb_char.blockSignals(True)
        self.cb_char.addItems(names)
        self.cb_char.blockSignals(False)
        if names:
            self._on_character_changed(names[0])

        self._populating = False
        self._loaded = True
        # 先算一遍：进页面就是一片空白的话，用户不知道这几个框有没有生效
        self._on_calc()

    def _on_character_changed(self, name: str) -> None:
        if not name:
            return
        self.cb_weapon.blockSignals(True)
        self.cb_weapon.clear()
        self.cb_weapon.addItems([w.name_cn for w in calc_api.list_weapons(name)])
        self.cb_weapon.blockSignals(False)
        self._auto_calc()

    def _auto_calc(self, *_) -> None:
        """选项一变就重算。加载过程中不响。"""
        if self._loaded and not self._populating:
            self._on_calc()

    # ------------------------------------------------------------ 动作

    def _params(self) -> dict:
        echo = self.cb_echo.currentText()
        focus = self.cb_focus.currentText()
        return {
            "character": self.cb_char.currentText(),
            "weapon": self.cb_weapon.currentText() or None,
            "echo_set": None if echo in ("", NO_ECHO) else echo,
            "focus": None if focus in ("", NO_FOCUS) else focus,
            "motion": float(self.sp_motion.value()),
            "chain": int(self.sp_chain.value()),
        }

    def _set_rows(self, rows: list[tuple[str, str]]) -> None:
        """重建明细网格。每次清空重填，行数不固定（换了打法行会变）。"""
        while self._rows_grid.count():
            item = self._rows_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        for r, (name, value) in enumerate(rows):
            key = QLabel(name)
            key.setObjectName("Hint")
            val = QLabel(value)
            val.setObjectName("RowName")
            val.setAlignment(Qt.AlignmentFlag.AlignRight
                             | Qt.AlignmentFlag.AlignVCenter)
            val.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse)
            self._rows_grid.addWidget(key, r, 0)
            self._rows_grid.addWidget(val, r, 1)

    def _on_calc(self):
        p = self._params()
        r = calc_api.summarize(p["character"], p["weapon"],
                               echo_set=p["echo_set"], focus=p["focus"],
                               motion=p["motion"], chain=p["chain"])
        if not r.get("ok"):
            self.lab_total.setText("—")
            self._set_rows([])
            self.lab_note.setText(r.get("reason", "计算失败"))
            return

        self.lab_total.setText(f"{r['total']:,.0f}")
        self._set_rows([
            ("攻击", f"{r['atk']:,.1f}"),
            ("白值", f"{r['base_atk']:.0f}"),
            ("暴击率", f"{r['crit_rate']:.1f}%"),
            ("暴击伤害", f"{r['crit_dmg']:.1f}%"),
            ("暴击期望", f"×{r['crit_mult']:.3f}"),
            ("伤害归属", f"{r.get('focus') or '—'} / {r.get('element') or '—'}"),
        ])

        notes = []
        if p["echo_set"]:
            notes.append("声骸按「满档」假设：5 槽副词条全取最高档，"
                         "套装 5 件效果当常驻 —— 这是上限，不是现实值。")
        if not p["focus"]:
            notes.append("没指定打法时，限定某类技能的增伤一律不计入。")
        self.lab_note.setText("\n".join(notes))

    def _on_make_page(self):
        p = self._params()
        path = calc_api.make_page(p["character"], p["weapon"])
        if not path:
            self.lab_note.setText("页面生成失败，看控制台日志")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        self.lab_note.setText(f"已生成并在浏览器打开：\n{path}")
