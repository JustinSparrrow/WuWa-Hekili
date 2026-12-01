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

from modules.hekili.utils.logger import log                        # noqa: E402
from modules.storage import data_dir as db_data_dir                   # noqa: E402
from modules.storage import (db_path as db_file, connect as db_connect,           # noqa: E402
                     ensure_schema, recreate_views, seed_static)
import combat_fetcher as cf                            # noqa: E402  复用解析逻辑
import echo_fetcher as ef                              # noqa: E402  强度->cost 映射共用

# 数据根由 storage 统一定义（仓库根/data），这里不再自己拼路径。
# 之前是 axis/data，数据层独立后整体上移了一层。
DATA_DIR = str(db_data_dir())
DEFAULT_DB = str(db_file())
COMBAT_DIR = os.path.join(DATA_DIR, "combat")
INDEX_JSON = os.path.join(COMBAT_DIR, "index.json")
WEAPON_DIR = os.path.join(COMBAT_DIR, "weapons")          # weapon_fetcher 的抽取结果
ECHO_DIR = os.path.join(COMBAT_DIR, "echoes")             # echo_fetcher 的抽取结果

# DDL 和视图不在这里拼字符串 —— 唯一真相是 storage/schema.sql 与 storage/views.sql。
# 建库脚本只负责「灌数据」，表结构改了改 sql 文件，别在 Python 里再写一份。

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
        # 跳过 _names.json 这类辅助文件：它以 .json 结尾但不是角色数据
        if not fn.endswith(".json") or fn.startswith("_"):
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
            """INSERT INTO skill(character_id, node, slot, type_cn, name, desc, icon)
               VALUES(?,?,?,?,?,?,?)""",
            (cid, sk.get("node"), sk.get("slot"), sk.get("type"), sk.get("name"),
             sk.get("desc"), sk.get("icon") or ""),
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


def _load_echoes() -> tuple:
    """读 echo_fetcher 的抽取结果：返回 (声骸列表, 套装字典)。"""
    sets_path = os.path.join(ECHO_DIR, "_sets.json")
    sets = {}
    if os.path.exists(sets_path):
        try:
            with open(sets_path, encoding="utf-8") as f:
                sets = json.load(f)
        except (OSError, json.JSONDecodeError):
            log.warning("套装聚合文件损坏，本次只灌声骸不灌套装")
    if not os.path.isdir(ECHO_DIR):
        return [], sets
    out = []
    for fn in sorted(os.listdir(ECHO_DIR)):
        if not fn.endswith(".json") or fn.startswith("_"):
            continue
        try:
            with open(os.path.join(ECHO_DIR, fn), encoding="utf-8") as f:
                out.append(json.load(f))
        except (OSError, json.JSONDecodeError):
            log.warning("跳过坏声骸文件 %s", fn)
    return out, sets


def _insert_echo_set(cur: sqlite3.Cursor, obj: dict, dataset_id: int) -> int:
    cur.execute(
        """INSERT INTO echo_set(dataset_id, game_id, name_cn, icon, color)
           VALUES(?,?,?,?,?)""",
        (dataset_id, str(obj.get("id")), obj.get("name"),
         obj.get("icon"), obj.get("color")),
    )
    sid = cur.lastrowid
    for eff in obj.get("effects") or []:
        cur.execute(
            """INSERT INTO echo_set_effect(set_id, pieces, desc, params_json)
               VALUES(?,?,?,?)""",
            (sid, eff.get("pieces"), eff.get("desc"),
             json.dumps(eff.get("params"), ensure_ascii=False)),
        )
    return sid


