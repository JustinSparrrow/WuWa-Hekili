# 角色战斗数据库设计

> 目标：把 `data/combat/` 下的 61 个 JSON 换成 SQLite，让"查一个动作的数值"
> 从"load 100KB 文件再内存扫描"变成一条带索引的 SQL。
>
> **只存满级数值**：技能取 Lv10，角色取 Lv90。不做等级曲线。

## 一、为什么需要换

现在 61 个 JSON 文件、8.7 MB。看着不大，但用法一变就是问题：

| 现在的痛点 | 具体场景 |
|---|---|
| 悬浮窗每 33ms tick | 要查"当前这步的协奏值/时长"，得把整份角色 JSON 读进内存 |
| 跨角色查询做不了 | "哪些角色的变奏回 15 协奏"、"队伍里 CD ≤ 8 秒的技能有哪些" |
| 没有历史 | 版本更新覆盖文件，答不了"3.8 → 3.9 琳奈改了什么" |
| 实测无处安放 | 自己测的动作时长放哪？重新抓数据就冲没了 |
| 人工修订会被覆盖 | 手工修正的延奏增益，`--rebuild` 一跑就没 |

前两条是性能，后三条是**数据治理**——这才是必须换库的真正理由。

## 二、三个核心决策

### 决策 1：只存满级，一行一个参数

原始数据每个参数带 20 个等级的数值。全存下来是 41120 行，而实际用途
99% 都是"满级是多少"。所以直接取 Lv10 落一行：

```
skill_param
  label  普攻第二段伤害
  kind   dmg
  hits   3              ← 段数（各级相同，只有数值在变）
  raw    52.39%+52.39%+52.39%
  total  157.17         ← 总倍率
  value  NULL           ← 多段时无单值
```

2056 行，整库约 1 MB。

**代价：等级曲线没了。** 将来要算"共鸣链 +1 技能等级提升多少"，
得从 `_raw/` 里的原始 JSON 重抽。所以 `_raw/` 不能再当临时目录删。

### 决策 2：数据集版本化，而不是"当前版本"

`dataset` 表一行 = 一次抓取（source + version + lang + fetched_at）。
`character` 挂 `dataset_id`，所以 3.8 和 3.9 的数据可以共存。

代价：所有查询要多过滤一个 `dataset_id`。所以用视图封一层，日常查询不感知。

好处：版本对比变成一条 SQL。

```sql
-- 3.8 到 3.9，哪些角色的协奏能量变了
SELECT a.name_cn, pa.label, pa.total AS v38, pb.total AS v39
FROM character a
JOIN character b   ON b.name_cn = a.name_cn
JOIN skill sa      ON sa.character_id = a.id
JOIN skill sb      ON sb.character_id = b.id AND sb.slot = sa.slot
JOIN skill_param pa ON pa.skill_id = sa.id
JOIN skill_param pb ON pb.skill_id = sb.id AND pb.label = pa.label
WHERE a.dataset_id = 1 AND b.dataset_id = 2
  AND pa.kind = 'concert' AND pa.total <> pb.total;
```

### 决策 3：解包值与实测值分开存

最关键的决策。解包数据**缺动作时长**，而时长只能自己测。
如果直接往 `skill` 表加 `duration_ms` 列，重抓数据时这一列会被清空。

所以单独一张 `observed_value`，按 `(角色, 对象, 字段)` 记录实测/人工值，
查询时用 `COALESCE(实测, 解包)` 取有效值。

**这张表用文本业务键，不用自增 id。** 这是被现实逼出来的：

```
character_key   subject_kind   subject_key             field              含义
琳奈            skill          basic|泛彩流光           duration_ms        这一招占多久
琳奈            param          basic|普攻第二段伤害      concert            修正后的协奏能量
琳奈            character      NULL                    outro_buff_value   延奏增益数值
琳奈            character      NULL                    outro_buff_ms      增益持续时间
```

如果存 `skill_id` 这种自增主键，重建库时 id 会重排，你测的所有数据瞬间指向
别的技能——更糟的是外键 `ON DELETE CASCADE` 会在 DROP 表时把它们**直接删掉**。
换成 `slot|技能名`、`slot|参数名` 这种业务键，重建多少次都不会断链。

代价：失去外键约束，引用完整性只能靠建库脚本的拼名规则保证。
但本来多态关联就没法做外键，这个代价是必须付的。

**这张表是唯一不会被重建清空的表。** 建库脚本只 `CREATE TABLE IF NOT EXISTS` 它，
其余表每次重建都 `DROP`。

## 三、表结构

