"""
数据访问层。**整个项目只允许这里出现 SQL。**

按「问题」分函数，不按「表」分
------------------------------
不要 `CharacterDAO` / `WeaponDAO` 那种表的镜像。上层关心的是「我要什么」，
不是「数据在哪三张表里」——一个需求常常要 JOIN 三四张表，按表分就切不出来了。

    find_action_duration("琳奈", "basic", "普攻第二段伤害")   ← 对
    character_dao.get_by_name("琳奈")                        ← 错

返回 dataclass 而不是 dict
--------------------------
dict 的键名拼错要到运行时才炸，而且没有补全。字段会变、但变得慢，
用 dataclass 换来的是 IDE 里能跳转、能重构。
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from .connection import connect

_SLOT_RE = re.compile(r"\{(\d+)\}")


# ---------------------------------------------------------------- 数据类

@dataclass(frozen=True)
class CharacterMeta:
    name_cn: str
    name_en: str | None
    code: str | None
    rarity: int | None
    element: str | None
    weapon_type: str | None
    hp_90: float | None
    atk_90: float | None
    def_90: float | None


@dataclass(frozen=True)
class Action:
    character: str
    slot: str
    label: str
    kind: str
    hits: int
    effective: float | None
    observed_source: str | None


@dataclass(frozen=True)
class Trait:
    """技能树上的属性节点（消耗材料解锁的那种小点点），不是固有技能。"""
    name: str
    value: float
    is_percent: bool


@dataclass(frozen=True)
class Chain:
    level: int
    name: str
    desc: str | None
    params: list


@dataclass(frozen=True)
class SkillBrief:
    """技能的定位信息（不含参数）。参数走 find_actions 拿。"""
    slot: str
    name: str
    desc: str | None


# 剧本 slot 与游戏内技能类型的对应。顺序就是游戏里技能面板的排列顺序。
SLOT_CN = {
    "basic": "常态攻击",
    "skill": "共鸣技能",
    "ult": "共鸣解放",
    "forte": "共鸣回路",
    "intro": "变奏技能",
    "outro": "延奏技能",
    "passive": "固有技能",
    "tune_break": "谐度破坏",
}


@dataclass(frozen=True)
class Weapon:
    name_cn: str
    name_en: str | None
    rarity: int
    type: str | None
    max_atk: float | None
    sub_stat: str | None
    sub_value: float | None
    sub_is_percent: bool
    effect_name: str | None
    effect_text: str | None
    is_cosmetic: bool
    # 每个占位符的五档值：params[slot][refine-1]
    params: list[list[str]] = field(default_factory=list)


@dataclass(frozen=True)
class EchoSet:
    set_id: int
    name_cn: str
    effect_2: str | None      # 老体系的 2 件套；3 件套体系这里是 None
    effect_5: str | None
    echo_count: int
    effects_all: str | None = None   # 所有档位拼在一起，兼容 1/3 件套


@dataclass(frozen=True)
class MainStat:
    """声骸主词条。is_fixed=True 的是该 cost 的白值底子，不参与随机。"""
    cost: int
    stat: str
    value: float
    value_type: str          # 'pct' | 'flat'
    is_fixed: bool

    @property
    def display(self) -> str:
        return f"{self.stat} {'+' if self.value_type == 'flat' else ''}{self.value:g}" \
               f"{'%' if self.value_type == 'pct' else ''}"


@dataclass(frozen=True)
class Echo:
    name_cn: str
    code: str | None
    category: str | None
    intensity: str | None
    cost: int | None
    sets: list[str]
    skill_desc: str | None
    rarity: list = field(default_factory=list)
    # cost 的来源：datamine / desc / same_code / rank。前三个可信，rank 是猜的
    cost_source: str | None = None
    # 已转置：skill_params[占位符][档位]，可直接喂 render_template
    skill_params: list = field(default_factory=list)
    skill_param_rows: int = 0


@dataclass(frozen=True)
class SetEffect:
    """
    一条套装效果。`pieces` 是触发档位 —— **不只是 2 和 5**：
    3.x 有 5 套是 3 件套、1 套是 1 件套（碎梦亡鬼之魇）。
    所以查询时不能写 `pieces IN (2,5)`，要按「≤ 实际件数的最大档」取。
    """
    set_name: str
    pieces: int
    desc: str | None
    params: tuple[str, ...] = ()


# ---------------------------------------------------------------- 文本渲染

def render_template(template: str | None, params: list | None, level: int) -> str:
    """
    把 `{0}{1}` 占位符换成第 level 档的值。

    武器特效、共鸣链、声骸技能都是同一套模板语法，所以只写一份。
    参数缺失时原样保留占位符 —— 宁可看到 `{3}` 也不要看到空白，
    空白会让人以为这个效果没有数值。
    """
    if not template:
        return ""
    def sub(m: re.Match) -> str:
        slot = int(m.group(1))
        try:
            return str(params[slot][level - 1])
        except (IndexError, TypeError):
            return m.group(0)
    return _SLOT_RE.sub(sub, template)


def render_flat(template: str | None, params: list | tuple | None) -> str:
    """
    一维参数渲染 —— 声骸套装效果用这个，不是 `render_template`。

    两者的 params 形状**不一样**，混用会静默出错：

        武器   params[占位符][精炼档]     → 二维（同一个 `{0}` 有 5 个精炼值）
        套装   params[占位符]             → 一维（只有一个值，没有精炼概念）

    把一维的喂给 `render_template`，`params[slot][level-1]` 会取到字符串的
    第 N 个字符，或者直接 TypeError 走 except 保留 `{0}`。两种都不报错，
    只会在页面上留下一个没人注意的 `{0}`。
    """
    if not template:
        return ""
    def sub(m: re.Match) -> str:
        slot = int(m.group(1))
        try:
            return str(params[slot])
        except (IndexError, TypeError):
            return m.group(0)
    return _SLOT_RE.sub(sub, template)


# ---------------------------------------------------------------- 角色

def get_character(name: str, conn: sqlite3.Connection | None = None) -> CharacterMeta | None:
    """按中文名查角色。hekili 悬浮窗要的元素色/中文名就靠这个。"""
    close = conn is None
    conn = conn or connect(readonly=True)
    try:
        row = conn.execute("""
            SELECT c.name_cn, c.name_en, c.code, c.rarity,
                   e.name_cn AS element, w.name_cn AS weapon_type,
                   c.hp_90, c.atk_90, c.def_90
            FROM character c
            LEFT JOIN element e      ON e.id = c.element_id
            LEFT JOIN weapon_type w  ON w.id = c.weapon_id
            WHERE c.name_cn = ? AND c.dataset_id = (SELECT MAX(id) FROM dataset)
        """, (name,)).fetchone()
        return CharacterMeta(*row) if row else None
    finally:
        if close:
            conn.close()


def get_character_by_en(name_en: str,
                        conn: sqlite3.Connection | None = None) -> CharacterMeta | None:
    """
    按**英文名**查角色。剧本和 `team_config` 用的是英文名（`Aemeath`），
    而 `get_character` 按中文名查 —— 两条路都要有，别在调用处自己拼。

    注意 `name_en` **不唯一**：漂泊者四形态的英文名带冒号（`Rover: Havoc`），
    是唯一的；但历史上出现过同英文名多行（皮肤）。这里取 id 最小的那行，
    和建库时去重的规则一致。
    """
    close = conn is None
    conn = conn or connect(readonly=True)
    try:
        row = conn.execute("""
            SELECT c.name_cn, c.name_en, c.code, c.rarity,
                   e.name_cn AS element, w.name_cn AS weapon_type,
                   c.hp_90, c.atk_90, c.def_90
            FROM character c
            LEFT JOIN element e      ON e.id = c.element_id
            LEFT JOIN weapon_type w  ON w.id = c.weapon_id
            WHERE c.name_en = ? AND c.dataset_id = (SELECT MAX(id) FROM dataset)
            ORDER BY c.id LIMIT 1
        """, (name_en,)).fetchone()
        return CharacterMeta(*row) if row else None
    finally:
        if close:
            conn.close()


def list_characters(conn: sqlite3.Connection | None = None) -> list[CharacterMeta]:
    close = conn is None
    conn = conn or connect(readonly=True)
    try:
        rows = conn.execute("""
            SELECT c.name_cn, c.name_en, c.code, c.rarity,
                   e.name_cn, w.name_cn, c.hp_90, c.atk_90, c.def_90
            FROM character c
            LEFT JOIN element e     ON e.id = c.element_id
            LEFT JOIN weapon_type w ON w.id = c.weapon_id
            WHERE c.dataset_id = (SELECT MAX(id) FROM dataset)
            ORDER BY c.game_id
        """).fetchall()
        return [CharacterMeta(*r) for r in rows]
    finally:
        if close:
            conn.close()


# ---------------------------------------------------------------- 动作

def find_actions(character: str, slot: str | None = None,
                 label_like: str | None = None,
                 kind: str | None = None,
                 conn: sqlite3.Connection | None = None) -> list[Action]:
    """
    查一个角色的动作参数。

    `kind='concert'` 查协奏能量、`'cd'` 查冷却、`'dmg'` 查倍率。
    注意 `effective` 已经过 COALESCE(实测, 解包) —— 上层不要再去做这个判断。
    """
    close = conn is None
    conn = conn or connect(readonly=True)
    sql = ["SELECT character, slot, label, kind, hits, effective, observed_source",
           "FROM v_action WHERE character = ?"]
    args: list = [character]
    if slot:
        sql.append("AND slot = ?")
        args.append(slot)
    if label_like:
        sql.append("AND label LIKE ?")
        args.append(f"%{label_like}%")
    if kind:
        sql.append("AND kind = ?")
        args.append(kind)
    sql.append("ORDER BY slot, label")
    try:
        return [Action(*r) for r in conn.execute(" ".join(sql), args)]
    finally:
        if close:
            conn.close()


def damage_labels_by_skill(character: str,
                           conn: sqlite3.Connection | None = None
                           ) -> dict[str, list[str]]:
    """
    {技能名: [伤害条目, ...]}。和 `find_actions(kind='dmg')` 同一批条目，
    但按 `skill` 分组 —— 技能的**描述**是整条技能共用的，判定"这一招算什么
    伤害类型"必须能把标签按技能归堆（见 `calc/sources/action_type.py`）。

    技能名只在同一角色内唯一（不同角色都有叫「常态攻击」的），所以键不带角色。
    """
    close = conn is None
    conn = conn or connect(readonly=True)
    sql = """SELECT s.name, sp.label
               FROM skill_param sp
               JOIN skill s ON s.id = sp.skill_id
               JOIN character c ON c.id = s.character_id
              WHERE c.name_cn = ? AND sp.kind = 'dmg'
              ORDER BY s.slot, s.id, sp.ord"""
    out: dict[str, list[str]] = {}
    try:
        for skill_name, label in conn.execute(sql, (character,)):
            if label:
                out.setdefault(skill_name or "", []).append(label)
        return out
    finally:
        if close:
            conn.close()


# ---------------------------------------------------------------- 实测参数

def find_observed(character: str,
                  conn: sqlite3.Connection | None = None
                  ) -> dict[tuple[str, str], dict[str, float]]:
    """
    这个角色身上所有实测/手工参数，按 `(subject_kind, subject_key)` 分组。

    键长这样：

        ("skill", "ult|晨昏交替之时伤害")   → {"cast_ms": 300, "anim_ms": 1400}
        ("param", "ult|回复协奏能量")       → {"concert": 20}
        ("character", "")                   → {"energy_regen": 1.25}

    `observed_value` 是**唯一不参与重建**的表，所以它可以放心装"我量出来的"：
    重建配表多少次都还在。字段名不用枚举，读的人按需取。
    """
    close = conn is None
    conn = conn or connect(readonly=True)
    out: dict[tuple[str, str], dict[str, float]] = {}
    try:
        for kind, key, field_name, value in conn.execute(
                """SELECT subject_kind, COALESCE(subject_key, ''),
                          field, value
                     FROM observed_value WHERE character_key = ?""",
                (character,)):
            if value is None:
                continue
            out.setdefault((kind, key), {})[field_name] = float(value)
        return out
    finally:
        if close:
            conn.close()


def set_observed(character: str, subject_kind: str, subject_key: str,
                 field_name: str, value: float | None, *,
                 value_text: str | None = None,
                 source: str = "manual", note: str | None = None,
                 conn: sqlite3.Connection | None = None) -> None:
    """
    写一条实测参数。`value` 和 `value_text` 都为 None 表示**删掉**它，回到解包值。

    必须写库而不是只写内存：这些数字是玩家在游戏里量出来的，重开编辑器就没了
    等于白量。`source` 区分量出来的（measured）和手填的（manual），
    以后要按可信度排序还用得上。

    为什么有 `value_text`：除了时长这种数字，还要存"改过的显示名 / 图标路径 /
    分组"这类文本。两列都留着，读的时候按用途取，不要互相覆盖。
    """
    from datetime import datetime
    close = conn is None
    conn = conn or connect()
    try:
        if value is None and value_text is None:
            conn.execute(
                """DELETE FROM observed_value
                    WHERE character_key = ? AND subject_kind = ?
                      AND subject_key = ? AND field = ?""",
                (character, subject_kind, subject_key, field_name))
        else:
            conn.execute(
                """INSERT INTO observed_value
                     (character_key, subject_kind, subject_key, field, value,
                      value_text, source, note, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(character_key, subject_kind, subject_key, field)
                   DO UPDATE SET value = excluded.value,
                                 value_text = excluded.value_text,
                                 source = excluded.source,
                                 note = excluded.note,
                                 created_at = excluded.created_at""",
                (character, subject_kind, subject_key, field_name,
                 None if value is None else float(value), value_text,
                 source, note, datetime.now().isoformat(timespec="seconds")))
        conn.commit()
    finally:
        if close:
            conn.close()


#: 显示层覆盖能用的字段。和 `skill` 层存的实测参数（cast_ms/anim_ms/…）**共用同一批行**，
#: 靠这个白名单分开 —— 不然读覆盖时会把"占场 300"当成"名字叫 300"。
OVERRIDE_FIELDS = ("alias", "group", "type", "order", "hidden", "icon")


def find_overrides(character: str,
                   conn: sqlite3.Connection | None = None
                   ) -> dict[tuple[str, str], dict[str, str]]:
    """
    显示层的覆盖：改过的动作名 / 分组 / 按键类型 / 排序 / 隐藏 / 图标。

    **不新建 kind**：`observed_value` 的 CHECK 只允许 character/skill/param，
    改它就得删库重建（SQLite 改不了约束），而那张表装的是玩家手填的数据。
    所以复用两层：

        ('skill',     "basic|第一段伤害")  → 动作级（和实测参数同一行，字段不重叠）
        ('character', "forte")            → 分类表头（赞妮的"共鸣回路"叫"重斩"）

    键里有没有 `|` 就能分清这两层：动作键一定是 `slot|动作名`。

    统一返回**文本**（`value_text` 优先，没有就把数字转字符串）——
    显示层不关心它是 300 还是 "300"。
    """
    close = conn is None
    conn = conn or connect(readonly=True)
    out: dict[tuple[str, str], dict[str, str]] = {}
    try:
        for kind, key, field_name, text in conn.execute(
                """SELECT subject_kind, COALESCE(subject_key, ''), field,
                          COALESCE(value_text, CAST(value AS TEXT))
                     FROM observed_value
                    WHERE character_key = ?
                      AND subject_kind IN ('skill', 'character')""",
                (character,)):
            if not text:
                continue
            if kind == "skill" and field_name in OVERRIDE_FIELDS:
                out.setdefault(("action", key), {})[field_name] = text
            elif kind == "character" and key and field_name == "label":
                out.setdefault(("category", key), {})["label"] = text
        return out
    finally:
        if close:
            conn.close()


def ult_cost(character: str, conn: sqlite3.Connection | None = None) -> float:
    """
    大招要多少共鸣能量。`skill_param` 里叫「消耗共鸣能量」，59/61 个角色有。

    **不要拿"能量条百分比"当数据**：每个角色的大招消耗不同
    （赞妮 125 / 守岸人 175 / 今汐 150），按百分比算会让守岸人的轴看起来永远充不满。
    """
    close = conn is None
    conn = conn or connect(readonly=True)
    try:
        row = conn.execute(
            """SELECT sp.value FROM skill_param sp
                 JOIN skill s ON s.id = sp.skill_id
                 JOIN character c ON c.id = s.character_id
                WHERE c.name_cn = ? AND s.slot = 'ult'
                  AND sp.label = '消耗共鸣能量'
                  AND sp.value IS NOT NULL
                ORDER BY sp.value DESC LIMIT 1""", (character,)).fetchone()
        return float(row[0]) if row and row[0] else 125.0
    finally:
        if close:
            conn.close()


def list_traits(character: str,
                conn: sqlite3.Connection | None = None) -> list[Trait]:
    """
    技能树属性节点（"暴击提升 1.2%" 这种）。

    注意这不是"固有技能"：固有技能是两个带机制的被动，这些是技能树上
    消耗材料点出来的纯属性小节点。同一个角色会有多个同名节点（不同分支各一个），
    **全部累加**才是总加成 —— 所以别去重。
    """
    close = conn is None
    conn = conn or connect(readonly=True)
    try:
        out = []
        for name, text in conn.execute(
                """SELECT t.name, t.value_text FROM character_trait t
                   JOIN character c ON c.id = t.character_id
                   WHERE c.name_cn = ? ORDER BY t.id""", (character,)):
            text = (text or "").strip()
            pct = text.endswith("%")
            try:
                value = float(text.rstrip("%"))
            except ValueError:
                continue
            out.append(Trait(name=name, value=value, is_percent=pct))
        return out
    finally:
        if close:
            conn.close()


def list_chains(character: str,
                conn: sqlite3.Connection | None = None) -> list[Chain]:
    """共鸣链 6 条。desc 里是 {0}{1} 占位符，params 是对应的值。"""
    close = conn is None
    conn = conn or connect(readonly=True)
    try:
        out = []
        for level, name, desc, pj in conn.execute(
                """SELECT ch.level, ch.name, ch.desc, ch.params_json
                   FROM chain ch JOIN character c ON c.id = ch.character_id
                   WHERE c.name_cn = ? ORDER BY ch.level""", (character,)):
            try:
                params = json.loads(pj) if pj else []
            except json.JSONDecodeError:
                params = []
            out.append(Chain(level=level, name=name, desc=desc, params=params))
        return out
    finally:
        if close:
            conn.close()


def list_skills(character: str,
                conn: sqlite3.Connection | None = None) -> list[SkillBrief]:
    """技能列表（只带名字和描述，参数用 find_actions 取）。按游戏内面板顺序。"""
    close = conn is None
    conn = conn or connect(readonly=True)
    order = list(SLOT_CN)
    try:
        rows = conn.execute(
            """SELECT s.slot, s.name, s.desc FROM skill s
               JOIN character c ON c.id = s.character_id
               WHERE c.name_cn = ?""", (character,)).fetchall()
        rows = sorted(rows, key=lambda r: (order.index(r[0]) if r[0] in order else 99, r[1]))
        return [SkillBrief(slot=r[0], name=r[1], desc=r[2]) for r in rows]
    finally:
        if close:
            conn.close()


def concert_profile(character: str, conn: sqlite3.Connection | None = None) -> dict[str, float]:
    """
    一个角色各动作的协奏能量产出。写轴估算换人节奏用的就是它。

    返回 {动作标签: 协奏值}。没有显式值的动作不会出现在结果里 ——
    普攻多数靠"命中回能"的全局规则，配表里没有，这是已知缺口。
    """
    close = conn is None
    conn = conn or connect(readonly=True)
    try:
        rows = conn.execute(
            "SELECT label, concert FROM v_concert WHERE character = ?", (character,)
        ).fetchall()
        return {r[0]: r[1] for r in rows if r[1] is not None}
    finally:
        if close:
            conn.close()


# ---------------------------------------------------------------- 武器

def _weapon_params(conn: sqlite3.Connection, weapon_id: int) -> list[list[str]]:
    params: list[list[str]] = []
    for slot, refine, text in conn.execute(
            "SELECT slot, refine, value_text FROM weapon_refine "
            "WHERE weapon_id = ? ORDER BY slot, refine", (weapon_id,)):
        while len(params) <= slot:
            params.append([""] * 5)
        params[slot][refine - 1] = text
    return params


def list_weapons(min_rarity: int = 1, weapon_type: str | None = None,
                 include_cosmetic: bool = False,
                 conn: sqlite3.Connection | None = None) -> list[Weapon]:
    """
    列武器。默认排除外观投影（`投影·xxx`）—— 它们没有白值和特效，
    混进伤害计算会把攻击力算成 0。
    """
    close = conn is None
    conn = conn or connect(readonly=True)
    sql = ["""
        SELECT w.id, w.name_cn, w.name_en, w.rarity, wt.name_cn, w.max_atk,
               w.sub_stat, w.sub_value_max, w.sub_is_percent,
               w.effect_name, w.effect_text, w.is_cosmetic
        FROM weapon w LEFT JOIN weapon_type wt ON wt.id = w.weapon_type_id
        WHERE w.dataset_id = (SELECT MAX(id) FROM dataset) AND w.rarity >= ?
    """]
    args: list = [min_rarity]
    if weapon_type:
        sql.append("AND wt.name_cn = ?")
        args.append(weapon_type)
    if not include_cosmetic:
        sql.append("AND w.is_cosmetic = 0")
    sql.append("ORDER BY w.rarity DESC, w.name_cn")
    try:
        out = []
        for r in conn.execute(" ".join(sql), args):
            wid = r[0]
            out.append(Weapon(
                name_cn=r[1], name_en=r[2], rarity=r[3], type=r[4], max_atk=r[5],
                sub_stat=r[6], sub_value=r[7], sub_is_percent=bool(r[8]),
                effect_name=r[9], effect_text=r[10], is_cosmetic=bool(r[11]),
                params=_weapon_params(conn, wid),
            ))
        return out
    finally:
        if close:
            conn.close()


def weapon_effect(weapon: Weapon, refine: int = 1) -> str:
    """把武器特效按指定精炼档展开成可读文本。"""
    return render_template(weapon.effect_text, weapon.params, refine)


def get_weapon(name_cn: str, conn: sqlite3.Connection | None = None) -> Weapon | None:
    """按中文名直查一把武器（避免全表扫描 N+1 查询）。"""
    close = conn is None
    conn = conn or connect(readonly=True)
    try:
        r = conn.execute(
            """SELECT w.id, w.name_cn, w.name_en, w.rarity, wt.name_cn, w.max_atk,
                      w.sub_stat, w.sub_value_max, w.sub_is_percent,
                      w.effect_name, w.effect_text, w.is_cosmetic
               FROM weapon w LEFT JOIN weapon_type wt ON wt.id = w.weapon_type_id
               WHERE w.dataset_id = (SELECT MAX(id) FROM dataset) AND w.name_cn = ?
               LIMIT 1""",
            (name_cn,),
        ).fetchone()
        if not r:
            return None
        return Weapon(
            name_cn=r[1], name_en=r[2], rarity=r[3], type=r[4], max_atk=r[5],
            sub_stat=r[6], sub_value=r[7], sub_is_percent=bool(r[8]),
            effect_name=r[9], effect_text=r[10], is_cosmetic=bool(r[11]),
            params=_weapon_params(conn, r[0]),
        )
    finally:
        if close:
            conn.close()


# ---------------------------------------------------------------- 声骸

def echo_set_effects(set_name: str | None = None,
                     conn: sqlite3.Connection | None = None) -> list[SetEffect]:
    """
    套装效果的**结构化**版本。`list_echo_sets` 给的是拼好的文本，这里给档位。

    为什么必须分档返回：一套 5 件套有 2 件和 5 件两条效果，
    「带了几件」决定哪几条生效。拼成一坨文本就没法判了。
    """
    close = conn is None
    conn = conn or connect(readonly=True)
    sql = """SELECT s.name_cn, e.pieces, e.desc, e.params_json
             FROM echo_set_effect e JOIN echo_set s ON s.id = e.set_id
             WHERE s.dataset_id = (SELECT MAX(id) FROM dataset)"""
    args: list = []
    if set_name:
        sql += " AND s.name_cn = ?"
        args.append(set_name)
    sql += " ORDER BY s.name_cn, e.pieces"
    try:
        out = []
        for name, pieces, desc, pj in conn.execute(sql, args):
            out.append(SetEffect(set_name=name, pieces=pieces, desc=desc,
                                 params=tuple(json.loads(pj)) if pj else ()))
        return out
    finally:
        if close:
            conn.close()


def list_echo_sets(conn: sqlite3.Connection | None = None) -> list[EchoSet]:
    close = conn is None
    conn = conn or connect(readonly=True)
    try:
        rows = conn.execute(
            "SELECT set_id, name_cn, effect_2, effect_5, echo_count, effects_all "
            "FROM v_echo_set ORDER BY name_cn"
        ).fetchall()
        return [EchoSet(*r) for r in rows]
    finally:
        if close:
            conn.close()


def list_echoes(set_name: str | None = None, cost: int | None = None,
                conn: sqlite3.Connection | None = None) -> list[Echo]:
    """
    列声骸。`set_name` 按套装中文名模糊匹配（一个声骸可能属于多个套装）。

    `cost` 来自 echo_intensity 的映射；配表里 140 个声骸缺 intensity，
    那部分由 `echo_fetcher --fix-meta` 从魔物 rank 补出来，来源记在
    `cost_source` 里 —— 标成 `rank` 的是推定值，抽样核对过但有误差可能。
    """
    close = conn is None
    conn = conn or connect(readonly=True)
    sql = ["""
        SELECT e.name_cn, e.code, e.category, e.intensity, e.cost,
               e.skill_desc, e.rarity_json, e.skill_params_json,
               e.cost_source,
               (SELECT GROUP_CONCAT(s.name_cn, ' / ')
                  FROM echo_set_member m JOIN echo_set s ON s.id = m.set_id
                 WHERE m.echo_id = e.id) AS sets
        FROM echo e
        WHERE e.dataset_id = (SELECT MAX(id) FROM dataset)
    """]
    args: list = []
    if set_name:
        sql.append("AND EXISTS (SELECT 1 FROM echo_set_member m2 "
                   "JOIN echo_set s2 ON s2.id = m2.set_id "
                   "WHERE m2.echo_id = e.id AND s2.name_cn LIKE ?)")
        args.append(f"%{set_name}%")
    if cost is not None:
        sql.append("AND e.cost = ?")
        args.append(cost)
    sql.append("ORDER BY e.cost DESC, e.name_cn")
    try:
        out = []
        for r in conn.execute(" ".join(sql), args):
            params = json.loads(r[7]) if r[7] else []
            out.append(Echo(
                name_cn=r[0], code=r[1], category=r[2], intensity=r[3],
                cost=r[4], sets=(r[9] or "").split(" / ") if r[9] else [],
                skill_desc=r[5],
                rarity=json.loads(r[6]) if r[6] else [],
                skill_params=params,
                cost_source=r[8],
                # 转置后行数 = 占位符数，档位数要看原始行；这里用第一列的宽度推断
                skill_param_rows=max((len(v) for v in params), default=0),
            ))
        return out
    finally:
        if close:
            conn.close()


# ---------------------------------------------------------------- 声骸词条

def list_main_stats(cost: int | None = None,
                    conn: sqlite3.Connection | None = None) -> list[MainStat]:
    """
    主词条池。cost 不给就返回全部（按 cost 降序、底值优先）。

    底值（is_fixed）和随机词条一起返回，因为算伤害时底值是必定要加的：
    带一个 4C 声骸 = 白值攻击 +150 + 随机主词条，两者都不能漏。
    """
    close = conn is None
    conn = conn or connect(readonly=True)
    sql = ("SELECT cost, stat, value, value_type, is_fixed FROM echo_main_stat")
    args: list = []
    if cost is not None:
        sql += " WHERE cost = ?"
        args.append(cost)
    sql += " ORDER BY cost DESC, is_fixed DESC, value DESC"
    try:
        return [MainStat(*r) for r in conn.execute(sql, args)]
    finally:
        if close:
            conn.close()


def sub_stat_tiers(conn: sqlite3.Connection | None = None) -> dict[str, list[float]]:
    """
    副词条池，返回 {属性名: [档1, 档2, ...]}，档位从低到高。

    注意档位数量不统一：多数 8 档，固定攻击/固定防御只有 4 档。
    所以不要按 len() 取"最高档"，用 [-1]。
    """
    close = conn is None
    conn = conn or connect(readonly=True)
    out: dict[str, list[float]] = {}
    try:
        for stat, tier, value in conn.execute(
                "SELECT stat, tier, value FROM echo_substat ORDER BY stat, tier"):
            out.setdefault(stat, []).append(value)
        return out
    finally:
        if close:
            conn.close()


def echo_cost_profile(conn: sqlite3.Connection | None = None) -> dict[str, int]:
    """声骸 cost 覆盖率，用来盯"补全"进度：'4C' / '3C' / '1C' / '未标注' -> 个数。"""
    close = conn is None
    conn = conn or connect(readonly=True)
    try:
        out = {}
        for cost, n in conn.execute(
                "SELECT cost, COUNT(*) FROM echo GROUP BY cost ORDER BY cost DESC"):
            out[f"{cost}C" if cost else "未标注"] = n
        return out
    finally:
        if close:
            conn.close()


# ---------------------------------------------------------------- 图标 / 动作时长

@dataclass(frozen=True)
class SkillIcon:
    character: str | None      # None = 全角色共用的通用图（_general/）
    category: str
    file_name: str
    rel_path: str


def list_skill_icons(character: str | None = None,
                     category: str | None = None,
                     conn: sqlite3.Connection | None = None) -> list[SkillIcon]:
    """
    图标索引。**运行时不要用它找图** —— hekili 的 AssetManager 直接扫目录，
    有变体匹配和跨目录降级。这张表是给"查缺"和打包自检用的。
    """
    close = conn is None
    conn = conn or connect(readonly=True)
    sql = ["""SELECT c.name_cn, i.category, i.file_name, i.rel_path
              FROM skill_icon i
              -- 必须 LEFT JOIN：通用图（_general/）的 character_id 是 NULL，
              -- INNER JOIN 会把它们全过滤掉，表现是"通用库一张图都没有"
              LEFT JOIN character c ON c.id = i.character_id
              WHERE i.dataset_id = (SELECT MAX(id) FROM dataset)"""]
    args: list = []
    if character:
        sql.append("AND c.name_cn = ?")
        args.append(character)
    if category:
        sql.append("AND i.category = ?")
        args.append(category)
    sql.append("ORDER BY c.name_cn, i.category, i.file_name")
    try:
        return [SkillIcon(*r) for r in conn.execute(" ".join(sql), args)]
    finally:
        if close:
            conn.close()



# ---------------------------------------------------------------- 剧本

@dataclass(frozen=True)
class Routine:
    name: str
    file_name: str | None
    team: dict
    aliases: dict
    initial_char: int
    step_count: int
    source: str | None
    updated_at: str | None
    raw: dict                     # 解析后的完整 JSON
    is_active: bool = True


@dataclass(frozen=True)
class RoutineHealth:
    """一条轴的健康状况。「过时」是**算出来的**，不存字段。"""
    name: str
    missing_chars: tuple[str, ...] = ()   # 队伍里引用了库里没有的角色
    empty_scripts: tuple[str, ...] = ()   # opener/loop 都没动作
    is_active: bool = True

    @property
    def ok(self) -> bool:
        return not self.missing_chars and not self.empty_scripts

    def reasons(self) -> list[str]:
        out = []
        if self.missing_chars:
            out.append("队伍里有库里没有的角色：" + "、".join(self.missing_chars))
        if self.empty_scripts:
            out.append("没有动作：" + "、".join(self.empty_scripts))
        return out


def check_routine(r: Routine, conn: sqlite3.Connection | None = None) -> RoutineHealth:
    """
    检查一条轴还能不能用。

    **实时算，不存字段**：角色补回库了、脚本修好了，状态要立刻变成正常。
    存成 `stale=1` 的话得等下一次导入才更新，而没人记得导入。

    检查两件事：
    - 队伍里的角色在库里还在不在（版本更新删角色 / 名字改了）
    - opener 和 loop 是不是**都**没动作（解析失败的典型表现）
    """
    close = conn is None
    conn = conn or connect(readonly=True)
    try:
        names = [v for v in (r.team or {}).values() if v]
        missing = tuple(n for n in names
                        if get_character_by_en(n, conn=conn) is None)
    finally:
        if close:
            conn.close()

    # 空脚本用 count_axes 判，不直接看 `*_script` 是否存在 ——
    # 手写轴只有 `original_*` 文本，直接看 list 会把健康的轴标成"过时"。
    opener, loop = count_axes(r.raw)
    empty = tuple(k for k, n in (("opener_script", opener), ("loop_script", loop))
                  if n == 0)
    return RoutineHealth(name=r.name, missing_chars=missing,
                         empty_scripts=empty, is_active=r.is_active)


def set_routine_active(name: str, active: bool,
                       conn: sqlite3.Connection | None = None) -> None:
    """启用/停用一条轴。停用不删 —— 用户可能只是暂时不用。"""
    close = conn is None
    conn = conn or connect()
    try:
        conn.execute("UPDATE routine SET is_active = ? WHERE name = ?",
                     (1 if active else 0, name))
        conn.commit()
    finally:
        if close:
            conn.close()


def _to_routine(row) -> Routine:
    keys = row.keys()
    return Routine(
        name=row["name"],
        file_name=row["file_name"],
        team=json.loads(row["team_json"]) if row["team_json"] else {},
        aliases=json.loads(row["aliases_json"]) if row["aliases_json"] else {},
        initial_char=row["initial_char"] or 1,
        step_count=row["step_count"] or 0,
        source=row["source"],
        updated_at=row["updated_at"],
        raw=json.loads(row["raw_json"]),
        is_active=bool(row["is_active"]) if "is_active" in keys else True,
    )


def list_routines(order: str = "updated_at", *, active_only: bool = False,
                  conn: sqlite3.Connection | None = None) -> list[Routine]:
    """
    剧本列表。

    `order` 可选 `updated_at`（默认，最近改的在前）/ `name` / `step_count`。
    `active_only=True` 只返回启用的（启动菜单用）；默认全给，
    选择窗要把停用的也列出来，只是排在后面。

    **停用的永远排在启用的后面**，不管 `order` 怎么指定 —— 停用是
    "我不想用它"，不该因为"最近改过"就冒到顶上。

    `raw_json` 坏掉的行会被跳过，而不是让整个列表崩 —— 一条脏数据
    不该让剧本选择窗打不开。
    """
    col = {"updated_at": "updated_at DESC", "name": "name",
           "step_count": "step_count DESC"}.get(order, "updated_at DESC")
    close = conn is None
    conn = conn or connect(readonly=True)
    where = "WHERE is_active = 1" if active_only else ""
    try:
        out = []
        for row in conn.execute(
                f"SELECT * FROM routine {where} ORDER BY is_active DESC, {col}"):
            try:
                out.append(_to_routine(row))
            except (json.JSONDecodeError, KeyError) as e:
                print(f"[dao] 剧本 {row['name']} 的 raw_json 坏了，跳过：{e}")
        return out
    finally:
        if close:
            conn.close()


def get_routine(name: str, conn: sqlite3.Connection | None = None) -> Routine | None:
    close = conn is None
    conn = conn or connect(readonly=True)
    try:
        row = conn.execute("SELECT * FROM routine WHERE name = ?", (name,)).fetchone()
        return _to_routine(row) if row else None
    except (json.JSONDecodeError, KeyError):
        return None
    finally:
        if close:
            conn.close()


def save_routine(name: str, raw: dict, *, file_name: str | None = None,
                 source: str = "local",
                 conn: sqlite3.Connection | None = None) -> None:
    """
    写入/更新一条剧本。供编辑器保存用。

    `raw` 是完整的剧本 dict（和 json 文件同构），这里只负责拆出索引字段。
    """
    close = conn is None
    conn = conn or connect()
    from datetime import datetime
    try:
        conn.execute(
            """INSERT INTO routine
                 (name, file_name, team_json, aliases_json, initial_char,
                  step_count, raw_json, source, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(name) DO UPDATE SET
                 file_name = excluded.file_name,
                 team_json = excluded.team_json,
                 aliases_json = excluded.aliases_json,
                 initial_char = excluded.initial_char,
                 step_count = excluded.step_count,
                 raw_json = excluded.raw_json,
                 updated_at = excluded.updated_at""",
            (name, file_name,
             json.dumps(raw.get("team_config") or {}, ensure_ascii=False),
             json.dumps(raw.get("team_aliases") or {}, ensure_ascii=False),
             int(raw.get("initial_char_index") or 1),
             count_steps(raw),
             json.dumps(raw, ensure_ascii=False), source,
             datetime.now().isoformat(timespec="seconds")))
        conn.commit()
    finally:
        if close:
            conn.close()


def upsert_skill_icon(char_en: str | None, category: str,
                      file_name: str, rel_path: str,
                      conn: sqlite3.Connection | None = None) -> bool:
    """
    素材工坊裁完图后，增量写一行 `skill_icon` 索引。返回是否写成功。

    **为什么要"先删再插"而不是 `ON CONFLICT`**：表上的约束是
    `UNIQUE(dataset_id, character_id, category, file_name)`，而通用图
    （`character_id IS NULL`）——SQLite 的 UNIQUE 里 **NULL 互不相等**，
    同样的 `(dataset, NULL, cat, file)` 插几次都不会冲突，会堆出重复行。
    所以两条路分开删。

    `char_en=None` 表示通用库（`_general/` 下的跳跃/闪避/声骸图）。
    """
    close = conn is None
    conn = conn or connect()
    try:
        row = conn.execute("SELECT MAX(id) FROM dataset").fetchone()
        dataset_id = row[0] if row and row[0] is not None else None
        if dataset_id is None:
            return False

        character_id = None
        if char_en:
            # 目录名可能是英文名（Aemeath）也可能是拼音代号（Xin），两种都试
            crow = conn.execute(
                """SELECT id FROM character
                   WHERE dataset_id = ? AND (name_en = ? OR LOWER(code) = LOWER(?))
                   ORDER BY id LIMIT 1""",
                (dataset_id, char_en, char_en)).fetchone()
            if crow is None:
                return False
            character_id = crow[0]

        if character_id is None:
            conn.execute(
                """DELETE FROM skill_icon
                   WHERE dataset_id = ? AND character_id IS NULL
                     AND category = ? AND file_name = ?""",
                (dataset_id, category, file_name))
        else:
            conn.execute(
                """DELETE FROM skill_icon
                   WHERE dataset_id = ? AND character_id = ?
                     AND category = ? AND file_name = ?""",
                (dataset_id, character_id, category, file_name))

        conn.execute(
            """INSERT INTO skill_icon
                 (dataset_id, character_id, category, file_name, rel_path)
               VALUES (?, ?, ?, ?, ?)""",
            (dataset_id, character_id, category, file_name, rel_path))
        conn.commit()
        return True
    finally:
        if close:
            conn.close()


def skill_icon(character: str, slot: str,
               conn: sqlite3.Connection | None = None) -> str:
    """
    某个角色某个技能槽的图标**相对路径**（`SkillIconAimisi/SP_IconAimisiY`）。

    这是"哪张图属于哪个技能"的唯一答案，来自解包原文
    `skill_trees[].skill.icon`，不是从目录名猜的。

    `character` 可以是中文名也可以是英文名/代号：`AssetManager` 手里是
    剧本里写的英文名（`Aemeath`），`editor.py` 手里是中文名（`爱弥斯`）。
    只认中文名的话，**运行时那条路径永远查不到**，会静默退回旧图库 ——
    而旧图库的文件名是当年猜后缀猜出来的，对不上号。

    同一槽位可能有多条（`passive` 就有 2~3 条），取 `node` 最小的那条 ——
    那是游戏技能面板里排在最上面的，也是 UI 上代表这个槽位的那张。

    查不到返回空串：空比猜一张强。猜出来的错图不会报错，
    只是打起来发现"这招的图标怎么是别的招"。
    """
    close = conn is None
    conn = conn or connect(readonly=True)
    try:
        row = conn.execute(
            """SELECT s.icon FROM skill s JOIN character c ON c.id = s.character_id
               WHERE (c.name_cn = ? OR c.name_en = ?) AND s.slot = ? AND s.icon != ''
                 AND c.dataset_id = (SELECT MAX(id) FROM dataset)
               ORDER BY CAST(s.node AS INTEGER), s.node LIMIT 1""",
            (character, character, slot)).fetchone()
        return (row["icon"] if row else "") or ""
    finally:
        if close:
            conn.close()


def sync_routines_from_dir(
        directory: str,
        conn: sqlite3.Connection | None = None) -> tuple[int, int, int]:
    """
    磁盘 → 库的**单向**同步。返回 `(新增, 更新, 删除)`。

    为什么需要
    ----------
    剧本有两个可能的地方：`hekili/configs/routines/*.json` 和 `routine` 表。
    双写必然漂移 —— 表现是"改了文件但列表还是旧的"或者"库里有、文件没了"，
    而且两种都不报错。

    所以定死一条规矩：**磁盘 JSON 是唯一事实源，库只是索引缓存**。
    想改轴/删轴/分享轴，只动文件；这个函数负责把库追平。

    为什么**不比较 mtime**
    ----------------------
    比 mtime 要在 `routine` 表加一列存文件时间戳，而那意味着又一次删库重建。
    现在的量级是几条轴、每个几百 KB，全量重读一遍是毫秒级 ——
    与其为省这点开销多一列和维护成本，不如每次都读。

    `is_active` 不会被覆盖：`save_routine` 的 `ON CONFLICT DO UPDATE`
    SET 列表里没有它，用户勾的"停用"能留住。

    孤儿只在 `source='local'` 里清 —— 从别处导入的轴（`source` 不是 local）
    没有对应文件是正常的，不能因为磁盘上没有就删掉。
    """
    root = Path(directory)
    files = sorted(root.glob("*.json")) if root.is_dir() else []

    close = conn is None
    conn = conn or connect()
    added = updated = removed = 0
    try:
        existing = {row["file_name"] for row in
                    conn.execute("SELECT file_name FROM routine WHERE source = 'local'")}
        for path in files:
            try:
                with open(path, encoding="utf-8") as f:
                    raw = json.load(f)
            except (OSError, json.JSONDecodeError) as e:
                print(f"[dao] 剧本 {path.name} 读不了，跳过：{e}")
                continue
            name = str(raw.get("name") or path.stem)
            # save_routine 自己 commit；传 conn 就不会另开连接
            save_routine(name, raw, file_name=path.name, source="local", conn=conn)
            if path.name in existing:
                updated += 1
            else:
                added += 1

        on_disk = {p.name for p in files}
        for file_name in existing - on_disk:
            conn.execute(
                "DELETE FROM routine WHERE source = 'local' AND file_name = ?",
                (file_name,))
            removed += 1
        conn.commit()
    finally:
        if close:
            conn.close()
    return added, updated, removed


def count_axes(raw: dict) -> tuple[int, int]:
    """
    两根轴各多少个动作：`(启动, 循环)`。

    **`*_script` 有就以它为准，`original_*` 只在它缺的时候顶上。**
    两者是"编译产物 vs 源文本"的关系，不是同一根轴的两半 ——
    相加会把同一根轴数两遍。真实例子：`爱琳莫轮椅轴.json` 里
    `opener_script` 49 项 + `original_opener` 一整行原文，相加得 92，
    实际是 90。

    `original_*` 是紧凑手写文本（`爱aaaa莫aaazr2...`），只能按空白切词，
    所以它是**近似值**；`*_script` 是解析后的动作数组，长度就是准确值。

    唯一实现，不要在各处重写：数字对不上时没人知道该信哪个。
    """
    def one(script_key: str, text_key: str) -> int:
        v = raw.get(script_key)
        if isinstance(v, list) and v:
            return len(v)
        v = raw.get(text_key)
        if isinstance(v, str):
            lines = [ln.split("//")[0].strip() for ln in v.splitlines()]
            return len([w for ln in lines for w in ln.split() if w])
        return 0

    return one("opener_script", "original_opener"), one("loop_script", "original_loop")


def count_steps(raw: dict) -> int:
    """两根轴的动作总数。存库时用它填 `routine.step_count`。"""
    opener, loop = count_axes(raw)
    return opener + loop


# ---------------------------------------------------------------- 体检

def inventory(conn: sqlite3.Connection | None = None) -> dict[str, int]:
    """各表行数。建完库想知道灌进去多少时看这个。"""
    close = conn is None
    conn = conn or connect(readonly=True)
    names = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite%' "
        "ORDER BY name")]
    try:
        return {n: conn.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0] for n in names}
    finally:
        if close:
            conn.close()
# ---------------------------------------------------------------- 攻略档

@dataclass(frozen=True)
class Playbook:
    """
    一条攻略档的索引。**正文不在库里** —— 它是给人读、给人改的 Markdown，
    路径指向 `data/combat/playbook/` 下的文件。

    `published_at` 是视频发布时间，不是抓取时间：取"最新理解"要按它排序。
    """
    title: str
    path: str
    bvid: str | None = None
    author: str | None = None
    published_at: str | None = None
    duration_s: int = 0
    character_key: str | None = None
    kind: str = "video"
    source_url: str | None = None
    char_count: int = 0
    text_kind: str | None = None          # caption / asr / manual
    asr_model: str | None = None
    fetched_at: str | None = None
    note: str | None = None


def upsert_playbook(title: str, path: str, *, bvid: str | None = None,
                    author: str | None = None, published_at: str | None = None,
                    duration_s: int = 0, character_key: str | None = None,
                    kind: str = "video", source_url: str | None = None,
                    char_count: int = 0, text_kind: str | None = None,
                    asr_model: str | None = None, note: str | None = None,
                    conn: sqlite3.Connection | None = None) -> None:
    """写入/更新一条攻略档索引。按 `bvid` 判重；没有 bvid 的手工稿每次都插新的。"""
    close = conn is None
    conn = conn or connect()
    from datetime import datetime
    try:
        now = datetime.now().isoformat(timespec="seconds")
        if bvid:
            conn.execute(
                """INSERT INTO playbook
                     (bvid, title, author, published_at, duration_s, character_key,
                      kind, source_url, path, char_count, text_kind, asr_model,
                      fetched_at, note)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(bvid) DO UPDATE SET
                     title=excluded.title, author=excluded.author,
                     published_at=excluded.published_at,
                     duration_s=excluded.duration_s,
                     character_key=excluded.character_key,
                     source_url=excluded.source_url, path=excluded.path,
                     char_count=excluded.char_count, text_kind=excluded.text_kind,
                     asr_model=excluded.asr_model, fetched_at=excluded.fetched_at,
                     note=excluded.note""",
                (bvid, title, author, published_at, duration_s, character_key,
                 kind, source_url, path, char_count, text_kind, asr_model, now, note))
        else:
            conn.execute(
                """INSERT INTO playbook
                     (title, author, published_at, duration_s, character_key, kind,
                      source_url, path, char_count, text_kind, asr_model,
                      fetched_at, note)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (title, author, published_at, duration_s, character_key, kind,
                 source_url, path, char_count, text_kind, asr_model, now, note))
        conn.commit()
    finally:
        if close:
            conn.close()


def _to_playbook(row) -> Playbook:
    return Playbook(
        title=row["title"] or "",
        path=row["path"],
        bvid=row["bvid"],
        author=row["author"],
        published_at=row["published_at"],
        duration_s=row["duration_s"] or 0,
        character_key=row["character_key"],
        kind=row["kind"] or "video",
        source_url=row["source_url"],
        char_count=row["char_count"] or 0,
        text_kind=row["text_kind"],
        asr_model=row["asr_model"],
        fetched_at=row["fetched_at"],
        note=row["note"],
    )


def list_playbooks(character: str | None = None, kind: str | None = None,
                   limit: int | None = None,
                   conn: sqlite3.Connection | None = None) -> list[Playbook]:
    """
    攻略档列表，**按视频发布时间倒序**（最新理解在最前）。

    没有 `published_at` 的手工稿排在最后：它们没有时间信息，
    混在按日期排的序列里会让"最新"失真。
    """
    where, args = [], []
    if character:
        where.append("character_key = ?")
        args.append(character)
    if kind:
        where.append("kind = ?")
        args.append(kind)
    sql = "SELECT * FROM playbook"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY published_at IS NULL, published_at DESC, id DESC"
    if limit:
        sql += f" LIMIT {int(limit)}"
    close = conn is None
    conn = conn or connect(readonly=True)
    try:
        return [_to_playbook(r) for r in conn.execute(sql, args)]
    finally:
        if close:
            conn.close()
# ---------------------------------------------------------------- 玩家账号数据（data/user.db）

#: 这些都读写 `data/user.db`，不是 combat.db。
#: 判据很简单：**这条数据只对"某一个人的号"成立**，就该去 user 库。

@dataclass(frozen=True)
class UserCharacter:
    character_key: str
    level: int = 0
    chain_level: int = 0
    weapon_key: str | None = None
    weapon_refine: int = 0
    weapon_level: int = 0


@dataclass(frozen=True)
class UserEcho:
    character_key: str
    slot: int
    name_cn: str | None = None
    echo_game_id: str | None = None
    cost: int = 0
    rarity: int = 0
    level: int = 0
    main_stat: str | None = None
    main_value: float = 0.0
    sub_stats: tuple[dict, ...] = ()
    set_name: str | None = None
    set_pieces: int = 0


def save_account(uid: str, nickname: str = "", role_id: str = "",
                 server_id: str = "", role_num: int = 0, game_level: str = "",
                 conn: sqlite3.Connection | None = None) -> None:
    """账号信息单行，重登覆盖。"""
    from .connection import connect_user
    from datetime import datetime
    close = conn is None
    conn = conn or connect_user()
    try:
        conn.execute(
            """INSERT INTO account
                 (uid, nickname, role_id, server_id, role_num, game_level, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(uid) DO UPDATE SET
                 nickname=excluded.nickname, role_id=excluded.role_id,
                 server_id=excluded.server_id, role_num=excluded.role_num,
                 game_level=excluded.game_level, updated_at=excluded.updated_at""",
            (uid, nickname, role_id, server_id, role_num, game_level,
             datetime.now().isoformat(timespec="seconds")))
        conn.commit()
    finally:
        if close:
            conn.close()


def get_account(conn: sqlite3.Connection | None = None) -> dict | None:
    from .connection import connect_user
    close = conn is None
    conn = conn or connect_user(readonly=True)
    try:
        row = conn.execute("SELECT * FROM account ORDER BY updated_at DESC LIMIT 1").fetchone()
        return dict(row) if row else None
    finally:
        if close:
            conn.close()


def upsert_user_character(character_key: str, *, level: int = 0,
                          chain_level: int = 0, weapon_key: str | None = None,
                          weapon_refine: int = 0, weapon_level: int = 0,
                          raw: str | None = None,
                          conn: sqlite3.Connection | None = None) -> None:
    from .connection import connect_user
    from datetime import datetime
    close = conn is None
    conn = conn or connect_user()
    try:
        conn.execute(
            """INSERT INTO user_character
                 (character_key, level, chain_level, weapon_key, weapon_refine,
                  weapon_level, raw_json, captured_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(character_key) DO UPDATE SET
                 level=excluded.level, chain_level=excluded.chain_level,
                 weapon_key=excluded.weapon_key, weapon_refine=excluded.weapon_refine,
                 weapon_level=excluded.weapon_level, raw_json=excluded.raw_json,
                 captured_at=excluded.captured_at""",
            (character_key, level, chain_level, weapon_key, weapon_refine,
             weapon_level, raw, datetime.now().isoformat(timespec="seconds")))
        conn.commit()
    finally:
        if close:
            conn.close()


def upsert_user_echo(character_key: str, slot: int, *, name_cn: str | None = None,
                     echo_game_id: str | None = None, cost: int = 0, rarity: int = 0,
                     level: int = 0, main_stat: str | None = None,
                     main_value: float = 0.0, sub_stats: list | None = None,
                     set_name: str | None = None, set_pieces: int = 0,
                     raw: str | None = None,
                     conn: sqlite3.Connection | None = None) -> None:
    from .connection import connect_user
    from datetime import datetime
    close = conn is None
    conn = conn or connect_user()
    try:
        conn.execute(
            """INSERT INTO user_echo
                 (character_key, slot, echo_game_id, name_cn, cost, rarity, level,
                  main_stat, main_value, sub_stats_json, set_name, set_pieces,
                  raw_json, captured_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(character_key, slot) DO UPDATE SET
                 echo_game_id=excluded.echo_game_id, name_cn=excluded.name_cn,
                 cost=excluded.cost, rarity=excluded.rarity, level=excluded.level,
                 main_stat=excluded.main_stat, main_value=excluded.main_value,
                 sub_stats_json=excluded.sub_stats_json, set_name=excluded.set_name,
                 set_pieces=excluded.set_pieces, raw_json=excluded.raw_json,
                 captured_at=excluded.captured_at""",
            (character_key, slot, echo_game_id, name_cn, cost, rarity, level,
             main_stat, main_value,
             json.dumps(sub_stats or [], ensure_ascii=False), set_name, set_pieces,
             raw, datetime.now().isoformat(timespec="seconds")))
        conn.commit()
    finally:
        if close:
            conn.close()


def list_user_characters(conn: sqlite3.Connection | None = None) -> list[UserCharacter]:
    from .connection import connect_user
    close = conn is None
    conn = conn or connect_user(readonly=True)
    try:
        return [UserCharacter(character_key=r["character_key"], level=r["level"] or 0,
                              chain_level=r["chain_level"] or 0,
                              weapon_key=r["weapon_key"],
                              weapon_refine=r["weapon_refine"] or 0,
                              weapon_level=r["weapon_level"] or 0)
                for r in conn.execute("SELECT * FROM user_character ORDER BY character_key")]
    finally:
        if close:
            conn.close()


def list_user_echoes(character_key: str,
                     conn: sqlite3.Connection | None = None) -> list[UserEcho]:
    from .connection import connect_user
    close = conn is None
    conn = conn or connect_user(readonly=True)
    try:
        return [UserEcho(character_key=r["character_key"], slot=r["slot"] or 0,
                         name_cn=r["name_cn"], echo_game_id=r["echo_game_id"],
                         cost=r["cost"] or 0, rarity=r["rarity"] or 0,
                         level=r["level"] or 0, main_stat=r["main_stat"],
                         main_value=r["main_value"] or 0.0,
                         sub_stats=tuple(json.loads(r["sub_stats_json"] or "[]")),
                         set_name=r["set_name"], set_pieces=r["set_pieces"] or 0)
                for r in conn.execute(
                    "SELECT * FROM user_echo WHERE character_key = ? ORDER BY slot",
                    (character_key,))]
    finally:
        if close:
            conn.close()


def user_data_counts(conn: sqlite3.Connection | None = None) -> dict:
    """概览：几个角色、几件声骸、最后一次同步。界面顶栏用。"""
    from .connection import connect_user
    close = conn is None
    conn = conn or connect_user(readonly=True)
    try:
        chars = conn.execute("SELECT COUNT(*) FROM user_character").fetchone()[0]
        echoes = conn.execute("SELECT COUNT(*) FROM user_echo").fetchone()[0]
        last = conn.execute(
            "SELECT MAX(captured_at) FROM user_character").fetchone()[0]
        return {"characters": chars, "echoes": echoes, "last_sync": last}
    finally:
        if close:
            conn.close()


def _parse_attr_num(text: str | None) -> float | None:
    if not text:
        return None
    try:
        return float(str(text).strip().rstrip("%"))
    except (TypeError, ValueError):
        return None


def load_user_profiles(conn: sqlite3.Connection | None = None) -> dict[str, dict]:
    """
    读取玩家账号库（`data/user.db`）中同步的角色真实面板、武器、共鸣链与声骸套装。

    返回 `{角色中文名: {level, chain, weapon, weapon_refine, energy_regen, er_pct,
    atk, hp, defense, crit_rate, crit_dmg, sets, main_echo}}`。
    若 `user.db` 不存在或尚未同步，安全返回空字典，绝不抛异常。
    """
    from .connection import connect_user, user_db_path
    close = conn is None
    if conn is None:
        if not user_db_path().exists():
            return {}
        try:
            conn = connect_user(readonly=True)
        except Exception:                        # noqa: BLE001
            return {}
    try:
        rows = conn.execute(
            "SELECT character_key, level, chain_level, weapon_key, weapon_refine, raw_json "
            "FROM user_character"
        ).fetchall()
    except Exception:                            # noqa: BLE001
        return {}
    finally:
        if close:
            conn.close()

    out: dict[str, dict] = {}
    for r in rows:
        name = r["character_key"]
        if not name:
            continue
        raw = {}
        try:
            raw = json.loads(r["raw_json"] or "{}")
        except (TypeError, ValueError):
            raw = {}
        attrs = {
            a.get("attributeName"): _parse_attr_num(a.get("attributeValue"))
            for a in (raw.get("roleAttributeList") or [])
            if isinstance(a, dict) and a.get("attributeName")
        }
        er_pct = attrs.get("共鸣效率")
        sets: dict[str, int] = {}
        main_echo = ""
        main_echo_id = ""
        main_echo_icon_url = ""
        main_echo_desc = ""
        main_echo_cd = 0
        equip_list = (raw.get("phantomData") or {}).get("equipPhantomList") or []
        for idx, ph in enumerate(equip_list):
            if not isinstance(ph, dict):
                continue
            if idx == 0 and isinstance(ph.get("phantomProp"), dict):
                prop = ph["phantomProp"]
                main_echo = prop.get("name") or ""
                main_echo_id = str(prop.get("phantomId") or prop.get("id") or "")
                main_echo_icon_url = prop.get("iconUrl") or ""
                main_echo_desc = (prop.get("skillDescription") or "").strip()
                m_cd = re.search(r"技能冷却[：:]\s*(\d+(?:\.\d+)?)\s*秒", main_echo_desc)
                if m_cd:
                    main_echo_cd = int(round(float(m_cd.group(1)) * 1000))
            fd = ph.get("fetterDetail")
            if isinstance(fd, dict) and fd.get("name"):
                nm = fd["name"]
                sets[nm] = sets.get(nm, 0) + 1

        profile = {
            "level": int(r["level"] or 0),
            "chain": int(r["chain_level"] or 0),
            "weapon": r["weapon_key"] or "",
            "weapon_refine": int(r["weapon_refine"] or 1),
            "er_pct": round(er_pct, 1) if er_pct is not None else 100.0,
            "energy_regen": round((er_pct or 100.0) / 100.0, 4),
            "atk": attrs.get("攻击"),
            "hp": attrs.get("生命"),
            "defense": attrs.get("防御"),
            "crit_rate": attrs.get("暴击"),
            "crit_dmg": attrs.get("暴击伤害"),
            "sets": sets,
            "main_echo": main_echo,
            "main_echo_id": main_echo_id,
            "main_echo_icon_url": main_echo_icon_url,
            "main_echo_desc": main_echo_desc,
            "main_echo_cd": main_echo_cd,
        }
        out[name] = profile
        # 库街区里漂泊者若带属性名（或统称「漂泊者」），做兼容索引
        if name == "漂泊者":
            attr_name = ((raw.get("role") or {}).get("attributeName") or "").strip()
            if attr_name:
                out.setdefault(f"漂泊者·{attr_name}", profile)
    return out


def load_hit_resources() -> dict[str, dict[tuple[str, str], tuple[float, float]]]:
    """全角色官方解包命中回能与命中协奏（转交 `storage.raw_hits` 统一出口）。"""
    from .raw_hits import load_hit_resources as _load
    return _load()


_FRAMES_CACHE: dict | None = None


def load_community_frames() -> dict[str, dict[str, dict]]:
    """
    读取社群 60fps 帧数表（`data/combat/frames_community.json`）。
    返回 `{角色中文名: {"slot|label": {"cast_ms", "anim_ms", "can_quickswap", "ability"}}}`。
    """
    global _FRAMES_CACHE
    if _FRAMES_CACHE is not None:
        return _FRAMES_CACHE
    from .connection import data_dir
    path = data_dir() / "combat" / "frames_community.json"
    if not path.is_file():
        _FRAMES_CACHE = {}
        return _FRAMES_CACHE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        _FRAMES_CACHE = raw.get("characters") or {}
    except (OSError, json.JSONDecodeError):
        _FRAMES_CACHE = {}
    return _FRAMES_CACHE
