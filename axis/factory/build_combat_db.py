"""
角色战斗数据库建库器 —— 把 _raw 里的解包 JSON 灌进 SQLite。

为什么需要这个
--------------
61 个 JSON 文件、8.7 MB，看着不大，但用法一变就是问题：悬浮窗每 33ms tick
要查一个动作的协奏值，现在得 json.load 一个 100KB 文件再内存扫描；跨角色查询
（"哪些角色变奏回 15 协奏"）根本做不了；版本更新覆盖文件后答不了"改了什么"。

详细设计见 docs/combat-db-design.md。这里只记实现上最容易踩的三点：

1. **只存满级**。原始数据每个参数带 20 级，全存是 41120 行，而实际用途 99%
   是"满级多少"。取 Lv10 落一行，2056 行，整库约 1 MB。代价是看不到等级曲线，
   将来要算"技能等级 +1"得从 _raw 重抽——所以 _raw 别删。

2. **observed_value 永不重建**。它存的是你实测的动作时长、手工修的协奏值。
   其余表每次建库都清空重建，只有这张表 CREATE IF NOT EXISTS 后原地保留。

3. **它用文本业务键，不是自增 id**。这是被现实逼出来的：如果存 skill_id，
   重建时 id 重排，你测的数据会指向别的技能，而且外键 ON DELETE CASCADE
   会在清表时把它们直接删掉。改成 'basic|泛彩流光' 这种拼名键，怎么重建都不断链。

用法
----
    python tools/factory/build_combat_db.py              # 从 _raw 建库（不联网）
    python tools/factory/build_combat_db.py --stats      # 看库内统计
    python tools/factory/build_combat_db.py --sql "SELECT * FROM v_concert LIMIT 5"
    python tools/factory/build_combat_db.py --db 别的路径.db
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
# 独立运行：就地向上找到项目根（含 main.py）并加入 import 路径
_root = HERE
while True:
    _root = os.path.dirname(_root)
    if os.path.exists(os.path.join(_root, "main.py")) or _root == os.path.dirname(_root):
        break
sys.path.insert(0, _root)
sys.path.insert(0, HERE)

from hekili.utils.logger import log                        # noqa: E402
import combat_fetcher as cf                         # noqa: E402  复用解析逻辑，不重复实现

# 同上：数据跟着 axis 模块走，本文件在 axis/factory/，上一级是 axis/
AXIS_DIR = os.path.dirname(HERE)
DEFAULT_DB = os.path.join(AXIS_DIR, "data", "combat.db")
INDEX_JSON = os.path.join(AXIS_DIR, "data", "combat", "index.json")

PRAGMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA synchronous = NORMAL;
"""

# 字典表每次重建；dataset 保留（多版本各自累积）
CREATE = """
CREATE TABLE IF NOT EXISTS element (
  id      INTEGER PRIMARY KEY,
  name_cn TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS weapon_type (
  id      INTEGER PRIMARY KEY,
  name_cn TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS dataset (
  id         INTEGER PRIMARY KEY,
  source     TEXT NOT NULL,
  version    TEXT NOT NULL,
  lang       TEXT NOT NULL DEFAULT 'zh',
  fetched_at TEXT NOT NULL,
  UNIQUE(source, version, lang)
);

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

CREATE TABLE IF NOT EXISTS skill (
  id           INTEGER PRIMARY KEY,
  character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
  node         TEXT,
  slot         TEXT NOT NULL CHECK (slot IN
                 ('basic','heavy','skill','ult','intro','outro','forte','passive','tune_break')),
  type_cn      TEXT,
  name         TEXT,
  desc         TEXT,
  UNIQUE(character_id, node)
);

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

CREATE TABLE IF NOT EXISTS chain (
  id           INTEGER PRIMARY KEY,
  character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
  level        INTEGER NOT NULL,
  name         TEXT,
  desc         TEXT,
  params_json  TEXT,
  UNIQUE(character_id, level)
);

-- 唯一不参与重建的表：用文本业务键，重建多少次都不会断链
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
"""

INDEXES = """
CREATE INDEX IF NOT EXISTS idx_skill_char_slot  ON skill(character_id, slot);
CREATE INDEX IF NOT EXISTS idx_param_skill_kind ON skill_param(skill_id, kind);
CREATE INDEX IF NOT EXISTS idx_param_label      ON skill_param(label);
CREATE INDEX IF NOT EXISTS idx_char_name        ON character(name_cn);
CREATE INDEX IF NOT EXISTS idx_char_code        ON character(code);
CREATE INDEX IF NOT EXISTS idx_obs_subject      ON observed_value(character_key, subject_kind, field);
"""

DROP_VIEWS = """
DROP VIEW IF EXISTS v_action;
DROP VIEW IF EXISTS v_concert;
DROP VIEW IF EXISTS v_cooldown;
"""

