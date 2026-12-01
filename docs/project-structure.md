# 项目结构

```
WuWa_Hekili/
├── main.py                 薄入口：加 sys.path，转交 shell.app（打包也用它）
├── build.bat               一键打包（版本号只在文件顶部改一处）
├── requirements.txt        运行依赖
│
├── shell/                  【外壳】主窗口 + 导航 + 模块页面
│   ├── app.py              QApplication + 装配：哪个页面归哪个导航项、哪个信号连到哪
│   ├── main_window.py      主窗口（左导航 + QStackedWidget），只画标题和切页
│   ├── nav.py              左侧导航栏（自绘，带选中竖条）
│   ├── page.py             页面基类（Page）：没有边框的"内容区块"
│   ├── widgets.py          页面共用控件：头像行、模块入口卡、文字级次
│   └── pages/              各模块的页面
│       ├── home.py         首页：上次用的轴 + 模块入口 + 数据概况
│       ├── hekili_page.py  连招提示：轴列表 + 状态 + 开打
│       └── calc_page.py    配装计算：选角色 → 打开网页
│
├── ui/                     【共享表现层】和业务无关，不 import 任何模块
│   ├── theme.py            设计系统：调色板 / 字体 / 圆角 / 玻璃面板 / 全局 QSS
│   ├── frame.py            窗口外壳 GlassWindow（无边框玻璃卡片 + 自绘标题栏）
│   ├── widgets.py          战斗格控件（纯自绘）/ 图片缓存 / 编辑器行
│   └── card.py             分组卡片容器
│
├── hekili/                 【模块一】实时连招提示
│   ├── api.py              外壳要用的那几个函数（剧本列表 / 健康度 / 路径 / 导出）
│   ├── controller.py       运行时控制器：起/停战斗、悬浮窗、输入线程
│   ├── core/               领域逻辑（不依赖 Qt）
│   │   ├── director.py     状态机：指针 / 闸门 / 缓冲 / 并行 / 回退
│   │   └── script_parser.py 黑话 ↔ 剧本 JSON 的分层解析器
│   ├── ui/                 这个模块自己的窗口（悬浮窗 / 编辑器 / 设置 / 素材工坊）
│   ├── utils/              paths / input_listener / asset_manager / config / logger
│   ├── tests/              89 项回归测试
│   ├── configs/routines/   剧本（可以分享给别人的"轴"）
│   ├── assets/             纯界面资源（按键图标）
│   └── logs/               运行日志
│
├── calc/                   【模块二】配装计算与查询
│   ├── cli.py              命令行入口
│   ├── core/               zones(乘区) panel(面板) scaling(缩放) build(配装)
│   ├── sources/            buff_parse echo chain passive outro effects
│   ├── analysis/           damage compare support team audit verify
│   ├── render/             report atlas entry outro_page（生成 HTML）
│   ├── tests/              157 项回归测试
│   └── out/                生成物落点（gitignore）
│
├── axis/                   【模块三】战斗轴（判断"打得出来吗、打多少"）
│   ├── editor.py           排轴编辑器（单页 HTML，配队 / 拖动作 / 设循环点）
│   ├── serve.py            编辑器的本地服务（127.0.0.1，"保存到项目"走它）
│   ├── convert.py          编辑器格式 ⇄ 契约 ⇄ 运行时剧本
│   └── timeline.py         剧本 + 时长表 → 时间轴网页（只读预览）
│
├── factory/                【数据生产】把游戏数据抓进来、建成 combat.db
│   ├── netfetch.py         下载层（curl 子进程 + 并发，urllib 会被限速）
│   ├── combat_fetcher.py   角色技能数值 → _raw JSON
│   ├── weapon_fetcher.py   武器数值与特效
│   ├── echo_fetcher.py     声骸本体 / 套装 / 所属关系
│   ├── wiki_outro_fetcher.py  库街区 wiki 文本（补"有模板没数值"的缺口）
│   └── build_combat_db.py  _raw → data/combat.db
│
├── kurobbs/                【数据生产】玩家账号（登录 / 同步）→ data/user.db
│
├── storage/                【数据层】唯一 SQL 出口
│   ├── connection.py       连接 / 建库 / WAL / icons_dir()
│   ├── dao.py              查询函数（返回 dataclass）
│   ├── schema.sql          表结构（22 表）
│   ├── views.sql           查询口径（4 视图）
│   ├── user_schema.sql     用户库（3 表，落 data/user.db，gitignore）
│   └── tests/              12 项数据层测试（步数口径 / 用户库拆分）
│
├── data/                   数据根（运行时从这里读）
│   ├── combat.db           配表库（可重建）
│   ├── combat/             JSON 快照 + _raw 原文（等级曲线的唯一原料）
│   ├── combat/playbook/    攻略档：成品 md + _raw 转写稿 + 索引
│   ├── icons/characters/   角色技能图标与头像（入库数据的实体）
│   └── video/              素材工厂的输入录屏（不进发布包）
│
├── tools/                  开发工装（factory / checks / build）
└── docs/                   文档（本目录）
```