```sql
PRAGMA journal_mode = WAL;      -- 读写并发：悬浮窗读的时候后台还能写
PRAGMA foreign_keys = ON;       -- 级联删除要生效
PRAGMA synchronous = NORMAL;    -- WAL 下够安全，比 FULL 快

-- 字典
CREATE TABLE element (
  id      INTEGER PRIMARY KEY,          -- 1..6
  name_cn TEXT NOT NULL UNIQUE          -- 冷凝/热熔/导电/气动/衍射/湮灭
);

CREATE TABLE weapon_type (
  id      INTEGER PRIMARY KEY,          -- 1..5
  name_cn TEXT NOT NULL UNIQUE          -- 长刃/迅刀/佩枪/臂铠/音感仪
);

-- 数据集：一次抓取一行，多版本共存
CREATE TABLE dataset (
  id         INTEGER PRIMARY KEY,
  source     TEXT NOT NULL,             -- static.nanoka.cc
  version    TEXT NOT NULL,             -- 3.8
  lang       TEXT NOT NULL DEFAULT 'zh',
  fetched_at TEXT NOT NULL,
  UNIQUE(source, version, lang)
);

-- 角色（满级属性直接放列里，不再单开表）
CREATE TABLE character (
  id         INTEGER PRIMARY KEY,
  dataset_id INTEGER NOT NULL REFERENCES dataset(id) ON DELETE CASCADE,
  game_id    TEXT NOT NULL,             -- 1509（nanoka 的数字 id）
  name_cn    TEXT NOT NULL,
  name_en    TEXT,
  code       TEXT,                      -- 拼音代号，跟 assets/characters 关联
  nick_name  TEXT,
  rarity     INTEGER,
  element_id INTEGER REFERENCES element(id),
  weapon_id  INTEGER REFERENCES weapon_type(id),
  hp_90      REAL,
  atk_90     REAL,
  def_90     REAL,
  UNIQUE(dataset_id, game_id)
);

CREATE TABLE character_tag (            -- 定位标签：快速协奏/伤害加深...
  character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
  tag          TEXT NOT NULL,
  PRIMARY KEY (character_id, tag)
);

CREATE TABLE character_trait (          -- 突破自带属性（暴击提升 1.2%）
  id           INTEGER PRIMARY KEY,
  character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
  name         TEXT NOT NULL,
  value_text   TEXT
);

-- 技能
CREATE TABLE skill (
  id           INTEGER PRIMARY KEY,
  character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
  node         TEXT,                    -- nanoka 的节点号
  slot         TEXT NOT NULL CHECK (slot IN
                 ('basic','heavy','skill','ult','intro','outro','forte','passive','tune_break')),
  type_cn      TEXT,                    -- 原始中文：常态攻击/共鸣解放...
  name         TEXT,
  desc         TEXT,                    -- 已去富文本
  UNIQUE(character_id, node)
);

-- 参数（满级数值直接在这一行）
CREATE TABLE skill_param (
  id         INTEGER PRIMARY KEY,
  skill_id   INTEGER NOT NULL REFERENCES skill(id) ON DELETE CASCADE,
  ord        INTEGER NOT NULL,          -- 节点内的顺序
  label      TEXT NOT NULL,             -- 普攻第二段伤害
  kind       TEXT NOT NULL CHECK (kind IN
               ('dmg','concert','cd','energy','sta','duration','other')),
  hits       INTEGER DEFAULT 1,         -- 段数（这一招打几下）
  raw        TEXT,                      -- "52.39%+52.39%+52.39%"
  value      REAL,                      -- 单值（协奏/CD/耐力/单段倍率）
  total      REAL,                      -- 总倍率（多段时 = 每段 × 段数）
  parts_json TEXT,                      -- [{"v":52.39,"n":3}] 多段明细
  UNIQUE(skill_id, ord)
);

-- 共鸣链（参数用 JSON 列，不再单开表）
CREATE TABLE chain (
  id           INTEGER PRIMARY KEY,
  character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
  level        INTEGER NOT NULL,        -- 1..6
  name         TEXT,
  desc         TEXT,                    -- 含 {0} {1} 占位符
  params_json  TEXT,                    -- ["120%","100%","6"]
  UNIQUE(character_id, level)
);

-- 实测与人工修订（重建时保留；用业务键，不用自增 id）
CREATE TABLE IF NOT EXISTS observed_value (
  id            INTEGER PRIMARY KEY,
  character_key TEXT NOT NULL,        -- 角色中文名，稳定
  subject_kind  TEXT NOT NULL CHECK (subject_kind IN ('character','skill','param')),
  subject_key   TEXT,                 -- 'basic|泛彩流光' / 'basic|普攻第二段伤害' / NULL
  field         TEXT NOT NULL,        -- duration_ms / concert / outro_buff_value
  value         REAL,
  value_text    TEXT,
  source        TEXT NOT NULL CHECK (source IN ('measured','manual','community')),
  note          TEXT,
  created_at    TEXT NOT NULL,
  UNIQUE(character_key, subject_kind, subject_key, field)
);
```

`skill` 和 `skill_param` 是两层不是一层，因为**一个节点里混着多个动作**：
"常态攻击"节点里同时有普攻 1-4 段、重击、空中攻击、闪避反击。
所以定位具体动作必须靠 `skill_param.label`，不能靠 `skill.slot`。

## 四、索引