# effective = 有实测用实测，没有用解包值。上层只认这一列，不关心数据来源。
VIEWS = """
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
      AND o.subject_key  = s.slot || '|' || p.label
      AND o.field        = p.kind
WHERE c.dataset_id = (SELECT MAX(id) FROM dataset);

CREATE VIEW v_concert AS
SELECT character, slot, label, hits, effective AS concert
FROM v_action WHERE kind = 'concert';

CREATE VIEW v_cooldown AS
SELECT character, slot, label, effective AS cd_seconds
FROM v_action WHERE kind = 'cd';
"""


# ---------------------------------------------------------------- 工具

def _lv10(params: dict) -> tuple:
    """
    从 20 级数组里取满级，算出 (raw, value, total, hits, parts_json)。

    value 只在"单一数值"时给（协奏 10、CD 8、单段倍率 86.19）。
    多段表达式（26.35%+26.35%+26.35%）value 必须留 NULL —— 否则会存成
    原始字符串，COALESCE 会把它当成"有效值"返回，视图里显示一坨表达式。
    """
    values = params.get("values") or []
    raw = values[9] if len(values) > 9 else (values[-1] if values else None)
    mult = params.get("mult_lv10")
    if mult:
        hits = mult.get("hits") or 1
        total = mult.get("total")
        return raw, (total if hits == 1 else None), total, hits, \
            json.dumps(mult.get("parts"), ensure_ascii=False)
    # 非伤害参数（协奏 10 / CD 8 / 耐力 25）走这里，lv10_num 已是 float
    single = params.get("lv10_num")
    if not isinstance(single, (int, float)):
        single = None
    return raw, single, single, 1, None


def _ensure_dicts(cur: sqlite3.Cursor) -> None:
    """元素和武器的数字枚举。表是从 65 个角色交叉验证出来的，不是猜的。"""
    for k, v in cf.ELEMENT_MAP.items():
        cur.execute("INSERT OR IGNORE INTO element(id, name_cn) VALUES(?,?)", (k, v))
    for k, v in cf.WEAPON_MAP.items():
        cur.execute("INSERT OR IGNORE INTO weapon_type(id, name_cn) VALUES(?,?)", (k, v))


def _read_index_meta() -> dict:
    """从 index.json 取版本信息。_raw 文件本身不带版本号，版本记在索引里。"""
    try:
        with open(INDEX_JSON, encoding="utf-8") as f:
            return (json.load(f) or {}).get("source") or {}
    except (OSError, json.JSONDecodeError):
        return {}


def _load_raws(raw_dir: str) -> list:
    """读 _raw 下所有原始 JSON，按中文名分组（同名是漂泊者的皮肤重复条目）。"""
    if not os.path.isdir(raw_dir):
        return []
    groups: dict = {}
    for fn in sorted(os.listdir(raw_dir)):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(raw_dir, fn), encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, json.JSONDecodeError):
            log.warning("跳过坏文件 %s", fn)
            continue
        name = raw.get("name") or str(raw.get("id"))
        groups.setdefault(name, []).append(raw)
    for raws in groups.values():
        raws.sort(key=lambda r: int(r.get("id") or 0))
    return list(groups.values())


# ---------------------------------------------------------------- 灌入

def _insert_character(cur: sqlite3.Cursor, obj: dict, dataset_id: int) -> int:
    stats = obj.get("base_stats") or {}
    cur.execute(
        """INSERT INTO character(dataset_id, game_id, name_cn, name_en, code, nick_name,
                                 rarity, element_id, weapon_id, hp_90, atk_90, def_90)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (dataset_id, obj.get("id"), obj.get("name"), obj.get("name_en"), obj.get("code"),
         obj.get("nick_name"), obj.get("rarity"),
         (obj.get("element") or {}).get("key"), (obj.get("weapon") or {}).get("key"),
         stats.get("hp"), stats.get("atk"), stats.get("def")),
    )
    cid = cur.lastrowid

    for tag in obj.get("tags") or []:
        cur.execute("INSERT OR IGNORE INTO character_tag(character_id, tag) VALUES(?,?)", (cid, tag))

    for tr in obj.get("traits") or []:
        cur.execute("INSERT INTO character_trait(character_id, name, value_text) VALUES(?,?,?)",
                    (cid, tr.get("name"), tr.get("value")))

    for sk in obj.get("skills") or []:
        cur.execute(
            """INSERT INTO skill(character_id, node, slot, type_cn, name, desc)
               VALUES(?,?,?,?,?,?)""",
            (cid, sk.get("node"), sk.get("slot"), sk.get("type"), sk.get("name"), sk.get("desc")),
        )
        sid = cur.lastrowid
        for ordn, p in enumerate(sk.get("params") or [], 1):
            raw, value, total, hits, parts = _lv10(p)
            cur.execute(
                """INSERT INTO skill_param(skill_id, ord, label, kind, hits, raw, value, total, parts_json)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (sid, ordn, p.get("label"), p.get("kind"), hits, raw, value, total, parts),
            )

    for ch in obj.get("chains") or []:
        cur.execute(
            """INSERT INTO chain(character_id, level, name, desc, params_json)
               VALUES(?,?,?,?,?)""",
            (cid, ch.get("level"), ch.get("name"), ch.get("desc"),
             json.dumps(ch.get("params"), ensure_ascii=False)),
        )

    return cid


