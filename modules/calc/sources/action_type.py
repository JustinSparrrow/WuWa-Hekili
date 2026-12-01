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

#: 「…，同时视为【光噪效应】伤害」。**双类型**：主类型之外再挂一个。
#:
#: 只认【】里带「效应」的，别把「同时视为施放声骸技能」也算进来 ——
#: 那句讲的是"当作放了一次声骸技能"（触发类机制），不是伤害归属。
_SIMUL_RE = re.compile(r"同时视为\s*[【\[]([\u4e00-\u9fa5]{2,6}?)[】\]]\s*伤害")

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
#: - **偏谐**（震谐 / 集谐 / 骇破）：3.x 的「失谐体系」，走共鸣模态切换。
#:   这类伤害**不吃攻击/增伤/加深/双暴**，公式是
#:   `固定值(同处决) × 倍率 × 抗性 × 防御 × (1 + 谐度破坏增幅%)`，
#:   只吃【最终伤害提升】。所以它不能套 `per100` 那套"面板 × 倍率 × 乘区"——
#:   拿常规模型算会错得很离谱（既多算了面板，也多算了增伤）。
PIXIE_TYPES = ("震谐", "集谐", "骇破")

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
        heading = para.splitlines()[0].strip()
        if not heading:
            continue
        found = _DECL_RE.search(para)
        if found:
            out.append((heading, _trim(found.group(1))))
        # 「同时视为」是**追加**类型，不是替换 —— 赞妮的破袭反击既是重击，
        # 也算光噪效应，两边的加成都该吃。
        for m in _SIMUL_RE.finditer(para):
            out.append((heading, _trim(m.group(1))))
    return out


def _trim(dtype: str) -> str:
    """「共鸣解放伤害」→「共鸣解放」：calc 的词表（含 per100 桶）用不带后缀的名字。"""
    return dtype[:-2] if dtype.endswith("伤害") else dtype


#: 判断"这段描述讲的是哪一招"时要忽略的词。它们太泛，一出现就全段命中。
_GENERIC_CORE = {"普攻", "重击", "空中", "闪避", "共鸣技能", "共鸣解放",
                 "变奏", "延奏", "声骸", "回路", "常态"}


def _full_move_name(label: str) -> str:
    """
    去掉「伤害」和「第N段」后的完整招式名（如 `重斩·破晓伤害` → `重斩·破晓`）。

    不用于以通用类别词（普攻/重击/空中/闪避…）开头的招式：这类词常作为前置条件
    出现在其它招式的段落里（如「施放普攻·爱弥斯后可接重击」），误匹配会把普攻改错。
    """
    s = label[:-2] if label.endswith("伤害") else label
    s = re.sub(r"第[一二三四五六七八九十\d]+段", "", s).strip("·・ ")
    if len(s) < 3 or s in _GENERIC_CORE:
        return ""
    if any(s.startswith(prefix) for prefix in _GENERIC_CORE):
        return ""
    return s


def _core_of(label: str) -> str:
    """
    动作名的"核心词"：`重击·寒簇·常世身第2段伤害` → `常世身`。

    用来在没有段首标题时，判断这段描述讲的是不是这一招
    （`施放集中压制造成衍射伤害…` 里就有「集中压制」）。
    """
    s = label[:-2] if label.endswith("伤害") else label
    s = re.sub(r"第[一二三四五六七八九十\d]+段", "", s)
    parts = [p for p in re.split(r"[·・]", s) if p]
    core = parts[-1] if parts else s
    return core if len(core) >= 3 and core not in _GENERIC_CORE else ""


def _paragraphs(desc: str) -> list[tuple[str, str, tuple[str, ...]]]:
    """[(段首, 段落正文, 该段声明的类型)]。一段可以声明多个（同时视为）。"""
    out = []
    for para in (desc or "").split("\n\n"):
        para = para.strip()
        if not para:
            continue
        heading = para.splitlines()[0].strip()
        types: list[str] = []
        found = _DECL_RE.search(para)
        if found:
            types.append(_trim(found.group(1)))
        for m in _SIMUL_RE.finditer(para):
            one = _trim(m.group(1))
            if one not in types:
                types.append(one)
        if heading and types:
            out.append((heading, para, tuple(types)))
    return out


