"""
axis —— 战斗轴模块（排轴沙盘、校正台、格式转换、伤害账本与只读时间轴）。

模块内部结构
------------
- `catalog.py`  动作树装配、图标池、按键推断、实测参数与校正台覆盖应用
- `editor.py`   排轴编辑器 HTML 渲染与导出（前端模板在 `web/editor.{html,css,js}`）
- `admin.py`    动作校正台后端逻辑与渲染（前端模板在 `web/admin.{html,css,js}`）
- `serve.py`    本地 HTTP 服务（127.0.0.1），对接主程序与浏览器
- `convert.py`  编辑器 JSON ⇄ `storage.contracts.Routine` 契约转换
- `ledger.py`   轴伤害账本核心计算（CLI 薄壳在 `tools/checks/axis_ledger.py`）
- `timeline.py` 只读时间轴预览网页

边界约束
--------
不 import `modules.hekili` 或 `PySide6`，所有持久化与跨模块契约走 `modules.storage`。
"""
