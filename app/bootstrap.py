"""
程序入口：建 QApplication、建主窗口、装配页面。

**装配关系只在这一个文件里**
---------------------------
哪个页面归哪个导航项、哪个信号连到哪个动作，全在这里一眼看完。
页面自己不知道自己被装在哪儿，模块更不知道 —— 它们只发信号/提供接口。

PyInstaller 从 `main.py -> shell.app.main` 跟进来，静态 import 都在这里，
不用额外声明 hidden-import（`storage` 那种函数内 import 的除外）。
"""

from __future__ import annotations

import os
import sys


def _ensure_std_streams():
    """
    windowed 打包（PyInstaller -w）后 sys.stdout / sys.stderr 是 None。

    这时任何一句 print() 都会抛 AttributeError，而最可能触发的恰恰是
    「首次运行生成配置」「配置损坏」这类最不该崩的路径。这里统一兜个
    黑洞流，让 print 变成无害的丢弃；真正的日志走 utils.logger 写文件。
    """
    if not getattr(sys, "frozen", False):
        return
    for name in ("stdout", "stderr"):
        if getattr(sys, name, None) is None:
            try:
                setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
            except OSError:
                pass


# 必须在其它项目模块 import 之前执行：它们在模块级就可能 print
_ensure_std_streams()

from PySide6.QtWidgets import QApplication                        # noqa: E402

import app.ui.theme as theme                                          # noqa: E402
from modules.hekili.controller import HekiliController                    # noqa: E402
from modules.hekili import api as hekili_api                             # noqa: E402
from modules.hekili.utils.config_manager import config                    # noqa: E402
from modules.hekili.utils.logger import log                               # noqa: E402
from app.bridges import axis_editor                                     # noqa: E402
from app.main_window import MainWindow                          # noqa: E402
from app.pages.account_page import AccountPage                  # noqa: E402
from app.pages.calc_page import CalcPage                        # noqa: E402
from app.pages.hekili_page import HekiliPage                    # noqa: E402
from app.pages.home import HomePage                             # noqa: E402


def main() -> int:
    # 打包后把工作目录切到 exe 所在位置，保证相对路径正确
    if getattr(sys, "frozen", False):
        os.chdir(os.path.dirname(sys.executable))

    app = QApplication(sys.argv)
    # 主窗口隐藏、只剩悬浮窗时不能自动退出
    app.setQuitOnLastWindowClosed(False)
    app.setFont(theme.font(13))
    theme.apply(config.get("settings.theme", "dark"))

    win = MainWindow()
    controller = HekiliController(parent_widget=win)

    home = HomePage()
    hekili_page = HekiliPage(controller)
    calc_page = CalcPage()
    account_page = AccountPage()

    win.register("home", home, "开始", "上次的轴 · 模块入口")
    win.register("hekili", hekili_page, "连招提示", "选一条轴进入实战")
    win.register("calc", calc_page, "配装计算", "面板与伤害期望")
    win.register("account", account_page, "账号数据", "库街区登录 · 声骸与共鸣链")
    win.finish("home")

    # ---- 装配 ----
    home.open_module.connect(win.navigate)

    def start_from_home(path: str) -> None:
        """首页"继续实战"：先切到连招页（让用户看到是哪条轴），再开打。"""
        win.navigate("hekili")
        controller.start(path)

    home.start_routine.connect(start_from_home)
    hekili_page.start_routine.connect(controller.start)

    def on_axis_saved(name: str) -> None:
        """
        网页里保存了一条轴 → 列表立刻刷新。

        不刷新就是"保存成功但列表里没有"，用户会重复保存、或以为程序坏了。
        这个回调从 http 线程发过来，Qt 已经排队到主线程，直接动界面是安全的。
        """
        log.info(f"网页编辑器保存了轴：{name}")
        hekili_page.on_show()

    axis_editor.on_saved(on_axis_saved)

    # 战斗期间主窗口让位；结束后回来（不然用户找不到程序）
    controller.started.connect(win.hide)
    controller.stopped.connect(win.show)
    controller.stopped.connect(lambda: win.navigate("hekili"))

    # 先把磁盘上的剧本同步进库索引 —— 首页"上次的轴"和列表页都读库
    hekili_api.sync_routines()

    log.info("============== 启动 ==============")
    win.show()

    ret = app.exec()
    controller.shutdown()
    axis_editor.shutdown()
    return ret


if __name__ == "__main__":
    sys.exit(main())
