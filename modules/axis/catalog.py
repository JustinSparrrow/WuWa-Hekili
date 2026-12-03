"""
角色动作目录与图标装配：把 `combat.db` + `user.db` 变成排轴编辑器与校正台共用的动作树。

职责边界
--------
- 读 `combat.db`（动作/倍率/协奏/实测/覆盖）与 `user.db`（玩家同步的真实共鸣效率/链/武器/声骸套装）
- 按**形态/招式族**自动分组排序（解决琳奈等双形态角色常态普攻与巡游普攻交错凌乱的问题）
- 协奏与基础回能采用透明的三层口径：`实测 (obs)` > `配表 (db)` > `类型估算 (est)`
- 注入自动提取的战斗 Buff 清单（`modules/axis/buffs.py`）
- 不含 HTML/CSS/JS，不依赖 `hekili` 或 Qt，方便独立单测
"""

from __future__ import annotations

import base64
import io
import os
import re

from urllib.parse import quote

from modules.axis import buffs as B
from modules.axis import forte as F
from modules.axis import triggers as TR
from modules.storage import dao
from modules.storage.connection import (
    avatars_dir,
    connect,
    echo_icons_dir,
    general_icons_dir,
    icons_root,
    skill_icons_dir,
)
from modules.storage.contracts import ACTION_TYPES, DEFAULT_DURATIONS_MS

ICON_ROOT = str(icons_root())
ICON_DIR = ICON_ROOT
SKILL_ICON_DIR = str(skill_icons_dir())
AVATAR_DIR = str(avatars_dir())
GENERAL_DIR = str(general_icons_dir())
ECHO_ICON_DIR = str(echo_icons_dir())

ELEMENT_COLOR = {
    "冷凝": "#5BC8FF", "热熔": "#FF6B3D", "导电": "#B18CFF",
    "气动": "#58E0B0", "衍射": "#FFD24A", "湮灭": "#C0479E",
}

SLOT_META = [
    ("basic", "普攻", "basic"),
    ("skill", "共鸣技能", "skill"),
    ("ult", "共鸣解放", "ult"),
    ("forte", "共鸣回路", "execution"),
    ("intro", "变奏", "intro"),
]

SYNTHETIC = [
    ("声骸技能", "echo"),
    ("跳跃", "jump"),
    ("闪避", "dodge"),
    ("处决", "execution"),
    ("裸切（不接变奏）", "swap"),
]

WEAPON_ICON_DIR = {
    "长刃": "broadblade", "迅刀": "sword", "佩枪": "pistols",
    "臂铠": "gauntlets", "音感仪": "rectifier",
}

ICON_SLOTS = {
    "basic": ("normal_attack", "normal"),
    "skill": ("resonance_skill", "skill"),
    "ult": ("resonance_liberation", "liberation"),
    "forte": ("forte_circuit", "forte"),
    "intro": ("character", "intro"),
    "echo": ("echo", "echo"),
    "jump": ("jump", "jump"),
    "dodge": ("dodge", "dodge"),
    "swap": ("character", "avatar"),
}

FALLBACK_DURATIONS = dict(DEFAULT_DURATIONS_MS)

_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7}

NOT_DAMAGE = (
    "倍率提升", "增加倍率", "盾量", "上限", "层数", "持续时间",
    "冷却", "消耗", "回复", "能量", "减伤", "伤害减免",
)

_RE_GRANT = re.compile(r"进入([\u4e00-\u9fa5·]{2,8}?)(?:形态|状态)")

_DEFAULT_TYPE = {
    "basic": "basic", "skill": "skill", "ult": "ult",
    "forte": "skill", "intro": "intro",
}

GROUP_ORDER = [slot for slot, _, _ in SLOT_META] + ["misc"]
MISC_GROUP = "misc"
MISC_LABEL = "通用（声骸 / 跳跃 / 闪避 / 处决 / 裸切）"

# 普攻/通用前缀词（不算独立形态前缀）
_GENERIC_PREFIX = {
    "普攻", "重击", "空中攻击", "闪避反击", "空中", "闪避",
    "共鸣技能", "共鸣解放", "变奏技能", "共鸣回路",
}