def _insert_echo(cur: sqlite3.Cursor, obj: dict, dataset_id: int,
                 set_ids: dict) -> int:
    cur.execute(
        """INSERT INTO echo(dataset_id, game_id, name_cn, code, category,
                            intensity, intensity_code, cost, cost_source, place, icon,
                            skill_desc, skill_params_json, damage_json, rarity_json,
                            monster_info)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (dataset_id, obj.get("game_id"), obj.get("name_cn"), obj.get("code"),
         obj.get("category"), obj.get("intensity"), obj.get("intensity_code"),
         obj.get("cost"), obj.get("cost_source"), obj.get("place"), obj.get("icon"),
         obj.get("skill_desc"),
         json.dumps(obj.get("skill_params"), ensure_ascii=False),
         json.dumps(obj.get("damage"), ensure_ascii=False),
         json.dumps(obj.get("rarity"), ensure_ascii=False),
         obj.get("monster_info")),
    )
    eid = cur.lastrowid
    for s in obj.get("sets") or []:
        sid = set_ids.get(str(s.get("id")))
        if sid:
            cur.execute(
                "INSERT OR IGNORE INTO echo_set_member(echo_id, set_id) VALUES(?,?)",
                (eid, sid),
            )
        else:
            # 套装聚合文件里没有这一条：说明 _sets.json 和声骸文件不同步。
            # 不 panic，只记日志 —— 关系丢了比整库建不起来好查。
            log.warning("声骸 %s 引用了未定义的套装 %s", obj.get("name_cn"), s.get("id"))
    return eid


def _ensure_echo_intensity(cur: sqlite3.Cursor) -> None:
    """
    强度 -> cost 的换算。配表里没有 cost，只有「轻波级/巨浪级」这套名字，
    换算关系是游戏规则，所以单独成表，人工可以改而不必动代码。
    """
    for name, cost in ef.INTENSITY_COST.items():
        cur.execute("INSERT OR IGNORE INTO echo_intensity(name, cost, note) VALUES(?,?,?)",
                    (name, cost, "游戏规则映射，配表无此字段"))


def _load_weapons() -> list:
    """读 weapon_fetcher 的抽取结果（不是 _raw，_raw 里是没拆过的原始结构）。"""
    if not os.path.isdir(WEAPON_DIR):
        return []
    out = []
    for fn in sorted(os.listdir(WEAPON_DIR)):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(WEAPON_DIR, fn), encoding="utf-8") as f:
                out.append(json.load(f))
        except (OSError, json.JSONDecodeError):
            log.warning("跳过坏武器文件 %s", fn)
    return out


def _weapon_type_id(cur: sqlite3.Cursor, name: str | None) -> int | None:
    """武器类型按中文名查 id。查不到返回 NULL 而不是报错 —— 新品类型先入库再补映射。"""
    if not name:
        return None
    row = cur.execute("SELECT id FROM weapon_type WHERE name_cn = ?", (name,)).fetchone()
    return row[0] if row else None


def _insert_weapon(cur: sqlite3.Cursor, obj: dict, dataset_id: int) -> int:
    cur.execute(
        """INSERT INTO weapon(dataset_id, game_id, name_cn, name_en, rarity,
                              weapon_type_id, icon, desc, effect_name, effect_text,
                              max_atk, sub_stat, sub_value_max, sub_is_percent, is_cosmetic)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (dataset_id, obj.get("game_id"), obj.get("name_cn"), obj.get("name_en"),
         obj.get("rarity"), _weapon_type_id(cur, obj.get("weapon_type")),
         obj.get("icon"), obj.get("desc"), obj.get("effect_name"), obj.get("effect_text"),
         obj.get("max_atk"), obj.get("sub_stat"), obj.get("sub_value_max"),
         obj.get("sub_is_percent"), obj.get("is_cosmetic") or 0),
    )
    wid = cur.lastrowid
    for r in obj.get("refines") or []:
        cur.execute(
            """INSERT INTO weapon_refine(weapon_id, refine, slot, value_text, value)
               VALUES(?,?,?,?,?)""",
            (wid, r.get("refine"), r.get("slot"), r.get("value_text"), r.get("value")),
        )
    return wid


def build(db_path: str = DEFAULT_DB, raw_dir: str | None = None) -> sqlite3.Connection:
    raw_dir = raw_dir or os.path.join(COMBAT_DIR, "_raw")
    meta = _read_index_meta()
    version = meta.get("version") or "unknown"
    fetched_at = meta.get("built_at") or datetime.now().isoformat(timespec="seconds")

    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    conn = db_connect(db_path)
    ensure_schema(conn)
    seed_static(conn)      # 词条池是静态规则，不依赖抓取，每次建库顺手刷新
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
    cur.execute("DELETE FROM weapon WHERE dataset_id = ?", (dataset_id,))
    # echo_set 要先清：echo_set_member 同时引用 echo 和 echo_set，
    # 先删 echo 会留下指向已删套装的悬空关系（外键会拦，直接报错）
    cur.execute("DELETE FROM echo WHERE dataset_id = ?", (dataset_id,))
    cur.execute("DELETE FROM echo_set WHERE dataset_id = ?", (dataset_id,))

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

    weapons = _load_weapons()
    for w in weapons:
        _insert_weapon(cur, w, dataset_id)

    # 声骸：套装必须先插（member 表要引用），再插声骸本体
    _ensure_echo_intensity(cur)
    echoes, echo_sets = _load_echoes()
    set_ids = {}
    for sid in sorted(echo_sets, key=lambda k: int(k)):
        set_ids[sid] = _insert_echo_set(cur, echo_sets[sid], dataset_id)
    for e in echoes:
        _insert_echo(cur, e, dataset_id, set_ids)

    conn.commit()
    recreate_views(conn)
    from modules.storage.raw_hits import sync_hit_resources_to_db
    n_hits = sync_hit_resources_to_db(conn)
    conn.commit()

    log.info("建库完成：%d 角色 / %d 参数 / %d 武器 / %d 声骸 / %d 套装 / %d 命中回能 -> %s",
             total_chars, total_params, len(weapons), len(echoes), len(echo_sets), n_hits, db_path)
    print(f"建库完成：{total_chars} 个角色，{total_params} 条参数，{len(weapons)} 把武器，"
          f"{len(echoes)} 个声骸，{len(echo_sets)} 个套装（数据集 v{version}）")
    print(f"数据库：{db_path}")
    return conn


