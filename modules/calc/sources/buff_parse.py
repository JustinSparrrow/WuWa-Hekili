"""
从武器/套装/共鸣链/技能文本解析结构化 `Buff` 列表。

支持两种形态：
- 模板 + 参数表（`parse_template`）：如 `攻击提升{0}` + 五档精炼参数表
- 内联百分比文本（`inline_buffs`）：如 `普攻伤害加深38%，持续14秒`

核心规则：全角归一 → 按句/分句解析 → 关键词长词优先 → 按句回填持续/CD/层数 → 作用域与去重。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from modules.storage import dao

CLAUSE_SEP = "，。；：\n、"

# wiki 的文本里全角和半角混用，同一个「20%」能写成 `20％`。
# 「今汐的衍射属性伤害加成提升20％」——全角百分号，正则 `(\d+)%` 匹配不到，
# 这条会**静默消失**（不是报错，是少一条 buff）。所以入口先归一化。
_FULLWIDTH = str.maketrans({
    "％": "%", "＋": "+", "－": "-", "＊": "*", "／": "/",
    "０": "0", "１": "1", "２": "2", "３": "3", "４": "4",
    "５": "5", "６": "6", "７": "7", "８": "8", "９": "9", "．": ".",
})


def normalize_text(text: str | None) -> str:
    """全角转半角。只转数值相关的字符，不碰中文标点（切句逻辑依赖它们）。"""
    return (text or "").translate(_FULLWIDTH)

# 真乘区：会进伤害计算
#: 全局乘区：吃全队所有伤害，不挂伤害类型限制（注意：dmgTakenInc / specialFinal1 可带技能/效应限定，不剥离）
GLOBAL_ZONES = frozenset({"finalDmg", "tuneBreakBoost",
                          "tuneStrainLayer", "unisonBoonLayer"})

MULTIPLIER_ZONES = frozenset({
    "atkPct", "hpPct", "defPct", "critRate", "critDmg", "energyRegen",
    "bonusDmg", "deepenDmg", "defDown", "defPen", "resDown", "healBonus",
    "dmgTakenInc", "finalDmg", "specialFinal1",
    "tuneBreakBoost", "tuneStrainLayer", "unisonBoonLayer",
    # 倍率提升不是「乘区」，但它直接改伤害、必须被解析出来 ——
    # 所以算 multiplier（会出现在 gains 里），但不进 effects.DAMAGE_ZONES
    # （不能按 1+sum 相加，那是给增伤用的算法）。
    "multBoost",
    # `resPen`（抗性穿透）和 `extraRatio`（额外倍率）原来不在这张表里，
    # 于是 `.is_multiplier` 恒为 False —— ChainEffect.gains / Outro.gains /
    # Passive.gains / summary() / support / team 全都会**静默丢掉**这两类条目，
    # 界面上显示成"—"，看起来像"这角色没这个加成"。
    "resPen", "extraRatio",
})
# 不是乘区，但写轴时有用：持续时间、层数、触发间隔、回复量、上限
META_ZONES = frozenset({"duration", "stacks", "interval", "restore", "cap", "heal"})

DAMAGE_TYPES = ("普攻", "重击", "共鸣技能", "共鸣解放",
                "声骸技能", "变奏技能", "延奏技能")
ELEMENTS = ("冷凝", "热熔", "导电", "气动", "衍射", "湮灭", "全属性")

# 异常效应：「光噪效应」「风蚀效应」「聚爆效应」「霜渐效应」…
# 这是**独立的伤害类型**，不是全伤害。漏了它会落到「无条件加成」上：
#   「目标受到【风蚀效应】的伤害加深100%」→ 误判成全伤害 +100%，差一个数量级。
# 效应名本身就是中文，不能写死清单（每个版本都在加），用模式抓。
EFFECT_RE = re.compile(r"【?([\u4e00-\u9fa5]{2}效应)】?")

# 「XX伤害加深」里的 XX 不限于技能名 —— 这个池子每个版本都在变大：
#   协同攻击伤害加深100%      釉瑚
#   协同攻击造成的伤害提升80%  高天共奏之曲
#   聚爆效应伤害加深60%       达妮娅
#   普攻伤害加深38%           散华
# 所以白名单之后还要一条兜底：直接抓 `伤害加深` 前面的修饰词。
_DMG_LIMIT_RE = re.compile(r"(?:的)?([\u4e00-\u9fa5·]{2,8})(?:造成的|的)?伤害(?:倍率)?(?:加深|加成|提升|增加)")

# 点名某招式的暴击/暴伤（如「重击·机兵暴击伤害提升300%」「预求我身·归刃暴击伤害提升500%」）
_CRIT_MOVE_RE = re.compile(r"([\u4e00-\u9fa5]+·[\u4e00-\u9fa5]+)(?:的)?暴击(?:伤害)?(?:提升|增加)")

# 这些修饰词表示「不限类型」，抓到了也不能当条件
_ANY_TYPE = frozenset({"全", "任何", "所有", "额外", "最终", "造成"})


# 面板属性：所有伤害都吃，不存在"限普攻的暴击率"这种写法。
# 不为它们取 damage_type，否则「暴击伤害提升」会被拼成 `critDmg<暴击伤害>`
# 这种自己限定自己的怪标签。
PANEL_ZONES = frozenset({
    "atkPct", "atkFlat", "hpPct", "hpFlat", "defPct", "defFlat",
    "critRate", "critDmg", "energyRegen", "healBonus",
})


def _skill_type_before_damage(clause: str) -> str | None:
    """
    小句里哪个技能类型在修饰「伤害」—— 取**离「伤害」最近**的那个。

    为什么不能用 `类型.{0,2}?伤害`：中间常插限定语，两个真实案例：

        重击·机兵造成的伤害加深200%        ← 「重击」到「伤害」隔 6 个字
        共鸣解放星辉破界而来·终结伤害加深25%  ← 隔 10 个字

    旧写法两跳都落空，然后掉进兜底正则，于是第一条被判成**无类型**
    （等于给所有伤害加 200%，爱弥斯的账凭空 ×3），第二条被截成
    「界而来·终结伤害」这种不存在的类型（等于永远不生效）。

    「最近」而不是「最先」：修饰语在中心词前面，越靠后越贴近中心词。
    允许的间隔要有上限且不含句读，否则会跨小句抓错。
    """
    best: tuple[int, str] | None = None
    for word in DAMAGE_TYPES:
        for m in re.finditer(re.escape(word), clause):
            tail = clause[m.end():]
            if re.match(r"[^，。；、！？\s]{0,12}?伤害", tail):
                if best is None or m.end() > best[0]:
                    best = (m.end(), word)
    return best[1] if best else None


#: 「此次伤害为 X 伤害」——只用来给「额外一击」定位归属
_DECL_TYPE_RE = re.compile(
    r"(?:此次|该次|本次|该|此)?伤害(?:为|视为|算作|作为)\s*([\u4e00-\u9fa5]{2,6}?伤害)")


#: 「额外一击」的触发次数。参考实现的 extraRatio 值是**总量**：
#: 卡卡罗 2 个猎杀影 × 100% = 200、吟霖最多 4 次 × 419.59% = 1678.36、
#: 布兰特 2 次爆炸 × 440% = 880、相里要 6 个模体 × 8% = 48。
#:
#: 只认「最多 N 次」和「N 个<名词>」这两种写法 —— "4 发共鸣解放加强音"（莫特斐）
#: 在参考实现里**不乘**，放宽会把 63.62 变成 254。
_EXTRA_TIMES_RE = re.compile(r"最多[^，。；]{0,6}?(\d+)\s*次")
_EXTRA_PIECES_RE = re.compile(r"(\d+)\s*个[\u4e00-\u9fa5]{1,6}")


#: 「由 255% 提升至 480%」：参考实现存 **基础值 + 补差**（255 和 225），
#: 不是"255 和 480"。补差是 upgraded 变体，默认不生效。
_RANGE_RE = re.compile(r"(?:由|从)\s*(\d+(?:\.\d+)?)\s*%[^。；]{0,12}?(?:提升至|变为|提高到)\s*(\d+(?:\.\d+)?)\s*%")


def _extra_count(sentence: str) -> int:
    m = _EXTRA_TIMES_RE.search(sentence)
    if m:
        return max(1, int(m.group(1)))
    m = _EXTRA_PIECES_RE.search(sentence)
    if m:
        return max(1, int(m.group(1)))
    return 1


def _damage_type_of(clause: str) -> str | None:
    """
    伤害类型。四层判定，从确定到兜底：

    1. **异常效应** —— 「XX效应」一定是独立类型，优先级最高
    2. **技能白名单** —— 普攻/重击/共鸣技能… 这些是最常见的
    3. **元素** —— 「冷凝伤害」是元素限定，不算伤害类型（element 那边管）
    4. **通用修饰词** —— 白名单外的（协同攻击），直接取 `伤害加深` 前面那截

    第 4 层是这次补的。之前只靠白名单，釉瑚的「协同攻击伤害加深100%」
    落到无条件加成上，直接虚高一个数量级 —— 而且看起来完全正常，最难发现。
    """
    # 「全属性伤害」「全伤害」= 不限定，不能当某个具体类型。
    # 今汐 4 阶「附近队伍中所有角色全属性伤害加成提升20%」，
    # 通用正则会把「所有角色全属性」截出来当类型（截成「有角色全属性伤害」）。
    if "全属性" in clause or "所有属性" in clause or "全伤害" in clause:
        return None

    for m in EFFECT_RE.finditer(clause):
        # 只有「XX效应」**紧跟着"伤害"**才是伤害类型。
        # 「对拥有【异常效应】的目标造成的气动伤害加深」里，异常效应是
        # **敌人的状态条件**（只对带该状态的敌人生效），不是伤害归属 ——
        # 不区分的话会拼出 `[气动]<异常效应伤害>` 这种双重限定，而且错得很隐蔽。
        tail = clause[m.end():m.end() + 6].lstrip("】")
        if tail.startswith("伤害") or tail.startswith("的伤害"):
            return m.group(1) + "伤害"

    # 技能类型在元素前直接修饰「造成的<元素>伤害」时保留技能类型（如莉莉 C6：
    # 「变奏技能·永绽造成的衍射伤害提升700%」），但不把主语中的技能词
    # （如吟霖「激活延奏技能的角色）导电伤害加深20%」）误判成技能类型。
    hit = _skill_type_before_damage(clause)
    elem_dmg_m = re.search(r"(?:" + "|".join(e for e in ELEMENTS if e != "全属性") + r")伤害", clause)
    if elem_dmg_m:
        if hit:
            # 确认 hit 在元素伤害前，且中间不含主语隔离词
            idx = clause.rfind(hit, 0, elem_dmg_m.start())
            if idx >= 0:
                between = clause[idx + len(hit):elem_dmg_m.start()]
                if not any(w in between for w in ("角色", "目标", "队员", "）", ")")):
                    return hit + "伤害"
        return None

    if hit:
        return hit + "伤害"

    if any(e in clause for e in ELEMENTS if e != "全属性"):
        return None          # 元素限定，交给 element 字段

    # 「全伤害」是无限定的写法，先拦掉 —— 否则下面的兜底会抓到
    # 「队伍中的角色全」这种把主语带上的垃圾（`全` 在 `_ANY_TYPE` 里也兜不住前面那截）
    if "全伤害" in clause:
        return None

    m = _DMG_LIMIT_RE.search(clause)
    if m:
        # 兜底正则会把主语一起吞进来：「下一位登场角色的协同攻击」→「色的协同攻击」。
        # 中文里修饰词一定在最后一个「的」之后。
        raw = m.group(1).split("的")[-1]
        for subj in ("角色", "目标", "者", "队员"):
            if raw.startswith(subj):
                raw = raw[len(subj):]
        # 代词不是类型：「受到**该**伤害」「**此**伤害」—— 赞妮的延奏曾被截成
        # 「受到该伤害」这种没有意义的限定词，看着像正常数据
        if any(w in raw for w in ("该", "此", "这", "上述", "其", "队伍", "所有角色", "附近", "目标", "受到", "处于")):
            return None
        return None if (not raw or raw in _ANY_TYPE) else raw + "伤害"
    return None


def _element_of(clause: str) -> str | None:
    e = next((e for e in ELEMENTS if e in clause), None)
    return None if e == "全属性" else e


@dataclass(frozen=True)
class Buff:
    """
    一条从文本解析出来的效果。

    `value` 可以是 None —— 延奏/固有技能在解包源里**没有参数表**
    （`params: []`，不是我们抓漏），只有模板。这时结构照样能判出来
    （哪个乘区、限定什么伤害类型、给谁），只有数字要人补。
    把"结构"和"数值"分开，是为了让缺口一眼可见，而不是整条丢掉。
    """
    zone: str
    value: float | None
    clause: str
    damage_type: str | None = None
    element: str | None = None
    scope: str = "self"
    # `提升至 X%` 是**覆盖**不是叠加。达妮娅「全伤害加深15%…提升至40%」
    # 要是记成两条就是 55%，实际最多 40%。
    variant: str = "base"        # base / upgraded
    # 只对**单次攻击**生效的加成（「使该次攻击的暴击率提升80%」）。
    # 当成常驻会高估好几倍 —— 穗穗那条是「每25秒最多触发1次」，
    # 实际覆盖率不到 5%，按 100% 算等于凭空多 240% 增伤。
    conditional: bool = False

    # ---------------------------------------------------------------- 时效
    # 这三项**必须挂在效果上**，不能是独立 Buff。
    # 「攻击提升28%，持续15秒，每15秒可触发1次」里，15 秒修饰的是那 28% 攻击，
    # 存成一条孤立的 `duration=15` 就再也找不到它属于谁了。
    duration: float | None = None    # 效果持续多少秒
    cooldown: float | None = None    # 多久能再触发一次
    stacks: int = 1                  # 最多叠几层

    @property
    def uptime(self) -> float:
        """
        覆盖率 0~1。乘进最终收益时用这个，不是直接用 value。

        - 没有 duration：常驻（光环类、面板类）→ 1.0
        - 有 duration 没 cooldown：触发后一直保持 → 1.0
        - 有 duration 有 cooldown：`持续 / CD`，钳在 1.0（不能超过 100%）

        **注意这只是单次触发的时间账**，不含"技能能不能按时放"。
        真实覆盖率还依赖循环轴，属于组队计算那一层的事。
        """
        if not self.duration:
            return 1.0
        if not self.cooldown or self.cooldown <= 0:
            return 1.0
        return min(1.0, self.duration / self.cooldown)

    def timing_text(self) -> str:
        """「持续15秒 / CD15秒 / 2层 / 覆盖100%」这样的短描述。"""
        parts = []
        if self.duration:
            parts.append(f"持续{self.duration:g}秒")
        if self.cooldown:
            parts.append(f"CD{self.cooldown:g}秒")
        if self.stacks > 1:
            parts.append(f"{self.stacks}层")
        if self.duration and self.cooldown:
            parts.append(f"覆盖{self.uptime * 100:.0f}%")
        return " / ".join(parts)

    @property
    def is_multiplier(self) -> bool:
        return self.zone in MULTIPLIER_ZONES

    @property
    def pending(self) -> bool:
        """结构认出来了但数值缺失 —— 需要补录。"""
        return self.value is None

    def label(self) -> str:
        s = self.zone
        if self.element:
            s += f"[{self.element}]"
        if self.damage_type:
            s += f"<{self.damage_type}>"
        if self.scope != "self":
            s += f"@{SCOPE_CN.get(self.scope, self.scope)}"
        return s


# 作用域判定：从文本判断这条 buff 给谁。这是需求「角色能给队友什么」的核心。
SCOPE_CN = {
    "self": "自身",
    "team": "全队",
    "next": "下一位",
    "team_except_self": "队友（除自己）",
}


def detect_scope(text: str) -> str:
    """
    从整段描述判断作用域。

    `self_except`（自己除外）这个语义很关键：延奏技能的增益**不给施放者自己**，
    是给下一个上场的人。之前库里只有 `chain.desc` 自然语言，判不出来。
    """
    has_next = (
        "下一位" in text
        or "下一个登场" in text
        or "入场角色" in text
        or ("下一个" in text and "登场" in text)
    )
    has_team = "队伍中" in text or "附近队伍" in text or "全队" in text
    if has_next:
        return "next"
    if has_team and ("除" in text or "以外" in text):
        return "team_except_self"
    if has_team:
        return "team"
    return "self"



def clause_span(text: str, pos: int) -> tuple[int, int]:
    """分句的 [起, 止)。局部上下文必须限制在这个区间内，不能跨标点。"""
    left = max([text.rfind(c, 0, pos) for c in CLAUSE_SEP] + [-1])
    rights = [i for i in (text.find(c, pos) for c in CLAUSE_SEP) if i >= 0]
    return left + 1, (min(rights) if rights else len(text))


def _zone_of(text: str) -> str | None:
    """
    一段文字 → 乘区。判定顺序即优先级：具体在前、泛用在后。

    「每」排最前是因为它几乎只出现在频率语境（每X秒/每层/触发X次），
    而同句里常同时出现「回复」「生命」这些更强的词 ——
    「每{0}秒回复白芷{1}生命上限」里 {0} 是间隔，不能让「回复」抢走。
    """
    # 「每」不能单独判 interval —— 「**每层**【锐意之势】使…伤害倍率提升120%」
    # 里的「每」是叠层修饰，主效果是倍率提升。必须跟着「秒/次」才算频率：
    #   每15秒可触发1次  ✓ interval
    #   每{4}秒可生效1次 ✓ interval（模板形态，局部上下文里占位符被切掉了，
    #                      只剩「每秒」，所以要允许数字缺省）
    #   每层…提升120%    ✗ 不是频率
    if re.search(r"每\s*(?:\d+(?:\.\d+)?\s*)?(?:秒|次)", text) \
            or re.search(r"触发\s*\d*\s*次", text):
        return "interval"
    # 血量阈值条件句不是属性加成：「生命低于60%时」「生命大于{0}时」
    if re.search(r"生命(?:值)?(?:低于|高于|大于|小于|不少于|不超过|不低于)\s*(?:\{\d+\}|\d+(?:\.\d+)?%?)", text):
        return None
    # 「暴击伤害固定为275%」是覆盖上限/固定值，不是叠加暴伤
    if "固定为" in text:
        return None
    # 「有 10% 概率免疫伤害」——概率不是加成，更不是一段伤害。
    # 链上下文放开「造成 X% 伤害」之后，这句会被误判成额外倍率。
    if "概率" in text or "几率" in text:
        return None
    # 「受到伤害降低 X%」是**减伤**，不是我们的增益。
    # 早期把它解析成攻击/增伤，露西的「受到攻击时使该次伤害降低100%」
    # 于是变成 +100% 攻击 —— 一个防御被动被当成了输出被动。
    # 抗性/防御的「降低」是另一回事（减抗、减防），下面分别处理。
    if "伤害降低" in text and "抗性" not in text and "防御" not in text:
        return None
    # 对敌减攻 debuff 不是自身攻击加成（如弗洛洛 C3「攻击降低20%」）
    if "攻击" in text and ("降低" in text or "减少" in text) and "提升" not in text and "增加" not in text:
        return None
    if "加深" in text:
        return "deepenDmg"
    # 「无视/忽视目标 X% 防御」都是穿防。长离六链写的是「额外忽视目标40%防御」，
    # 只认「无视」会整条丢掉。
    if ("无视" in text or "忽视" in text) and "防御" in text:
        return "defPen"
    # 「使目标防御降低 X%」是减防（defDown），不是自身防御提升（defPct）
    if "防御" in text and ("降低" in text or "减少" in text) and "自身" not in text:
        return "defDown"
    # 抗性穿透和减抗是两回事：穿透直接削抗性区，减抗是给对方挂 debuff。
    # 千咲「无视目标 10% 湮灭伤害抗性」、露帕「热熔穿抗 15%」都属于穿透。
    if "穿抗" in text or ("抗性" in text and ("无视" in text or "穿透" in text)):
        return "resPen"
    if "抗性" in text:
        return "resDown"
    # 治疗/护盾排在「倍率」与「额外造成」前面：
    # - 「频隙回响治疗倍率提升 20%」讲的是治疗量，不是伤害倍率
    # - 「造成伤害时额外获得生命上限0.8%的护盾」是护盾，不是额外倍率伤害
    if "护盾" in text:
        return "heal"
    if "治疗" in text and ("治疗效果" in text or "治疗倍率" in text):
        return "healBonus"
    if "共鸣能量" in text:
        return "restore"
    # 「伤害倍率增加50%」是**抬高技能倍率**，不是增伤乘区 ——
    # 今汐「变奏技能蟠龙清辉伤害倍率增加50%」等于那一段直接 ×1.5。
    # 必须排在「伤害加成/提升」之前，否则会被归进增伤区，算成 +50%。
    # 「额外倍率 / 倍率增加」是**加到倍率上**（`motion + 额外×段数`）；
    # 「倍率提升」是特殊乘区（1+X%）。参考实现就是按这个措辞分的：
    #   琳奈「幻光折跃的伤害倍率**提升**120%」→ specialFinal1
    #   忌炎「克己伤害倍率**增加**120%」      → extraRatio
    # 「伤害倍率为 XX 的 8%」也是额外一击的倍率（相里要一链）。
    # 带「额外」的倍率一律是 extraRatio（加到倍率上）：
    # 绯雪「额外附加的异常倍率提升488%」参考实现记 extraRatio，不是特殊乘区。
    if "额外倍率" in text or "倍率为" in text \
            or ("倍率" in text and ("增加" in text or "额外" in text)):
        return "extraRatio"
    if "倍率" in text:
        return "multBoost"
    # 「额外造成 X% 攻击的伤害」「额外进行一次攻击」——这类是**多打一段**，
    # 不是给已有伤害加成。珂莱塔三链 1032%、相里要一链 8%×6 都属于这种。
    if ("额外造成" in text or "额外进行" in text) and "伤害" in text:
        return "extraRatio"
    # **暴击必须在「伤害提升」之前判**：
    # 「共鸣回路冰绽的暴击伤害提升100%」含「伤害提升」，
    # 排在后面会被归成「增伤（限暴击伤害）」，数值一样但乘区完全不同。
    if "暴击伤害" in text or "暴伤" in text:
        return "critDmg"
    if "暴击" in text:
        return "critRate"
    # 易伤：**只认「受到伤害提升 / 增加」**。「受到伤害降低」是减伤（另一套机制），
    # 两者只差一个字，判错会让全队伤害凭空高 20%，而且看不出来。
    if "最终伤害" in text:
        if "每层" in text or "每点" in text:
            return None
        # 参考实现里「最终伤害提升」全部落在 **specialFinal1**（特殊乘区），
        # `finalDmg` 那个区它一次都没用过（全量 buff 里 0 次）。
        # 跟着它走，否则同一句话在两边是两个乘区，数值会分叉。
        return "specialFinal1"
    # 易伤：**主语是敌人**。「使目标受到 X 的 Y 伤害提升 40%」也是易伤，
    # 不是增伤 —— 以前只认「受到伤害提升」这一种紧挨着写法的，其余全判成 bonus。
    # 「受到伤害降低」是减伤，前面已经返回 None；治疗相关要排除。
    if "受到" in text and "伤害" in text and "治疗" not in text \
            and any(k in text for k in ("提升", "增加", "提高")):
        return "dmgTakenInc"
    # 最终伤害：独立乘区，不能并进增伤。
    # 「每层/每点…最终伤害提升」是层数换算（集谐、同奏），这里不接 —— 没有层数，
    # 接成固定值等于把 3% 当成 3%×N 的常驻，宁可不算。
    # 谐度破坏增幅：必须带「提升/增加」，否则「每点谐度破坏增幅计入…」这种
    # 换算句会被误判成固定增幅，数值完全不同量级。
    if "谐度破坏增幅" in text and ("提升" in text or "增加" in text):
        return "tuneBreakBoost"
    # **不能只写「额外提升」**：「攻击额外提升30%」的主语是攻击，
    # 那条规则会把它判成增伤（炽霞五链就是这么错的：+30% 攻击变成 +30% 增伤）。
    if "伤害" in text and ("加成" in text or "提升" in text or "增加" in text):
        return "bonusDmg"
    if "共鸣效率" in text:
        return "energyRegen"
    # 治疗 / 护盾量：必须是"回复 1.5% 生命上限""基于生命上限的护盾"这种。
    #
    # **不能只看「生命上限」** —— 「白芷的生命上限提升12%，持续10秒」是
    # 面板生命%，早期把「生命上限」整个当治疗，于是白芷 3 阶共鸣链
    # 解析成 heal 12（治疗加成），面板一点没加。这类错不会报错，
    # 只是那个角色的血条短了一截。
    if ("回复" in text or "治疗" in text or "恢复" in text or "护盾" in text):
        return "heal"
    if "攻击" in text:
        return "atkPct"
    if "生命" in text:
        return "hpPct"
    if "防御" in text:
        return "defPct"
    if "持续" in text or "延迟" in text or "秒" in text:
        return "duration"
    if "叠加" in text or "层" in text:
        return "stacks"
    if "最多" in text:
        return "cap"
    return None


def classify(clause: str, local: str = "") -> tuple[str, str | None, str | None] | None:
    """
    小句 → (乘区, 伤害类型, 元素)。认不出返回 None。

    `local` 是占位符紧邻的前后几个字。**先看 local 再看整句**：
    一个分句里常塞两个占位符（"每{0}秒回复白芷{1}生命上限的生命值"），
    只看整句会把两个都判成同一类。

    伤害类型和元素始终从整句取 —— 「下一位登场角色**普攻**伤害加深{0}」里
    类型词在句首，紧邻上下文里没有。
    """
    # 「暴击伤害固定为275%」不是加成也不是额外攻击，直接跳过整句
    if "固定为" in clause:
        return None
    dtype = _damage_type_of(clause)
    elem = _element_of(clause)

    zone = (local and _zone_of(local)) or _zone_of(clause)
    if zone is None:
        return None
    # 面板属性默认不挂伤害类型（否则「暴击伤害提升」会被拼成 critDmg<暴击伤害>）；
    # 但明确点名具体招式的暴击/暴伤（「重击·机兵暴击伤害提升300%」「预求我身·归刃暴击伤害提升500%」）
    # 必须保留招式限定，避免泄露为全局面板暴伤。
    if zone in ("critRate", "critDmg"):
        m_move = _CRIT_MOVE_RE.search(clause)
        dtype = (m_move.group(1) + "伤害") if m_move else None
    elif zone in PANEL_ZONES or zone in GLOBAL_ZONES:
        dtype = None
    return zone, dtype, elem


def _to_float(text: str) -> float | None:
    try:
        return float(str(text).strip().rstrip("%"))
    except (TypeError, ValueError):
        return None


def _attach_timing(parsed: list[tuple], *, use_forced: bool = False) -> list[Buff]:
    """
    把时效（持续/冷却/层数）回填到它修饰的那组效果上。

    输入每条：`(句号, zone, value, dtype, elem, clause, scope, cond, is_timing)`
    —— 内联和模板两条解析路径都先归成这个形状，共用同一套回填规则。

    归属规则：时效属于**同一句**的主效果；本句没有主效果时继承上一个纯时效句
    （穗穗「冷凝提升240%。每25秒最多触发1次。」就是这么写的）。
    有主效果的句子**不**继承前一句 —— 否则「攻击+10%。暴击+5%，持续8秒。」
    里那个 8 秒会错误地也扣到攻击头上。
    """
    timing_by_sent: dict[int, dict[str, float]] = {}
    has_main: set[int] = set()
    for row in parsed:                    # 内联路径是 10 元组（多一个 forced）
        si, zone, _v, _dt, _el, _cl, _sc, _cd, is_t = row[:9]
        if is_t:
            timing_by_sent.setdefault(si, {})[zone] = _v
        else:
            has_main.add(si)

    out: list[Buff] = []
    seen: set[tuple] = set()
    for row in parsed:
        si, zone, value, dtype, elem, clause, scope, cond, is_t = row[:9]
        if is_t:
            continue                      # 时效已回填，不单独出 buff
        t = timing_by_sent.get(si)
        if not t and (si + 1) not in has_main:
            t = timing_by_sent.get(si + 1)
        t = t or {}

        # 内联路径能给出 forced（"提升至"改写后的补差必须标 base，不能取 max）
        forced = row[9] if use_forced and len(row) > 9 else None
        variant = forced or ("upgraded" if _is_upgrade(clause) else "base")
        # **去重 key 里不放 clause，但必须含 scope**：
        # 同句复述同一效果要去重，但「队伍中角色气动伤害提升15%，自身气动伤害额外提升15%」
        # （流云逝尽之空）是两条不同作用域的独立叠加，不能互相吞掉。
        key = (zone, dtype, elem, scope, value, variant)
        if key in seen:                    # 同一句有时会把效果复述两遍
            continue
        seen.add(key)
        out.append(Buff(
            zone=zone, value=value, clause=clause,
            damage_type=dtype, element=elem, scope=scope,
            variant=variant, conditional=cond,
            duration=t.get("duration"),
            cooldown=t.get("interval") or t.get("cooldown"),
            stacks=max(int(t.get("stacks", 1)), 1),
        ))
    return out


# 换算公式（每超过 X% / 每点 XX 使 YY 提升 Z%）：比率项不能当成固定常驻值
_CONVERSION_RE = re.compile(
    r"(?:计算为|计入|每(?:超过)?\s*(?:\d+(?:\.\d+)?\s*%|1?\s*点)\s*的?[\u4e00-\u9fa5]{2,8})"
)


def parse_template(template: str | None,
                   params: list[list[str]] | None = None,
                   refine: int = 1,
                   scope: str = "self") -> list[Buff]:
    """
    模板 + 参数 → buff 列表。`params` 可以是 None（延奏/固有技能就是这种）。

    同一个编号只取一次：某些模板会把 `{2}` 用两遍（"持续{2}秒…{2}秒内"），
    重复记会让持续时间翻倍。取第一次命中的分句，因为第一句通常是主效果。
    `refine` 从 1 起，越界时夹到最近档。
    """
    if not template:
        return []
    template = normalize_text(template)
    parsed: list[tuple] = []
    seen: set[int] = set()

    for m in re.finditer(r"\{(\d+)\}", template):
        slot = int(m.group(1))
        if slot in seen:
            continue
        a, b = clause_span(template, m.start())
        clause = template[a:b]
        # 局部窗口不跨分句、且遇到其它占位符 `{k}` 时截断；
        # 左取最多 10 字（确保「暴击伤害提升{4}」不被截成「伤害提升」），右取最多 4 字。
        left_raw = template[max(a, m.start() - 10):m.start()]
        if "}" in left_raw:
            left_raw = left_raw.rsplit("}", 1)[-1]
        right_raw = template[m.end():min(b, m.end() + 4)]
        if "{" in right_raw:
            right_raw = right_raw.split("{", 1)[0]
        local = left_raw + right_raw
        # 若占位符紧邻「生命低于/大于{0}」或换算公式，属于条件阈值而非增益
        if re.search(r"生命(?:值)?(?:低于|高于|大于|小于|不少于|不超过|不低于)\s*$", left_raw):
            continue
        if _CONVERSION_RE.search(clause):
            continue
        got = classify(clause, local)
        if got is None:
            continue
        zone, dtype, elem = got
        # 非时效项要求分句内存在变化动词（挡住纯阈值/纯倍率模板）
        if zone not in TIMING_ZONES and zone not in ("heal", "restore", "cap") \
                and not any(v in clause for v in CHANGE_VERBS) \
                and "额外倍率" not in clause and "穿抗" not in clause \
                and "护盾" not in clause:
            continue

        value: float | None = None
        if params and slot < len(params) and params[slot]:
            idx = min(max(refine - 1, 0), len(params[slot]) - 1)
            value = _to_float(params[slot][idx])
            if value is None:
                continue

        seen.add(slot)
        # 句号数 = 属于第几句。时效回填和按句作用域都要用句子边界
        si = template.count("。", 0, m.start())
        s_start = template.rfind("。", 0, m.start()) + 1
        s_end = template.find("。", m.end())
        sent = template[s_start:(s_end if s_end >= 0 else len(template))]
        sent_scope = _scope_of(sent, scope)
        parsed.append((si, zone, value, dtype, elem, clause.strip(),
                       sent_scope, False, zone in TIMING_ZONES))
    return _attach_timing(parsed)


def text_buffs(desc: str | None, scope: str | None = None) -> list[Buff]:
    """
    一段没有参数表的描述 → buff 列表。

    两种文本形态，自动分流：

    - **模板**（`普攻伤害加深{0}`）：解包源，`params` 可能为空 → 数值 None（待补）
    - **内联**（`普攻伤害加深38%`）：wiki 编辑者手填，数值直接在句子里

    作用域从整段文本判（"下一位登场角色…" → next），不看单个分句 ——
    「给谁」通常写在句首，分句里是效果本身。
    """
    if not desc:
        return []
    desc = normalize_text(desc)
    sc = scope or detect_scope(desc)
    if re.search(r"\{\d+\}", desc):
        return parse_template(desc, None, 1, sc)
    return inline_buffs(desc, sc)


# 变化动词：只有它们出现，句里的百分比才是「加成」。
# 反例：「造成仇远自身100%攻击的气动伤害」—— 100% 是倍率，不是 buff。
CHANGE_VERBS = ("提升", "加成", "加深", "增加", "提高", "上升",
                "降低", "减少", "无视", "忽视", "回复", "治疗")

# 「每3秒」「持续30秒」「3次」里的数字不是百分比，但会把乘区判定带偏
# （`_zone_of` 见到「每」就判 interval，那是给占位符用的规则）
_FREQ_RE = re.compile(r"每?\s*\d+(?:\.\d+)?\s*(?:秒|次)")


def _zone_of_inline(text: str) -> str | None:
    """内联主效果的乘区判定：先剥掉「每3秒」「3次」等频率片段，避免被误判为 interval。"""
    return _zone_of(_FREQ_RE.sub("", text))


# 时效类：这些不是"加成"，是修饰别的加成的属性。
# 值后面**没有百分号**（15秒 / 2层），所以不能用 `(\d+)%` 去抓。
TIMING_ZONES = frozenset({"duration", "interval", "cooldown", "stacks"})

# 「只对这一次攻击生效」的写法。和「施放技能时，持续10秒」要区分开：
# 后者在正常循环里能维持覆盖，前者是一次性的，平均收益低一个量级。
_ONCE_RE = re.compile(r"该次攻击|此次攻击|下一次攻击|本次攻击|该次伤害|此次伤害")

# 频率限制：「每25秒最多触发1次」。和 `_ONCE_RE` 同时出现才是真的低频。
_RATE_LIMIT_RE = re.compile(r"每\s*\d+\s*秒\s*(?:最多|至多)?\s*触发\s*\d+\s*次")


def _is_conditional(clause: str) -> bool:
    """这一句的效果是不是只对单次攻击 / 低频触发有效。"""
    return bool(_ONCE_RE.search(clause) or _RATE_LIMIT_RE.search(clause))


# 「最多额外提升40%」是**上限**，不是另一条独立加成。
# 锁暝：「每拥有一层【同奏增益】，导电伤害加成额外提升20%，最多额外提升40%」
# —— 满层有效值是 40%，不是 20%+40%=60%。
# 和「提升至 X%」同构，共用 variant=upgraded（summary 时取 max 不累加）。
_CAP_RE = re.compile(r"最多.{0,6}?提升\s*\d")


def _is_upgrade(clause: str) -> bool:
    """同一效果的强化值/上限值。覆盖基础值，不叠加。"""
    return ("提升至" in clause or "提升为" in clause
            or bool(_CAP_RE.search(clause)))


def _scope_of(sentence: str, default: str) -> str:
    """
    一句的作用域。句子里没写就沿用整段的。

    必须**按句**判，不能只看整段：锁暝的固有技能一段里塞了三个效果，
    其中「下一个登场的角色导电伤害加成提升30%」是给别人的，
    「使**自身**暴击伤害提升100%」是给自己的。按整段判会全归一类，
    然后 30% 被算进自己的伤害（虚高），或者 100% 被算进拐力（也虚高）。

    先看有没有「自身/自己」这种**明确指向**，再退回文本推断 ——
    `detect_scope` 把"没信号"和"明确给自己"都返回 self，分不出来，
    所以这里要自己先处理明确的自我指涉。
    """
    if ("自身" in sentence or "自己" in sentence) \
            and "下一个" not in sentence and "下一位" not in sentence \
            and "入场角色" not in sentence and "队伍中" not in sentence:
        return "self"
    s = detect_scope(sentence)
    return s if s != "self" else default


def inline_buffs(desc: str | None, scope: str | None = None, *,
                 extra_moves: bool = False) -> list[Buff]:
    """
    内联百分比的文本 → buff。wiki 的延奏/技能描述是这种形态。

    三层过滤，每一层都对应一类真实错例：

    1. **整句必须有变化动词** —— 挡住「造成100%攻击的伤害」这种倍率
    2. **按标点切句再看** —— 一句里可能有两个效果（`冷凝伤害加深20%，共鸣技能伤害加深25%`）
    3. **伤害类型/元素从整句取** —— 类型词常在句首（`下一位登场角色普攻伤害加深38%`）

    时效（持续/冷却/层数）单独处理
    -----------------------------
    「攻击提升28%，持续15秒，每15秒可触发1次」里的 15 秒修饰的是那 28% 攻击。
    所以时效不能当独立 buff 存（存了就找不回主人了），要**收集起来回填**。

    两遍走：
    1. 第一遍扫出所有 clause，分类成「主效果」和「时效」
    2. 第二遍给每个主效果配上它那句（或紧接的纯时效句）的时效

    为什么允许跨到下一句：穗穗写在两句话里 ——
    「…冷凝伤害提升240%。**每25秒最多触发1次**。」
    第二句是纯时效句，没有自己的效果，时效属于前一句的 240%。
    但有主效果的句子不继承前一句时效 —— 否则「攻击+10%。暴击+5%，持续8秒」
    里那个 8 秒会错误地也扣到攻击头上。
    """
    if not desc:
        return []
    desc = normalize_text(desc)
    sc = scope or detect_scope(desc)

    # ---------------------------------------------------------- 第一遍：分类
    # 每条：(句号, zone, value, dtype, elem, clause, scope, cond, is_timing)
    parsed: list[tuple] = []
    sentences = re.split(r"[。\n]", desc)
    for si, sentence in enumerate(sentences):
        if not sentence.strip():
            continue
        cond = _is_conditional(sentence)
        sent_scope = _scope_of(sentence, sc)
        for clause in re.split(r"[，；：、]", sentence):
            if not clause.strip():
                continue
            clause_scope = _scope_of(clause, sent_scope)
            # 时效判定要用**原始** clause：`_zone_of_inline` 会先把「每15秒」
            # 整个剥掉，剥完就只剩「可触发」，判断不出 interval 了。
            # 但当分句里同时含百分比增益时（「自身攻击每1.5秒提升5%」，不绝余音 5 件），
            # 它是带频率的主效果而非纯时效句，不能整句被 interval 吞掉。
            has_pct = re.search(r"\d+(?:\.\d+)?\s*%", clause) is not None
            raw_zone = _zone_of(clause)
            if raw_zone in TIMING_ZONES and not has_pct:
                m = re.search(r"(\d+(?:\.\d+)?)", clause)
                if m:
                    parsed.append((si, raw_zone, float(m.group(1)), None, None,
                                   clause.strip(), clause_scope, cond, True, None))
                continue

            # 无百分号的点数型谐度破坏增幅（「谐度破坏增幅提升20点」，剪心辑梦之影 5 件）
            if not has_pct and "谐度破坏增幅" in clause \
                    and ("提升" in clause or "增加" in clause) \
                    and not _CONVERSION_RE.search(clause):
                m_pt = re.search(r"(?:提升|增加)\s*(\d+(?:\.\d+)?)\s*点?", clause)
                if m_pt:
                    parsed.append((si, "tuneBreakBoost", float(m_pt.group(1)),
                                   None, None, clause.strip(), clause_scope, cond, False, None))
                continue

            # 「200%额外倍率」这种写法没有"提升/增加"动词，但它就是个加成 ——
            # 只放过这一种，别把"造成200%攻击的伤害"（纯倍率描述）也放进来。
            # 「额外造成…伤害」没有"提升/增加"动词，但它确实是一段伤害；
            # 只放过这几个词，别把"造成200%攻击的伤害"（纯倍率描述）也放进来。
            # 珂莱塔三链被逗号切开后，"额外"留在前半句，所以要连句子一起看。
            extra_hit = ("额外" in sentence and "伤害" in clause and has_pct)
            if not any(v in clause for v in CHANGE_VERBS) \
                    and "额外倍率" not in clause and "额外造成" not in clause \
                    and "额外进行" not in clause and "穿抗" not in clause \
                    and not extra_hit \
                    and not (extra_moves and "伤害" in clause and has_pct):
                continue
            # 「暴击伤害固定为275%」是覆写而非叠加/额外伤害，直接跳过
            if "固定为" in clause:
                continue
            # 换算公式不是固定加成：「每超过1%的共鸣效率使…提升2%」「每点…提升0.3%」
            if _CONVERSION_RE.search(clause):
                continue
            # 对带百分比的主效果分句，先剥离「每1.5秒」再判乘区
            zone = _zone_of_inline(clause) if raw_zone in TIMING_ZONES else raw_zone
            # 「造成珂莱塔1032%攻击的冷凝伤害」单独看会被"攻击"判成 atkPct；
            # 有句子级「额外」且这句没有增益动词时，它就是一次额外伤害。
            if extra_hit and not any(v in clause for v in CHANGE_VERBS):
                zone = "extraRatio"
            # 链里「造成 X% 攻击的伤害」= 链白给的一招（鉴心 556.67%、秧秧 337.98%）。
            # 只对共鸣链开（`extra_moves`）：技能描述里同样的话是技能自己的倍率。
            if extra_moves and "伤害" in clause \
                    and has_pct \
                    and "概率" not in clause and "几率" not in clause \
                    and not any(v in clause for v in CHANGE_VERBS) \
                    and zone in (None, "atkPct", "hpPct", "defPct"):
                # 「造成鉴心556.67%攻击的气动伤害」会被"攻击"判成 atkPct ——
                # 没有增益动词时，它就是一段伤害，不是攻击加成。
                zone = "extraRatio"
            if zone is None:
                # 「…，额外进行一次攻击，造成 X% 攻击的伤害」——分句之后「额外」
                # 留在了前半句，后半句只剩一个纯倍率描述。靠句子级的「额外」兜住。
                if "额外" in sentence and "伤害" in clause and has_pct and "护盾" not in clause:
                    zone = "extraRatio"
                else:
                    continue
            # 额外倍率要挂到"这次多打的伤害算什么类型"，类型常常写在**下一句**
            # （`…造成450%的衍射伤害，该次伤害为重击伤害`），所以按整句取。
            if zone in ("critRate", "critDmg"):
                m_move = _CRIT_MOVE_RE.search(clause)
                dtype = (m_move.group(1) + "伤害") if m_move else None
            elif zone in PANEL_ZONES or zone in GLOBAL_ZONES:
                dtype = None
            elif zone == "extraRatio":
                # 「造成 450% 的衍射伤害，该次伤害为重击伤害」——元素在前提早返回 None，
                # 会漏掉后半句真正的归属，所以这里只看"伤害为/视为 X"的声明。
                m = _DECL_TYPE_RE.search(sentence)
                dtype = m.group(1) if m else _damage_type_of(clause)
            else:
                dtype = _damage_type_of(clause)
            elem = _element_of(clause)
            # 次数可能写在下一句（布兰特：「…造成 440% 伤害。爆炸最多可触发 2 次」）
            look = sentence + "。" + (sentences[si + 1] if si + 1 < len(sentences) else "")
            count = _extra_count(look) if zone == "extraRatio" else 1
            rng = _RANGE_RE.search(sentence)
            pct_matches = list(re.finditer(r"(\d+(?:\.\d+)?)\s*%", clause))
            multi_pct = len(pct_matches) > 1 and not rng
            for m in pct_matches:
                # 若同一分句含多个独立百分比（如「每层额外提升2%暴击和6%暴击伤害」
                # 或「生命低于60%时湮灭伤害加成额外提升15%」），按每个数值紧邻片段单独判区，
                # 避免把血量阈值或暴击率错套成全句的 zone。
                cur_zone, cur_dtype, cur_elem = zone, dtype, elem
                if multi_pct:
                    pre = clause[max(0, m.start() - 10):m.start()]
                    post = clause[m.end():min(len(clause), m.end() + 10)]
                    if re.search(r"生命(?:值)?(?:低于|高于|大于|小于|不少于|不超过|不低于)\s*$", pre):
                        continue
                    # 按「和/且/并/，」把该百分比所在子片段切出来再判
                    seg_a = max([clause.rfind(sep, 0, m.start()) for sep in ("和", "且", "并", "时")] + [-1]) + 1
                    seg_rights = [i for i in (clause.find(sep, m.end()) for sep in ("和", "且", "并", "时")) if i >= 0]
                    seg_b = min(seg_rights) if seg_rights else len(clause)
                    sub = clause[seg_a:seg_b]
                    sub_zone = _zone_of_inline(sub)
                    if sub_zone is not None:
                        cur_zone = sub_zone
                        cur_dtype = None if (cur_zone in PANEL_ZONES or cur_zone in GLOBAL_ZONES) else _damage_type_of(sub)
                        cur_elem = _element_of(sub) or elem
                    elif re.search(r"暴击(?!伤害)", post):
                        cur_zone, cur_dtype = "critRate", None
                value = _to_float(m.group(1))
                if value is None:
                    continue

                # 「由 A 提升至 B」：A 是**技能原本就有的**倍率提升，链只负责补差 B-A。
                # 参考实现只记 B-A 一条；我们以前 A、B 都记 —— A 是重复计算。
                #
                # **必须在 `value *= count` 之前做**：带次数的句子（「…提升至 400%，
                # 最多 2 次」）先乘次数就和 A/B 都对不上了，整条悄悄走 else。
                forced = None
                if rng and ("提升至" in clause or "变为" in clause or "提高到" in clause):
                    a, b = float(rng.group(1)), float(rng.group(2))
                    if abs(value - a) < 1e-6:
                        continue                       # 这条就是原本的 A，不重复记
                    if abs(value - b) < 1e-6:
                        value = round(b - a, 4)
                        if value <= 0:
                            continue
                        # 补差是**累加项**（base），不能标 upgraded。
                        # 标了 upgraded 的话 `summary()` 会取 max 而不是相加：
                        # 「由 200% 提升至 400%」补差 200%，max(200, 200) 还是 200，
                        # 而正确结果应该是 200(基础) + 200(补差) = 400。
                        forced = "base"

                value *= count
                parsed.append((si, cur_zone, value, cur_dtype, cur_elem, clause.strip(),
                               clause_scope, cond, False, forced))

    return _attach_timing(parsed, use_forced=True)


def weapon_buffs(weapon: dao.Weapon, refine: int = 1) -> list[Buff]:
    """一把武器在某精炼档下的 buff（带作用域检测，避免将给下一位的 buff 误算给自身）。"""
    return parse_template(
        weapon.effect_text, weapon.params, refine,
        scope=detect_scope(weapon.effect_text or ""),
    )



def summary(buffs: list[Buff]) -> dict[str, float]:
    """
    按乘区合并同类项。

    **只在同区且条件完全相同时合并** —— 「增伤 20%（限共鸣解放）」和
    「增伤 20%（无条件）」是两码事，合起来算 40 会算错。
    """
    out: dict[str, float] = {}
    upgraded: dict[str, float] = {}
    for b in buffs:
        if b.is_multiplier and b.value is not None:
            bucket = upgraded if b.variant == "upgraded" else out
            bucket[b.label()] = bucket.get(b.label(), 0.0) + b.value
    # 强化形态覆盖同标签的基础值，不累加
    for k, v in upgraded.items():
        out[k] = max(out.get(k, 0.0), v)
    return out


# ---------------------------------------------------------------------------
# 延奏技能自身造成的伤害
# ---------------------------------------------------------------------------
# 延奏分两类，混着看会漏掉一半：
#   增益型  队伍中的角色全伤害加深25%      → buff（上面那套）
#   伤害型  造成景燃795%攻击的热熔伤害      → 倍率（下面那套）
# 伤害型的百分比**不是加成**，所以 `inline_buffs` 特意把它排除了（没有变化动词）。
# 但延奏伤害在写轴时占一整段，必须单独结构化。
#
# 三种写法都要认：
#   嘉贝莉娜  79.5%*3+556.5%攻击     ← 三段小伤害 + 一段大伤害
#   卡卡罗    195.98%+391.96%攻击    ← 两段并列
#   安可      176.76%攻击            ← 单段

# 兼容三种写法：
#   1) 传统：造成景燃 795%攻击 的热熔伤害
#   2) 攻击在前：造成总计菲比攻击 528.41% 的衍射伤害
#   3) 省略「攻击」：造成 100% 的衍射伤害
_MULT_EXPR = re.compile(
    r"((?:\d+(?:\.\d+)?%\s*\*?\s*\d*\s*\+?\s*)+)(?:攻击|生命上限|防御|的[\u4e00-\u9fa5]{0,4}伤害)"
)


def _eval_parts(expr: str) -> tuple[float, list[dict]]:
    """`79.5%*3+556.5%` → (795.0, [{'pct':79.5,'times':3}, {'pct':556.5,'times':1}])"""
    total = 0.0
    parts = []
    for seg in re.split(r"\+", expr):
        m = re.match(r"\s*(\d+(?:\.\d+)?)\s*%\s*(?:\*\s*(\d+))?", seg)
        if not m:
            continue
        pct = float(m.group(1))
        times = int(m.group(2)) if m.group(2) else 1
        total += pct * times
        parts.append({"pct": pct, "times": times})
    return total, parts


def outro_damage(desc: str | None) -> dict | None:
    """
    延奏技能自身造成的伤害倍率。没有造成伤害返回 None。

    只认「造成 … X%攻击」这个结构 —— 这是游戏文案里唯一表示技能倍率的写法。
    「每1.5秒」里的 1.5 没有百分号，不会被误取。
    """
    if not desc:
        return None
    for clause in re.split(r"[。\n]", desc):
        if "造成" not in clause:
            continue
        seg = clause[clause.index("造成"):]
        m = _MULT_EXPR.search(seg)
        if not m:
            continue
        total, parts = _eval_parts(m.group(1))
        if total <= 0:
            continue
        elem = next((e for e in ELEMENTS if e in clause), None)
        return {
            "multiplier": round(total, 2),
            "parts": parts,
            "element": None if elem == "全属性" else elem,
            "clause": clause.strip(),
        }
    return None