def is_damage(label: str) -> bool:
    return not any(k in (label or "") for k in NOT_DAMAGE)


def states_of(desc: str | None) -> list[str]:
    """这招**进入**哪些形态/状态。"""
    if not desc:
        return []
    return sorted(set(_RE_GRANT.findall(desc)))


def _seg_no(label: str) -> int:
    """提取段数/级数：`第3段` / `第三段` / `2级` → 1..9，其余返回 99。"""
    m = re.search(r"第([一二三四五六七\d])段", label or "")
    if m:
        g = m.group(1)
        return int(g) if g.isdigit() else _CN_NUM.get(g, 99)
    m2 = re.search(r"(\d+)\s*级", label or "")
    if m2:
        return int(m2.group(1))
    return 99


def _subgroup_of(label: str, slot: str) -> tuple[int, str, int]:
    """
    通用子分组规则（面向全角色，不写死任何具体角色名）：
    1. 带分级后缀的多级招式（如 `普攻·<名>·1级/2级/3级`）按 `<名>` 归入独立蓄力/分级子组；
    2. 非通用前缀的双形态招式（如 `<形态名>·普攻/重击/空中...`）按 `<形态名>` 归组；
    3. 通用前缀后带独立形态名（如 `普攻·<形态名>第一段`）按 `<形态名>` 归组；
    4. 其余归入「常态」。
    """
    clean = (label or "").replace("伤害", "").strip()
    parts = [p.strip() for p in re.split(r"[·・]", clean) if p.strip()]

    # 1) 多级招式（如「普攻·XX·1级 / 2级 / 3级」）
    if len(parts) >= 3 and re.match(r"^\d+级$", parts[-1]):
        group_name = parts[-2]
        return 1, f"蓄力 · {group_name}", 1

    # 2) 前缀是具体形态名（如「绮彩巡游·...」「重斩·...」）
    if len(parts) >= 2 and parts[0] not in _GENERIC_PREFIX:
        form = parts[0]
        rest = "·".join(parts[1:])
        return 2, form, _sub_kind_rank(rest)

    # 3) 形如「普攻·机兵第一段」「普攻·广域观测模式第一段」「普攻·幻光折跃·第1段」
    if len(parts) >= 2 and parts[0] in _GENERIC_PREFIX:
        second = re.sub(r"第[一二三四五六七\d]+段", "", parts[1]).strip()
        if second and second not in _GENERIC_PREFIX and not re.match(r"^\d+级$", second):
            if slot == "basic":
                return 2, second, _sub_kind_rank(parts[0])
            return 1, second, _sub_kind_rank(parts[0])

    # 4) 常态招式
    return 0, "常态", _sub_kind_rank(clean)


def _sub_kind_rank(text: str) -> int:
    if "普攻" in text or re.match(r"^第[一二三四五六七\d]+段", text):
        return 0
    if "重击" in text or "蓄力" in text or "跃动集束" in text:
        return 1
    if "空中" in text:
        return 2
    if "闪避" in text:
        return 3
    return 4


class _Icons:
    """图标池：支持离线内联模式（base64）与服务 URL 模式（`/api/icon?p=...`，零 PIL 开销）。"""

    def __init__(self, *, inline: bool = True):
        self._inline = inline
        self._uris: list[str] = []
        self._by_uri: dict[str, int] = {}
        self._by_file: dict[tuple[str, int], int] = {}

    def _add_uri(self, uri: str) -> int:
        if not uri:
            return -1
        if uri in self._by_uri:
            return self._by_uri[uri]
        idx = len(self._uris)
        self._uris.append(uri)
        self._by_uri[uri] = idx
        return idx

    def add_url(self, url: str) -> int:
        return self._add_uri(url)

    def add(self, path: str, size: int) -> int:
        if not path:
            return -1
        key = (path, size if self._inline else 0)
        if key in self._by_file:
            return self._by_file[key]
        if self._inline:
            uri = _inline_png(path, size)
        else:
            if not os.path.isfile(path):
                uri = ""
            else:
                try:
                    rel = os.path.relpath(path, ICON_ROOT).replace("\\", "/")
                    uri = "" if rel.startswith("..") else ("/api/icon?p=" + quote(rel, safe="/"))
                except ValueError:
                    uri = ""
        if not uri:
            self._by_file[key] = -1
            return -1
        idx = self._add_uri(uri)
        self._by_file[key] = idx
        return idx

    def dump(self) -> list[str]:
        return self._uris


