"""
官方解包原始伤害段（`data/combat/_raw/<id>.json` → `skill.damage`）读取器。

`combat.db` 的 `skill_param` 只落了技能面板表（`skill.level`），其中只有大招/变奏/部分技能
写了固定「回复协奏能量」，普攻/重击/多数技能的命中协奏与基础回能都在同文件的 `skill.damage`
子表里：
  - `rate_lv[9] / 100`   满级 Lv10 单段倍率（百分数）
  - `energy / 100`       单段命中回复的基础共鸣能量
  - `element_power / 100` 单段命中回复的协奏能量

本模块作为 `storage` 层的只读数据出口，按 Lv10 倍率表达式（如 `139.31%+46.44%*3`）
与 `skill.damage` 逐段精确匹配，返回 `{角色中文名: {(slot, label): (energy, concerto_from_hits)}}`。
"""

from __future__ import annotations

import json
import re
from functools import lru_cache

from .connection import data_dir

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


@lru_cache(maxsize=1)
def load_hit_resources() -> dict[str, dict[tuple[str, str], tuple[float, float]]]:
    """
    加载全角色每条招式的官方解包命中回能与命中协奏。

    匹配顺序：先在本技能槽位 `damage` 池内匹配；双形态/变身招式（如赞妮大招形态重斩）
    若在本槽位找不到，则回退到该角色全槽位 `damage` 池精确匹配。
    """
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
