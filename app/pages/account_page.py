"""
账号页：手机号 + 短信验证码登录库街区，然后把角色/声骸同步到 `data/user.db`。

为什么只有两个输入框
--------------------
库街区的角色数据只认 **App 端** token，而 App token 只能靠短信验证码换。
取码那一步（打开网页、拖滑块）**由你自己在浏览器里做** —— 我们不去模拟验证码，
那既不可靠也没必要，因为短信码 App/Web 通用。

同步仍然走子进程而不是线程：Playwright 的自带事件循环塞进 Qt 线程容易互相等待卡死，
而且子进程崩了客户端还在，重跑一次即可。代价是**打包后没有 python 可调**
（`sys.executable` 是 exe 自己），所以那种情况下按钮置灰并说明原因。
"""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton

from app.page import Page
from app.ui.page_widgets import h1, hint, muted
from modules.storage import dao
from modules.storage.connection import repo_root
from app.ui.card import Card

#: 取码说明里要给出的地址。写成常量而不是散在文案里，
#: 站点换路由时只改这一行（`/mc/home/9` 是社区首页；`/login` 是死路由）。
COMMUNITY_URL = "www.kurobbs.com/mc/home/9"


def _credential_state() -> str:
    """
    凭据状态。**不能只看文件在不在**：早期存过网页 token（对角色接口无效），
    只看存在会把"过期凭据"显示成"已登录"。

    解析走 `client.load_token_info()`，不在这里另写一份 `json.load` ——
    凭据文件的形状只有那个模块说了算。
    """
    from pipelines.kurobbs.client import TOKEN_FILE, load_token_info

    d = load_token_info()
    if d is None:
        # load_token_info 把"文件不存在"和"读不出来 / 没有 token"都归成 None，
        # 这两种对用户是不同的事，所以要再看一眼文件在不在。
        return "尚未登录" if not os.path.exists(TOKEN_FILE) else "凭据文件损坏，请重新登录"
    if d.get("kind") != "app":
        return "旧凭据无效（网页 token 读不到角色数据），请重新登录"
    when = (d.get("saved_at") or "")[:16].replace("T", " ")
    return f"已登录：{d.get('nickname') or '（未知昵称）'}　凭据存于 {when}"


def _has_app_credential() -> bool:
    """本地有 **App 端** 凭据。状态文案复用 `_credential_state()`，不重复读文件。"""
    return _credential_state().startswith("已登录")


def _worker_cmd(task: str, *extra: str) -> tuple[str, list[str]]:
    """
    构造子进程命令（源码版与打包版统一走 `main.py --worker`）。

    - 打包版：`WuWa_Hekili.exe --worker <task> ...`
    - 源码版：`python main.py --worker <task> ...`
    """
    if getattr(sys, "frozen", False):
        return sys.executable, ["--worker", task, *extra]
    return sys.executable, [str(repo_root() / "main.py"), "--worker", task, *extra]


