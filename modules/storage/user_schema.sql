-- 玩家账号数据 · 独立库 `data/user.db`
--
-- 为什么单独一个文件
-- -----------------
-- `combat.db` 是**配表**，随解包重建、跟着仓库走；这里是**你的号上有什么**，
-- 泄露的是账号信息（UID、角色、声骸），不该进版本库。
-- 两个库分开之后：删 combat.db 不影响你的数据，清 user.db 也不影响配表。
--
-- 表结构和配表库同一个风格：文本业务键（中文名 / game_id），不挂自增 id 的外键。
-- 理由同 `observed_value`：重建配表时 id 会重排，存 id 会指错人且不报错。
--
-- 技能等级**故意不存**：我们只按满级（Lv10）算，存了也没人读，
-- 反而会让"这个角色是不是满级"变成一个要判断的状态。
-- 共鸣链要存 —— 它改变机制（例：莉莉 1/2/6 链各解锁一层加成的上限）。

-- 登录拿到的账号信息。单行，重登就覆盖。
CREATE TABLE IF NOT EXISTS account (
  id         INTEGER PRIMARY KEY,
  uid        TEXT UNIQUE,        -- 游戏内 UID
  nickname   TEXT,
  role_id    TEXT,               -- 库街区的游戏角色 id（调接口用）
  server_id  TEXT,               -- 区服（32 位十六进制，不是数字）
  role_num   INTEGER DEFAULT 0,  -- 角色数量（绑定接口直接给，省一次请求）
  game_level TEXT,               -- 账号等级
  updated_at TEXT NOT NULL
);

-- 一个角色一行。`raw_json` 存接口返回的原文：
-- 解析错了还能从原文重来，不用重新联网（接口有风控，重抓一次要等）。
CREATE TABLE IF NOT EXISTS user_character (
  id           INTEGER PRIMARY KEY,
  character_key TEXT NOT NULL,   -- 中文名，和配表库的 character.name_cn 对齐
  level        INTEGER,          -- 角色等级
  chain_level  INTEGER,          -- 共鸣链 0-6
  weapon_key   TEXT,             -- 武器中文名
  weapon_refine INTEGER,         -- 精炼 1-5
  weapon_level INTEGER,
  raw_json     TEXT,
  captured_at  TEXT NOT NULL,
  UNIQUE(character_key)
);

-- 一人一套声骸（5 行）。
-- `echo_game_id` 用文本而不是自增 id：重建声骸配表时 id 会重排。
-- `main_value` / `sub_stats_json` 里的数值统一存**游戏内显示值**
-- （暴击 22.0 表示 22%，防御 100 表示 100 点），不做归一化 ——
-- 归一化要在写入时决定"这个字段是不是百分比"，而那个判断会错。
CREATE TABLE IF NOT EXISTS user_echo (
  id             INTEGER PRIMARY KEY,
  character_key  TEXT NOT NULL,
  slot           INTEGER,        -- 1-5 号位
  echo_game_id   TEXT,
  name_cn        TEXT,
  cost           INTEGER,
  rarity         INTEGER,
  level          INTEGER,
  main_stat      TEXT,
  main_value     REAL,
  sub_stats_json TEXT,           -- [{"name":"暴击","value":6.3}, ...]
  set_name       TEXT,           -- 所属套装（一件声骸可能同时属于多套，这里存主套）
  set_pieces     INTEGER DEFAULT 0,  -- 接口给的件数（2/3/5），用于判断是否吃满
  raw_json       TEXT,
  captured_at    TEXT,
  UNIQUE(character_key, slot)
);

CREATE INDEX IF NOT EXISTS idx_uc_chain ON user_character(chain_level);
CREATE INDEX IF NOT EXISTS idx_ue_char  ON user_echo(character_key);
