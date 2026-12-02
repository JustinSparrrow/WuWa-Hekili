# axis —— 战斗轴与合轴沙盘模块

负责**合轴排轴沙盘、动作校正台、契约转换、轴伤害账本、自动 Buff 追踪与只读时间轴预览**。本模块不依赖 `modules/hekili` 或 `PySide6`。

## 目录结构

| 路径 | 职责 |
|---|---|
| `catalog.py` | 装配角色动作树（按形态子分组排序、描述驱动按键推断）、同步 `user.db` 真实充能与主声骸、服务模式零 PIL 懒加载首屏 |
| `buffs.py` | 自动提取角色延奏、大招/技能/回路、固有、已解锁共鸣链、已穿戴武器、声骸套装与主声骸技能的持续 Buff |
| `forte.py` | 全角色通用共鸣回路（Forte Circuit）槽位与官方规则提取器（合并 `resources.json` 与 `wiki_skills.json`） |
| `triggers.py` | 全角色协奏/回能触发特效提取器（固有技能 + 已解锁共鸣链 + 已装备武器精炼特效，带独立 CD） |
| `editor.py` | 排轴编辑器 HTML 组装与静态导出（前端位于 `web/editor.{html,css,js}`） |
| `admin.py` | 动作校正台后端与渲染：修改左栏显示名、分组、按键类型、排序、隐藏与图标，持久化至 `observed_value`（前端位于 `web/admin.{html,css,js}`） |
| `serve.py` | 本地 HTTP 服务（`127.0.0.1`）：提供保存到项目、实测参数落库、校正台与 `POST /api/ledger` 伤害账本接口 |
| `convert.py` | 编辑器 JSON ⇄ `storage.contracts.Routine` 契约双向转换 |
| `ledger.py` | 轴伤害账本核心计算（CLI 薄壳在 `tools/checks/axis_ledger.py`） |
| `timeline.py` | 基于 `contracts.from_runtime()` 的只读时间轴 HTML 生成 |
| `web/` | 排轴编辑器与校正台的前端静态资源（HTML / CSS / JS） |

## 核心沙盘特性

- **极速懒加载首屏**：服务模式首屏仅下发角色目录与头像 URL（~40ms / 280KB），选人时按需拉取动作树；
- **社群 60fps 帧数与实测闭环**：动作时长按 `玩家实测 (obs) > WuwaLAB 社群帧数 (已扣 timeStop 时停帧) > 类型默认` 三级取值，内置 60fps 帧换算与三击秒表；
- **账号练度定制与动态主声骸**：顶栏一键同步库街区 `user.db`，自动套用真实共鸣效率、共鸣链、武器精炼、声骸套装与主声骸图标/技能/Buff，账本支持「我的实装练度」与「裸装对比」切换；
- **完整能量与机制追踪**：官方解包命中协奏/回能 + 固有/武器/共鸣链带 CD 触发器 + 前台 100% / 后台 50% 回能 + 全角色独立「共鸣回路」轨 + 展示全队已触发/未触发的「Buff 覆盖」轨（含队友处决触发后台增伤与切人切断可视化）。

## 常用入口与测试

```bash
python tools/open_axis_editor.py                                   # 启动本地服务并打开沙盘
python tools/preview_axis.py data/configs/routines/爱琳莫轮椅轴.json # 生成只读时间轴
python tools/checks/axis_ledger.py data/configs/routines/爱琳莫轮椅轴.json
python -m unittest discover -s tests/axis -p "test_*.py"           # 单元测试
```
