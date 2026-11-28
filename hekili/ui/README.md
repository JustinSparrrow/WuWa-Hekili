# ui —— 窗口与主题

只负责画。**不判断"下一步是什么"**，那在 `core/director`。

## 文件

| 文件 | 职责 |
|---|---|
| `overlay_window.py` | 主悬浮窗（技能格、元素弧、按键提示） |
| `start_menu.py` | 启动菜单（最近剧本、角色头像墙） |
| `routine_selector.py` | 剧本选择/下载 |
| `routine_uploader.py` | 剧本上传 |
| `settings_window.py` | 设置 |
| `frame.py` | `GlassWindow` 基类（毛玻璃窗口） |
| `widgets.py` | 通用控件 |
| `theme.py` | 配色、字体、圆角 |
| `asset_factory.py` | **开发工具**，不是运行时界面（切图标用） |

## 四条硬约定（违反会静默出错）

**① 颜色必须写 `theme.X`，不能 `from ui.theme import X`**

```python
from hekili.ui.theme import GOLD      # ✗ 导入期拷贝了值，切主题不跟
theme.GOLD                            # ✓ 每次读都是当前主题
```

缓存主题相关的计算结果时，用 `theme.generation()` 判过期。

**② 圆角用 `theme.squircle()`，不要 QSS `border-radius`**

QSS 的圆角在混合 DPI 下会有锯齿，而且不受 `paintEvent` 控制。

**③ 禁止 `QGraphicsOpacityEffect`**

离屏合成会让 `QWidget.render()` 的子控件偏移 —— 导出的预览图和实际显示不一致，
而且只在截图对比时才发现。用控件自带的 `_opacity` Property。

**④ 不用 QtWebEngine**

+100MB 只为了排版，锅在 QSS 上。

## 素材查找

`utils/asset_manager.py`（不在本目录）负责，降级链见 `../README.md`。
**界面只调 `get_icon_path()`，不要自己拼路径** —— 拼路径会绕开变体匹配和通用库兜底。

## 看效果

```bash
python tools/preview_ui.py --shot              # 暗色截图
python tools/preview_ui.py --shot --theme light # 日间配色
```

不要靠启动整个程序看效果，那样每次改一个像素都要等窗口起来。

## asset_factory 是开发工具

它需要 PySide6 + OpenCV，用来从录屏里按 ROI 切图标。**不参与打包**，
也不该被运行时 import。

`data/video/`（2.6G 录屏）就是它的输入 —— 图标切完之后就没用了，
所以**不在 hekili 里**（它在仓库的数据根下，已 gitignore），也不随包发布。
