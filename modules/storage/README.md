# storage —— 数据访问与契约层

全项目**唯一的数据出口与跨模块契约层**。上层业务模块（`hekili` / `axis` / `calc` / `report`）均通过 `dao.py` 和 `contracts.py` 读取数据，不直接编写 SQL，也不绕过本层直接扫描 `data/` 原文。

## 两个 SQLite 数据库

| 文件 | 用途 | 版本库 | 数据来源 |
|---|---|---|---|
| `data/combat.db` | 游戏配表快照（角色 / 技能 / 武器 / 声骸 / 剧本索引 / 攻略索引 / 实测与校正覆盖） | 进版本库（可重建） | `pipelines/combat/build_combat_db.py` |
| `data/user.db` | 玩家个人账号数据（UID / 角色真实面板 / 共鸣链 / 武器 / 声骸） | `.gitignore`（隐私隔离） | `pipelines/kurobbs/sync.py` |

## 文件清单

| 文件 | 职责 |
|---|---|
| `connection.py` | 数据库连接（WAL + 外键）、自动补列、全项目路径出口（`repo_root` / `data_dir` / `icons_dir` / `out_dir` / `report_out_dir`） |
| `schema.sql` / `views.sql` | 配表库 22 张表结构与 4 个口径视图（`v_action` 自动 `COALESCE(实测, 解包)`） |
| `user_schema.sql` | 玩家账号库结构（`account` / `user_character` / `user_echo`） |
| `seed_echo_stats.sql` | 声骸主副词条池静态种子 |
| `dao.py` | 全项目统一读写入口，返回 dataclass（含 `load_user_profiles()` 与 `load_hit_resources()`） |
| `raw_hits.py` | 从官方解包原文件 `data/combat/_raw/<id>.json` 的 `skill.damage` 精确提取每招命中协奏（`element_power/100`）与命中基础回能（`energy/100`） |
| `contracts.py` | 跨模块纯数据契约：`Routine` / `RoutineStep` / `ActionRef` 及唯一动作常量（`ACTION_TYPES` / `SWITCH_TYPES` / `TYPE_CN` / `SLOT_HINT` / `DEFAULT_DURATIONS_MS`） |

## 测试

```bash
python -m unittest discover -s tests/storage -p "test_*.py"
```
