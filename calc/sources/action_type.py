"""
动作的伤害归属：**以技能描述里的声明为准**，不看招式名。

一次伤害同时挂在三条轴上（见 docs/damage-formula.md）：**属性 / 类别 / 类型**。
本模块管后两条：
    - 类别：普攻 / 重击 / 共鸣技能 / 共鸣解放 / 变奏 / 延奏 / 声骸
    - 类型：效应（风蚀 / 虚湮 / 光噪 / 霜渐 / 聚爆…）和偏谐（震谐 / 集谐）

一个动作可以**同时**有类别和类型（震谐响应＝共鸣技能＋震谐），所以别指望
一个字段装下两件事 —— 以前就是这么错的。

为什么不能看名字
----------------
名字只说明"按了哪个键"。`共鸣技能·卡提希娅` 的描述写着「此次伤害视为**普攻伤害**」，
`普攻·明悟` 写着「视为**声骸技能伤害**」，`断命之铗`（在「俱寂」下）写着
「视为**共鸣解放伤害**」—— 按名字判，这三个全错，而且错得看不出来：
倍率对、段数对，只是吃错了增伤。

全库有 193 段文本带这种声明（`skill.desc` 里 `伤害为 X` / `伤害视为 X`）。

规则
----
技能描述按**空行分段**，每段第一行是招式名（`重击·寒簇·常世身`、`谐振场`…），
段内出现「(该|此|本|该)次伤害为/视为 X」就把 X 记在这个招式名下。
查的时候按**标签以招式名开头**匹配，多个候选取最长的那个。

已知的坑
--------
- 一段里出现多个声明（散华「重击·爆裂」同时写了重击和共鸣技能）→ 取第一个。
  宁可漏判也不要在一段里挑错的。
- 声明值可能是 calc 词表外的类型（`震谐伤害` / `骇破伤害` / `探索工具伤害`）——
  照实返回，上层查不到对应加成时应退回"无类型"，**不能当 0 算**。
- 描述里带 `{0}` 这类占位符，跟本模块无关，不处理。
"""

from __future__ import annotations

import re

#: 「该技能伤害为X」「此次伤害视为X」「本次伤害为X」「此伤害为X」
_DECL_RE = re.compile(
    r"(?:该技能|此次|本次|该次|此)?伤害(?:为|视为|算作|作为)\s*([\u4e00-\u9fa5]{2,6}?伤害)")

#: 剧本 type → 默认**类别**（没有声明时的兜底）
SLOT_TYPE = {
    "basic": "普攻", "skill": "共鸣技能", "ult": "共鸣解放",
    "intro": "变奏技能", "echo": "声骸技能",
}

#: 三类伤害里的第 2 类：**类别**（"这招是按哪个键打出来的"）。
CATEGORIES = ("普攻", "重击", "共鸣技能", "共鸣解放",
              "变奏技能", "延奏技能", "声骸技能")

#: 第 3 类：**类型**。两组，性质完全不同：
#:
#: - **效应**（风蚀/虚湮/光噪/霜渐/聚爆…）：敌人身上的持续状态，吃对应加成，照常算
#: - **偏谐**（震谐 / 集谐）：3.x 的「失谐体系」，走共鸣模态切换。
#:   这类伤害**不吃攻击/增伤/加深/双暴**，公式是
#:   `固定值(同处决) × 倍率 × 抗性 × 防御 × (1 + 谐度破坏增幅%)`，
#:   只吃【最终伤害提升】。所以它不能套 `per100` 那套"面板 × 倍率 × 乘区"——
#:   拿常规模型算会错得很离谱（既多算了面板，也多算了增伤）。
PIXIE_TYPES = ("震谐", "集谐")

#: 宣告里出现这些词说明它指的是**类型**而不是类别
_TYPE_WORDS = PIXIE_TYPES + ("效应",)


