"""
hekili 的运行时控制器：把状态机、悬浮窗、输入线程串成一条链路。

它**不认识主窗口**
------------------
以前这个类叫 `HekiliApp`，构造函数里直接 `StartMenu()`，退出时 `self.menu.show()`。
外壳抽出去之后它只负责"进战斗"和"退战斗"，不再管主界面长什么样：

    controller.start(path)   -> 校验剧本、建 director、开悬浮窗、起监听线程
    controller.stop()        -> 停线程、关悬浮窗、发 stopped 信号
    controller.shutdown()    -> 程序退出前收尾

外壳收到 `stopped` 之后自己决定回到哪个页面。
"""

from __future__ import annotations

import json

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QMessageBox

from modules.hekili.core.director import Director
from modules.storage.contracts import from_runtime
from modules.hekili.ui.overlay_window import HekiliOverlay
from modules.hekili.ui.settings_window import SettingsWindow
from modules.hekili.utils.asset_manager import AssetManager
from modules.hekili.utils.input_listener import InputListener
from modules.hekili.utils.logger import log
from app.ui.widgets import clear_pixmap_cache


class HekiliController(QObject):
    """
    典型使用流程
    -----------
        start(path) -> Director(状态机) + HekiliOverlay(悬浮窗) + InputListener(监听线程)
                    -> 玩家按启动键激活 -> 每次按键喂给 Director -> 推进则刷新悬浮窗
                    -> 悬浮窗右键"回主菜单" -> stop() -> 发 stopped 信号

    子窗口（设置 / 编辑器 / 选择器 / 素材工坊）仍然懒加载：
    其中"流程编辑器"要扫描角色目录并生成下拉框，是启动阶段最重的一步，
    现在完全不占用启动时间。
    """

    #: 战斗结束（用户主动退出，或剧本加载失败）
    stopped = Signal()
    #: 战斗已就绪（悬浮窗已显示，等待按启动键）
    started = Signal()

    def __init__(self, parent_widget=None):
        super().__init__()
        self._parent = parent_widget        # 弹对话框时的父窗口
        self.is_active = False

        self.overlay = None
        self.director = None
        #: 心跳异常只记一次（30Hz 的槽，刷屏比不记更糟）
        self._tick_failed = False
        self.input_thread = None
        self.asset_mgr = None

        # 时间轴心跳：把"预输入"在动作结束的瞬间兑现成真正的推进。
        # 只在悬浮窗激活期间运行，30Hz，空缓冲时立即返回，开销可忽略。
        self._tick_timer = QTimer()
        self._tick_timer.setInterval(30)
        self._tick_timer.timeout.connect(self.on_tick)
        self._gate_visible = False

        # 子窗口：按需创建
        self.settings_win = None
        self.factory_win = None

    # ============================================================ 懒加载窗口

    def _get_settings_win(self):
        if self.settings_win is None:
            self.settings_win = SettingsWindow()
            self.settings_win.config_saved.connect(self.on_config_reload)
        return self.settings_win

    def _get_factory_win(self):
        # 素材工坊只有做素材时才用，懒加载 —— 它要 import cv2 并扫一遍角色目录
        if self.factory_win is None:
            from pipelines.asset_factory.window import AssetFactoryWindow
            self.factory_win = AssetFactoryWindow()
            # 裁完图要让图标解析重新来过：`AssetManager` 按 `(角色, 槽位)` 缓存了
            # 解析结果，不清的话新图不会出现（缓存里存的是上一次的 None 或旧路径）。
            self.factory_win.icon_saved.connect(self._on_icon_saved)
        return self.factory_win

    def _on_icon_saved(self, _rel_path: str):
        """素材工坊裁完一张图。清缓存 + 刷新悬浮窗。"""
        if self.asset_mgr is not None:
            self.asset_mgr.clear_cache()
        # Qt 的 `QPixmap` 缓存是**进程级**的，按路径存。素材工坊覆盖同一路径的 png 时，
        # 只清 `AssetManager` 的解析缓存不够 —— 图还是旧那张。
        try:
            from app.ui.widgets import clear_pixmap_cache
            clear_pixmap_cache()
        except Exception:                        # 打包版 / 单测里可能没有 UI
            pass
        if self.overlay is not None:
            self.refresh_ui(is_advance=False)

    # ============================================================ 对外入口

    def show_settings(self):
        self._get_settings_win().show()

    def show_factory(self):
        self._get_factory_win().show()

    # ================================================================ 生命周期

    def shutdown(self):
        """程序退出前的收尾：确保监听线程已经停下。"""
        self._tick_timer.stop()
        if self.input_thread:
            self.input_thread.stop()
            self.input_thread.wait()
            self.input_thread = None

    # ================================================================ 界面刷新

    def refresh_ui(self, is_advance=False):
        """
        把 Director 的最新状态推给悬浮窗。

        :param is_advance: True 走滑动动画；False 瞬间重排（启动/回退/切设备）
        """
        if self.overlay and self.director:
            data = self.director.get_visual_data(preview_count=3)
            self.overlay.update_ui(
                data, is_advance=is_advance,
                parallel_slot=self.director.get_parallel_slot(),
                meta=self.director.get_overlay_meta())

    # ================================================================ 流程控制

    def stop(self):
        """停止战斗悬浮窗。外壳收到 `stopped` 后决定回哪个页面。"""
        log.info("正在停止悬浮窗...")

        # 0. 先停心跳，避免它继续往即将销毁的界面推数据
        self._tick_timer.stop()
        self._gate_visible = False

        # 1. 先停后台线程，避免它继续往已销毁的界面发信号
        self.is_active = False
        if self.input_thread:
            self.input_thread.stop()
            self.input_thread.wait()
            self.input_thread = None

        # 2. 关掉悬浮窗前，把这局观察到的动作节奏打出来，方便调 timing 配置
        if self.director:
            summary = self.director.timing_summary()
            if summary:
                log.info(f"[Timing] 本局观测到的动作节奏(毫秒)，"
                         f"可填入 config 的 timing.durations_ms: {summary}")

        # 3. 关闭悬浮窗
        if self.overlay:
            self.overlay.close()
            self.overlay.deleteLater()
            self.overlay = None

        self.director = None
        self.stopped.emit()

    def _preflight(self, json_path) -> bool:
        """
        加载前的剧本体检。

        只拦 **error**（会导致崩溃或明显错图的问题），warning 只写日志——
        否则每次进悬浮窗都弹一堆提示，玩家会直接学会无脑点"是"。
        体检本身异常时一律放行：辅助工具的故障不能挡住正常游玩。
        """
        try:
            from modules.hekili.core.routine_lint import lint_routine
            report = lint_routine(json_path, self.asset_mgr)
        except Exception as e:
            log.warning(f"剧本体检跳过（检查器自身异常）: {e}")
            return True

        if not report.errors:
            if report.warnings:
                log.info(f"剧本体检: {len(report.warnings)} 条警告（不影响加载），"
                         f"想看详情运行 python -m modules.hekili.core.routine_lint")
            return True

        log.warning(f"剧本体检发现 {len(report.errors)} 个错误")
        shown = "\n".join(i.render().strip() for i in report.errors[:5])
        more = f"\n… 还有 {len(report.errors) - 5} 条" if len(report.errors) > 5 else ""

        answer = QMessageBox.warning(
            self._parent, "剧本有问题",
            f"检测到 {len(report.errors)} 个会导致崩溃或显示错乱的问题：\n\n"
            f"{shown}{more}\n\n"
            f"建议先修好再加载。完整报告：python -m modules.hekili.core.routine_lint <剧本>\n\n"
            f"仍然加载吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        return answer == QMessageBox.StandardButton.Yes

    def start(self, json_path: str):
        """加载剧本 JSON 并启动核心链路。"""
        log.info(f"正在加载流程: {json_path}")

        # 不传路径：AssetManager 走 `storage.connection.icons_dir()`
        if self.asset_mgr is None:
            self.asset_mgr = AssetManager()
        else:
            self.asset_mgr.clear_cache()
            # 连 QPixmap 缓存一起清：素材工厂可能刚切完新图，
            # 只清路径缓存，界面拿到的还是旧图片对象。
            clear_pixmap_cache()

        if not self._preflight(json_path):
            log.info("用户取消了加载（剧本体检未通过）")
            return

        try:
            with open(json_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            log.error(f"剧本加载失败: {e}")
            QMessageBox.critical(self._parent, "加载失败", f"无法读取剧本文件：\n{e}")
            return

        # 走契约层：剧本文件 → Routine → Director。
        # 和"直接读 dict"比起来只多一步转换，换来的是**只有一个事实源**
        # （编辑器、账本、运行时读同一套字段名）。
        # 读不出来的老剧本直接报错，不猜。
        try:
            routine = from_runtime(data)
        except (KeyError, ValueError, TypeError) as e:
            QMessageBox.critical(self._parent, "剧本格式不对",
                                 f"这个文件读不出轴结构：\n{e}")
            log.error(f"剧本转契约失败: {e}")
            return
        self.director = Director.from_routine(routine, asset_mgr=self.asset_mgr)

        self.overlay = HekiliOverlay()
        self.overlay.open_settings_signal.connect(self.show_settings)
        self.overlay.return_to_menu_signal.connect(self.stop)
        self.overlay.set_active(False)     # 先以"待命"出现，激活后点亮
        self.overlay.show()

        self.input_thread = InputListener()
        self.input_thread.action_detected.connect(self.on_action_detected)
        # 切设备时不用播动画，原地换掉角落的按键图标即可
        self.input_thread.device_switched.connect(
            lambda name: self.refresh_ui(is_advance=False))
        self.input_thread.start()

        self.refresh_ui(is_advance=False)
        self._tick_timer.start()
        self.started.emit()
        log.info("悬浮窗已就绪，按启动键(X)激活...")

    # ================================================================ 输入回调

    def on_action_detected(self, action_name, is_down, duration=-1.0):
        """
        槽函数。**任何异常都不能漏出去**：PySide6 在槽里遇到未捕获异常会打一份
        traceback 然后 abort 整个进程 —— 悬浮窗会在战斗中直接消失，玩家看到的是
        "按了没反应"，日志里什么都没有（因为 windowed 打包没有 stderr）。
        一次输入处理失败最多是"这一下没提示"，不该赔上整个程序。
        """
        try:
            self._handle_action(action_name, is_down, duration)
        except Exception:
            log.exception("[输入] 处理动作 %s 时出错，已跳过（悬浮窗继续运行）", action_name)

    def _handle_action(self, action_name, is_down, duration=-1.0):
        """
        输入线程发来的动作事件。

        未激活状态下只认启动键；激活后所有非回退动作都交给 Director 判定。
        """
        if self.director is None:
            return

        # 回退键在任何时候都可用（包括未激活），方便玩家倒带重练
        if is_down and action_name == "rollback":
            if self.director.rollback():
                self.refresh_ui(is_advance=False)
            return

        if not self.is_active:
            if is_down and action_name == "start_trigger":
                self.is_active = True
                log.info("[System] 脚本正式激活！")
                self.director.reset()
                self.refresh_ui(is_advance=False)
                self.overlay.set_active(True)
                self.overlay.play_activate()
            return

        advanced = self.director.input_received(
            action_name, is_down,
            duration=(duration if duration is not None and duration >= 0 else None))
        if advanced:
            self.refresh_ui(is_advance=True)
            return

        # 键按对了但时间不对（该长按却轻点 / 该轻点却按太久）：
        # 不推进，只闪一下红框。没这个反馈，玩家会以为程序卡住了。
        reason = self.director.last_press_reject
        if reason and self.overlay:
            self.director.last_press_reject = None
            self.overlay.flash_reject(reason)

    def on_tick(self):
        """
        时间轴心跳：把到期的预输入兑现掉，并把动作占位进度画出来。

        按键事件不会在动作刚好结束的那一帧到来，所以必须有一个轻量心跳，
        在闸门打开的瞬间去看缓冲里还有没有有效输入。

        **异常必须在这里吞掉**：这是 30Hz 的 Qt 定时器槽。
        `-w` 无控制台打包版里，槽函数抛异常会直接把进程带走；
        而如果改成每次弹窗，30 次/秒 能把界面淹掉。所以只记第一次。
        """
        try:
            self._tick()
        except Exception as e:                    # noqa: BLE001
            if not self._tick_failed:
                self._tick_failed = True
                log.exception(f"心跳异常（后续同类不再记录）: {e}")

    def _tick(self):
        if not self.is_active or self.director is None or self.overlay is None:
            return

        if self.director.tick():
            self.refresh_ui(is_advance=True)
            return

        remain, total = self.director.get_gate_state()
        if total > 0 and remain > 0:
            self.overlay.update_gate_progress(remain, total)
            self._gate_visible = True
        elif self._gate_visible:
            self.overlay.update_gate_progress(0.0, 0.0)
            self._gate_visible = False

    def on_config_reload(self):
        """设置界面保存后的回调：热重载按键映射并刷新图标。"""
        if self.input_thread and self.input_thread.isRunning():
            self.input_thread.reload_mapping()
        if self.asset_mgr:
            self.asset_mgr.clear_cache()
            clear_pixmap_cache()
        if self.overlay:
            self.refresh_ui(is_advance=False)