class AccountPage(Page):
    title = "账号数据"
    subtitle = "手机号 + 短信验证码登录库街区，同步角色 / 共鸣链 / 武器 / 声骸"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._proc: QProcess | None = None
        self._verify: QProcess | None = None
        self._mode = ""

        row = QHBoxLayout()
        row.setSpacing(14)

        # ---------------- 左：登录 ----------------
        left = Card(padding=18, spacing=10)
        left.body.addWidget(h1("登录库街区"))

        left.body.addWidget(muted(
            "库街区的角色数据只认 App 端登录，所以要一次性短信验证码。"
            "取码在你自己的浏览器里完成，我们不经手。"))

        self.tip = hint(
            "验证码怎么拿：\n"
            f"1. 浏览器打开 {COMMUNITY_URL}\n"
            "2. 点右上角圆形头像 → 填手机号 → 「获取验证码」（可能要拖一下滑块）\n"
            "3. 把短信里的 6 位数字填到下面\n"
            "网页上那个「登录」按钮不用点 —— 它换来的凭据读不到角色数据。")
        left.body.addWidget(self.tip)

        self.ed_phone = QLineEdit()
        self.ed_phone.setPlaceholderText("手机号")
        self.ed_phone.setMaxLength(11)
        left.body.addWidget(self.ed_phone)

        self.ed_code = QLineEdit()
        self.ed_code.setPlaceholderText("6 位短信验证码")
        self.ed_code.setMaxLength(6)
        left.body.addWidget(self.ed_code)

        self.btn_login = QPushButton("登录")
        self.btn_login.setObjectName("Primary")
        self.btn_login.setMinimumHeight(40)
        self.btn_login.clicked.connect(lambda: self._run("login"))
        left.body.addWidget(self.btn_login)

        self.btn_sync = QPushButton("同步数据")
        self.btn_sync.setMinimumHeight(36)
        self.btn_sync.clicked.connect(lambda: self._run("sync"))
        left.body.addWidget(self.btn_sync)

        self.btn_relogin = QPushButton("换账号 / 重新登录")
        self.btn_relogin.setFlat(True)
        self.btn_relogin.clicked.connect(self._show_login_form)
        left.body.addWidget(self.btn_relogin)

        left.body.addSpacing(4)
        self.lab_state = QLabel("")
        self.lab_state.setObjectName("Muted")
        self.lab_state.setWordWrap(True)
        left.body.addWidget(self.lab_state)

        self.lab_counts = QLabel("")
        self.lab_counts.setObjectName("Hint")
        self.lab_counts.setWordWrap(True)
        left.body.addWidget(self.lab_counts)

        left.body.addWidget(hint(
            "凭据存在本地，不用每次登录；失效或被顶掉时才需要重新获取验证码。\n"
            "登录会顶掉手机 App 上的会话（同一账号只允许一个）。"))
        left.body.addStretch(1)
        row.addWidget(left, 2)

        # ---------------- 右：日志 ----------------
        right = Card(padding=18, spacing=10)
        right.body.addWidget(h1("运行日志"))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(260)
        self.log.setObjectName("LogView")
        right.body.addWidget(muted(
            "同步会先把接口原文存到本地 kuro/raw/，再解析写入 data/user.db。"
            "解析对不对可以对照原文核，不用重新联网。"))
        right.body.addWidget(self.log, 1)
        row.addWidget(right, 3)

        self.body.addLayout(row)
        self.body.addStretch(1)

    # ------------------------------------------------------------ 状态

    def on_show(self) -> None:
        self._refresh()
        self._verify_async()

    def _refresh(self) -> None:
        self.lab_state.setText(_credential_state())

        try:
            c = dao.user_data_counts()
        except Exception as e:                      # user.db 还没建
            self.lab_counts.setText(f"读 user.db 失败：{e}")
            return
        if c["characters"]:
            self.lab_counts.setText(
                f"{c['characters']} 个角色 · {c['echoes']} 件声骸 · "
                f"上次同步 {c['last_sync'] or '—'}")
        else:
            # 角色数据没拉到也可能已经登录过 —— 账号本身先记下来了
            acct = dao.get_account()
            self.lab_counts.setText(
                f"账号 {acct['nickname']}（Lv.{acct['game_level']}，"
                f"共 {acct['role_num']} 个角色），还没同步角色明细"
                if acct else "本地还没有账号数据")

        # 有有效凭据就把表单收起来 —— 本地已经能用了，还让对方填手机号是 bug，
        # 不是"谨慎"。要换账号点「换账号 / 重新登录」。
        logged = _has_app_credential()
        for w in (self.tip, self.ed_phone, self.ed_code, self.btn_login):
            w.setVisible(not logged)
        self.btn_relogin.setVisible(logged)

        for b in (self.btn_login, self.btn_sync):
            b.setEnabled(self._proc is None)

    def _verify_async(self) -> None:
        """
        切进页面时后台校验一次凭据。

        只读本地文件是不够的：token 被 App 顶掉之后文件还在，界面却显示"已登录"，
        用户点同步才发现 220。校验一次只要一个请求，换来的是状态可信。
        """
        if self._verify is not None or not _has_app_credential():
            return
        prog, args = _worker_cmd("kurobbs-login", "--check")
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.setWorkingDirectory(str(repo_root()))
        env = proc.processEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        proc.setProcessEnvironment(env)
        proc.setProgram(prog)
        proc.setArguments(args)
        proc.finished.connect(self._on_verify_done)
        proc.start()
        self._verify = proc

    def _on_verify_done(self, code: int, _status) -> None:
        out = ""
        if self._verify is not None:
            out = bytes(self._verify.readAllStandardOutput()).decode("utf-8", "replace")
        self._verify = None
        if code == 0:
            self.lab_state.setText(_credential_state() + "　✓ 凭据有效")
            return
        # 校验失败：凭据在服务端已作废，把表单露出来，别让人对着一句"已登录"干瞪眼
        self.lab_state.setText("凭据已失效（被 App 顶掉或过期），需要重新登录")
        self.btn_relogin.setVisible(False)
        for w in (self.tip, self.ed_phone, self.ed_code, self.btn_login):
            w.setVisible(True)
        if out.strip():
            self._append(out.strip())

    def _show_login_form(self) -> None:
        for w in (self.tip, self.ed_phone, self.ed_code, self.btn_login):
            w.setVisible(True)
        self.btn_relogin.setVisible(False)
        self.ed_phone.setFocus()

    # ------------------------------------------------------------ 执行

    def _run(self, mode: str) -> None:
        if self._proc is not None:
            return

        if mode == "login":
            phone = self.ed_phone.text().strip()
            code = self.ed_code.text().strip()
            if len(phone) != 11 or not phone.isdigit():
                self._append("手机号要 11 位数字。")
                return
            if len(code) != 6 or not code.isdigit():
                self._append("验证码要 6 位数字。")
                return
            prog, args = _worker_cmd("kurobbs-login", "--phone", phone, "--code", code)
            display_cmd = "--worker kurobbs-login --phone *** --code ***"
        else:
            prog, args = _worker_cmd("kurobbs-sync")
            display_cmd = "--worker kurobbs-sync"

        self._mode = mode
        self._append(f"\n$ {display_cmd}")
        self._set_busy(True)

        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.setWorkingDirectory(str(repo_root()))
        env = proc.processEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")     # 否则中文日志在 GBK 控制台下是乱码
        proc.setProcessEnvironment(env)

        proc.readyReadStandardOutput.connect(self._drain)
        proc.finished.connect(self._on_finished)
        proc.errorOccurred.connect(lambda e: self._append(f"[进程错误] {e}"))
        proc.start(prog, args)
        self._proc = proc

    def _drain(self) -> None:
        if self._proc is None:
            return
        text = bytes(self._proc.readAllStandardOutput()).decode("utf-8", "replace")
        if text:
            self._append(text.rstrip())

    def _on_finished(self, code: int, _status) -> None:
        self._append(f"—— 结束（exit={code}）")
        # exit=2 是 argparse 的「参数不认识」。界面和命令行的参数名是**约定**，
        # 改了一边另一边会静默失效 —— 之前 `--sms` 被删掉时就是这样，日志里只有一行
        # usage。这里把它变成一句人话，省得下次又对着报错猜。
        if code == 2:
            self._append("界面传的参数和命令行对不上，改 app/pages/account_page.py 里的 args。")
        # 220 = 服务端说这个 token 无效。最常见的原因是**在 App 或别处登录了同一账号**，
        # 新会话把旧的顶掉（库街区单账号单会话）。这时本地文件还在，但已经没用了 ——
        # 必须把表单重新露出来，否则用户会以为"明明登录过却又要登录"。
        if code != 0 and "220" in self.log.toPlainText()[-400:]:
            self.lab_state.setText("凭据已被顶掉（在 App 或别处登录过），需要重新登录")
            self._show_login_form()
            self._append("提示：登录后别再打开库街区 App —— 它一登录就会把这里的会话顶掉。")
        if code == 0 and self._mode == "login":
            self._append("登录成功，接着点「同步数据」。")
        elif code == 0:
            self._append("同步完成，已写入 data/user.db。")
        self._proc = None
        self._set_busy(False)
        self._refresh()

    def _set_busy(self, busy: bool) -> None:
        for b in (self.btn_login, self.btn_sync):
            b.setEnabled(not busy)
        self.btn_login.setText("运行中…" if busy else "登录")

    def _append(self, text: str) -> None:
        self.log.appendPlainText(text)
        bar = self.log.verticalScrollBar()
        bar.setValue(bar.maximum())