def build(db_path: str = DEFAULT_DB, raw_dir: str | None = None) -> sqlite3.Connection:
    raw_dir = raw_dir or os.path.join(AXIS_DIR, "data", "combat", "_raw")
    meta = _read_index_meta()
    version = meta.get("version") or "unknown"
    fetched_at = meta.get("built_at") or datetime.now().isoformat(timespec="seconds")

    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(PRAGMA)
    conn.executescript(CREATE)
    conn.executescript(INDEXES)
    _ensure_dicts(conn.cursor())

    # dataset 复用而不是重建：同一版本重跑不该产生第二个数据集
    cur = conn.cursor()
    cur.execute(
        "INSERT OR IGNORE INTO dataset(source, version, lang, fetched_at) VALUES(?,?,?,?)",
        ("static.nanoka.cc", version, "zh", fetched_at),
    )
    cur.execute("SELECT id FROM dataset WHERE source=? AND version=? AND lang=?",
                ("static.nanoka.cc", version, "zh"))
    dataset_id = cur.fetchone()[0]

    # 只清本数据集的数据。级联会把 skill/skill_param/chain/tag/trait 一起带走，
    # observed_value 因为用文本键、没有外键，不受影响。
    cur.execute("DELETE FROM character WHERE dataset_id = ?", (dataset_id,))

    codes = cf._load_code_map()
    groups = _load_raws(raw_dir)
    total_chars = total_params = 0
    for group in groups:
        main = group[0]
        name = main.get("name") or str(main.get("id"))
        obj = cf.extract(main, codes.get(name), version)
        # extract 不输出英文名，但索引里有，补一下（--list 和跨语言查询要用）
        obj["name_en"] = main.get("name_en") or _en_of(str(main.get("id")))
        _insert_character(cur, obj, dataset_id)
        total_chars += 1
        total_params += sum(len(s.get("params") or []) for s in obj.get("skills") or [])

    conn.commit()
    conn.executescript(DROP_VIEWS)
    conn.executescript(VIEWS)
    conn.commit()

    log.info("建库完成：%d 角色 / %d 参数 -> %s", total_chars, total_params, db_path)
    print(f"建库完成：{total_chars} 个角色，{total_params} 条参数，数据集 v{version}")
    print(f"数据库：{db_path}")
    return conn


def _en_of(game_id: str) -> str | None:
    """索引里存着英文名，_raw 里没有，建库时补回来。"""
    try:
        with open(INDEX_JSON, encoding="utf-8") as f:
            rec = (json.load(f).get("characters") or {}).get(game_id)
        return (rec or {}).get("name")
    except (OSError, json.JSONDecodeError):
        return None


# ---------------------------------------------------------------- 命令

def cmd_stats(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    print(f"数据库 {db_path}（{os.path.getsize(db_path) / 1024:.0f} KB）\n")
    tables = ["dataset", "character", "character_tag", "character_trait",
              "skill", "skill_param", "chain", "observed_value"]
    for t in tables:
        n = cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        print(f"  {t:<18} {n:>6} 行")

    print("\n参数分类：")
    for kind, n in cur.execute("SELECT kind, COUNT(*) FROM skill_param GROUP BY kind ORDER BY 2 DESC"):
        print(f"  {kind:<10} {n:>5}")

    print("\n数据集：")
    for row in cur.execute("SELECT id, version, lang, fetched_at FROM dataset"):
        print(f"  #{row[0]} v{row[1]} {row[2]}  {row[3]}")

    print("\n抽查（琳奈协奏值）：")
    rows = cur.execute(
        "SELECT slot, label, hits, concert FROM v_concert WHERE character='琳奈'"
    ).fetchall()
    for r in rows:
        print(f"  {r[0]:<8} {r[1]:<24} {r[2]} 段  {r[3]}")
    if not rows:
        print("  （无数据，检查是否已建库）")


def cmd_sql(db_path: str, sql: str) -> None:
    conn = sqlite3.connect(db_path)
    cur = conn.execute(sql)
    cols = [d[0] for d in cur.description] if cur.description else []
    rows = cur.fetchall()
    # 必须提交：WAL 模式下不 commit 的数据在连接关闭时直接回滚，
    # 看起来"插入成功了"其实什么都没写
    conn.commit()
    if cols:
        print(" | ".join(cols))
        print("-" * 60)
    for r in rows:
        print(" | ".join("" if v is None else str(v) for v in r))
    print(f"\n{len(rows)} 行")


def main() -> None:
    ap = argparse.ArgumentParser(description="从 _raw 解包数据建 SQLite 库")
    ap.add_argument("--db", default=DEFAULT_DB, help="数据库路径")
    ap.add_argument("--stats", action="store_true", help="只打印统计，不重建")
    ap.add_argument("--sql", help="执行一条 SQL 并打印结果")
    args = ap.parse_args()

    if args.sql:
        cmd_sql(args.db, args.sql)
        return
    if args.stats:
        cmd_stats(args.db)
        return
    build(args.db)


if __name__ == "__main__":
    main()
