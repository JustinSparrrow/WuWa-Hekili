-- 鸣潮战斗数据库 · 表结构
--
-- 这个文件是 DDL 的唯一真相。建库脚本读它，将来的迁移脚本也读它。
-- 改表结构只改这里，不要在 Python 里再写一份。
--
-- 分域约定（重要）：
--   配表域   只读，从解包更新，丢了能重抓 → 按 dataset_id 清空重建
--   用户域   可编辑，重抓配表绝不动它     → 只 CREATE IF NOT EXISTS
--   跨域     两边都要用
--
-- 凡是能重抓的，都挂 dataset_id 外键并 ON DELETE CASCADE；
-- 凡是用户自己产生的（observed_value / user_echo），一律用文本业务键，不挂级联。

-- ============================================================ 字典

CREATE TABLE IF NOT EXISTS element (
  id      INTEGER PRIMARY KEY,
  name_cn TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS weapon_type (
  id      INTEGER PRIMARY KEY,
  name_cn TEXT NOT NULL UNIQUE
);

-- ============================================================ 跨域

CREATE TABLE IF NOT EXISTS dataset (
  id         INTEGER PRIMARY KEY,
  source     TEXT NOT NULL,
  version    TEXT NOT NULL,
  lang       TEXT NOT NULL DEFAULT 'zh',
  fetched_at TEXT NOT NULL,
  UNIQUE(source, version, lang)
);

-- 唯一不参与重建的表：用文本业务键，重建多少次都不会断链。
-- 存自增 id 会在重建时 id 重排 → 你测的数据指向别的技能，
-- 而且 ON DELETE CASCADE 会在清表时把它一起删掉。
CREATE TABLE IF NOT EXISTS observed_value (
  id            INTEGER PRIMARY KEY,
  character_key TEXT NOT NULL,
  subject_kind  TEXT NOT NULL CHECK (subject_kind IN ('character','skill','param')),
  subject_key   TEXT,
  field         TEXT NOT NULL,
  value         REAL,
  value_text    TEXT,
  source        TEXT NOT NULL CHECK (source IN ('measured','manual','community')),
  note          TEXT,
  created_at    TEXT NOT NULL,
  UNIQUE(character_key, subject_kind, subject_key, field)
);

-- ============================================================ 角色

CREATE TABLE IF NOT EXISTS character (
  id         INTEGER PRIMARY KEY,
  dataset_id INTEGER NOT NULL REFERENCES dataset(id) ON DELETE CASCADE,
  game_id    TEXT NOT NULL,
  name_cn    TEXT NOT NULL,
  name_en    TEXT,
  code       TEXT,
  nick_name  TEXT,
  rarity     INTEGER,
  element_id INTEGER REFERENCES element(id),
  weapon_id  INTEGER REFERENCES weapon_type(id),
  hp_90      REAL,
  atk_90     REAL,
  def_90     REAL,
  UNIQUE(dataset_id, game_id)
);

CREATE TABLE IF NOT EXISTS character_tag (
  character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
  tag          TEXT NOT NULL,
  PRIMARY KEY (character_id, tag)
);

CREATE TABLE IF NOT EXISTS character_trait (
  id           INTEGER PRIMARY KEY,
  character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
  name         TEXT NOT NULL,
  value_text   TEXT
);

-- ============================================================ 技能

CREATE TABLE IF NOT EXISTS skill (
  id           INTEGER PRIMARY KEY,
  character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
  node         TEXT,
  slot         TEXT NOT NULL CHECK (slot IN
                 ('basic','heavy','skill','ult','intro','outro','forte','passive','tune_break')),
  type_cn      TEXT,
  name         TEXT,
  desc         TEXT,
  -- 图库内的相对路径（`SkillIconAimisi/SP_IconAimisiB1` / `SkillIconNor/SP_IconNorKnife`），
  -- 从解包原文 `skill_trees[].skill.icon` 里提取。
  -- **这是"哪张图属于哪个技能"的唯一答案。**
  --
  -- 存完整相对路径而不是光存资源名：目录反推不出来 ——
  -- `SP_IconNorKnife` 和 `SP_IconWeakPointBreakKnife` 都在 `SkillIconNor/` 下，
  -- 而 `SP_IconAimisiB1` 在 `SkillIconAimisi/` 下，没有规律。
  --
  -- 以前没有这一列，图标靠目录名约定（`normal_attack` ↔ `basic`）去猜，
  -- 而约定本身是猜的 —— `SP_Icon<代号>A1..A4` 被当成"普攻 1~4 段"用了很久，
  -- 实际那四张是别的图，普攻在游戏里只有一张按武器的通用图。
  icon         TEXT,
  UNIQUE(character_id, node)
);

-- 只存满级（Lv10）值。等级曲线留在 _raw，需要时重抽。
CREATE TABLE IF NOT EXISTS skill_param (
  id         INTEGER PRIMARY KEY,
  skill_id   INTEGER NOT NULL REFERENCES skill(id) ON DELETE CASCADE,
  ord        INTEGER NOT NULL,
  label      TEXT NOT NULL,
  kind       TEXT NOT NULL CHECK (kind IN
               ('dmg','concert','cd','energy','sta','duration','other')),
  hits       INTEGER DEFAULT 1,
  raw        TEXT,
  value      REAL,
  total      REAL,
  parts_json TEXT,
  UNIQUE(skill_id, ord)
);

-- 共鸣链：6 条/角色，desc 里用 {0}{1} 占位，params 是值数组
CREATE TABLE IF NOT EXISTS chain (
  id           INTEGER PRIMARY KEY,
  character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
  level        INTEGER NOT NULL,
  name         TEXT,
  desc         TEXT,
  params_json  TEXT,
  UNIQUE(character_id, level)
);

-- ============================================================ 图标与动作时长

-- 技能图标索引。扫 `data/icons/characters/` 得到。
--
-- **这是图标查找的唯一数据源** —— hekili 的 AssetManager 查这张表，
-- 不再 `os.listdir`。好处不是快（目录扫描也不慢），是**目录结构不再是接口**：
-- 换命名规则、加子目录、换大小写，都只改入库脚本，不动运行时。
--
-- `character_id` 为 NULL = 全角色共用的图（`_general/` 下）。
-- `category` 可以是带层级的路径片段（`normal_attack/sword`），因为通用库
-- 按武器类型分文件：长剑角色借不到太刀角色的普攻图。
CREATE TABLE IF NOT EXISTS skill_icon (
  id           INTEGER PRIMARY KEY,
  dataset_id   INTEGER NOT NULL REFERENCES dataset(id) ON DELETE CASCADE,
  -- NULL = 通用图。SQLite 的外键对 NULL 不校验，正好用来区分
  character_id INTEGER REFERENCES character(id) ON DELETE CASCADE,
  category     TEXT NOT NULL,          -- normal_attack / resonance_skill / normal_attack/sword
  file_name    TEXT NOT NULL,          -- normal_2.png
  rel_path     TEXT NOT NULL,          -- characters/Aemeath/normal_attack/normal_2.png
  UNIQUE(dataset_id, character_id, category, file_name)
);

-- 连招剧本索引。
--
-- **不带 dataset_id** —— 这里放的是用户创作，不是配表快照。
-- 重建配表库（换版本、改 CHECK 约束）时不该把人家写的轴清掉，
-- 所以它和 `observed_value` 一样独立于 dataset 生命周期。
--
-- 角色用**英文名文本**引用（`Aemeath`），不存 character_id：
-- 重建库后 id 会重排，存 id 的话所有轴都会指错人，而且不报错。
CREATE TABLE IF NOT EXISTS routine (
  id           INTEGER PRIMARY KEY,
  name         TEXT NOT NULL UNIQUE,
  file_name    TEXT,                -- configs/routines/xxx.json，导入来源
  team_json    TEXT,                -- {"1": "Aemeath", "2": "Lynae", "3": "Mornye"}
  aliases_json TEXT,                -- {"1": "爱", "2": "琳", "3": "莫"}
  initial_char INTEGER DEFAULT 1,
  step_count   INTEGER DEFAULT 0,   -- opener+loop 的动作数，给列表展示用
  raw_json     TEXT NOT NULL,       -- 完整原始 JSON，解析失败时还能还原
  source       TEXT DEFAULT 'local',-- local / downloaded
  -- 用户手动启停。停用的轴还在列表里，但排在后面、启动时给提示。
  -- 「过时」不存这个字段 —— 那是实时算的（引用的角色还在不在、脚本能不能解析），
  -- 存死值的话角色补回来了它还标着过时。
  is_active    INTEGER NOT NULL DEFAULT 1,
  updated_at   TEXT
);

-- 攻略档索引。**正文在磁盘上**（`data/combat/playbook/<角色>.md`），这里只存索引。
--
-- 为什么不把正文塞进库：正文是给人读、给人改的文档，会有版本、会被人手改标点；
-- 放进 BLOB 之后 diff 不可读、改一个字要写一条 UPDATE。库里只需要能回答
-- "这个角色有哪些攻略档、哪份最新"，那是 SQL 擅长的。
--
-- `published_at` 是**视频发布时间**，不是抓取时间。作者的要求是"近的理解覆盖旧的"，
-- 排序必须按前者；抓取时间只说明我什么时候下的，混用会让老视频因为"刚抓"排到最前。
CREATE TABLE IF NOT EXISTS playbook (
  id            INTEGER PRIMARY KEY,
  bvid          TEXT UNIQUE,        -- B 站唯一标识；手工写的档可空（SQLite 允许多个 NULL）
  title         TEXT,
  author        TEXT,
  published_at  TEXT,               -- YYYY-MM-DD，视频发布日
  duration_s    INTEGER,
  character_key TEXT,               -- 中文角色名；通用/多角色的档留空
  kind          TEXT NOT NULL DEFAULT 'video',   -- video / wiki / post / manual
  source_url    TEXT,
  path          TEXT NOT NULL,      -- 相对仓库根，如 data/combat/playbook/_raw/xxx.txt
  char_count    INTEGER,
  text_kind     TEXT,               -- caption(官方字幕) / asr(本地转写) / manual
  asr_model     TEXT,
  fetched_at    TEXT NOT NULL,
  note          TEXT
);

-- ============================================================ 武器


-- 一把一行，只存 90 级终态。
-- 特效只留原文 + 参数，不做结构化：一条特效里塞了条件、触发方式、状态名、
-- 叠层规则，硬解析必错，错了还看不出来（数值长得都很合理）。
CREATE TABLE IF NOT EXISTS weapon (
  id             INTEGER PRIMARY KEY,
  dataset_id     INTEGER NOT NULL REFERENCES dataset(id) ON DELETE CASCADE,
  game_id        TEXT NOT NULL,
  name_cn        TEXT NOT NULL,
  name_en        TEXT,
  rarity         INTEGER,
  weapon_type_id INTEGER REFERENCES weapon_type(id),
  icon           TEXT,
  desc           TEXT,
  effect_name    TEXT,
  effect_text    TEXT,
  max_atk        REAL,
  sub_stat       TEXT,
  sub_value_max  REAL,
  sub_is_percent INTEGER,
  is_cosmetic    INTEGER NOT NULL DEFAULT 0,
  UNIQUE(dataset_id, game_id)
);

-- 精炼参数：{0}{1}... 每个占位符 × 五档
CREATE TABLE IF NOT EXISTS weapon_refine (
  id         INTEGER PRIMARY KEY,
  weapon_id  INTEGER NOT NULL REFERENCES weapon(id) ON DELETE CASCADE,
  refine     INTEGER NOT NULL,
  slot       INTEGER NOT NULL,
  value_text TEXT,
  value      REAL,
  UNIQUE(weapon_id, refine, slot)
);

-- ============================================================ 声骸

-- 声骸强度 -> cost。配表里没有 cost，只有"轻波级/巨浪级"这种名称，
-- 换算关系是游戏规则不是数据，所以单独一张表，方便人工改而不用动代码。
CREATE TABLE IF NOT EXISTS echo_intensity (
  name TEXT PRIMARY KEY,
  cost INTEGER,
  note TEXT
);

CREATE TABLE IF NOT EXISTS echo (
  id                INTEGER PRIMARY KEY,
  dataset_id        INTEGER NOT NULL REFERENCES dataset(id) ON DELETE CASCADE,
  game_id           TEXT NOT NULL,
  name_cn           TEXT NOT NULL,
  code              TEXT,
  category          TEXT,          -- 残象-自然种 / 异变动物
  intensity         TEXT,          -- 轻波级 / 巨浪级（部分声骸该字段为空）
  intensity_code    INTEGER,
  cost              INTEGER,       -- 从 echo_intensity 回填，推不出就留 NULL
  -- cost 从哪来的：datamine（解包源直接给）/ desc（魔物文案）/ same_code / rank。
  -- 配表里 140 个声骸的强度字段是空字符串，这些值是补出来的 —— 必须能追溯，
  -- 否则算错配装 cost 时无从查起。
  cost_source       TEXT,
  place             TEXT,          -- 瑝珑 / 黎那汐塔
  icon              TEXT,
  skill_desc        TEXT,          -- 声骸技能原文（{0}{1} 占位）
  skill_params_json TEXT,          -- 五档参数
  damage_json       TEXT,          -- 技能伤害结构（倍率/元素/韧性）
  rarity_json       TEXT,          -- 可出的星级 [2,3,4,5]
  monster_info      TEXT,
  UNIQUE(dataset_id, game_id)
);

-- 套装名与图标。group id 是游戏内的套装编号。
CREATE TABLE IF NOT EXISTS echo_set (
  id         INTEGER PRIMARY KEY,
  dataset_id INTEGER NOT NULL REFERENCES dataset(id) ON DELETE CASCADE,
  game_id    TEXT NOT NULL,
  name_cn    TEXT NOT NULL,
  icon       TEXT,
  color      TEXT,
  UNIQUE(dataset_id, game_id)
);

-- 套装效果。
-- desc 是原文（已填好数值，不是模板），params 是拆出来的数字，两者都留。
--
-- **件数不只有 2 和 5。** 3.x 新增了一套体系：失序彼岸之梦、荣斗铸锋之冠、
-- 息界同调之律、焚羽猎魔之影、命理崩毁之弦 都是 3 件套，碎梦亡鬼之魇是 1 件套。
-- 所以这里不写死 CHECK，只要求件数是正数。
CREATE TABLE IF NOT EXISTS echo_set_effect (
  id          INTEGER PRIMARY KEY,
  set_id      INTEGER NOT NULL REFERENCES echo_set(id) ON DELETE CASCADE,
  pieces      INTEGER NOT NULL CHECK (pieces > 0),
  desc        TEXT,
  params_json TEXT,
  UNIQUE(set_id, pieces)
);

-- 一个声骸可以同时属于多个套装（group 是个列表）
CREATE TABLE IF NOT EXISTS echo_set_member (
  echo_id INTEGER NOT NULL REFERENCES echo(id) ON DELETE CASCADE,
  set_id  INTEGER NOT NULL REFERENCES echo_set(id) ON DELETE CASCADE,
  PRIMARY KEY (echo_id, set_id)
);

-- 主词条池：cost 决定能出什么，同一属性在 1/3/4C 上数值不同（攻击% 18/30/33）
-- 一行 = 一个 (cost, 属性) 组合，不用 JSON：要能按 cost 筛、按属性名 JOIN
CREATE TABLE IF NOT EXISTS echo_main_stat (
  id         INTEGER PRIMARY KEY,
  cost       INTEGER NOT NULL CHECK (cost IN (1, 3, 4)),
  stat       TEXT NOT NULL,          -- 暴击率 / 冷凝伤害加成 / 攻击% ...
  value      REAL NOT NULL,
  value_type TEXT NOT NULL CHECK (value_type IN ('pct', 'flat')),
  -- 每个 cost 都有一条"底值"：4C 必带攻击+150、3C 攻击+100、1C 生命+2280。
  -- 它是白值不是随机主词条，算伤害时要单独加，所以标出来。
  is_fixed   INTEGER NOT NULL DEFAULT 0,
  UNIQUE(cost, stat)
);

-- 副词条池：13 种，跟 cost 无关（调谐出来的，与声骸出身无关）。
-- 一行 = (属性, 档位)，档位数不统一：多数 8 档，固定攻/防只有 4 档。
CREATE TABLE IF NOT EXISTS echo_substat (
  id         INTEGER PRIMARY KEY,
  stat       TEXT NOT NULL,
  tier       INTEGER NOT NULL,       -- 1 = 最低档
  value      REAL NOT NULL,
  value_type TEXT NOT NULL CHECK (value_type IN ('pct', 'flat')),
  UNIQUE(stat, tier)
);

-- ============================================================ 用户域

-- 玩家自己的数据**不在这个库**。
--
-- `data/user.db`（见 `storage/user_schema.sql`）：账号信息、角色练度、共鸣链、
-- 武器、声骸。里面是账号隐私，不该跟着仓库走；而 combat.db 是可重建的配表快照。
--
-- 原来那张空的 `user_echo` 已迁走。`observed_value` / `routine` / `playbook`
-- 留在本库：它们是"人工资产"而不是"账号信息"，泄露风险低，且要和配表 JOIN。

-- ============================================================ 动作命中回能/协奏（来自 _raw skill.damage）
-- 建库时从 data/combat/_raw/<id>.json 提取落库，运行时无需携带 10MB 原始解包文件。
CREATE TABLE IF NOT EXISTS action_hit_resource (
    character_cn TEXT NOT NULL,
    slot         TEXT NOT NULL,
    label        TEXT NOT NULL,
    energy       REAL NOT NULL DEFAULT 0,
    concerto     REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (character_cn, slot, label)
);

-- ============================================================ 索引

CREATE INDEX IF NOT EXISTS idx_skill_char_slot  ON skill(character_id, slot);
CREATE INDEX IF NOT EXISTS idx_param_skill_kind ON skill_param(skill_id, kind);
CREATE INDEX IF NOT EXISTS idx_param_label      ON skill_param(label);
CREATE INDEX IF NOT EXISTS idx_char_name        ON character(name_cn);
CREATE INDEX IF NOT EXISTS idx_char_code        ON character(code);
CREATE INDEX IF NOT EXISTS idx_obs_subject      ON observed_value(character_key, subject_kind, field);
CREATE INDEX IF NOT EXISTS idx_weapon_name      ON weapon(name_cn);
CREATE INDEX IF NOT EXISTS idx_weapon_type      ON weapon(weapon_type_id);
CREATE INDEX IF NOT EXISTS idx_weapon_rarity    ON weapon(rarity);
CREATE INDEX IF NOT EXISTS idx_wref_stat        ON weapon_refine(weapon_id, refine);
CREATE INDEX IF NOT EXISTS idx_echo_name        ON echo(name_cn);
CREATE INDEX IF NOT EXISTS idx_echo_cost        ON echo(cost);
CREATE INDEX IF NOT EXISTS idx_echo_intensity   ON echo(intensity);
CREATE INDEX IF NOT EXISTS idx_set_name         ON echo_set(name_cn);
CREATE INDEX IF NOT EXISTS idx_playbook_char    ON playbook(character_key, published_at);
CREATE INDEX IF NOT EXISTS idx_playbook_pub     ON playbook(published_at);
