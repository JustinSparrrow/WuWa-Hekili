# 项目结构

```text
WuWa_Hekili/
├── main.py                      薄入口：注入 sys.path，转交 app.bootstrap（打包入口）
├── pyproject.toml               工具配置（ruff / unittest），不用于 pip install
├── build.bat                    一键打包脚本（GBK 编码，版本号在顶部单点修改）
├── requirements.txt             运行依赖
│
├── app/                         【外壳层】只管 Qt 窗口、页面与装配，不含业务
│   ├── bootstrap.py             启动与信号装配表
│   ├── main_window.py           主窗口 + 左导航
│   ├── nav.py / page.py         导航与页面基类
│   ├── bridges/axis_editor.py   本地 HTTP 服务 ↔ Qt 信号桥接
│   ├── pages/                   home / hekili_page / calc_page / account_page
│   ├── ui/                      共享表现层：theme / frame / card / widgets / page_widgets
│   └── assets/input/            按键提示图标（纯 UI 资源）
│
├── modules/                     【核心业务层】不依赖 app/，可脱离 Qt 独立单测
│   ├── storage/                 唯一 SQL / 数据出口 + 跨模块契约
│   │   ├── contracts.py         Routine / RoutineStep / ACTION_TYPES / TYPE_CN / SLOT_HINT / DEFAULT_DURATIONS_MS
│   │   ├── dao.py               查询与写入函数（返回 dataclass，含 user_profiles / hit_resources）
│   │   ├── raw_hits.py          官方 `_raw` skill.damage 命中协奏与基础回能读取器
│   │   ├── connection.py        连接 / WAL / 数据目录与输出目录入口
│   │   └── schema.sql / views.sql / user_schema.sql / seed_echo_stats.sql
│   ├── calc/                    配装与伤害计算（纯数值）
│   │   ├── core/                zones / panel / scaling / build / resources / tune_break
│   │   ├── sources/             buff_parse / action_type / echo / chain / passive / outro / effects
│   │   ├── analysis/            damage / compare / support / team / audit / verify
│   │   └── cli.py               命令行入口
│   ├── axis/                    战斗轴与排轴沙盘（不 import hekili / Qt）
│   │   ├── catalog.py           角色动作树装配、图标池、按键推断与覆盖应用
│   │   ├── buffs.py             自动提取角色延奏/大招/固有/链/武器/套装持续 Buff
│   │   ├── editor.py            排轴编辑器页面组装与静态导出
│   │   ├── admin.py             动作校正台后端逻辑与页面渲染
│   │   ├── serve.py             本地 HTTP 服务（127.0.0.1）
│   │   ├── convert.py           编辑器 JSON ⇄ Routine 契约转换
│   │   ├── ledger.py            轴伤害账本核心计算
│   │   ├── timeline.py          只读时间轴网页渲染
│   │   └── web/                 前端模板与脚本（editor.{html,css,js} / admin.{html,css,js}）
│   ├── report/                  静态 HTML 报表渲染（atlas / entry / outro_page / report）
│   └── hekili/                  实时连招提示（纯代码包，不含运行期数据）
│       ├── api.py / controller.py
│       ├── core/                director / script_parser / routine_lint
│       ├── ui/                  overlay_window / settings_window
│       └── utils/               paths / config_manager / input_listener / asset_manager / character_meta / logger
│
├── pipelines/                   【数据生产层】不参与日常运行，按职责分三类
│   ├── combat/                  配表抓取、攻略采集与 combat.db 建库（含 db/*.json 映射表）
│   ├── assets/                  官方图标抓取/索引与录像裁图素材工坊（window.py + factory_config.json）
│   └── kurobbs/                 玩家账号数据同步（写 data/user.db）
│
├── tools/                       【开发与运维工装】
│   ├── build/                   打包辅助（make_version / make_zip / size_report / pack_context）
│   ├── checks/                  检查与压测（axis_ledger / check_input_ids / coverage / mem_bench / mem_probe / playbook_audit）
│   ├── assets/                  预览底图（backdrop.jpg）
│   └── open_axis_editor.py / preview_axis.py / preview_ui.py / scaffold.py
│
├── data/                        【运行期数据】与源码彻底分离
│   ├── combat.db                配表库（可重建，进版本库）
│   ├── user.db                  玩家账号库（gitignore）
│   ├── config.json              用户配置（gitignore，首次运行生成）
│   ├── configs/routines/        剧本 JSON
│   ├── combat/                  wiki_skills.json / 攻略档 / 人工维护配置（_raw 与中间 JSON 均 gitignore）
│   ├── icons/                   skills（官方技能图）+ avatars（扁平角色头像）+ general（通用图）
│   └── logs/ / video/           日志与录屏源（gitignore）
│
├── tests/                       【测试层】与 modules/ 严格镜像
│   ├── storage/                 数据层测试
│   ├── calc/                    配装与伤害计算测试
│   ├── axis/                    轴转换、目录、账本、时间轴与本地服务测试
│   ├── hekili/                  状态机、解析器与资源管理测试
│   └── integration/             编辑器 → 契约 → 实战状态机端到端测试
│
├── out/                         【生成物统一出口】report/ / preview/ / context/（gitignore）
└── docs/                        【现行文档】架构、公式、表结构与开发规范
```

## 依赖方向只能朝下

```text
app ──→ modules/{hekili, axis, calc, report} ──→ modules/storage ──→ sqlite3
 └─→ app/ui（共享表现层，不依赖业务逻辑）
```

四条硬约定：

1. **业务模块边界清晰**：`modules/` 下严禁 `import pipelines` 或 `import tools`；`hekili` 与 `axis` 互不 import；外壳 `app/` 负责页面与窗口的最终装配（包括按需打开 `pipelines/assets/window.py` 素材工坊）。
2. **SQL 与契约收口在 `modules/storage/`**：所有 SQL 只写在 `modules/storage/dao.py`，跨模块轴数据与常量收口在 `modules/storage/contracts.py`。
3. **路径根统一入口**：
   - `modules.storage.connection.repo_root()` / `data_dir()` / `icons_dir()` / `out_dir()` / `report_out_dir()`
   - `modules.hekili.utils.paths.repo_root()` / `data_root()` / `app_root()`
   - 严禁靠数 `dirname` 层数定位根目录。
4. **改完跑全量测试**：`python -m unittest discover -s tests -p "test_*.py"`。
