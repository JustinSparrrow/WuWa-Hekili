# report —— 静态配装报表渲染模块

负责将 `modules/calc` 与 `modules/storage` 的数值结果渲染为离线静态 HTML 网页，所有产物统一输出至 `out/report/`（由 `storage.connection.report_out_dir()` 定位），不依赖 Qt。

## 文件清单

| 文件 | 输出产物 | 说明 |
|---|---|---|
| `entry.py` | `out/report/index.html` | 配装报表总入口页 |
| `atlas.py` | `out/report/character_atlas.html` | 全角色横向对比图鉴 |
| `report.py` | `out/report/characters/<角色>.html` | 单角色交互式配装与武器拉表页（前端下拉切换武器本地重算） |
| `outro_page.py` | `out/report/outro.html` | 全角色延奏技能与拐力总表 |

## 依赖方向

`app/pages/calc_page.py`（或 `modules/calc/cli.py`） → `modules/report` → `modules/calc` → `modules/storage`。