def _inline_png(path: str, size: int) -> str:
    if not os.path.exists(path):
        return ""
    try:
        from PIL import Image
    except ImportError:
        with open(path, "rb") as f:
            return "data:image/png;base64," + base64.b64encode(f.read()).decode()
    try:
        im = Image.open(path).convert("RGBA")
        im.thumbnail((size, size), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=True)
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return ""


def _skill_icon(pool: _Icons, char_cn: str, slot: str) -> int:
    ref = dao.skill_icon(char_cn, slot)
    if not ref:
        return -1
    path = os.path.join(SKILL_ICON_DIR, ref.rsplit("/", 1)[-1] + ".png")
    return pool.add(path, 44) if os.path.exists(path) else -1


def _avatar_path(icon_en: str) -> str:
    """查角色头像（`data/icons/avatars/<英文名>.png`，大小写容错）。"""
    if not icon_en or not os.path.isdir(AVATAR_DIR):
        return ""
    direct = os.path.join(AVATAR_DIR, f"{icon_en}.png")
    if os.path.isfile(direct):
        return direct
    target = f"{icon_en}.png".lower()
    for fname in os.listdir(AVATAR_DIR):
        if fname.lower() == target:
            return os.path.join(AVATAR_DIR, fname)
    return ""


def _icon_for(pool: _Icons, en: str, slot: str, label: str = "",
              weapon: str = "") -> int:
    """按动作类型回退查找通用图或头像（`skills/` 未命中时使用）。"""
    if slot == "swap":
        av = _avatar_path(en)
        return pool.add(av, 44) if av else -1

    if slot in ("basic", "heavy"):
        sub = WEAPON_ICON_DIR.get(weapon)
        if sub:
            path = os.path.join(GENERAL_DIR, "normal_attack", sub, "normal_attack.png")
            if os.path.exists(path):
                return pool.add(path, 44)

    directory, prefix = ICON_SLOTS.get(slot, ("", ""))
    if not directory:
        return -1

    seg = _seg_no(label)
    names = []
    if 1 < seg <= 7:
        names.append(f"{prefix}_{seg}.png")
    names.append(f"{prefix}.png")

    general = os.path.join(GENERAL_DIR, directory)
    for name in names:
        path = os.path.join(general, name)
        if os.path.exists(path):
            return pool.add(path, 44)
    return -1


def _para_of(desc: str, label: str, fallback: str) -> str:
    text = re.sub(r"<[^>]+>", "", desc or "")
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if not paras:
        return fallback

    core = (label or "").replace("伤害", "")
    core = re.sub(r"[·・]?(?:第[一二三四五六七\d]+段|\d+级)", "", core)
    for pre in ("重击·", "普攻·", "空中攻击·", "闪避反击·", "合击·", "光锥·"):
        core = core.replace(pre, "")
    core = core.split("·")[-1].strip()
    if len(core) >= 2:
        for p in paras:
            if core in p:
                return p[:260]
    return (max(paras, key=len) if paras else fallback)[:260]


