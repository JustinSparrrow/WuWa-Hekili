"""
校正台：让玩家自己修「左栏里这一招叫什么、归到哪一组、用哪张图」。

前端模板与交互逻辑位于 `modules/axis/web/admin.{html,css,js}`；
动作树数据直接复用 `modules/axis/catalog.py`，落库复用 `observed_value`。
"""

from __future__ import annotations

import os
from pathlib import Path

from modules.axis import catalog
from modules.storage import dao

_WEB_DIR = Path(__file__).resolve().parent / "web"

#: 允许改的字段白名单
FIELDS = ("alias", "group", "type", "order", "hidden", "icon", "label")

#: 分类下拉（含通用合成动作组）
GROUPS = [{"slot": slot, "label": cn} for slot, cn, _ in catalog.SLOT_META]
GROUPS.append({"slot": catalog.MISC_GROUP, "label": "通用（声骸/跳跃/闪避/处决/裸切）"})

#: 按键类型下拉
TYPE_LABELS = [
    ("basic", "普攻键"),
    ("heavy", "长按普攻（重击）"),
    ("skill", "共鸣技能 E"),
    ("ult", "共鸣解放 R"),
    ("execution", "处决 F / 回路"),
    ("intro", "变奏（切人）"),
    ("swap", "裸切（不接变奏）"),
    ("echo", "声骸技能"),
    ("jump", "跳跃"),
    ("dodge", "闪避"),
]
TYPES = [{"value": v, "label": n} for v, n in TYPE_LABELS
         if v in catalog.ACTION_TYPES]


def characters() -> list[dict]:
    """左侧角色列表（轻量，不含动作明细）。"""
    out = []
    for c in dao.list_characters():
        if not c.name_en:
            continue
        out.append({
            "en": c.name_en,
            "cn": c.name_cn,
            "element": c.element or "",
            "color": catalog.ELEMENT_COLOR.get(c.element or "", "#6B7C93"),
        })
    return out


def icon_files() -> list[str]:
    """可选官方技能图标清单（相对 `data/icons`）。"""
    out = []
    root = catalog.SKILL_ICON_DIR
    if os.path.isdir(root):
        for name in sorted(os.listdir(root)):
            if name.lower().endswith(".png"):
                out.append("skills/" + name)
    return out


def payload(name_en: str, include_hidden: bool = False) -> dict:
    """单个角色的编辑数据（服务 URL 模式，零 PIL 编解码开销）。"""
    data = catalog.character_payload(name_en, include_hidden=include_hidden, inline=False)
    if data is None:
        raise FileNotFoundError(f"没有这个角色：{name_en}")
    return {
        "icons": data["icons"],
        "char": data["character"],
        "groups": GROUPS,
        "types": TYPES,
    }


def _check(name_en: str, kind: str, key: str) -> str:
    ch = dao.get_character_by_en(name_en)
    if ch is None:
        raise ValueError(f"认不出角色 {name_en!r}")
    if kind not in ("action", "category"):
        raise ValueError(f"kind 只能是 action / category，收到 {kind!r}")
    if kind == "action" and ("|" not in key or len(key) < 3):
        raise ValueError(f"动作键不合法：{key!r}")
    if kind == "category" and key not in [g["slot"] for g in GROUPS]:
        raise ValueError(f"没有这个分类：{key!r}")
    return ch.name_cn


def save(name_en: str, kind: str, key: str, field: str, value) -> dict:
    """改一个字段。`value` 为 None / 空串表示恢复默认（删除覆盖）。"""
    cn = _check(name_en, kind, key)
    if field not in FIELDS:
        raise ValueError(f"不能改 {field!r}")
    text = "" if value is None else str(value).strip()

    if field == "label" and kind != "category":
        raise ValueError("动作改名请用 alias，label 只给分类表头")
    if field == "group" and text and text not in [g["slot"] for g in GROUPS]:
        raise ValueError(f"没有这个分类：{text!r}")
    if field == "type" and text and text not in catalog.ACTION_TYPES:
        raise ValueError(f"没有这个动作类型：{text!r}")
    if field == "order" and text:
        try:
            text = str(int(text))
        except ValueError as exc:
            raise ValueError("排序要填整数") from exc
    if field == "hidden":
        text = "1" if text in ("1", "true", "on") else ""
    if field == "icon" and text:
        rel = text.replace("\\", "/")
        path = os.path.join(catalog.ICON_ROOT, *rel.split("/"))
        if ".." in rel.split("/") or not os.path.exists(path):
            raise ValueError(f"找不到这张图：{rel}")
        text = rel
    if field in ("alias", "label") and len(text) > 40:
        raise ValueError("名字最多 40 个字")

    dao.set_observed(cn, "skill" if kind == "action" else "character",
                     key, field, None, value_text=text or None)
    return {"cleared": not text}


def reset(name_en: str, kind: str, key: str) -> dict:
    """删除一个动作或分类的全部覆盖，恢复解包默认。"""
    cn = _check(name_en, kind, key)
    ov = dao.find_overrides(cn)
    removed = 0
    db_kind = "skill" if kind == "action" else "character"
    for field in (ov.get((kind, key)) or {}):
        dao.set_observed(cn, db_kind, key, field, None)
        removed += 1
    return {"removed": removed}


def render() -> str:
    """渲染校正台完整 HTML。"""
    html = (_WEB_DIR / "admin.html").read_text(encoding="utf-8")
    css = (_WEB_DIR / "admin.css").read_text(encoding="utf-8")
    js = (_WEB_DIR / "admin.js").read_text(encoding="utf-8")
    return html.replace("__CSS__", css).replace("__DATA__", js)
