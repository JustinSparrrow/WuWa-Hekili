# ui —— 共享表现层

设计系统 + 窗口外壳 + 通用控件。**和业务无关，不 import 任何模块。**

依赖方向：`shell / hekili.ui / （将来 calc 的窗口）→ ui → PySide6`。

## 文件

| 文件 | 职责 |
|---|---|
| `theme.py` | 调色板、字体栈、连续曲率圆角、玻璃面板、金环、全局 QSS |
| `frame.py` | `GlassWindow` 无边框玻璃卡片（自绘标题栏 + 拖动 + 淡入） |
| `widgets.py` | 战斗格控件（纯自绘）、图片缓存、编辑器行 |
| `card.py` | 分组卡片容器（页面里给一组控件做承托） |

## 为什么从这里开始分层

这三样东西是"所有界面都要、但和玩法无关"的：换个模块也要同样的圆角、
同样的玻璃、同样的中文字体回退。以前它们住在 `hekili/ui/` 里，
`calc` 想用就得 `import hekili.ui.theme` —— 一个纯计算模块去依赖连招提示模块，
方向反了。

搬出来之后 `hekili` 的窗口、`shell` 的页面、将来 `calc` 的页面都用同一套皮肤，
而且**删掉任何一个模块都不影响这一层**。

## 硬约定（违反会静默出错）

**① 颜色必须写 `theme.X`，不能 `from ui.theme import X`**

```python
from ui.theme import GOLD      # ✗ 导入期拷贝了值，切主题不跟
theme.GOLD                     # ✓ 每次读都是当前主题
```

缓存主题相关的计算结果时，用 `theme.generation()` 判过期 ——
主题一换代数 +1，比逐项比较颜色省事。

**② 圆角用 `theme.squircle()`，不要 QSS `border-radius`**

QSS 圆角在混合 DPI 下会有锯齿，而且不受 `paintEvent` 控制。

**③ 禁止 `QGraphicsOpacityEffect`**

离屏合成会让 `QWidget.render()` 的子控件偏移，导出的预览图和实际显示不一致，
而且只在截图对比时才发现。用控件自带的 `_opacity` Property。

**④ 中文最小 10px**

`theme.font()` 传像素字号，小于 10 的中文在 125% 缩放下会糊成一团。

**⑤ `drawText(QRectF, ...)` 的矩形高度用 `QFontMetricsF.height()`**

这个重载会把文字**裁在矩形内**。中文字形的 ascent 比同字号英文高，
随手给 14px 会把字顶削掉 —— 而且在某些字号下看不出来，换字号就露馅。

## 不加在这里的东西

任何需要知道"角色 / 技能 / 轴"是什么的控件都不属于这里。
比如"轴列表"看着通用，但它读 `storage.dao.list_routines()`，
那是 hekili 的业务 —— 放 `shell/pages/`。
