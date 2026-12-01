"""
排轴编辑器页面渲染与导出。

后端动作树装配已拆至 `modules/axis/catalog.py`，前端模板与交互逻辑已拆至
`modules/axis/web/editor.{html,css,js}` —— 本文件只负责把三者组装成可独立打开
（`--static`）或由本地服务下发（`server=True`）的单页 HTML。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from modules.axis.catalog import (                                     # noqa: F401
    ACTION_TYPES,
    ELEMENT_COLOR,
    FALLBACK_DURATIONS,
    GROUP_ORDER,
    ICON_DIR,
    ICON_ROOT,
    ICON_SLOTS,
    MISC_GROUP,
    MISC_LABEL,
    NOT_DAMAGE,
    SKILL_ICON_DIR,
    SLOT_META,
    SYNTHETIC,
    WEAPON_ICON_DIR,
    build_boot_payload,
    build_payload,
    character_payload,
    infer_key_type,
    is_damage,
    states_of,
)

_WEB_DIR = Path(__file__).resolve().parent / "web"


def _load_asset(name: str) -> str:
    return (_WEB_DIR / name).read_text(encoding="utf-8")


def render(payload: dict, server: bool = False) -> str:
    """
    渲染排轴编辑器完整 HTML。

    `server=True` 时告知前端启用本地服务接口（「保存到项目」「校正台」「伤害账本」）。
    """
    raw = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    boot = f"const SERVER = {'true' if server else 'false'};\nconst P = {raw};\n"
    html = _load_asset("editor.html")
    css = _load_asset("editor.css")
    js = _load_asset("editor.js")
    return html.replace("__CSS__", css).replace("__DATA__", boot + js)


def write(out_path: str, durations: dict | None = None,
          char_durations: dict | None = None, server: bool = False) -> str:
    """生成离线或服务版编辑器 HTML 并写入 `out_path`。"""
    page = render(build_payload(durations, char_durations), server=server)
    parent = os.path.dirname(os.path.abspath(out_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)
    return out_path
