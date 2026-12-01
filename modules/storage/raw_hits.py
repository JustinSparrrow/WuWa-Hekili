"""
官方解包动作命中回能与命中协奏读取与入库。

数据来源为 `data/combat/_raw/<id>.json` 中 `skill.damage` 子表（`energy / 100` 与
`element_power / 100`），建库时经 `sync_hit_resources_to_db()` 落入 `combat.db` 的
`action_hit_resource` 表。运行期直接读表（毫秒级且零 `_raw/` 依赖），仅当表为空时
兜底扫描本地 `_raw/`。
"""

from __future__ import annotations

import json
import re
import sqlite3
from functools import lru_cache

from .connection import connect, data_dir

_RAW_SLOT_MAP = {
    "常态攻击": "basic",
    "共鸣技能": "skill",
    "共鸣解放": "ult",
    "变奏技能": "intro",
    "延奏技能": "outro",
    "共鸣回路": "forte",
}

_RAW_ELEM_MAP = {
    1: "冷凝", 2: "热熔", 3: "导电", 4: "气动", 5: "衍射", 6: "湮灭",
}

_CREATE_SQL = """
CREATE TABLE IF NOT EXISTS action_hit_resource (
    character_cn TEXT NOT NULL,
    slot         TEXT NOT NULL,
    label        TEXT NOT NULL,
    energy       REAL NOT NULL DEFAULT 0,
    concerto     REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (character_cn, slot, label)
)
"""


def _parse_rate_expr(raw_str: str | None) -> list[tuple[float, int]]:
    """解析满级倍率表达式（`139.31%+46.44%*3` → `[(139.31, 1), (46.44, 3)]`）。"""
    if not raw_str:
        return []
    out: list[tuple[float, int]] = []
    for seg in str(raw_str).split("+"):
        m = re.match(r"\s*(\d+(?:\.\d+)?)\s*%(?:\s*\*\s*(\d+))?", seg)
        if m:
            out.append((float(m.group(1)), int(m.group(2) or 1)))
    return out


def _match_parts(parts: list[tuple[float, int]],
                 pool: list[tuple[float, float, float]]) -> tuple[float, float] | None:
    en_sum = ep_sum = 0.0
    for rate, mult in parts:
        hit = next((e for e in pool if abs(e[0] - rate) <= 0.03), None)
        if hit is None:
            return None
        en_sum += hit[1] * mult
        ep_sum += hit[2] * mult
    return round(en_sum, 2), round(ep_sum, 2)


def extract_from_raw() -> dict[str, dict[tuple[str, str], tuple[float, float]]]:
    """从本地 `data/combat/_raw/<id>.json` 提取全角色官方命中回能与命中协奏。"""
    raw_dir = data_dir() / "combat" / "_raw"
    if not raw_dir.is_dir():
        return {}

    result: dict[str, dict[tuple[str, str], tuple[float, float]]] = {}
    for p in sorted(raw_dir.glob("*.json")):
        if not p.stem.isdigit():
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:                        # noqa: BLE001
            continue
        name = (d.get("name") or "").strip()
        if not name:
            continue
        if name == "漂泊者":
            el = _RAW_ELEM_MAP.get(d.get("element"))
            if el:
                name = f"漂泊者·{el}"
        if name in result:
            continue

        by_slot: dict[str, list[tuple[float, float, float]]] = {}
        all_pool: list[tuple[float, float, float]] = []
        levels: list[tuple[str, str, list[tuple[float, int]]]] = []

        for node in (d.get("skill_trees") or {}).values():
            sk = (node or {}).get("skill") or {}
            slot = _RAW_SLOT_MAP.get(sk.get("type") or "")
            if not slot:
                continue
            slot_pool = by_slot.setdefault(slot, [])
            for dv in (sk.get("damage") or {}).values():
                rlv = dv.get("rate_lv") or []
                if len(rlv) >= 10:
                    entry = (
                        round(rlv[9] / 100.0, 2),
                        (dv.get("energy") or 0) / 100.0,
                        (dv.get("element_power") or 0) / 100.0,
                    )
                    slot_pool.append(entry)
                    all_pool.append(entry)

            for lv in (sk.get("level") or {}).values():
                lname = (lv.get("name") or "").strip()
                if not lname:
                    continue
                p_arr = (lv.get("param") or [[""] * 10])[0]
                v10 = p_arr[9] if len(p_arr) > 9 else (p_arr[-1] if p_arr else "")
                parts = _parse_rate_expr(v10)
                if parts:
                    levels.append((slot, lname, parts))

        table: dict[tuple[str, str], tuple[float, float]] = {}
        for slot, lname, parts in levels:
            got = _match_parts(parts, by_slot.get(slot) or [])
            if got is None:
                got = _match_parts(parts, all_pool)
            if got is not None:
                table[(slot, lname)] = got
        result[name] = table

    return result


def sync_hit_resources_to_db(conn: sqlite3.Connection | None = None) -> int:
    """将 `_raw/` 提取的命中回能与命中协奏写入 `combat.db` 的 `action_hit_resource` 表。"""
    data = extract_from_raw()
    if not data:
        return 0
    close = conn is None
    conn = conn or connect(readonly=False)
    try:
        conn.execute(_CREATE_SQL)
        conn.execute("DELETE FROM action_hit_resource")
        rows = [
            (cn, slot, label, en, ep)
            for cn, table in data.items()
            for (slot, label), (en, ep) in table.items()
        ]
        conn.executemany(
            "INSERT OR REPLACE INTO action_hit_resource "
            "(character_cn, slot, label, energy, concerto) VALUES (?, ?, ?, ?, ?)",
            rows,
        )
        conn.commit()
        load_hit_resources.cache_clear()
        return len(rows)
    finally:
        if close:
            conn.close()


def _load_from_db() -> dict[str, dict[tuple[str, str], tuple[float, float]]]:
    try:
        conn = connect(readonly=True)
    except Exception:                            # noqa: BLE001
        return {}
    try:
        rows = conn.execute(
            "SELECT character_cn, slot, label, energy, concerto FROM action_hit_resource"
        ).fetchall()
    except Exception:                            # noqa: BLE001
        return {}
    finally:
        conn.close()

    out: dict[str, dict[tuple[str, str], tuple[float, float]]] = {}
    for r in rows:
        out.setdefault(r["character_cn"], {})[(r["slot"], r["label"])] = (
            float(r["energy"]),
            float(r["concerto"]),
        )
    return out


@lru_cache(maxsize=1)
def load_hit_resources() -> dict[str, dict[tuple[str, str], tuple[float, float]]]:
    """
    加载全角色官方解包命中回能与命中协奏。
    优先读取 `combat.db` 的 `action_hit_resource` 表；表为空时兜底读本地 `_raw/`。
    """
    return _load_from_db() or extract_from_raw()