def parse(desc: str) -> list[tuple[str, str]]:
    """
    技能描述 -> [(招式名, 声明的伤害类型)]。

    招式名 = 段首那一行。段首可能是说明文字（「安可无力压制黑咩…」），
    那种段落照样返回，反正没有标签会以它开头，匹配不上就是没覆盖。
    """
    out: list[tuple[str, str]] = []
    for para in (desc or "").split("\n\n"):
        para = para.strip()
        if not para:
            continue
        found = _DECL_RE.search(para)
        if not found:
            continue
        heading = para.splitlines()[0].strip()
        dtype = found.group(1)
        # 「共鸣解放伤害」→「共鸣解放」：calc 的词表（含 per100 桶）用的是不带后缀的名字
        if dtype.endswith("伤害"):
            dtype = dtype[:-2]
        if heading:
            out.append((heading, dtype))
    return out


def declared_types(character: str) -> dict[str, str]:
    """
    {库内动作名: 声明的伤害类型}。两条路，按可信度排序：

    1. **段首匹配**：标签以段落标题开头（`重击·寒簇·常世身伤害` ← 段首「重击·寒簇·常世身」）。
       多段命中取最长的那条 —— 越具体越可信。
    2. **整条技能兜底**：这个技能下的标签一个都没被段首匹配上（卡提希娅的
       「第一段伤害」就没有招式名前缀），且整条技能只声明了**一种**类型 → 全给这条技能。
       只有一种声明才敢这么推；像爱弥斯「校准无垠」那样一段写共鸣解放、
       其余普攻还是普攻的，绝不能整条技能一起改。
    """
    from storage import dao

    by_skill = dao.damage_labels_by_skill(character)
    if not by_skill:
        return {}

    declared: list[tuple[str, str]] = []
    skill_types: dict[str, set[str]] = {}
    for sk in dao.list_skills(character):
        pairs = parse(sk.desc or "")
        declared.extend(pairs)
        if pairs:
            skill_types[sk.name or ""] = {t for _, t in pairs}

    out: dict[str, str] = {}
    for skill_name, labels in by_skill.items():
        matched = 0
        for label in labels:
            best: tuple[int, str] | None = None
            for heading, dtype in declared:
                if label.startswith(heading) and (best is None or len(heading) > best[0]):
                    best = (len(heading), dtype)
            if best:
                out[label] = best[1]
                matched += 1
        # 整条技能兜底：只在**一条都没匹配上**时才敢用。
        # 爱弥斯「校准无垠」里「重击·爱弥斯」匹配上了（共鸣解放），
        # 但它的普攻仍是普攻 —— 这时候整条覆盖就错了。
        types = skill_types.get(skill_name) or set()
        if matched == 0 and len(types) == 1:
            only = next(iter(types))
            for label in labels:
                out[label] = only
    return out


def category_of(label: str, slot: str | None,
                declared: dict[str, str] | None = None) -> str | None:
    """
    第 2 类：**类别**（普攻/重击/…）。声明里写的是类别就用它，否则按名字/槽位。

    例：爱弥斯「重击·二段蓄力」声明「共鸣解放」→ 类别是共鸣解放，不是重击。
    """
    hit = declared.get(label) if (declared and label) else None
    if hit in CATEGORIES:
        return hit
    if label and label.startswith("重击"):
        return "重击"
    if slot == "forte":
        return None          # 共鸣回路：calc 的类别词表里没有这一栏
    return SLOT_TYPE.get(slot or "")


def type_of(label: str, declared: dict[str, str] | None = None) -> str | None:
    """
    第 3 类：**类型**（效应 / 偏谐）。声明写的是类别就返回 None。

    它和类别**同时存在**：一次震谐响应既是「震谐」类型，也挂在某个槽位下。
    以前一个 `damage_type` 字段装不下两件事，于是只能二选一 —— 两边必错一边。
    """
    hit = declared.get(label) if (declared and label) else None
    if not hit or hit in CATEGORIES:
        return None
    return hit


def is_pixie(dtype: str | None) -> bool:
    """偏谐类（震谐/集谐）不吃常规乘区，不能套 per100。"""
    return bool(dtype) and dtype in PIXIE_TYPES