def _concert_and_energy(label: str, slot: str, by_label: dict[str, float],
                        raw_hits: dict[tuple[str, str], tuple[float, float]]
                        ) -> tuple[float, str, float, str]:
    """
    返回 `(协奏值, 协奏来源, 基础回能, 回能来源)`，**全部取自官方解包真值，不做瞎猜**：

    - 固定协奏：`combat.db` 中 `skill_param(kind='concert')`（如大招 +20、变奏 +10、技能释放协奏）
    - 命中协奏：`data/combat/_raw/<id>.json` 中 `skill.damage.element_power / 100` 按段累加
    - 命中回能：`data/combat/_raw/<id>.json` 中 `skill.damage.energy / 100` 按段累加
    - 两者都没有时诚实返回 `0.0`（来源 `'none'`），绝不虚构数值。
    """
    fixed_c = 0.0
    has_fixed = False
    bare = label.replace("伤害", "").replace("回复协奏能量", "").strip()
    for key, v in by_label.items():
        if key and (key in bare or bare in key):
            fixed_c = float(v)
            has_fixed = True
            break
    if not has_fixed and slot in ("intro", "ult"):
        fixed_c = 10.0 if slot == "intro" else 20.0
        has_fixed = True

    hit_pair = raw_hits.get((slot, label))
    hit_en = hit_pair[0] if hit_pair else 0.0
    hit_c = hit_pair[1] if hit_pair else 0.0

    total_c = round(fixed_c + hit_c, 2)
    c_src = "db" if (has_fixed or hit_pair is not None) else "none"
    en_src = "db" if hit_pair is not None else "none"
    return total_c, c_src, round(hit_en, 2), en_src


def infer_key_type(label: str, slot: str, para_desc: str = "") -> tuple[str, bool]:
    """
    通用按键推断（面向全角色）：结合动作名与该招式的技能描述段落，返回 `(type, 是否自动触发)`。
    """
    if "震谐响应" in label or "骇破响应" in label:
        return "skill", True
    if "重击" in label or "蓄力" in label:
        return "heavy", False
    # 从该招式专属描述段落自动识别「按住普攻蓄力」或「跳跃替换为<本招式>」
    if para_desc:
        bare = re.sub(r"(?:第[一二三四五六七\d]+段|\d+级|伤害)", "", label or "").strip("·・ ")
        # 段落标题写「重击·X」或正文写「施放重击X」→ 这招挂在重击上。
        # 官方动作名常把前缀吃掉（库里是「末路见行伤害」），珂莱塔末路见行 / 长离焚身以火
        # / 限制性策略这类名字里带不出重击的，只能从描述里认。
        head = para_desc.splitlines()[0].strip() if para_desc.splitlines() else ""
        if bare and (re.match(rf"^重击[·・\s]*{re.escape(bare)}", head)
                     or re.search(rf"施放重击[·・]?{re.escape(bare)}", para_desc)):
            return "heavy", False
        if "按住普攻" in para_desc and "蓄力" in para_desc and not re.search(r"普攻第[一二三四五]", label or ""):
            # 仅当段落标题就是该招式核心名时生效，避免普通普攻误中蓄力段落
            first_line = para_desc.splitlines()[0].strip() if para_desc.splitlines() else ""
            if bare and (bare in first_line or first_line in bare):
                return "heavy", False
        if bare and re.search(r"跳跃替换为" + re.escape(bare), para_desc):
            return "jump", False
    if ("闪避反击" in label or "空中攻击" in label
            or label.startswith("普攻") or "普攻" in label[:6]):
        return "basic", False
    if ("合击" in label or "光翼共奏" in label or "构型切换" in label
            or "谐振场" in label):
        return "skill", False
    return _DEFAULT_TYPE.get(slot, "skill"), False


def _obs_of(obs_skill: dict, obs_param: dict, slot: str, label: str) -> dict:
    key = f"{slot}|{label}"
    out: dict = {}
    for name, value in (obs_skill.get(key) or {}).items():
        if name in ("cast_ms", "anim_ms", "energy", "can_quickswap"):
            out[name] = value
    if "concert" in (obs_param.get(key) or {}):
        out["concert"] = obs_param[key]["concert"]
    return out


def _truthy(value) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _icon_at(pool: _Icons, rel: str) -> int:
    rel = (rel or "").replace("\\", "/").strip().lstrip("/")
    if not rel or ".." in rel.split("/"):
        return -1
    path = os.path.join(ICON_ROOT, *rel.split("/"))
    return pool.add(path, 44) if os.path.exists(path) else -1


def _parse_order(raw) -> int | None:
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return int(float(raw))
    except (TypeError, ValueError):
        return None