## 依赖方向只能朝下

```
shell ──→ 模块入口（calc.render / hekili.api）──→ 模块内部 ──→ storage ──→ sqlite3
  └────→ ui（共享表现层，谁都能用，它不依赖任何人）
```

四条约定，改代码前值得知道：

1. **模块不认识外壳**：`hekili` / `calc` 里不许出现 `import shell`。需要"打开某个窗口/弹个提示"时
   发信号或返回值，由外壳决定怎么做。
2. **不用门面文件装样子**：外壳直接 import 模块里干活的函数
   （`calc.render.report.write_character`、`hekili.api.list_routines`），不为了"对外"再包一层。
   判据是**谁会因此改代码** —— 有外部消费者、契约不能变时才需要门面；自用项目只有一个调用点，
   包一层只让改名要改两处。`calc/api.py` 原来那层就是纯转发，v3.6 已删。
   `hekili/api.py` 留着是因为里面真有活（剧本路径解析、健康度汇总、导出临时文件）。
3. **两个根别混**：`package_root()` 是 `hekili/`（assets/configs/logs 挂在这儿），
   `repo_root()` 是仓库根（只有 `tools/` 和测试用）；数据一律走
   `storage.connection.data_dir()` / `icons_dir()`。**不要用 `dirname` 数层数。**
4. **改完跑测试**：`calc` 155 项 + `hekili` 89 项 + `storage` 7 项，见各自 `tests/README.md`。
   覆盖率：`python tools/checks/coverage.py --html`。

## 为什么 SQL 只写在 `storage/dao.py`

散出去之后，换个库或改个口径要改多处，而且**必然改漏**。
具体的坑是口径不一致：`v_action.effective = COALESCE(实测, 解包)` 这种取数规则
如果在两个文件里各写一遍，一个写了 `COALESCE`、一个没写，结果差一截，但两边都能跑、都不报错。

配套的两条：

- **DAO 按问题分，不按表分**（`find_actions(...)` 而不是 `CharacterDAO`），返回 dataclass 不返回 dict。
- **"独立模块" = 能单独启动、能单独测试、业务不互调**，不是"连公共库都不能用"。
  各写一套的真正代价同样是语义漂移。

## 素材取舍

按「**默认通用、按需专属**」取舍，判据是「这张图会随角色变化吗」：

- 普攻 / 重击按武器类型落到 `_general`（单手剑、迅刀、长刃……）
- 技能 / 解放 / 头像 / 回路**必须专属**
- 声骸 / 跳跃 / 闪避 / 协奏值**通用**

图标来源是社区解包镜像（`static.nanoka.cc`），批量下载见 `python tools/factory/icon_fetcher.py`。
查找是三级降级：角色专属 → 关键字匹配（`normal_2` / `skill_3` 这类）→ 通用。
`tools/checks/routine_lint.py` 能打印每一步素材到底从哪来（`explain_icon_path`）。