_NAMES_CACHE: dict | None = None


def _raw_names() -> dict:
    """
    game_id -> 英文名。

    zh 版角色 JSON 里没有英文名（只有中文 name），所以抓取时单独存了一份
    `_raw/_names.json`。之前这里错从 index.json 的 `name` 字段取，而那个字段
    存的是中文名，导致 61 个角色的 name_en 全是中文。
    """
    global _NAMES_CACHE
    if _NAMES_CACHE is None:
        path = os.path.join(COMBAT_DIR, "_raw", "_names.json")
        try:
            with open(path, encoding="utf-8") as f:
                _NAMES_CACHE = json.load(f)
        except (OSError, json.JSONDecodeError):
            _NAMES_CACHE = {}
    return _NAMES_CACHE


def _en_of(game_id: str) -> str | None:
    return _raw_names().get(str(game_id))


# ---------------------------------------------------------------- 命令

def cmd_stats(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    print(f"数据库 {db_path}（{os.path.getsize(db_path) / 1024:.0f} KB）\n")
    tables = ["dataset", "character", "character_tag", "character_trait",
              "skill", "skill_param", "chain",
              "weapon", "weapon_refine", "observed_value"]
    for t in tables:
        n = cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        print(f"  {t:<18} {n:>6} 行")

    print("\n参数分类：")
    for kind, n in cur.execute("SELECT kind, COUNT(*) FROM skill_param GROUP BY kind ORDER BY 2 DESC"):
        print(f"  {kind:<10} {n:>5}")

    print("\n武器分布：")
    for r in cur.execute("""SELECT rarity, COUNT(*), SUM(CASE WHEN effect_text IS NULL
                                                     THEN 1 ELSE 0 END)
                            FROM weapon WHERE is_cosmetic = 0
                            GROUP BY rarity ORDER BY rarity DESC"""):
        print(f"  {r[0]}★  {r[1]:>3} 把（{r[2]} 把无特效文本）")
    n_cos = cur.execute("SELECT COUNT(*) FROM weapon WHERE is_cosmetic = 1").fetchone()[0]
    if n_cos:
        print(f"  另有 {n_cos} 把外观投影（无数值，已标记 is_cosmetic）")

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

    print("\n抽查（五星武器）：")
    # 直接查表，不走 `v_weapon` —— 那个视图只有这一处用，删掉省一个维护点
    rows = cur.execute(
        "SELECT w.name_cn, wt.name_cn, w.max_atk, w.sub_stat, w.sub_value_max, "
        "       CASE WHEN w.sub_is_percent = 1 THEN 'percent' ELSE 'flat' END, w.effect_name "
        "FROM weapon w LEFT JOIN weapon_type wt ON wt.id = w.weapon_type_id "
        "WHERE w.rarity = 5 AND w.is_cosmetic = 0 "
        "  AND w.dataset_id = (SELECT MAX(id) FROM dataset) "
        "ORDER BY w.name_cn LIMIT 5"
    ).fetchall()
    for r in rows:
        val = f"{r[4]}{'%' if r[5] == 'percent' else ''}"
        print(f"  {r[0]:<10}{r[1]:<6} ATK {r[2]:<7} {r[3]:<12}{val:<8}{r[6] or '-'}")
    if not rows:
        print("  （无武器数据，先跑 weapon_fetcher.py）")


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