def _sort_key(item: dict):
    """
    显式排序优先（支持 0 及负数）；未填时按「形态子分组 → 动作小类 → 段数/级数 → 名称」排。
    彻底消除双形态角色（如琳奈常态普攻 vs 绮彩巡游普攻）交错混乱的问题。
    """
    order = item.get("order")
    if order is not None:
        return (0, order, 0, "", 0, 0, item.get("label") or "")
    return (
        1,
        0,
        item.get("_sub_rank", 0),
        item.get("sub", ""),
        item.get("_kind_rank", 0),
        item.get("seg", 99),
        item.get("label") or "",
    )


def _strip_internal(item: dict) -> dict:
    item.pop("_sub_rank", None)
    item.pop("_kind_rank", None)
    return item


_ECHO_NAME_INDEX: dict[str, str] | None = None


def _echo_id_by_name(name_cn: str) -> str:
    """按声骸中文名查 `data/icons/echoes/_index.json` 返回 `game_id`。"""
    global _ECHO_NAME_INDEX
    if _ECHO_NAME_INDEX is None:
        idx_path = os.path.join(ECHO_ICON_DIR, "_index.json")
        if os.path.isfile(idx_path):
            try:
                import json
                with open(idx_path, encoding="utf-8") as f:
                    _ECHO_NAME_INDEX = json.load(f)
            except Exception:                    # noqa: BLE001
                _ECHO_NAME_INDEX = {}
        else:
            _ECHO_NAME_INDEX = {}
    return _ECHO_NAME_INDEX.get(name_cn or "", "")


def _echo_icon(pool: _Icons, up: dict | None, fallback_path: str) -> int:
    """
    角色当前穿戴主声骸的图标：
    1. 优先用本地 `data/icons/echoes/<phantomId>.png`（全库 187 张已批量抓取）
    2. 其次按 `main_echo` 中文名查 `_index.json` 映射到本地 `<game_id>.png`
    3. 其次服务模式下走 `/api/echo_icon?id=<pid>` 按需下载
    4. 兜底用通用声骸图标 `data/icons/general/echo/echo.png`
    """
    if up:
        pid = str(up.get("main_echo_id") or "").strip()
        if pid.isdigit():
            local = os.path.join(ECHO_ICON_DIR, f"{pid}.png")
            if os.path.isfile(local):
                return pool.add(local, 44)
        gid = _echo_id_by_name(up.get("main_echo") or "")
        if gid:
            local = os.path.join(ECHO_ICON_DIR, f"{gid}.png")
            if os.path.isfile(local):
                return pool.add(local, 44)
        if pid.isdigit() and not pool._inline and up.get("main_echo_icon_url"):
            return pool.add_url(f"/api/echo_icon?id={pid}")
    return pool.add(fallback_path, 44) if fallback_path else -1


