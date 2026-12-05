"""
把网页排轴编辑器接到项目里。

为什么这一层存在
----------------
`axis.serve` 是纯 Python（不 import Qt），保存成功只调一个回调函数。
把那个回调转成 Qt 信号、再连到页面的列表刷新，是**外壳的活** ——
和"哪个页面归哪个导航项"属于同一层，都放在 shell/。

这样 `hekili` 不用知道网页的存在，`axis` 也不用知道 Qt 的存在。
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from modules.axis import serve
from modules.hekili.utils.logger import log


class _Bridge(QObject):
    """
    保存后通知主线程。

    http 服务在自己的线程里 emit，Qt 会**排队**到接收者的线程执行 ——
    所以连到界面组件上是安全的，不需要手工写 QMetaObject.invokeMethod。
    """

    saved = Signal(str)


_bridge: _Bridge | None = None


def _get_bridge() -> _Bridge:
    global _bridge
    if _bridge is None:
        _bridge = _Bridge()
    return _bridge


def on_saved(slot) -> None:
    """连一个"网页里保存了轴之后要干什么"。"""
    _get_bridge().saved.connect(slot)


def _durations() -> dict:
    """
    从 `director.read_durations()` 和 config 里取手感时长，交给编辑器。

    **在 app 层装配**：`axis` 不能 import `hekili`（互不引用），
    而 app 是唯一同时认识两边的地方。

    取不到就返回空 dict —— 编辑器会退到兜底值，不会崩。
    """
    try:
        from modules.hekili.core.director import read_durations
        from modules.hekili.utils.config_manager import config
        return {
            "durations": read_durations(),
            "char_durations": config.get("timing.character_durations", {}) or {},
        }
    except Exception as e:                        # noqa: BLE001
        log.warning(f"取时长表失败（编辑器用兜底值）: {e}")
        return {}


def open_editor(routine_name: str | None = None) -> str:
    """
    起服务 + 用系统浏览器打开。`routine_name` 给了就直接载入那条轴。

    服务只起一次：重复点「新建」「编辑」会复用同一个端口，
    第二次是瞬开（浏览器里可能只多开一个标签页）。
    """
    url = serve.open_editor(routine_name, on_saved=_get_bridge().saved.emit,
                            **_durations())
    log.info(f"排轴编辑器: {url}" + (f"（载入 {routine_name}）" if routine_name else ""))
    return url


def invalidate() -> None:
    """数据包热更后刷新正在运行的沙盘缓存（若尚未启动则忽略）。"""
    srv = getattr(serve, "_server", None)
    if srv is not None and hasattr(srv, "state"):
        srv.state.invalidate()


def shutdown() -> None:
    serve.shutdown()
