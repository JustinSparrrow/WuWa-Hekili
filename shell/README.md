# shell —— 程序外壳

主窗口、导航、模块页面。**只做装配，不含业务**。

这个目录里不写业务规则，只调模块里干活的函数：`calc.render.*` 的生成函数、
`hekili.api.*` 的剧本查询。业务规则写在这里等于让同一件事有两份实现，
以后模块内部一改就断。

## 为什么单独抽出来

原来 `hekili/app.py` 同时干三件事：管主窗口、管导航、管战斗生命周期。
`calc` 和 `axis` 要接进来时，**没有一个中立的地方放它们的入口** ——
只能把 calc 的界面塞进 `hekili/ui/`，等于承认"calc 住在 hekili 包里"。

现在：

```
shell/          ← 谁都能被装进来
├── app.py            装配表：哪个页面归哪个导航项、哪个信号连到哪
├── main_window.py    主窗口（左导航 + QStackedWidget）
├── nav.py            左侧导航（自绘，选中项带金色竖条）
├── page.py           页面基类
└── pages/            home / hekili_page / calc_page / account_page
```

## 加一个模块页面要动的地方

1. 模块里要有一个明确的入口函数（`calc` 就是 `render.write_character`）。**不必专门写
   `api.py`** —— 只有转发没有逻辑的门面，等于让改名要改两处
2. `shell/pages/<模块>_page.py`：`class FooPage(Page)`，填 `title` / `subtitle`
3. `shell/app.py` 里三行：构造、`win.register(...)`、连信号

导航栏不用改 —— `register()` 会顺着加一项。**顺序就是注册顺序。**

## 三条约定

**① 页面不是窗口**

`Page` 没有边框、没有标题栏、不能拖动。标题由 `MainWindow` 统一画
（`PageHeader`），否则三个模块的字号/间距会各写各的，一眼看出是拼的。

**② 数据刷新放 `on_show()`，不要放 `__init__`**

页面只构造一次。用户可能在别处新建了轴、导入了新角色，每次切回来都该看到最新的。
`__init__` 里读的数据会一直停在打开那一刻。

**③ 起战斗这类"改变程序状态"的动作发信号，别直接调**

```python
self.start_routine.emit(path)      # ✓ 外壳决定切哪个页、要不要隐藏主窗口
controller.start(path)             # ✗ 页面替外壳做了决定
```

## 不需要 QtWebEngine

`calc` 的结果是网页。做法是**生成 HTML + 系统浏览器打开**，
不是嵌一个浏览器内核进来（+100MB）。

**页面只做入口**：选角色 → 打开网页。拉表的内容（武器对比、乘区拆解、
六段技能）全是表格，用 Qt 重画一遍等于把 `calc/render/report.py` 再实现一次，
而且改样式要改两处。网页里换武器是 JS 本地重算，不用回来再点。