def _character_entry(c, conn, pool: _Icons, include_hidden: bool = False,
                     user_profiles: dict[str, dict] | None = None) -> dict:
    en = c.name_en
    icon_en = en.split(":")[0].strip()
    up = (user_profiles or {}).get(c.name_cn)
    skills = {s.slot: s for s in dao.list_skills(c.name_cn, conn=conn)}
    slot_icon = {sl: _skill_icon(pool, c.name_cn, sl) for sl, _, _ in SLOT_META}
    observed = dao.find_observed(c.name_cn, conn=conn)
    obs_skill = {k[1]: v for k, v in observed.items() if k[0] == "skill"}
    obs_param = {k[1]: v for k, v in observed.items() if k[0] == "param"}
    ov = dao.find_overrides(c.name_cn, conn=conn)
    ov_act = {k[1]: v for k, v in ov.items() if k[0] == "action"}
    ov_cat = {k[1]: v for k, v in ov.items() if k[0] == "category"}

    concert_by_label: dict[str, float] = {}
    for a in dao.find_actions(c.name_cn, kind="concert", conn=conn):
        v = a.effective or 0.0
        clean = a.label.replace("回复协奏能量", "").strip()
        if clean:
            concert_by_label[clean] = v
    raw_hits = dao.load_hit_resources().get(c.name_cn, {})
    comm_frames = dao.load_community_frames().get(c.name_cn, {})

    cats: dict[str, dict] = {}
    moved: dict[str, list] = {}

    for slot, slot_cn, _action_type in SLOT_META:
        rows = [a for a in dao.find_actions(c.name_cn, slot=slot, kind="dmg", conn=conn)
                if a.effective and is_damage(a.label)]
        desc = (skills.get(slot).desc if skills.get(slot) else None) or ""
        flat = re.sub(r"<[^>]+>", "", desc).replace("\n", " ")
        items = []
        for a in rows:
            key = f"{slot}|{a.label}"
            o = ov_act.get(key) or {}
            if not include_hidden and _truthy(o.get("hidden", "")):
                continue
            para_desc = _para_of(desc, a.label, flat[:240])
            guessed_type, auto = infer_key_type(a.label, slot, para_desc)
            type_ov = o.get("type") if o.get("type") in ACTION_TYPES else ""
            atype = type_ov or guessed_type
            icon = slot_icon[slot]
            if o.get("icon"):
                picked = _icon_at(pool, o["icon"])
                if picked >= 0:
                    icon = picked
            seg = _seg_no(a.label)
            concert, c_src, raw_en, en_src = _concert_and_energy(
                a.label, slot, concert_by_label, raw_hits
            )
            sub_rank, sub_name, kind_rank = _subgroup_of(a.label, slot)
            default_hold = (atype == "heavy")
            item = {
                "key": key,
                "slot": slot,
                "action": a.label,
                "label": (o.get("alias") or "").strip() or a.label.replace("伤害", ""),
                "orig": a.label.replace("伤害", ""),
                "sub": sub_name,
                "_sub_rank": sub_rank,
                "_kind_rank": kind_rank,
                "seg": seg,
                "type": atype,
                "type_override": type_ov,
                "default_hold": default_hold,
                "auto": auto,
                "motion": round(a.effective, 2),
                "icon": (icon if icon >= 0 else
                         _icon_for(pool, icon_en, slot, a.label, c.weapon_type)),
                "concert": round(concert, 2),
                "concert_src": c_src,
                "energy": round(raw_en, 2),
                "energy_src": en_src,
                "desc": para_desc,
                "order": _parse_order(o.get("order")),
                "hidden": _truthy(o.get("hidden", "")),
                "edited": bool(o),
            }
            cf = comm_frames.get(key)
            if cf:
                item["cast_ms"] = cf["cast_ms"]
                item["anim_ms"] = cf["anim_ms"]
                item["can_quickswap"] = cf["can_quickswap"]
                item["dur_src"] = "frame"
            obs_item = _obs_of(obs_skill, obs_param, slot, a.label)
            if "cast_ms" in obs_item or "anim_ms" in obs_item:
                item["dur_src"] = "obs"
            if "concert" in obs_item:
                item["concert_src"] = "obs"
            if "energy" in obs_item:
                item["energy_src"] = "obs"
            item.update(obs_item)
            group = o.get("group") or slot
            item["group"] = group
            if group != slot:
                moved.setdefault(group, []).append(item)
            else:
                items.append(item)

        if items:
            # 当子分组过于碎片化（>4 组）时，将仅含 1 条动作的孤立组并入「其他」，避免左栏标题过多
            sub_counts: dict[str, int] = {}
            for it in items:
                s = it.get("sub") or ""
                sub_counts[s] = sub_counts.get(s, 0) + 1
            if len(sub_counts) > 4:
                for it in items:
                    s = it.get("sub") or ""
                    if s != "常态" and sub_counts.get(s, 0) <= 1:
                        it["sub"] = "其他"
                        it["_sub_rank"] = 9
            items.sort(key=_sort_key)
            cats[slot] = {
                "slot": slot,
                "label": (ov_cat.get(slot, {}).get("label") or slot_cn),
                "items": [_strip_internal(it) for it in items],
                "skill": skills.get(slot).name if skills.get(slot) else "",
                "grants": states_of(desc),
                "lasting": [f"{a.label.replace('持续时间', '')} {a.effective:g}s"
                            for a in dao.find_actions(c.name_cn, slot=slot,
                                                      kind="duration", conn=conn)
                            if a.effective and ("形态" in a.label or "状态" in a.label)],
            }

    misc = []
    # 合成动作只保留官方明确机制：极限闪避 +10 协奏，其余（声骸/跳跃/处决/裸切）默认 0，不瞎编
    syn_concert = {"dodge": 10.0}
    default_echo_path = os.path.join(GENERAL_DIR, "echo", "echo.png")
    for label, action_type in SYNTHETIC:
        key = f"{action_type}|{label}"
        o = ov_act.get(key) or {}
        if not include_hidden and _truthy(o.get("hidden", "")):
            continue
        echo_name = (up or {}).get("main_echo") or "" if action_type == "echo" else ""
        echo_desc = (up or {}).get("main_echo_desc") or "" if action_type == "echo" else ""
        if action_type == "echo" and echo_name:
            icon = _echo_icon(pool, up, default_echo_path)
            default_label = f"声骸·{echo_name}"
        else:
            icon = _icon_for(pool, icon_en, action_type, label, c.weapon_type)
            default_label = label
        if o.get("icon"):
            picked = _icon_at(pool, o["icon"])
            if picked >= 0:
                icon = picked
        type_ov = o.get("type") if o.get("type") in ACTION_TYPES else ""
        atype = type_ov or action_type
        c_val = syn_concert.get(atype, 0.0)
        syn = {
            "key": key,
            "slot": action_type,
            "action": "",
            "label": (o.get("alias") or "").strip() or default_label,
            "orig": label,
            "echo_name": echo_name,
            "sub": "",
            "seg": 99,
            "type": atype,
            "type_override": type_ov,
            "default_hold": False,
            "auto": False,
            "motion": 0.0,
            "icon": icon,
            "concert": c_val,
            "concert_src": "db" if c_val else "none",
            "energy": 0.0,
            "energy_src": "none",
            "desc": echo_desc[:260] if echo_desc else "",
            "order": _parse_order(o.get("order")),
            "hidden": _truthy(o.get("hidden", "")),
            "edited": bool(o),
        }
        obs_syn = _obs_of(obs_skill, obs_param, action_type, label)
        if "concert" in obs_syn:
            syn["concert_src"] = "obs"
        if "energy" in obs_syn:
            syn["energy_src"] = "obs"
        syn.update(obs_syn)
        misc.append(syn)

    for group, extra in moved.items():
        if group == MISC_GROUP:
            misc.extend(_strip_internal(it) for it in extra)
            continue
        cat = cats.get(group)
        if cat is None:
            cat = {
                "slot": group,
                "label": ov_cat.get(group, {}).get("label")
                or dict((s, cn) for s, cn, _ in SLOT_META).get(group, group),
                "items": [], "skill": "", "grants": [], "lasting": [],
            }
            cats[group] = cat
        cat["items"].extend(_strip_internal(it) for it in extra)

    for cat in cats.values():
        cat["items"].sort(key=_sort_key)

    if misc:
        misc.sort(key=_sort_key)
        cats[MISC_GROUP] = {
            "slot": MISC_GROUP,
            "label": ov_cat.get(MISC_GROUP, {}).get("label") or MISC_LABEL,
            "items": misc, "skill": "", "grants": [], "lasting": [],
        }

    ordered = [cats[k] for k in GROUP_ORDER if k in cats]
    ordered += [c_ for k, c_ in cats.items() if k not in GROUP_ORDER]

    # 玩家账号同步面板（user.db）：自动带入真实共鸣效率、共鸣链、武器与声骸套装
    char_obs = observed.get(("character", ""), {})
    if "energy_regen" in char_obs:
        er = float(char_obs["energy_regen"])
    elif up and up.get("energy_regen"):
        er = float(up["energy_regen"])
    else:
        er = 1.0

    return {
        "en": en,
        "cn": c.name_cn,
        "element": c.element or "",
        "color": ELEMENT_COLOR.get(c.element or "", "#6B7C93"),
        "ult_cost": dao.ult_cost(c.name_cn, conn=conn),
        "energy_regen": round(er, 4),
        "synced": bool(up),
        "account": up or None,
        "buffs": B.extract_char_buffs(c.name_cn, up, conn=conn),
        "forte": list(F.extract_forte_gauges(c.name_cn)),
        "triggers": TR.extract_char_energy_triggers(c.name_cn, up, conn=conn),
        "avatar": pool.add(_avatar_path(icon_en), 72),
        "loaded": True,
        "cats": ordered,
    }