def declared_types(character: str) -> dict[str, tuple[str, ...]]:
    """
    {库内动作名: 声明的伤害类型}。两条路，按可信度排序：

    1. **段首匹配**：标签以段落标题开头（`重击·寒簇·常世身伤害` ← 段首「重击·寒簇·常世身」）。
       多段命中取最长的那条 —— 越具体越可信。
    2. **整条技能兜底**：这个技能下的标签一个都没被段首匹配上（卡提希娅的
       「第一段伤害」就没有招式名前缀），且整条技能只声明了**一种**类型 → 全给这条技能。
       只有一种声明才敢这么推；像爱弥斯「校准无垠」那样一段写共鸣解放、
       其余普攻还是普攻的，绝不能整条技能一起改。
    """
    from modules.storage import dao

    by_skill = dao.damage_labels_by_skill(character)
    if not by_skill:
        return {}

    paras: dict[str, list[tuple[str, str, tuple[str, ...]]]] = {}
    skill_types: dict[str, set[str]] = {}
    for sk in dao.list_skills(character):
        items = _paragraphs(sk.desc or "")
        if items:
            paras[sk.name or ""] = items
            skill_types[sk.name or ""] = {x for _, _, ts in items for x in ts}

    out: dict[str, tuple[str, ...]] = {}
    for skill_name, labels in by_skill.items():
        matched = 0
        for label in labels:
            # 三路匹配，**段首 > 完整招式名 > 唯一核心词**：
            #   ① 标签以段首开头（`重击·寒簇·常世身伤害` ← 「重击·寒簇·常世身」）
            #   ② 完整招式名（如 `重斩·破晓`）在段落正文中唯一命中，避免 2 字尾词被 _core_of 丢弃
            #   ③ 否则看核心词有没有在段落正文里唯一出现（排除「替换为<核心词>」的转跳句）
            best_score, best_types = -1, []
            full_name = _full_move_name(label)
            if full_name == character or any(full_name == c for c in CATEGORIES):
                full_name = ""
            elif full_name:
                fn_hits = [1 for _, para, _ts in paras.get(skill_name, [])
                           if full_name in para]
                if len(fn_hits) != 1:
                    full_name = ""

            core = _core_of(label)
            # 核心词只在**这条技能里只出现一次**时才敢用。
            # 「普攻·爱弥斯第一段」的核心词是「爱弥斯」—— 它既是角色名，
            # 又是这段描述里唯一出现的词，用它匹配会让普攻吃上「重击·爱弥斯」的
            # 共鸣解放声明。所以角色名一律不作核心词。
            if core == character:
                core = ""
            elif core:
                hits = [1 for _, para, _ts in paras.get(skill_name, [])
                        if core in para and f"替换为共鸣技能·{core}" not in para
                        and f"替换为{core}" not in para]
                if len(hits) != 1:
                    core = ""
            for heading, para, types in paras.get(skill_name, []):
                if label.startswith(heading):
                    score = 10000 + len(heading)
                elif full_name and full_name in para:
                    score = 5000 + len(full_name)
                elif core and core in para and f"替换为共鸣技能·{core}" not in para and f"替换为{core}" not in para:
                    score = len(core)
                else:
                    continue
                if score > best_score:
                    best_score, best_types = score, list(types)
                elif score == best_score:
                    for x in types:
                        if x not in best_types:
                            best_types.append(x)
            if best_types:
                out[label] = tuple(best_types)
                matched += 1
        # 整条技能兜底：只在**一条都没匹配上**、且只声明了一个**类别**时才用。
        #
        # 只看类别，不看类型：「普攻 + 风蚀效应」这种双声明里，类别只有一个（普攻），
        # 兜底该照常生效 —— 卡提希娅的「第一段伤害」就是靠这条拿到普攻的。
        # 效应/偏谐本身不参与兜底：「这个技能提到过光噪」不代表每一招都是光噪。
        cats = {x for x in (skill_types.get(skill_name) or set()) if x in CATEGORIES}
        if len(cats) == 1:
            only = next(iter(cats))
            for label in labels:
                if label in out:
                    continue
                # 标签自己就带类别名的（`普攻·爱弥斯第一段`）不能套兜底 ——
                # 那正是爱弥斯「重击声明共鸣解放」那类情况，套了就把普攻改错。
                if any(label.startswith(c) for c in CATEGORIES if c != only):
                    continue
                out[label] = (only,)
    return out


def _as_tuple(hit) -> tuple[str, ...]:
    """容许调用方传单个字符串（老代码/手工写死的小表），不要按字符拆开。"""
    if not hit:
        return ()
    return (hit,) if isinstance(hit, str) else tuple(hit)


def category_of(label: str, slot: str | None,
                declared: dict[str, tuple[str, ...]] | None = None) -> str | None:
    """
    第 2 类：**类别**（普攻/重击/…）。声明里写的是类别就用它，否则按名字/槽位。

    例：爱弥斯「重击·二段蓄力」声明「共鸣解放」→ 类别是共鸣解放，不是重击。
    """
    hit = _as_tuple(declared.get(label) if (declared and label) else None)
    for one in hit:
        if one in CATEGORIES:
            return one
    if label and label.startswith("重击"):
        return "重击"
    if slot == "forte":
        return None          # 共鸣回路：calc 的类别词表里没有这一栏
    return SLOT_TYPE.get(slot or "")


def types_of(label: str, declared: dict[str, tuple[str, ...]] | None = None
             ) -> tuple[str, ...]:
    """
    第 3 类：**类型**（效应 / 偏谐），可以有多个（「同时视为」）。

    它和类别**同时存在**：一次震谐响应既是「震谐」类型，也挂在某个槽位下。
    以前一个 `damage_type` 字段装不下两件事，于是只能二选一 —— 两边必错一边。
    """
    hit = _as_tuple(declared.get(label) if (declared and label) else None)
    return tuple(one for one in hit if one not in CATEGORIES)


def type_of(label: str, declared: dict[str, tuple[str, ...]] | None = None
            ) -> str | None:
    """主类型（第一个非类别声明）。多个类型用 `types_of`。"""
    types = types_of(label, declared)
    return types[0] if types else None


def is_pixie(dtype: str | None) -> bool:
    """偏谐类（震谐/集谐）不吃常规乘区，不能套 per100。"""
    return bool(dtype) and dtype in PIXIE_TYPES
