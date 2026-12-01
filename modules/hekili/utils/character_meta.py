"""
角色元数据（元素 / 稀有度 / 中文名）查询。

两个数据源，**数据库优先**
------------------------
1. `data/combat.db` 的 `character` 表 —— 和 calc / axis 用同一份数据
2. `db_<中文名>.json`（素材工厂产物）—— 老路径，仅当库读不到时退回

为什么要接库而不是继续读 JSON：配表一旦更新，JSON 和库会各说各话。
比如新角色加到库里但没重新跑素材工厂，悬浮窗会认不出这个人（退回金色），
而 calc 算得好好的 —— 同一个角色在两个模块里"存在性"不一致，最难查。

**没有这份数据也必须能跑** —— 查不到就退回金色，绝不抛异常。

为什么单独一个模块而不是塞进 AssetManager
--------------------------------------
AssetManager 管的是"图从哪来"，这里是"角色是什么属性"。
以后接视觉识别 / 计时器 / 队伍分析都要用元素信息，
放在 utils 里谁都能拿，不必依赖素材目录的结构。
"""

from __future__ import annotations

import glob
import json
import os

from modules.hekili.utils.logger import log
from modules.hekili.utils.paths import package_root, repo_root

# 元素 / 武器类型的英文枚举。
#
# 库里的 `element` / `weapon_type` 表**只有中文名**（配表本身就没有英文），
# 而悬浮窗的配色函数 `theme.element_color()` 要英文（havoc / glacio …）。
# 所以这层映射只能在代码里。它们是**游戏固定枚举**（6 元素、5 武器），
# 不会随版本增减 —— 这也是为什么写死是安全的。
_ELEMENT_EN = {
    "冷凝": "glacio", "热熔": "fusion", "导电": "electro",
    "气动": "aero", "衍射": "spectro", "湮灭": "havoc",
}
_WEAPON_EN = {
    "长刃": "broadblade", "迅刀": "sword", "佩枪": "pistols",
    "臂铠": "gauntlets", "音感仪": "rectifier",
}

# 老路径：索引可能落在两处（跟着包走 / 开发期产物在包外）。
# 注意这两个位置属于**不同的根**，所以候选存绝对路径，不能存相对路径再拼同一个 root。
_DB_DIR_CANDIDATES = (
    package_root() / "configs" / "db" / "characters",
    repo_root() / "tools" / "factory" / "db" / "characters",
)

_INDEX: dict | None = None      # 英文名 -> {cn, element, element_cn, weapon, rarity}


def _load_from_combat_db() -> dict:
    """从 `combat.db` 读。读不到（没打包 / 库损坏）返回空 dict，不抛。"""
    try:
        from modules.storage import dao
        chars = dao.list_characters()
    except Exception as e:                       # noqa: BLE001
        log.debug(f"角色元数据：数据库读不到（{e}），退回 JSON")
        return {}

    index: dict = {}
    for c in chars:
        if not c.name_en:
            continue                         # 没有英文名就没法和剧本对上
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


def _load_from_json() -> dict:
    """老路径：扫 `db_*.json`。只在库读不到时用。"""
    index: dict = {}
    for folder in _DB_DIR_CANDIDATES:
        if not os.path.isdir(folder):
            continue
        for path in glob.glob(os.path.join(folder, "db_*.json")):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:            # noqa: BLE001
                continue
            en = data.get("name_en")
            if not en:
                continue
            index[en] = {
                "cn": data.get("name", ""),
                "element": (data.get("element") or {}).get("en", ""),
                "element_cn": (data.get("element") or {}).get("cn", ""),
                "weapon": (data.get("weapon") or {}).get("en", ""),
                "rarity": data.get("rarity", 0),
            }
        if index:
            log.debug(f"角色元数据加载：{len(index)} 条（{folder}）")
            break
    return index


def _load() -> dict:
    """第一次用到时加载一次，之后全部走内存。"""
    global _INDEX
    if _INDEX is not None:
        return _INDEX
    _INDEX = _load_from_combat_db() or _load_from_json()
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