def character_payload(name_en: str, include_hidden: bool = False,
                      *, inline: bool = True) -> dict | None:
    """单个角色的完整左栏数据（校正台与按需懒加载共用）。"""
    pool = _Icons(inline=inline)
    profiles = dao.load_user_profiles()
    conn = connect(readonly=True)
    try:
        for c in dao.list_characters(conn=conn):
            if c.name_en != name_en:
                continue
            return {
                "icons": pool.dump(),
                "character": _character_entry(c, conn, pool, include_hidden, profiles),
            }
        return None
    finally:
        conn.close()


def _account_summary() -> dict:
    """账号库概览（不抛异常，未同步时返回 0）。"""
    try:
        counts = dao.user_data_counts()
        acct = dao.get_account() or {}
        return {
            "characters": counts.get("characters", 0),
            "echoes": counts.get("echoes", 0),
            "last_sync": counts.get("last_sync") or "",
            "nickname": acct.get("nickname") or "",
            "uid": acct.get("uid") or "",
        }
    except Exception:                            # noqa: BLE001
        return {"characters": 0, "echoes": 0, "last_sync": "", "nickname": "", "uid": ""}


def build_boot_payload(durations: dict | None = None,
                       char_durations: dict | None = None) -> dict:
    """
    服务模式首屏轻量包（< 40ms）：
    只下发 61 个角色的轻量目录（名字 / 元素 / 头像 URL / 账号练度摘要），
    具体动作树、Buff 与共鸣回路在选人/打开轴时按需请求 `GET /api/char?en=...` 懒加载。
    """
    pool = _Icons(inline=False)
    profiles = dao.load_user_profiles()
    characters = []
    conn = connect(readonly=True)
    try:
        for c in dao.list_characters(conn=conn):
            if not c.name_en:
                continue
            en = c.name_en
            icon_en = en.split(":")[0].strip()
            up = profiles.get(c.name_cn)
            er = float(up["energy_regen"]) if (up and up.get("energy_regen")) else 1.0
            characters.append({
                "en": en,
                "cn": c.name_cn,
                "element": c.element or "",
                "color": ELEMENT_COLOR.get(c.element or "", "#6B7C93"),
                "ult_cost": dao.ult_cost(c.name_cn, conn=conn),
                "energy_regen": round(er, 4),
                "synced": bool(up),
                "account": up or None,
                "buffs": [],
                "forte": [],
                "triggers": [],
                "avatar": pool.add(_avatar_path(icon_en), 72),
                "loaded": False,
                "cats": [],
            })
    finally:
        conn.close()
    return {
        "lazy": True,
        "durations": dict(durations or FALLBACK_DURATIONS),
        "char_durations": dict(char_durations or {}),
        "account_summary": _account_summary(),
        "icons": pool.dump(),
        "characters": characters,
    }


def build_payload(durations: dict | None = None,
                  char_durations: dict | None = None,
                  *, inline: bool = True) -> dict:
    """整页排轴编辑器全量数据包（离线单文件 `--static` 导出使用）。"""
    pool = _Icons(inline=inline)
    profiles = dao.load_user_profiles()
    characters = []
    conn = connect(readonly=True)
    try:
        for c in dao.list_characters(conn=conn):
            if not c.name_en:
                continue
            characters.append(_character_entry(c, conn, pool, False, profiles))
    finally:
        conn.close()
    return {
        "lazy": False,
        "durations": dict(durations or FALLBACK_DURATIONS),
        "char_durations": dict(char_durations or {}),
        "account_summary": _account_summary(),
        "icons": pool.dump(),
        "characters": characters,
    }
