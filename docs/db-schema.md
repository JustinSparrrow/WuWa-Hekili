# 战斗数据库结构（combat.db）

> 生成于 2026-11-30。DDL 唯一真相是 `storage/schema.sql`，视图是 `storage/views.sql`。
> 本文只是**读图用**，改了表结构请回来同步。

23 张表 + 6 个视图。按 `schema.sql` 的分域约定：

| 域 | 规则 | 表 |
|---|---|---|
| **配表域** | 只读，从解包重建，挂 `dataset_id` 且 `ON DELETE CASCADE` | character / skill / skill_param / chain / weapon / weapon_refine / echo / echo_set / echo_set_effect / echo_set_member / skill_icon / action_time |
| **用户域** | 可编辑，重抓配表**绝不动**，用文本业务键 | routine / observed_value / playbook |
| **账号域** | 单独一个库 `data/user.db`，**不进版本库** | account / user_character / user_echo |
| **字典 / 参数** | 手工维护，不挂 dataset | element / weapon_type / dataset / echo_intensity / echo_main_stat / echo_substat |

## 配表域

```mermaid
erDiagram
  dataset ||--o{ character : "快照"
  dataset ||--o{ weapon : "快照"
  dataset ||--o{ echo : "快照"
  dataset ||--o{ echo_set : "快照"
  dataset ||--o{ skill_icon : "快照"
  element ||--o{ character : ""
  weapon_type ||--o{ character : ""
  weapon_type ||--o{ weapon : ""
  character ||--o{ skill : "9 槽位"
  skill ||--o{ skill_param : "满级 Lv10"
  character ||--o{ chain : "6 条"
  character ||--o{ skill_icon : "可空=通用图"
  weapon ||--o{ weapon_refine : "5 档"
  echo ||--o{ echo_set_member : ""
  echo_set ||--o{ echo_set_member : "多对多"
  echo_set ||--o{ echo_set_effect : "1/2/3/5 件"

  dataset {
    int id PK
    text source "static.nanoka.cc"
    text version "3.8"
  }
  character {
    int id PK
    int dataset_id FK
    text name_cn
    text name_en "用作目录名"
    int element_id FK
    int weapon_id FK
  }
  skill {
    int id PK
    int character_id FK
    text slot "basic/skill/ult/..."
    text name
    text desc "状态机写在这里"
  }
  skill_param {
    int id PK
    int skill_id FK
    text label "描述这条是什么"
    text kind "dmg/cd/energy/duration"
    real total "满级倍率"
    text parts_json "逐段倍率"
  }
  chain {
    int id PK
    int character_id FK
    int level "1-6"
    text desc "带 {0} 占位"
  }
  weapon {
    int id PK
    text name_cn
    real max_atk
    text sub_stat
    int is_cosmetic "皮肤要过滤"
  }
  weapon_refine {
    int weapon_id FK
    int refine "1-5"
    int slot "占位符序号"
    real value
  }
  echo {
    int id PK
    text name_cn
    int cost "1/3/4"
    text cost_source "补出来的，要可追溯"
  }
  echo_set {
    int id PK
    text name_cn
  }
  echo_set_effect {
    int set_id FK
    int pieces "不只 2 和 5"
    text desc
  }
```

**独立小池（无外键）**

| 表 | 行 | 说明 |
|---|---|---|
| `echo_intensity` | 4 | 轻波/巨浪/怒涛/海啸 → cost 的游戏规则映射，配表里没有 |
| `echo_main_stat` | 22 | 主词条池，按 cost 分档（4C 攻击 18% / 3C 30% / 1C 33%），含 `is_fixed` 白值 |
| `echo_substat` | 96 | 副词条 13 种 × 档位，多数 8 档、固定攻防 4 档 |

## 用户域（不挂 dataset）

```mermaid
erDiagram
  observed_value {
    int id PK
    text character_key "文本键，不用 id"
    text subject_kind "character/skill/param"
    text field
    real value
    text source "measured/manual/community"
  }
  routine {
    int id PK
    text name
    text team_json "英文名，不用 id"
    int step_count
    text raw_json "完整剧本"
    int is_active
  }
  playbook {
    int id PK
    text bvid "视频唯一键"
    text published_at "发布时间，排序用"
    text character_key
    text path "正文在磁盘"
    text text_kind "caption/asr"
  }
  action_time {
    int id PK
    int dataset_id FK "问题就在这"
    int character_id FK
    text action_type
    int duration_ms
  }
```

四张用户表都**故意不挂外键**：重建配表时自增 id 会重排，挂级联会把玩家数据一起删掉。
`routine` 用英文名引用角色、`observed_value` 用文本业务键。

## 账号库（`data/user.db`，不进版本库）

```mermaid
erDiagram
  account {
    int id PK
    text uid
    text nickname
    text role_id
    text server_id
  }
  user_character {
    int id PK
    text character_key
    int chain_level
    text weapon_key
    int weapon_refine
    text raw_json
  }
  user_echo {
    int id PK
    text character_key
    int slot
    text echo_game_id
    real main_value
    text sub_stats_json
  }
```

三张表都没有外键：`character_key` 是中文名、`echo_game_id` 是游戏内 id。
理由和 `observed_value` 一样 —— 重建配表时自增 id 会重排，存 id 会指错东西且不报错。
**技能等级不存**：只按满级算，存了没人读，反而多一个"是不是满级"的状态要判断。

## 审计：空表与死代码

| 对象 | 行数 | 读者 | 结论 |
|---|---|---|---|
| **`action_time`** | 0 | `dao.action_time()`（没有调用方） | **建议删表 + 删函数**。① 从未写入过；② 它挂了 `dataset_id`，重建配表时会 `CASCADE` 清空 —— 人工实测数据本就该按用户域存（`observed_value` 才是正确归宿） |
| ~~`user_echo`~~ | 0 | — | **已迁到 `data/user.db`**（v3.13）。它属于账号隐私，而这个库跟着仓库走 |
| **`observed_value`** | 0 | 设计中的实测值归宿 | **保留**。文本业务键 + 不挂级联，是对的；只是还没开始填 |
| `v_cooldown` | 156 | **零引用** | 死视图（时间标定回退后没人读），建议删 |
| `v_weapon` | 98 | **零引用** | 死视图，`dao` 直接查 `weapon` 表 |
| `v_concert` | 283 | 1 处 | 留着，`calc` 读协奏值 |
| `character_tag` | 208 | 仅 `gen_review_page.py` | 运行时不用，是"生成页"的素材，留着 |
| `character_trait` | 488 | 仅 `dao.get_character_traits()` | 同上，角色面板用 |
| `routine` | 1 | 主程序 | 与磁盘上 1 个剧本文件一致，不是残留 |

### 有内容但要注意的

- `skill_icon`（481 行）**不是**运行时找图的入口，运行时直接扫目录；这张表用于查缺和打包自检
- `weapon.is_cosmetic` 有 36 行是皮肤（`八千古`、`投影`系列），查询必须 `WHERE is_cosmetic = 0`
- `echo.cost` 有 140 行是**补出来的**（配表缺 intensity），必须看 `cost_source` 才知道怎么补的
