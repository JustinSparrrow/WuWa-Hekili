"""
角色元数据（元素 / 稀有度 / 中文名）查询。

唯一数据源：`data/combat.db` 的 `character` 表 —— 和 calc / axis 共用同一份配表。
查不到或数据库缺失时返回空 dict（界面降级为默认金色），绝不抛异常。
"""

from __future__ import annotations

from modules.hekili.utils.logger import log

_ELEMENT_EN = {
    "冷凝": "glacio", "热熔": "fusion", "导电": "electro",
    "气动": "aero", "衍射": "spectro", "湮灭": "havoc",
}
_WEAPON_EN = {
    "长刃": "broadblade", "迅刀": "sword", "佩枪": "pistols",
    "臂铠": "gauntlets", "音感仪": "rectifier",
}

_INDEX: dict | None = None      # 英文名 -> {cn, element, element_cn, weapon, rarity}


def _load_from_combat_db() -> dict:
    """从 `combat.db` 读。读不到（没打包 / 库损坏）返回空 dict，不抛。"""
    try:
        from modules.storage import dao
        chars = dao.list_characters()
    except Exception as e:                       # noqa: BLE001
        log.debug(f"角色元数据：数据库读不到（{e}），将退回默认配色")
        return {}

    index: dict = {}
    for c in chars:
        if not c.name_en:
            continue
        index[c.name_en] = {
            "cn": c.name_cn or "",
            "element": _ELEMENT_EN.get(c.element or "", ""),
            "element_cn": c.element or "",
            "weapon": _WEAPON_EN.get(c.weapon_type or "", ""),
            "rarity": c.rarity or 0,
        }
    if index:
        log.debug(f"角色元数据加载：{len(index)} 条（combat.db）")
    return index


def _load() -> dict:
    """第一次用到时加载一次，之后全部走内存。"""
    global _INDEX
    if _INDEX is not None:
        return _INDEX
    _INDEX = _load_from_combat_db()
    return _INDEX


def info(char_name: str | None) -> dict:
    """取一个角色的元数据；查不到返回空 dict。"""
    if not char_name:
        return {}
    return _load().get(char_name, {})


def all_info() -> dict:
    """全部角色的元数据（英文名 -> dict）。给需要批量遍历的场景用。"""
    return _load()


def element_of(char_name: str | None) -> str:
    """元素英文名（spectro/fusion/...）；查不到返回空串。"""
    return info(char_name).get("element", "")


def name_cn(char_name: str | None) -> str:
    """中文名；查不到就原样返回英文名。"""
    return info(char_name).get("cn", "") or (char_name or "")

