# 项目结构

```
WuWa_Hekili/
├── main.py                 薄入口：加 sys.path，转交 app.bootstrap（打包也用它）
├── pyproject.toml          工具配置（ruff / 测试路径），**不用于 pip install**
├── build.bat               一键打包（版本号只在文件顶部改一处）
├── requirements.txt        运行依赖
│
├── app/                        【外壳】只管 Qt 窗口与装配，不含业务
│   ├── bootstrap.py            启动装配表（原 shell/app.py）
│   ├── main_window.py          主窗口 + 左导航
│   ├── nav.py / page.py / widgets.py
│   ├── bridges/axis_editor.py  本地 HTTP 服务 ↔ Qt 信号
│   ├── pages/                  home / hekili / calc / account
│   ├── ui/                     theme / frame / card / widgets（共享表现层）
│   └── assets/input/           按键图标（纯 UI 资源，跟界面走）
│
├── modules/                    【业务】不依赖 app/，能脱离 Qt 跑和单测
│   ├── storage/                唯一 SQL 出口 + 跨模块契约
│   │   ├── contracts.py        Routine / RoutineStep / TYPE_CN / ICON_PREFIX
│   │   ├── dao.py              查询函数（返回 dataclass）
│   │   ├── schema.sql          22 表
│   │   ├── views.sql           4 视图
│   │   └── connection.py       连接 / WAL / 三个根的入口
│   ├── calc/                   配装计算（纯数值）
│   │   ├── core/               zones panel scaling build resources
│   │   ├── sources/            buff_parse echo chain passive outro effects
│   │   ├── analysis/           damage compare support team audit verify
│   │   └── cli.py              命令行（唯一允许 calc → report 的地方）
│   ├── axis/                   战斗轴
│   │   ├── editor.py           排轴编辑器（单页 HTML）
│   │   ├── serve.py            本地服务（127.0.0.1）
│   │   ├── convert.py          编辑器格式 ⇄ 契约 ⇄ 运行时剧本
│   │   └── timeline.py         只读时间轴预览
│   ├── report/                 静态网页渲染（原 calc/render）
│   └── hekili/                 连招提示（纯代码，不含数据）
│       ├── api.py / controller.py
│       ├── core/               director script_parser
│       ├── ui/                 overlay_window settings_window
│       └── utils/              paths config input_listener asset_manager
│
├── pipelines/                  【数据生产】不参与日常运行
│   ├── factory/                抓配表 → _raw → combat.db
│   ├── kurobbs/                玩家账号 → user.db
│   └── asset_factory/          素材工坊（隔离 cv2，单独入口）
│
├── data/                       【数据】全部运行期数据，与源码分离
│   ├── combat.db               配表库（可重建，进版本库）
│   ├── user.db                 玩家账号（gitignore）
│   ├── config.json             用户配置（gitignore，首次启动生成）
│   ├── configs/routines/       剧本（可分享，进版本库）
│   ├── logs/                   运行日志（gitignore）
│   ├── combat/                 _raw 原文 + 攻略档 + 人工维护的 JSON 补丁
│   ├── icons/                  characters（旧，含 _general）+ skills（新扁平库）
│   └── video/                  录像源（gitignore）
│
├── tests/                      【测试】按归属分目录，一条命令跑完
│   ├── storage/  calc/  hekili/
│   └── __init__.py             让 discover 能进子目录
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
`modules/hekili/core/routine_lint.py` 能打印每一步素材到底从哪来（`explain_icon_path`）。
