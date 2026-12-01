# hekili/ui —— 这个模块自己的窗口

只负责画。**不判断"下一步是什么"**，那在 `core/director`。

## 这里放什么，不放什么

判据：**这个窗口的生死跟着谁走**。

| 跟着模块内部状态走（留这里） | 跟着用户点导航走（在 `shell/`） |
|---|---|
| 悬浮窗 —— 必须和 director 同生共死 | 主窗口 |
| 编辑器 / 设置 / 素材工坊 —— 屏幕位置固定，独立开窗更顺手 | 连招提示页面 |

主界面和「连招提示」页面搬到了 `shell/`，因为 `calc` / `axis` 也要进同一个外壳，
主界面不能住在 hekili 包里。

## 文件

| 文件 | 职责 |
|---|---|
| `overlay_window.py` | 主悬浮窗（技能格、元素弧、按键提示） |
| `routine_selector.py` | 剧本选择（独立窗口，可从页面或悬浮窗唤起） |
| `routine_uploader.py` | **已废弃**：旧剧本编辑器（黑话 → 预览 → 保存）。入口已被网页排轴编辑器取代（`shell/axis_editor.py`），代码留到 `RoutineSelector` 也换掉再删 |
| `settings_window.py` | 设置（按键映射 + 外观） |
| `asset_factory.py` | **开发工具**，不是运行时界面（切图标用） |

主题、`GlassWindow` 基类、通用控件都在顶层 `ui/` 包，**不在这个目录**。

## 四条硬约定（违反会静默出错）

**① 颜色必须写 `theme.X`，不能 `from ui.theme import X`**

```python
from ui.theme import GOLD      # ✗ 导入期拷贝了值，切主题不跟
theme.GOLD                     # ✓ 每次读都是当前主题
```

缓存主题相关的计算结果时，用 `theme.generation()` 判过期。

**② 圆角用 `theme.squircle()`，不要 QSS `border-radius`**

QSS 的圆角在混合 DPI 下会有锯齿，而且不受 `paintEvent` 控制。

**③ 禁止 `QGraphicsOpacityEffect`**

离屏合成会让 `QWidget.render()` 的子控件偏移 —— 导出的预览图和实际显示不一致，
而且只在截图对比时才发现。用控件自带的 `_opacity` Property。

**④ 不用 QtWebEngine**

+100MB 只为了排版，锅在 QSS 上。需要网页结果时用系统浏览器打开
（见 `shell/pages/calc_page.py`）。

## 素材查找

`utils/asset_manager.py`（不在本目录）负责，降级链见 `../README.md`。
**界面只调 `get_icon_path()`，不要自己拼路径** —— 拼路径会绕开变体匹配和通用库兜底。

## 看效果

```bash
python tools/preview_ui.py --shot               # 暗色截图
python tools/preview_ui.py --shot --theme light # 日间配色
```

不要靠启动整个程序看效果，那样每次改一个像素都要等窗口起来。

## asset_factory 是开发工具

它需要 PySide6 + OpenCV，用来从录屏里按 ROI 切图标。**不参与打包**，
也不该被运行时 import。

`data/video/`（2.6G 录屏）就是它的输入 —— 图标切完之后就没用了，
所以**不在 hekili 里**（它在仓库的数据根下，已 gitignore），也不随包发布。
