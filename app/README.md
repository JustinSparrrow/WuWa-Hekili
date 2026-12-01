# app —— 桌面外壳层

负责 PySide6 主窗口、左侧导航、页面装配与共享表现层组件，**不包含任何业务计算或 SQL 查询**。

## 目录结构

| 路径 | 职责 |
|---|---|
| `bootstrap.py` | 唯一装配表：初始化 `QApplication`、加载主题、注册页面、连接信号与模块控制器 |
| `main_window.py` | 主窗口框架与左侧导航栏切换 |
| `nav.py` / `page.py` | 导航项与页面基类 |
| `pages/home.py` | 首页（上次实战入口 + 模块快捷卡片） |
| `pages/hekili_page.py` | 连招提示管理页（剧本选择、启动、排轴编辑器与素材工坊入口） |
| `pages/calc_page.py` | 配装计算入口页（选择角色 → 调用 `modules/report` 生成静态 HTML 并在浏览器打开） |
| `pages/account_page.py` | 账号数据页（库街区登录与账号数据同步到 `data/user.db`） |
| `bridges/axis_editor.py` | 本地 HTTP 排轴编辑器（`modules/axis/serve.py`）与 Qt 信号桥接 |
| `ui/` | 共享表现层：`theme.py`（深/浅双主题）、`frame.py`（无边框玻璃窗）、`card.py`、`widgets.py`（悬浮窗技能格）、`page_widgets.py`（页面公共控件） |
| `assets/input/` | 键鼠 / Xbox 手柄按键提示图（纯 UI 资源） |

## 依赖边界

- `app/` 负责向下装配 `modules/*` 与 `pipelines/*`（如按需打开 `pipelines/assets/window.py` 素材工坊）；
- `app/ui/` 只提供无业务依赖的表现层组件。