```sql
CREATE INDEX idx_skill_char_slot  ON skill(character_id, slot);
CREATE INDEX idx_param_skill_kind ON skill_param(skill_id, kind);
CREATE INDEX idx_param_label      ON skill_param(label);
CREATE INDEX idx_char_name        ON character(name_cn);
CREATE INDEX idx_char_code        ON character(code);
CREATE INDEX idx_obs_subject      ON observed_value(character_id, subject_kind, field);
```

`idx_param_skill_kind` 是最热的——"这个角色所有协奏值"、"所有 CD" 都走它。

## 五、视图（日常查询的唯一入口）

```sql
CREATE VIEW v_action AS
SELECT
  c.id      AS character_id,
  c.name_cn AS character,
  c.code,
  s.id      AS skill_id,
  s.slot,
  s.type_cn,
  s.name    AS skill_name,
  p.id      AS param_id,
  p.label,
  p.kind,
  p.hits,
  p.raw,
  p.total,
  COALESCE(o.value, p.value, p.total) AS effective,
  o.source  AS observed_source
FROM character c
JOIN skill s       ON s.character_id = c.id
JOIN skill_param p ON p.skill_id = s.id
LEFT JOIN observed_value o
       ON o.character_key = c.name_cn
      AND o.subject_kind = 'param'
      AND o.subject_key = s.slot || '|' || p.label
      AND o.field = p.kind
WHERE c.dataset_id = (SELECT MAX(id) FROM dataset);
```

`effective` 是全库最该被用的那一列：**有实测用实测，没有用解包值**。
上层代码只认它，不需要关心数据从哪来。

```sql
CREATE VIEW v_concert AS
SELECT character, slot, label, hits, effective AS concert
FROM v_action WHERE kind = 'concert';

CREATE VIEW v_cooldown AS
SELECT character, slot, label, effective AS cd_seconds
FROM v_action WHERE kind = 'cd';
```

## 六、写轴会用到的查询

```sql
-- 1. 琳奈全部动作的协奏产出（换人节奏的原料）
SELECT slot, label, hits, effective FROM v_action
WHERE character = '琳奈' AND kind = 'concert';

-- 2. 这套队伍里 8 秒内能转好的技能
SELECT character, label, cd_seconds FROM v_cooldown
WHERE character IN ('爱弥斯','琳奈','莫宁') AND cd_seconds <= 8;

-- 3. 还没测过时长的技能（录制模式的待办清单）
SELECT c.name_cn, s.slot, s.name
FROM skill s JOIN character c ON c.id = s.character_id
LEFT JOIN observed_value o
       ON o.character_key = c.name_cn AND o.subject_kind = 'skill'
      AND o.subject_key = s.slot || '|' || s.name
      AND o.field = 'duration_ms'
WHERE o.id IS NULL AND c.dataset_id = (SELECT MAX(id) FROM dataset)
ORDER BY c.name_cn, s.slot;

-- 4. 悬浮窗查单个动作
SELECT * FROM v_action WHERE character = '琳奈' AND label = '普攻第二段伤害';

-- 5. 谁还没填延奏增益（缺口进度表）
SELECT c.name_cn
FROM character c
LEFT JOIN observed_value o
       ON o.character_key = c.name_cn AND o.subject_kind = 'character'
      AND o.field = 'outro_buff_value'
WHERE o.id IS NULL AND c.dataset_id = (SELECT MAX(id) FROM dataset);
```

查询 3 和 5 把三个数据缺口变成了可勾选的清单，而不是一句"有些数据没有"。

## 七、技术选型

**SQLite**，理由按重要性排：

1. 标准库 `sqlite3`，零依赖。PyInstaller 打包不用额外处理
2. 单文件 `data/combat.db`，可以直接拷走、备份、发给人
3. 两千行 + 多表 JOIN 毫秒级，远没到需要服务端的量级
4. SQL 基本兼容 PostgreSQL，将来真要做云端轴库迁移成本低

## 八、迁移路径

分三步，每步都能独立回滚：

1. **建库**：`tools/factory/build_combat_db.py`，从现有 `_raw/*.json` 灌入
   （已有缓存，不用重新下载）。同时导出 JSON 快照，方便人工查看和 git diff。
2. **接线**：`utils/character_meta.py` 改成查 `v_action`，
   悬浮窗行为不变——用回归测试确认显示没差。
3. **加实测**：录制功能把测到的时长写进 `observed_value`，JSON 库不再参与。

JSON 文件不删。它是数据库的导出视图，人肉可读、能进 git、能手工改一版再导回。
数据库是主存储，JSON 是快照。

## 九、明确不做的

**剧本不进库。** `configs/routines/*.json` 是用户自己编辑的内容，有草稿/试打/
丢弃的生命周期，跟只读的游戏配表性质完全不同。硬塞一起会让"重抓数据"和
"用户编辑"互相干扰。剧本要不要入库是另一个设计问题（届时需要版本历史、
撤销、多设备同步）。

**原始 JSON 不进库。** 65 个文件 8.7 MB，90% 是剧情/语音/立绘。留在 `_raw/`
作为"重新抽取的原料"，尤其现在只存满级——将来要等级曲线就得靠它。

**不做等级曲线。** 已明确：技能取 Lv10、角色取 Lv90。
