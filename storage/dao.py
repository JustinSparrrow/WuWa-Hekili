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
from typing import Iterable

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


# ---------------------------------------------------------------- 声骸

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
