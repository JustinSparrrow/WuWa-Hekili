# storage —— 数据层

全项目**唯一的 SQL 出口**。上层（`hekili` / `axis` / `calc`）只调 `dao.py` 的函数、
拿 dataclass，不写 SQL、不碰连接。

## 两个库，两套规矩

| 文件 | 是什么 | 进版本库吗 | 怎么来 |
|---|---|---|---|
| `data/combat.db` | 配表快照：角色 / 技能 / 武器 / 声骸 / 剧本索引 / 攻略索引 | **进**（可重建） | `axis/factory/build_combat_db.py` 从 `data/combat/_raw/` 灌 |
| `data/user.db` | 你自己的号：UID / 角色 / 共鸣链 / 武器 / 声骸 | **不进**（gitignore） | `axis/kurobbs/sync.py` 从库街区拉 |

为什么拆开：`combat.db` 是"游戏里有什么"，`user.db` 是"你号上有什么"。
前者进版本库所有人共用，后者有 UID 属隐私 —— **靠文件边界而不是靠自觉**。
早先 `user_echo` 放在 `combat.db` 里，等于把账号信息提交上去。

## 文件

| 文件 | 内容 | 改动时要注意 |
|---|---|---|
| `schema.sql` | 配表库的**结构**：22 张表 + 索引 | 改 CHECK / 列类型必须**删库重建**（SQLite 改不了约束） |
| `views.sql` | 配表库的**口径**：6 个视图（`v_action` / `v_concert` / `v_cooldown` / `v_weapon` / `v_echo` / `v_echo_set`） | 改"怎么算"，不改"存什么" |
| `user_schema.sql` | 用户库结构：`account` / `user_character` / `user_echo` | 可以 `ALTER ADD COLUMN` 补列（`connection._add_missing_columns`） |
| `seed_echo_stats.sql` | 声骸词条池（配表里完全没有，只能人工维护） | 数值三处分歧见 changelog v3.3 / 遗留清单 |
| `dao.py` | 所有查询与写入，返回 dataclass | 按**问题**分组，不按表分组（`find_actions()` 而不是 `CharacterDAO`） |
| `connection.py` | 连接、建库、补列、`icons_dir()` / `user_db_path()` | 测试传 `path=` 到临时目录，别碰真实文件 |
| `tests/` | 12 项（routine 计数 / 用户库拆分） | 系统 python 就能跑，不需要 PySide6 |

## 设计约定（踩过的）

1. **表存"游戏里的事实"，视图算"我们要的口径"**。
   `v_action.effective = COALESCE(observed_value, 解包值)` —— 上层不要再自己判一遍"用哪个"。
2. **`observed_value` 用文本业务键**（`character|slot|label`），不用自增 id。
   库是重建出来的，id 每次重排；用 id 关联，重建一次就断链。
3. **只存满级**（Lv10 / Lv90）。等级曲线不在库里，在 `data/combat/_raw/` ——
   删了 `_raw` 就再也补不回来，它不是缓存。
4. **DAO 返回 dataclass，不返回 Row / dict**。字段名拼错要能被 pyflakes 抓到，
   `row["charcter"]` 这种只能运行时炸。
5. **查询默认只读连接**（`connect(readonly=True)`）。写操作显式给 `conn`，
   一是不容易误写，二是测试好塞临时库。

## 常用入口

```python
from storage import dao

dao.list_characters()                  # 61 个角色（CharacterMeta）
dao.find_actions("菲比", kind="dmg")    # 伤害条目（Action，带 hits / effective）
dao.list_skills("菲比")                 # 技能定位（SkillBrief：slot / name / desc）
dao.echo_set_effects("凝夜白霜")         # 套装效果（按件数）
dao.upsert_playbook(...)               # 攻略档索引（正文留在文件里）
dao.list_routines()                    # 剧本（Routine，raw 是原始 JSON）
```

表关系图（25 张表全景、哪些是空的）见 [docs/db-schema.md](../docs/db-schema.md)。

## 测试

```bash
python storage/tests/test_routine_count.py
python storage/tests/test_user_db.py
```

12 项，不依赖 PySide6。`test_user_db.py` 用临时目录建库，跑完删掉 ——
**不要**让它指向真实的 `data/user.db`。
