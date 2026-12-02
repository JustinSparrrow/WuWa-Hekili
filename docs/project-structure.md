# 项目结构与模块边界

项目按五层职责清晰划分：**外壳装配层 → 业务模块层 → 数据契约层 → 离线管线层 → 运行期数据目录**。

## 目录树

```text
WuWa_Hekili/
├── main.py                      程序唯一入口（切工作目录、初始化日志、启动外壳）
├── build.bat                    Windows 一键打包（GBK 编码，打包前自动跑全量测试）
├── app/                         桌面外壳层（PySide6 主窗口、导航、页面与共享 UI）
│   ├── bootstrap.py             唯一装配表（连接外壳页面与各业务模块）
│   ├── main_window.py / nav.py / page.py
│   ├── pages/                   home / hekili_page / calc_page / account_page
│   ├── bridges/                 axis_editor.py（本地 HTTP 沙盘与 Qt 桥接）
│   ├── ui/                      theme / frame / card / widgets / page_widgets
│   └── assets/input/            键鼠 / Xbox 手柄按键提示图（纯 UI 资源）
├── modules/                     核心业务模块（互不越界、零 pipelines/tools 依赖）
│   ├── storage/                 唯一 SQL / 数据出口与跨模块纯数据契约
│   │   ├── connection.py        数据库连接与全项目路径出口
│   │   ├── dao.py               统一查询写入（含 user_profiles / hit_resources / community_frames）
│   │   ├── raw_hits.py          官方解包命中协奏与基础回能落库/读取
│   │   ├── contracts.py         Routine / RoutineStep / ACTION_TYPES / DEFAULT_DURATIONS_MS
│   │   └── schema.sql / views.sql / user_schema.sql / seed_echo_stats.sql
│   ├── calc/                    配装与伤害计算引擎（纯标准库，零 Qt）
│   │   ├── core/                zones / panel / scaling / build / resources / tune_break
│   │   ├── sources/             buff_parse / action_type / echo / chain / passive / outro / effects
│   │   ├── analysis/            damage / compare / support / team / audit / verify
│   │   └── cli.py               命令行入口
│   ├── axis/                    战斗轴与合轴沙盘（纯 Python + Web，零 Qt / hekili）
│   │   ├── catalog.py           角色动作树、形态子分组、社群帧数接入、懒加载首屏
│   │   ├── buffs.py             延奏 / 大招 / 固有 / 链 / 武器 / 套装 / 主声骸 / 处决增伤提取
│   │   ├── forte.py             全角色共鸣回路槽位与官方规则提取
│   │   ├── triggers.py          全角色固有 / 武器 / 共鸣链协奏与回能触发器（带 CD）
│   │   ├── editor.py / admin.py / serve.py / convert.py / ledger.py / timeline.py
│   │   └── web/                 前端资源（editor.{html,css,js} / admin.{html,css,js}）
│   ├── hekili/                  实时连招悬浮窗（零 pipelines 依赖）
│   │   ├── api.py / controller.py
│   │   ├── core/                director / script_parser / routine_lint
│   │   ├── ui/                  overlay_window / settings_window
│   │   └── utils/               paths / config_manager / input_listener / asset_manager / character_meta / logger
│   └── report/                  静态 HTML 配装报表渲染（entry / atlas / report / outro_page）
├── pipelines/                   离线数据生产与版本持续更新（不被 modules/* import）
│   ├── updater/                 一键版本持续更新总控（检测新版本 + 社区滞后保留与提醒）
│   ├── combat/                  解包抓取、建库、Wiki 文本与 WuwaLAB 帧数导入
│   ├── assets/                  官方技能图/头像/声骸图标抓取、录像逐帧标定、素材工坊
│   └── kurobbs/                 库街区短信登录与账号练度同步
├── tools/                       开发辅助、打包辅助与压测脚本
├── tests/                       单元测试与集成测试（镜像 modules/ 与 pipelines/）
├── data/                        运行期数据目录
│   ├── combat.db                游戏配表快照（含 action_hit_resource）
│   ├── user.db                  玩家隐私账号库（gitignore）
│   ├── config.json              个人键位与手感配置（gitignore）
│   ├── combat/                  wiki_skills.json / frames_community.json / scaling.json / resources.json / tune_break.json
│   ├── configs/routines/        战斗轴 JSON 剧本
│   └── icons/                   skills（技能图）+ avatars（头像）+ general（通用图）+ echoes（声骸图，gitignore）
└── docs/                        精简核心文档
```

## 模块依赖铁律

1. **严格单向分层**：`app/` 负责向下装配 `modules/*` 与 `pipelines/*`；`modules/` 严禁 `import pipelines` 或 `import tools`；`pipelines/` 除 `assets/window.py`（由外壳打开的 GUI 窗口）外只依赖 `modules/storage/`。
2. **唯一数据出口**：所有 SQL 与运行期配表/帧数/账号读取全部收口到 `modules/storage/`。
3. **运行期零耦合**：`hekili` 与 `axis` 互不 import，通过 `modules/storage/contracts.py` 的 `Routine` 契约交换剧本。
