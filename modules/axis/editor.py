"""
轴编辑器：单页 HTML，选配队 → 折叠动作树 → 拖到时间轴 → 导出 JSON。

三条硬规矩（都是踩过才知道的）
------------------------------
1. **动作树从数据库建，不从图标目录建**。图标只是素材，覆盖不全（56 个角色里
   8 个连一张都没有，漂泊者就是），拿它当数据源会得出"这个角色只有跳跃"这种结论。
   数据库里 61 个角色每个都有 15~30 条动作，那才是权威。
2. **图标内联成 data URI**。页面可能被 http 服（预览面板）打开，也可能被
   file:// 打开，相对路径在 http 下必然 404 —— 上一版"图标全裂"就是这么来的。
   内联之后两种打开方式都对，代价是 HTML 大几百 KB。
3. **拖拽的归属跟着动作走，不跟着泳道走**。赞妮的普攻丢到菲比的泳道上它还该是
   赞妮的动作，否则会造出"菲比用赞妮的动作"这种不存在的步。

名字从哪来
----------
库里的 `label` 就是官方动作名（`普攻·爱弥斯第三段伤害`）。这就是之前一直缺的
"动作身份"—— 编辑器让它变成显式数据：导出的每一步都带 `action`，账本和转换器
以后都不用再猜。
"""

from __future__ import annotations

import base64
import io
import json
import os
import re

from modules.storage import dao
from modules.storage.connection import connect, icons_dir

#: 图标根走 `icons_dir()`（唯一根查找）。这里曾经自己数 dirname 层数，
#: 打包后 `__file__` 在 `_internal/` 里，数出来的路径指向不存在的目录 ——
#: 表现为"打包版图标全裂、开发版正常"，最难查的一类。
ICON_DIR = str(icons_dir())

#: 新图库：`data/icons/skills/<资源名>.png`，按 `skill.icon` 直接定位。
#: 和旧的 `characters/<英文名>/<分类>/` 并存，**新图优先** ——
#: 旧图是当年猜后缀抓的，文件名和技能对不上号。
SKILL_ICON_DIR = os.path.join(os.path.dirname(ICON_DIR), "skills")

ELEMENT_COLOR = {"冷凝": "#5BC8FF", "热熔": "#FF6B3D", "导电": "#B18CFF",
                 "气动": "#58E0B0", "衍射": "#FFD24A", "湮灭": "#C0479E"}

#: 槽位 -> (分类名, 剧本动作类型)。顺序就是左栏分类的显示顺序。
SLOT_META = [
    ("basic", "普攻", "basic"),
    ("skill", "共鸣技能", "skill"),
    ("ult", "共鸣解放", "ult"),
    ("forte", "共鸣回路", "execution"),
    ("intro", "变奏", "intro"),
]

#: 库里没有、但剧本要用的固定动作（声骸看装备，跳跃/闪避没有倍率条目）
#:
#: `swap`（裸切）是 v3.44 新增的：协奏不满时按切人键直接换人，
#: 没有延奏也没有变奏，不耗也不回协奏。和 `intro`（变奏）**物理上是同一个键**，
#: 区别只在账本 —— 不区分的话，简单切人会被算成"消耗 100 协奏"。
#: 库里没有独立条目、但剧本要用的固定动作。
#:
#: `处决` 是**全角色通用**的（打空韧性条后的处决，不消耗协奏），
#: 所以放在这里而不是从某个角色的技能表里取 —— 每个角色都该有这一条。
SYNTHETIC = [("声骸技能", "echo"), ("跳跃", "jump"),
             ("闪避", "dodge"), ("处决", "execution"),
             ("裸切（不接变奏）", "swap")]

#: 武器类型 → `_general/normal_attack/` 下的子目录。
#: 有些角色（白芷）的 `normal_attack/` 是空目录，但通用库里有按武器分的一套
#: 普攻图 —— 那套文件名是 `normal_attack.png`，不是 `normal.png`。
WEAPON_ICON_DIR = {"长刃": "broadblade", "迅刀": "sword", "佩枪": "pistols",
                   "臂铠": "gauntlets", "音感仪": "rectifier"}

#: 槽位 -> (图标子目录, 文件名前缀)。
#:
#: **和 `hekili/config.json` 的 folder_mapping 故意不完全一样**：那张表是
#: 给运行时"按类型找默认图"用的（`execution` 归 `resonance_skill`），
#: 而这里要区分"共鸣回路"和"共鸣技能"两个槽位 —— 回路有自己的目录
#: `forte_circuit/`，里面是 `forte.png` 系列。混用会让回路全显示成技能图标。
#:
#: `intro` 用 `intro.png` 不是 `avatar.png`：运行时显示的是"切到谁的头像"，
#: 编辑器里要显示的是"变奏这个动作"，后者才是技能图。
ICON_SLOTS = {
    # basic 走不到这里（`_icon_for` 开头就按武器走通用库了），留着只为兜底
    "basic": ("normal_attack", "normal"),
    "skill": ("resonance_skill", "skill"),
    "ult": ("resonance_liberation", "liberation"),
    "forte": ("forte_circuit", "forte"),
    "intro": ("character", "intro"),
    "echo": ("echo", "echo"),
    "jump": ("jump", "jump"),
    "dodge": ("dodge", "dodge"),
    # 裸切显示"切到谁"，就是那张头像
    "swap": ("character", "avatar"),
}

_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7}

#: 库里有些条目 `kind='dmg'` 但根本不是伤害 —— 「普攻倍率提升 25%」被当成一招列出来，
#: 排轴时会以为能打 25% 倍率。用黑名单挡掉：全库 1229 条 dmg 里只有 39 条不以
#: 「伤害」结尾，其中一半是真伤害（`月环·闪避反击`），所以只能按关键词排，
#: 不能按"必须含伤害"这种白名单（会误杀）。
NOT_DAMAGE = ("倍率提升", "增加倍率", "盾量", "上限", "层数", "持续时间",
              "冷却", "消耗", "回复", "能量")

#: 从技能描述里抠状态：「进入灼焰形态」= 这招给状态，「处于灼焰形态时」= 这招要状态。
_RE_GRANT = re.compile(r"进入([\u4e00-\u9fa5·]{2,8}?)(?:形态|状态)")
# 「形态/状态」不能省 —— 省了就会把「处于编队时」抓成状态要求（赞妮踩过）
# 只认「进入 X 形态/状态」这一种确定形状。
#
# 试过抓「需要什么状态」（`处于X形态期间` / `X形态时`），结果全是垃圾：
# 「需射伤害并进入格挡」「需·星屑共振」—— 中文技能描述里形态/状态出现的
# 位置太杂，正则拿不到主语边界。而乱码标签比没有标签更糟（用户会以为数据错了）。
# 「需要什么状态」这一步留给人工标注或 LLM 抽取，不在正则里硬凑。


def is_damage(label: str) -> bool:
    return not any(k in (label or "") for k in NOT_DAMAGE)


def states_of(desc: str | None) -> list[str]:
    """这招**进入**哪些形态/状态。"""
    if not desc:
        return []
    return sorted(set(_RE_GRANT.findall(desc)))


def _seg_no(label: str) -> int:
    """`普攻·爱弥斯第三段伤害` -> 3。不是"第 N 段"的返回 99，排到后面。"""
    m = re.search(r"第([一二三四五六七])段", label or "")
    return _CN_NUM.get(m.group(1), 99) if m else 99


# ------------------------------------------------------------------ 图片内联

class _Icons:
    """
    图标池：同一张图只内联一次，动作里存**下标**。

    不这么做的话 61 个角色 × 每人几十个动作 = 898 处 data URI，其中只有 339
    张是唯一的 —— 同一张 `normal.png` 被复制几十遍，页面 18 MB，浏览器解析要 7 秒。
    去重之后 7 MB 左右，而且动作里那个数字比一长串 base64 也好读。

    约定：`-1` = 没有图。**不能用 0 表示没有** —— 0 是合法下标，
    JS 里 `if (icon)` 会把第一张图判成"没有"。
    """

    def __init__(self):
        self._uris: list[str] = []
        self._by_uri: dict[str, int] = {}
        self._by_file: dict[tuple[str, int], int] = {}

    def add(self, path: str, size: int) -> int:
        key = (path, size)
        if key in self._by_file:
            return self._by_file[key]
        uri = _inline_png(path, size)
        if not uri:
            self._by_file[key] = -1
            return -1
        if uri in self._by_uri:
            idx = self._by_uri[uri]
        else:
            idx = len(self._uris)
            self._uris.append(uri)
            self._by_uri[uri] = idx
        self._by_file[key] = idx
        return idx

    def dump(self) -> list[str]:
        return self._uris


def _inline_png(path: str, size: int) -> str:
    """
    缩到 size 见方并转成 data URI。失败返回空串 —— 调用方会退回"文字块"，
    绝不输出一个会 404 的 src（那正是上一版"图标全裂"的原因）。
    """
    if not os.path.exists(path):
        return ""
    try:
        from PIL import Image
    except ImportError:                 # 没装 Pillow 就原样内联，别缩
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
    """
    按 `skill.icon` 取这个**槽位**的图标 —— 唯一权威来源。

    解包原文里每个技能都写着用哪张图（`SkillIconAimisi/SP_IconAimisiB1`），
    建库时落进了 `skill.icon`。以前靠目录名约定猜，`SP_Icon<代号>A1..A4`
    被当成"普攻 1~4 段"用了很久 —— 实际普攻在游戏里只有一张按武器的通用图。

    查不到返回 -1，交给 `_icon_for` 的旧逻辑兜底（图没抓全时不至于全空）。
    """
    ref = dao.skill_icon(char_cn, slot)
    if not ref:
        return -1
    path = os.path.join(SKILL_ICON_DIR, ref.rsplit("/", 1)[-1] + ".png")
    return pool.add(path, 44) if os.path.exists(path) else -1


def _icon_for(pool: _Icons, en: str, slot: str, label: str = "",
              weapon: str = "") -> int:
    """
    挑图标：按**动作段号**找精确图，找不到就一层层往回退。

    以前是 `files[min(idx, len(files) - 1)]` —— 拿"目录里第几张"硬对应
    "第几个动作"。琳奈把常态普攻和绮彩巡游混在一个槽位的十几条动作里，
    第 4 条之后全部重复最后一张图，看起来像"所有招都是同一招"。
    段号能从 label 读出来（`普攻·琳奈第三段伤害` → 3），就用它。

    回退顺序：`{前缀}_{N}.png` → `{前缀}.png` → 目录里第一张 →
    `_general/<目录>/`。最后一层是通用库，跳跃这种每个角色不一定有的靠它。
    """
    # 常态攻击（含重击 / 空中 / 闪避反击）：游戏里就是**按武器**的一张通用图，
    # 从来没给"普攻第 N 段"单独画过图标。
    #
    # 这一条是"图标全对不上"的根因：以前去 `<角色>/normal_attack/` 找
    # `normal_N.png`，而那几张是当年**猜后缀**（`SP_Icon<代号>A1..A4`）抓来的、
    # 四张互不相干的图（剑 / 三角 / 枪 / 扇形），却当成"普攻 1~4 段"显示。
    # 从解包 JSON 的 `skill_trees[1].skill.icon` 能看到真相：普攻指向
    # `SkillIconNor/SP_IconNor{武器}` —— 通用库，不是角色目录。
    if slot in ("basic", "heavy"):
        sub = WEAPON_ICON_DIR.get(weapon)
        if sub:
            path = os.path.join(ICON_DIR, "_general", "normal_attack", sub,
                                "normal_attack.png")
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

    base = os.path.join(ICON_DIR, en, directory)
    for name in names:
        path = os.path.join(base, name)
        if os.path.exists(path):
            return pool.add(path, 44)

    # 角色目录里没有 → 通用库。`_general/jump/jump.png` 是真实存在的，
    # 以前没走这一步，缺跳跃图的角色会直接变文字块。
    general = os.path.join(ICON_DIR, "_general", directory)
    for name in names:
        path = os.path.join(general, name)
        if os.path.exists(path):
            return pool.add(path, 44)

    # 普攻再退一级：通用库里按**武器**分了一套（长刃/迅刀/佩枪/臂铠/音感仪）。
    # 白芷这种角色目录是空的，但武器通用的普攻图能顶上。
    # 注意这套的文件名是 `normal_attack.png`，和角色目录的 `normal.png` 不一样。
    if slot == "basic":
        sub = WEAPON_ICON_DIR.get(weapon)
        if sub:
            path = os.path.join(ICON_DIR, "_general", "normal_attack", sub,
                                "normal_attack.png")
            if os.path.exists(path):
                return pool.add(path, 44)

    # 最后兜底：目录里任意一张。总比空着强，但**不能当成"这招的图"** ——
    # 所以按文件名排序取第一张，而不是按动作下标（那会随动作增删而漂移）。
    if os.path.isdir(base):
        files = sorted(f for f in os.listdir(base) if f.endswith(".png"))
        if files:
            return pool.add(os.path.join(base, files[0]), 44)
    return -1


# ------------------------------------------------------------------ 数据组装

#: 兜底时长（毫秒）。**只在调用方没传时才用** —— 真实值由外壳从
#: `director.read_durations()` 取（`modules/hekili/core/director.py`）。
#:
#: 为什么不由 editor 直接 import director：`axis` 和 `hekili` 互不 import，
#: 这是项目唯一一条不能破的依赖方向。所以时长表**由 app 层装配时传进来** ——
#: app 是唯一同时认识两边的地方。
FALLBACK_DURATIONS = {
    "basic": 290, "heavy": 700, "skill": 520, "ult": 1100, "echo": 520,
    "execution": 600, "jump": 280, "dodge": 320, "intro": 500, "swap": 500,
}


#: 槽位 → 兜底按键类型。**只在 label 看不出按键时用**。
#:
#: `forte` / `skill` 是**技能升级页签**，不是物理按键 —— 这两个页签下混着
#: 普攻、长按重击、E 技能、甚至全自动后台响应。以前把 `forte` 一刀切映射成
#: `execution`（F 键），于是「重击·位势转换」提示玩家按 F，按了当然没反应。
_DEFAULT_TYPE = {"basic": "basic", "skill": "skill", "ult": "ult",
                 "forte": "skill", "intro": "intro"}


def _para_of(desc: str, label: str, fallback: str) -> str:
    """
    从技能整段描述里，挑出**属于这一招**的那一段。

    以前是 `flat[:240]` —— 整个技能的描述前 240 字，于是同一页签下
    「分布式阵列」和「最优求解」的悬停说明完全一样，看的人只能靠猜。

    匹配规则：用动作名去掉前缀（`重击·` / `普攻·`）后的核心词去段落里找。
    找不到就退回整段（至少不比以前差）。
    """
    import re as _re
    text = _re.sub(r"<[^>]+>", "", desc or "")
    paras = [p.strip() for p in _re.split(r"\n\s*\n", text) if p.strip()]
    if not paras:
        return fallback

    core = label.replace("伤害", "")
    for pre in ("重击·", "普攻·", "空中攻击·", "闪避反击·", "合击·", "光锥·"):
        core = core.replace(pre, "")
    core = core.split("·")[-1].strip()
    if len(core) >= 2:
        for p in paras:
            if core in p:
                return p[:260]
    # 退一步用整段里最长的那一段（通常是这一招的说明）
    return (max(paras, key=len) if paras else fallback)[:260]


def _concert_of(label: str, slot: str, by_label: dict, by_slot: dict,
                slot_default: dict) -> float:
    """
    这一步回多少协奏。三层：动作名精确 → 槽位实测 → 槽位规则。

    三层都要，因为配表只覆盖了 283 条（61 角色 × 平均 4.6 条），
    普攻 488 条里只有 9 条有值 —— 绝大多数靠槽位规则兜。
    """
    bare = label.replace("伤害", "").replace("回复协奏能量", "").strip()
    for key, v in by_label.items():
        if key and (key in bare or bare in key):
            return v
    if slot in by_slot:
        return by_slot[slot]
    return slot_default.get(slot, 0.0)


def infer_key_type(label: str, slot: str) -> tuple[str, bool]:
    """
    从动作名判断**物理按键**，返回 `(type, 是否自动触发)`。

    这是配表里最反直觉的一处：`slot` 是"这个技能升在哪个页签"，
    和"按哪个键"没有一一对应。爱弥斯机兵形态的普攻升在 `skill` 页签下，
    但它就是普攻键；莫宁的「重击·位势转换」升在 `forte` 页签下，
    但它是长按普攻。

    自动触发的招式（震谐响应这类）**没有按键** —— 玩家打不出，
    它在前置条件满足时自己发生。这种不能让玩家拖进轴里等提示。
    """
    if "震谐响应" in label:
        return "skill", True
    if "重击" in label:
        return "heavy", False          # 长按普攻
    if ("闪避反击" in label or "空中攻击" in label
            or label.startswith("普攻") or "普攻" in label[:6]):
        return "basic", False
    if ("合击" in label or "光翼共奏" in label or "构型切换" in label
            or "谐振场" in label):
        return "skill", False          # 短按 E
    return _DEFAULT_TYPE.get(slot, "skill"), False


def build_payload(durations: dict | None = None,
                  char_durations: dict | None = None) -> dict:
    """
    整页要的数据。

    `durations` / `char_durations` 是**手感配置**（`config.json` 的
    `timing.durations_ms` 和 `timing.character_durations`）。不传就用兜底值，
    那样时间轴宽度只是示意图，和实战闸门对不上。

    **共用一条数据库连接**：61 个角色 × 每个 5 个槽位 × 查倍率和时长
    = 六百多次查询，每次 `connect()` 都要重新打开库、读 WAL，实测占掉
    构建总时间的一半（6 秒 → 3 秒）。只读查询共用连接没有并发问题。
    """
    pool = _Icons()
    characters = []
    conn = connect(readonly=True)
    try:
        for c in dao.list_characters(conn=conn):
            en = c.name_en
            if not en:
                continue
            # 漂泊者四个形态的 name_en 是 `Rover: Spectro` 这种带冒号的，
            # 既不是合法目录名（Windows 不许冒号），也找不到图 —— 取冒号前那段。
            # 后果是四个形态共用 `Rover/` 一套图（那套目前还是空的），先保证路径合法。
            icon_en = en.split(":")[0].strip()
            skills = {s.slot: s for s in dao.list_skills(c.name_cn, conn=conn)}
            # 每个槽位先按 skill.icon 取一次 —— 同一槽位的所有动作用同一张图。
            # 游戏里本来就是一个技能一张图，"每段一张"是当年猜出来的错觉。
            slot_icon = {sl: _skill_icon(pool, c.name_cn, sl) for sl, _, _ in SLOT_META}
            # 协奏产出：解包数据里只有变奏(+10)和解放(+20)写明，普攻/技能没有 ——
            # 那是按时间隐式回复的，配表里查不到。同一槽位有多条时取 max，
            # 因为一次只能放一个（爱弥斯两条变奏各 +10，加起来是错的）。
            # 协奏能量：**先按动作名精确匹配，再退到槽位兜底**。
            #
            # 槽位级 `max()` 的问题是：同一页签下不同招式的协奏值本来不同
            # （`forte` 页签 0.5~50 都有），取 max 会让每条都显示同一个数。
            # 精确匹配不到时用槽位规则兜底 —— 那套规则来自机制确认：
            # 声骸 0 / 极限闪避 +10 / 变奏 +10 / 大招 +20。
            SLOT_CONCERT = {"echo": 0.0, "dodge": 10.0, "intro": 10.0, "ult": 20.0}
            concert_by_label: dict[str, float] = {}
            concert_by_slot: dict[str, float] = {}
            for a in dao.find_actions(c.name_cn, kind="concert", conn=conn):
                v = a.effective or 0.0
                concert_by_label[a.label.replace("回复协奏能量", "").strip()] = v
                concert_by_slot[a.slot] = max(concert_by_slot.get(a.slot, 0.0), v)
            cats = []
            for slot, label, action_type in SLOT_META:
                rows = [a for a in dao.find_actions(c.name_cn, slot=slot,
                                                    kind="dmg", conn=conn)
                        if a.effective and is_damage(a.label)]
                if not rows:
                    continue
                rows.sort(key=lambda a: (_seg_no(a.label), a.label))
                desc = (skills.get(slot).desc if skills.get(slot) else None) or ""
                grants = states_of(desc)
                # 状态持续多久是**解包参数**（kind='duration'），不是从描述里猜的
                lasting = [f"{a.label.replace('持续时间', '')} {a.effective:g}s"
                           for a in dao.find_actions(c.name_cn, slot=slot,
                                                     kind="duration", conn=conn)
                           if a.effective and ("形态" in a.label or "状态" in a.label)]
                flat = re.sub(r"<[^>]+>", "", desc).replace("\n", " ")
                items = [{
                    "action": a.label,
                    "label": a.label.replace("伤害", ""),
                    # 按键按 label 判，不按槽位一刀切（见 infer_key_type）
                    "type": infer_key_type(a.label, slot)[0],
                    "auto": infer_key_type(a.label, slot)[1],
                    "motion": round(a.effective, 2),
                    "icon": (slot_icon[slot] if slot_icon[slot] >= 0
                             else _icon_for(pool, icon_en, slot, a.label, c.weapon_type)),
                    "concert": round(_concert_of(a.label, slot, concert_by_label,
                                                 concert_by_slot, SLOT_CONCERT), 1),
                    # 悬停要知道这招干嘛用的 —— 只说倍率等于什么都没说。
                    # 按招式名挑它自己那段，不是整个技能的前 240 字。
                    "desc": _para_of(desc, a.label, flat[:240]),
                } for a in rows]
                cats.append({"label": label, "items": items,
                             "skill": skills.get(slot).name if skills.get(slot) else "",
                             "grants": grants, "lasting": lasting})

            for label, action_type in SYNTHETIC:
                # 走和普通动作同一条回退链：角色目录 → `_general/` → 空。
                # 以前这里直接拼 `<角色>/echo/echo.png`，缺图的角色（61 个里
                # 有 16 个没有 echo 目录）必然拿到空，声骸技能就成了文字块。
                icon = _icon_for(pool, icon_en, action_type, label, c.weapon_type)
                # **`action` 必须留空**：它是"库里那一招的名字"，用来对倍率；
                # 而声骸/跳跃/闪避/裸切在库里根本没有对应条目。
                # 以前把展示文字塞进 `action`，导出后体检拿它去 `v_action` 里查，
                # 查不到就报 error 拦下剧本 —— 拖个声骸都开不了实战。
                # 合成动作的协奏按机制规则给（配表里没有它们的位置）：
                # 极限闪避固定 +10；声骸 0；跳跃/处决/裸切都不耗不回。
                SYN_CONCERT = {"dodge": 10.0}
                cats.append({"label": label, "items": [{
                    "label": label, "type": action_type,
                    "motion": 0.0, "icon": icon,
                    "concert": SYN_CONCERT.get(action_type, 0.0)}]})

            characters.append({
                "en": en, "cn": c.name_cn, "element": c.element or "",
                "color": ELEMENT_COLOR.get(c.element or "", "#6B7C93"),
                # 只有 8 个角色有真头像（avatar.png）。试过拿 intro.png 兜底，
                # 但那是变奏的**技能图标**（白描剪影），放进人物格子像加载失败，
                # 不如统一的"元素色 + 名字首字"干净。真头像要单独补一批。
                "avatar": pool.add(
                    os.path.join(ICON_DIR, icon_en, "character", "avatar.png"), 72),
                "cats": cats,
            })
    finally:
        conn.close()
    return {
        # 时长表由外壳注入（见 build_payload 的说明）；不传就是兜底值
        "durations": dict(durations or FALLBACK_DURATIONS),
        "char_durations": dict(char_durations or {}),
        "icons": pool.dump(),
        "characters": characters,
    }


HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>排轴编辑器</title><style>__CSS__</style></head>
<body>
<div class="app">
  <aside class="side">
    <div class="brand">排轴编辑器</div>
    <div id="pick"><button id="btnPick" class="big">＋ 选择配队</button>
      <p class="hint">选 3 个角色，展开分类把动作拖到右边时间轴上</p></div>
    <!-- 动作搜索：技能名/段数/形态关键词/描述全文都能搜。
         61 个角色 × 每个十几个动作，光靠眼睛找"哪一段蓄力"太难。 -->
    <input id="sideQ" class="side-q" type="search" placeholder="搜动作：蓄力 / 机兵 / 第2段 …">
    <div id="cards"></div>
  </aside>
  <main class="main">
    <div class="bar">
      <button id="btnOpen">打开</button>
      <button id="btnImport">导入文件</button>
      <span class="sep"></span>
      <button id="btnSave" class="primary">保存到项目</button>
      <button id="btnRuntime">导出运行时剧本</button>
      <button id="btnExport">导出编辑器 JSON</button>
      <span class="sep"></span>
      <button id="btnClear">清空</button>
      <span class="sep"></span>
      <!-- 循环起点：以前只藏在右键菜单里，没人发现得了。
           它决定运行时剧本的切分点，切错不会报错，只是每轮重放启动轴。 -->
      <label class="cut-in">启动
        <input id="cutIn" type="number" min="0" step="1" value="0">
        <span id="cutOut" class="cut-out">循环 —</span> 步
      </label>
      <span id="stat" class="stat"></span>
      <span class="tip">左栏拖进来 = 追加到末尾 · 下方表格拖行 = 调顺序 · 双击方块删除 · 右键设循环起点</span>
    </div>
    <div class="chart">
      <div class="stage" id="stage"></div>
      <div class="ticks" id="ticks"></div>
      <div id="lanes"></div>
      <div class="legend" id="legend"></div>
    </div>
    <div class="table" id="table">
      <div class="thead">
        <span>#</span><span>角色</span><span>动作</span>
        <span>标记</span><span class="num">倍率</span><span class="num">协奏</span>
      </div>
      <div class="notice" id="notice"></div>
      <div class="tbody" id="rows"></div>
    </div>
    <div class="empty" id="emptyHint">左边选好角色后，把动作拖到上面的时间轴</div>
    <input type="file" id="fileIn" accept=".json" hidden>
  </main>
</div>

<div class="menu" id="menu"></div>

<div class="mask" id="mask">
  <div class="modal">
    <div class="modal-h"><b>选择配队</b><span class="hint">点角色填入当前槽位</span>
      <button id="btnClose" class="x">✕</button></div>
    <div class="slots" id="slots"></div>
    <div class="search"><input id="q" placeholder="搜角色名 / 英文名"></div>
    <div class="grid" id="grid"></div>
    <div class="modal-f"><button id="btnDone" class="primary">完成</button></div>
  </div>
</div>

<div class="mask" id="maskOpen">
  <div class="modal narrow">
    <div class="modal-h"><b>打开项目里的轴</b><span class="hint" id="openHint"></span>
      <button id="btnOpenClose" class="x">✕</button></div>
    <div class="list" id="routineList"></div>
  </div>
</div>
<script>const P = __DATA__;const SERVER = __SERVER__;__JS__</script>
</body></html>"""

CSS = """
:root{--bg:#12161d;--panel:#1B2029;--lane:#232A35;--text:#E6E8EC;
      --muted:#8A94A6;--line:#2C3542;--gold:#E8C88C}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--text);overflow:hidden;
     font-family:system-ui,-apple-system,'Microsoft YaHei',sans-serif;font-size:13px}
.app{display:flex;height:100vh}
.side{width:300px;flex:0 0 300px;background:var(--panel);border-right:1px solid var(--line);
      display:flex;flex-direction:column;overflow-y:auto}
.brand{padding:18px 18px 12px;font-size:15px;font-weight:600;letter-spacing:.5px}
#pick{padding:8px 18px 24px}
.big{width:100%;padding:14px;background:transparent;color:var(--gold);
     border:1px dashed var(--gold);border-radius:10px;font-size:14px;cursor:pointer}
.big:hover{background:rgba(232,200,140,.08)}
.hint{color:var(--muted);font-size:12px;line-height:1.7;margin:10px 0 0}
.card{border-top:1px solid var(--line);padding:10px 12px}
.card-h{display:flex;align-items:center;gap:10px}
.av{border-radius:8px;object-fit:cover;background:var(--lane);flex:0 0 auto}
.fb{display:flex;align-items:center;justify-content:center;border-radius:8px;font-weight:600}
.nm{flex:1;min-width:0}
.nm b{display:block;font-size:13px;font-weight:500}
.nm span{color:var(--muted);font-size:11px}
.rm{background:none;border:none;color:var(--muted);cursor:pointer;font-size:14px;padding:4px}
.rm:hover{color:var(--text)}
details{margin:5px 0 0}
summary{cursor:pointer;color:var(--muted);font-size:12px;padding:4px 2px;list-style:none}
summary::-webkit-details-marker{display:none}
summary:before{content:'\\25B8';display:inline-block;width:12px;transition:transform .12s}
.need{color:#E8A33C;font-size:11px;margin-left:4px}
.give{color:#6FA38C;font-size:11px;margin-left:4px}
details[open]>summary:before{transform:rotate(90deg)}
.items{display:flex;flex-direction:column;gap:2px;padding:4px 0 4px 14px}
.it{display:flex;align-items:center;gap:8px;padding:3px 6px;border-radius:7px;
    background:var(--lane);cursor:grab;border:1px solid transparent}
.it:hover{border-color:var(--gold)}
.it .ic{width:26px;height:26px;border-radius:5px;object-fit:contain;flex:0 0 auto}
.it .nm2{flex:1;min-width:0;font-size:11.5px;white-space:nowrap;overflow:hidden;
         text-overflow:ellipsis}
.it .mo{color:var(--muted);font-size:11px;font-variant-numeric:tabular-nums}
.main{flex:1;display:flex;flex-direction:column;min-width:0}
.bar{display:flex;align-items:center;gap:10px;padding:12px 18px;border-bottom:1px solid var(--line)}
.side-q{width:100%;box-sizing:border-box;margin:6px 0 8px;padding:5px 9px;font-size:11.5px;
        background:var(--bg);border:1px solid var(--line);color:var(--text);border-radius:6px}
.side-q:focus{outline:none;border-color:var(--gold)}
.it.auto{opacity:.55;cursor:default}
.it.auto .au{font-size:9.5px;color:var(--muted);border:1px solid var(--line);
             border-radius:3px;padding:0 3px;margin-left:auto}
.side-q::placeholder{color:var(--muted)}
.cut-in{display:flex;align-items:center;gap:5px;font-size:11.5px;color:var(--muted)}
.cut-in input{width:52px;background:var(--bg);border:1px solid var(--line);color:var(--text);
              border-radius:5px;padding:2px 5px;font-size:11.5px;text-align:right;
              font-variant-numeric:tabular-nums}
.cut-in input:focus{outline:none;border-color:var(--gold)}
.cut-out{color:var(--muted)}
.bar button{background:var(--lane);color:var(--text);border:1px solid var(--line);
            border-radius:7px;padding:6px 12px;font-size:12px;cursor:pointer}
.bar button:hover{border-color:var(--gold);color:var(--gold)}
.bar button:disabled{opacity:.38;cursor:not-allowed;border-color:var(--line);color:var(--text)}
.bar .sep{width:1px;height:18px;background:var(--line);flex:0 0 auto}
.bar .primary{background:var(--gold);color:#1B2029;border-color:var(--gold);font-weight:600}
.bar .primary:hover{color:#1B2029;filter:brightness(1.08)}
.bar .primary:disabled{background:var(--lane);color:var(--text);border-color:var(--line)}
.stat{color:var(--gold);font-size:12px;margin-left:6px}
.tip{color:var(--muted);font-size:11px;margin-left:auto}
.chart{flex:0 0 auto;padding:10px 18px 0}
/* 启动轴 / 循环轴 的分区带。位置和 .ticks/.lane 同一个左缩进，否则和方块对不齐 */
.stage{position:relative;height:16px;margin:8px 0 0 106px;border-radius:4px;overflow:hidden;
       display:none;background:var(--lane);border:1px solid var(--line)}
.stage.on{display:block}
.stage .seg{position:absolute;top:0;bottom:0}
.stage .seg.op{background:rgba(232,200,140,.20)}
.stage .seg.lp{background:rgba(107,140,176,.26)}
.stage span{position:absolute;top:0;bottom:0;line-height:16px;font-size:10px;
            color:var(--text);padding:0 6px;white-space:nowrap;pointer-events:none}
.stage .cut{position:absolute;top:0;bottom:0;width:2px;background:var(--gold)}
.ticks{position:relative;height:20px;margin-left:106px;border-bottom:1px solid var(--line)}
.ticks span{position:absolute;top:2px;color:var(--muted);font-size:11px;transform:translateX(-50%)}
.row{display:flex;align-items:center;height:44px}
.who{width:106px;flex:0 0 106px;display:flex;align-items:center;gap:7px;font-size:12px}
.who .av{width:22px;height:22px}
.who .fb{width:22px;height:22px;font-size:10px}
.lane{position:relative;flex:1;height:52px;background:var(--lane);border-radius:6px;cursor:pointer}
/* 横轴只画**节奏**：谁在场、什么时候切人、大招落在哪一格。
   90 步 / 41 秒压进 1000px，每步只有 11px —— 放图标和文字必然糊成一团。
   方块的**高度表示动作重量**（普攻矮、大招高），一眼看出爆发点在哪。
   明细在下面的纵表里，这里一个字都不写。 */
.blk{position:absolute;bottom:4px;border-radius:4px;cursor:grab;
     border:1px solid rgba(0,0,0,.2);padding:0;overflow:hidden}
.blk.drag{opacity:.35}
.tr.drag{opacity:.45}
/* 标记按钮：并(parallel) / 长(hold) / 锁(uncancellable) */
.flags{display:flex;gap:3px}
.flg{font-size:10px;line-height:1;padding:3px 5px;border-radius:4px;cursor:pointer;
     border:1px solid var(--line);background:transparent;color:var(--muted)}
.flg:hover{border-color:var(--gold)}
.flg.on{border-color:var(--gold);color:var(--gold);background:rgba(232,200,140,.16)}
.flg.off{opacity:.3}
/* 拖到行的上半/下半 = 插到它前面/后面。用边框当指示线，
   比"瞄准两行之间的缝"宽容得多 */
.tr.drop-before{box-shadow:inset 0 2px 0 var(--gold)}
.tr.drop-after{box-shadow:inset 0 -2px 0 var(--gold)}
.tr[draggable="true"]{cursor:grab}
.blk:hover{outline:1px solid var(--gold);z-index:2}
.blk.on{outline:2px solid var(--gold);z-index:3}
.legend{display:flex;gap:16px;margin:8px 0 0 106px;color:var(--muted);font-size:12px}
.legend i{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:5px}

/* 纵表：一步一行。90 步的明细只能这么放，横轴放不下。 */
.table{flex:1;min-height:0;display:flex;flex-direction:column;
       margin:10px 18px 0;border-top:1px solid var(--line)}
.thead,.tr{display:grid;grid-template-columns:38px 54px minmax(0,1fr) 84px 72px 66px;
           gap:10px;align-items:center}
.thead{padding:7px 10px;color:var(--muted);font-size:11px;
       border-bottom:1px solid var(--line);flex:0 0 auto}
.thead .num{text-align:right}
.tbody{flex:1;overflow-y:auto;padding:2px 0 40px}
.tr{padding:2px 10px;border-radius:5px;font-size:12px;cursor:pointer;
    border-left:2px solid transparent}
.tr:hover{background:var(--lane)}
.tr.on{background:rgba(232,200,140,.13);border-left-color:var(--gold)}
.tr.start{border-left-color:rgba(232,200,140,.5)}
.tr .n{color:var(--muted);font-size:11px;font-variant-numeric:tabular-nums}
.tr .who{width:auto;flex:none;gap:5px;font-size:11px;color:var(--muted)}
.tr .who i{width:6px;height:6px;border-radius:2px;display:inline-block;flex:0 0 auto}
.tr .act{display:flex;align-items:center;gap:7px;min-width:0}
.tr .act img{width:22px;height:22px;object-fit:contain;display:block}
/* 角标压在图标右下角。常态攻击八条动作共用一张武器通用图，全靠它区分。 */
.icw{position:relative;flex:0 0 auto;display:inline-block;line-height:0}
.icw .tg{position:absolute;right:-3px;bottom:-2px;font-style:normal;
         font-size:8.5px;line-height:1;padding:1px 2px;border-radius:3px;
         background:rgba(10,13,19,.88);color:var(--gold);font-weight:700}
.it .icw{width:26px;height:26px;display:inline-flex;align-items:center;justify-content:center}
.tr .act .noimg{width:22px;height:22px;border-radius:4px;flex:0 0 auto;
                display:flex;align-items:center;justify-content:center;
                font-size:9px;font-weight:600}
.tr .act b{font-weight:400;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tr .act b.unbound{color:#6B7C93}          /* 名字是糊的，不是警告，别用橙色 */
.notice{display:none;margin:8px 10px 0;padding:8px 10px;border-radius:7px;
        background:rgba(232,163,60,.10);border:1px solid rgba(232,163,60,.28);
        color:#E8A33C;font-size:11.5px;line-height:1.6;flex:0 0 auto}
.tr .act .vtag{font-size:10px;color:var(--muted);border:1px solid var(--line);
               border-radius:3px;padding:0 3px;flex:0 0 auto}
.tr .m{text-align:right;color:var(--muted);font-variant-numeric:tabular-nums;font-size:11px}
.tr .c{text-align:right;font-variant-numeric:tabular-nums;font-size:11px;color:#6FA38C}
.tr .c.zero{color:var(--muted)}
.tr .vtag.warn{color:#E8A33C;border-color:rgba(232,163,60,.45)}
.empty{color:var(--muted);font-size:13px;text-align:center;padding:40px 0}
.mask{position:fixed;inset:0;background:rgba(4,6,9,.72);display:none;
      align-items:center;justify-content:center;z-index:20}
.mask.on{display:flex}
.modal{width:660px;max-height:82vh;background:var(--panel);border:1px solid var(--line);
       border-radius:14px;display:flex;flex-direction:column;overflow:hidden}
.modal-h{display:flex;align-items:center;gap:10px;padding:14px 18px;border-bottom:1px solid var(--line)}
.modal-h .hint{margin:0;flex:1}
.x{background:none;border:none;color:var(--muted);font-size:15px;cursor:pointer}
.slots{display:flex;gap:10px;padding:14px 18px}
.slot{flex:1;height:62px;border:1px dashed var(--line);border-radius:10px;
      display:flex;align-items:center;gap:8px;padding:8px;cursor:pointer}
.slot.on{border-color:var(--gold);background:rgba(232,200,140,.06)}
.slot .av{width:34px;height:34px}
.slot .fb{width:34px;height:34px;font-size:14px}
.slot .ph{color:var(--muted);font-size:12px}
.search{padding:0 18px 8px}
.search input{width:100%;background:var(--lane);border:1px solid var(--line);color:var(--text);
              border-radius:8px;padding:8px 10px;font-size:12px;outline:none}
.grid{flex:1;overflow-y:auto;padding:6px 18px 14px;display:grid;
      grid-template-columns:repeat(auto-fill,minmax(92px,1fr));gap:8px}
.cell{display:flex;flex-direction:column;align-items:center;gap:6px;padding:8px 4px;
      border:1px solid var(--line);border-radius:10px;cursor:pointer;background:var(--lane)}
.cell:hover{border-color:var(--gold)}
.cell.sel{border-color:var(--gold);background:rgba(232,200,140,.1)}
.cell img{width:48px;height:48px;border-radius:10px;object-fit:cover}
.cell .fb2{width:48px;height:48px;border-radius:10px;display:flex;align-items:center;
           justify-content:center;font-size:17px;font-weight:600}
.cell span{font-size:11.5px;text-align:center;line-height:1.2}
.modal-f{padding:12px 18px;border-top:1px solid var(--line);text-align:right}
.primary{background:var(--gold);color:#1B2029;border:none;border-radius:8px;
         padding:8px 20px;font-size:13px;font-weight:600;cursor:pointer}
.modal.narrow{width:520px}
.list{flex:1;overflow-y:auto;padding:8px 12px 14px}
.ritem{display:flex;align-items:center;gap:10px;padding:9px 10px;border-radius:8px;
       cursor:pointer;border:1px solid transparent}
.ritem:hover{border-color:var(--gold);background:rgba(232,200,140,.06)}
.ritem b{font-weight:500;font-size:13px}
.ritem span{color:var(--muted);font-size:11px}
.ritem .grow{flex:1;min-width:0}
.menu{position:fixed;z-index:40;display:none;background:var(--panel);border:1px solid var(--line);
      border-radius:8px;padding:4px;min-width:168px;box-shadow:0 10px 28px rgba(0,0,0,.5)}
.menu.on{display:block}
.menu .mh{padding:5px 10px 4px;color:var(--muted);font-size:11px}
.menu button{display:block;width:100%;text-align:left;background:none;border:none;
             color:var(--text);font-size:12px;padding:7px 10px;border-radius:6px;cursor:pointer}
.menu button:hover{background:var(--lane);color:var(--gold)}
"""

JS = """
const el = s => document.querySelector(s);
let team = [null, null, null];
let steps = [];                 // {char: 槽位, type, action, label, motion, icon}
let pickSlot = 0;
let loopFrom = 0;               // 从第几步开始循环（0 起），见 renderStage
let curName = '';               // 当前编辑的轴名（保存/导出时当默认值）
let aliases = {};               // 槽位简称 {"1":"爱"} —— 丢了悬浮窗就显示槽位号
//: 剧本里的布尔标记。和 storage/contracts.py 的 KNOWN_FLAGS 一一对应，
//: 少认一个就是"打开老轴再保存，这个标记没了"。
const FLAGS = ['parallel', 'hold', 'uncancellable', 'force_general'];
const COLORS = ['#E8C88C', '#6B8CB0', '#5F8A79'];
// 时长表由 Python 注入（外壳从 director.read_durations() 取），
// 这里的兜底值只在注入失败时用 —— 那样时间轴宽度只是示意图。
const DUR = P.durations || {basic:290, heavy:700, skill:520, ult:1100, echo:520,
                            execution:600, jump:280, dodge:320, intro:500, swap:500};
const CHAR_DUR = P.char_durations || {};

const initials = cn => cn.replace(/·.*$/, '').slice(0, 1);
// `dur(step)` 而不是 `dur(type)`：**剧本单步的 duration_ms 优先级最高**，
// 其次是角色级覆盖，最后才是类型默认值。以前只按类型查，
// 用户给某一步单独调过时长也看不出来。
function defaultDur(step) {
  const c = P.characters[team[step.char]];
  const per = c && CHAR_DUR[c.en];
  if (per && per[step.type] != null) return per[step.type];
  return DUR[step.type] || 300;
}
function dur(step) {
  if (step && step.duration_ms != null && step.duration_ms !== '' && +step.duration_ms >= 0) {
    return +step.duration_ms;
  }
  return defaultDur(step);
}
// 图标是**下标**不是 data URI（同一张图只内联一次，见 Python 侧的 _Icons）。
// `-1` = 没有图。判空必须写 `>= 0`：0 是合法下标，`if (icon)` 会把它当成空。
const ICONS = P.icons;
const pic = i => ICONS[i] || '';
// 动作 → 图标下标 的反查表。打开已有轴时要靠它把图标补回来 ——
// 编辑器格式不存图标（那是展示，不是数据），但重新渲染要它。
const ICON_INDEX = {};
P.characters.forEach(c => c.cats.forEach(cat => cat.items.forEach(it => {
  const key = c.en + '|' + it.action;
  if (!(key in ICON_INDEX)) ICON_INDEX[key] = it.icon;
})));
const iconOf = (en, action) => {
  const k = en + '|' + action;
  return (k in ICON_INDEX) ? ICON_INDEX[k] : -1;
};
// 协奏产出。配表里只有变奏(+10)和解放(+20)写明，别的都是 0。
// 老剧本没有 action，按**类型**兜底 —— 类型是确定的（变奏就是回 10），
// 这不算猜。没有这一层的话，打开老轴整列都是"—"，像是没算。
const CONCERT_BY_ACTION = {}, CONCERT_BY_TYPE = {};
P.characters.forEach(c => c.cats.forEach(cat => cat.items.forEach(it => {
  const v = it.concert || 0;
  if (!v) return;
  CONCERT_BY_ACTION[c.en + '|' + it.action] = v;
  CONCERT_BY_TYPE[c.en + '|' + it.type] = v;
})));
function concertOf(en, action, type){
  return CONCERT_BY_ACTION[en + '|' + action]
      || CONCERT_BY_TYPE[en + '|' + type] || 0;
}
// 缺图时的短角标。**比截断的动作名清楚得多**：34px 宽的方块里
// "普攻·爱弥斯第三段"只能露出"普攻·"，而 "A3" 一眼就知道是普攻第三段。
// 素材本身就缺（dodge 全库 0 张、echo 45 个目录里有 39 个是空的），
// 与其显示空白，不如给个能读的记号。
const TYPE_TAG = {basic: 'A', heavy: '重', skill: 'E', ult: 'R', echo: '声',
                  execution: 'F', intro: '变', swap: '切', jump: '跳', dodge: '闪'};
const CN_NUM = '一二三四五六七';
function tagOf(it){
  const lb = it.label || '';
  // 常态攻击在游戏里只给一张**武器通用图**，所以角标必须能区分八条动作：
  // 普攻 1~4 段 / 空中 / 重击两段蓄力 / 闪避反击。只写 "A" 就全一样了。
  if (/闪避反击/.test(lb)) return '反';
  if (/空中攻击/.test(lb)) return '空';
  if (/重击/.test(lb)) {
    const m = lb.match(/[一二三四]段/);
    return '重' + (m ? CN_NUM.indexOf(m[0][0]) + 1 : '');
  }
  if (it.type === 'basic' || it.type === 'heavy') {
    const m = lb.match(/第([一二三四五六七])段/);
    if (m) return 'A' + (CN_NUM.indexOf(m[1]) + 1);
  }
  const t = TYPE_TAG[it.type] || '?';
  if (it.variant) return t + it.variant;
  return t;
}
function face(c, size){
  if (c.avatar >= 0) return `<img class="av" style="width:${size}px;height:${size}px" src="${pic(c.avatar)}">`;
  return `<div class="fb" style="width:${size}px;height:${size}px;font-size:${Math.round(size*0.42)}px;`
       + `background:${c.color}22;color:${c.color}">${initials(c.cn)}</div>`;
}

// ---------- 左栏：三个角色 + 折叠动作树（内容来自数据库） ----------
// 左栏搜索关键词。渲染时按它过滤动作，不动数据。
let sideQuery = "";

function renderSide(){
  el('#pick').style.display = team.every(v => v === null) ? 'block' : 'none';
  const box = el('#cards'); box.innerHTML = '';
  team.forEach((idx, slot) => {
    if (idx === null) return;
    const c = P.characters[idx];
    const card = document.createElement('div');
    card.className = 'card';
    card.innerHTML = `<div class="card-h">${face(c, 34)}
        <div class="nm"><b>${c.cn}</b><span>${c.element} · 槽位 ${slot + 1}</span></div>
        <button class="rm" title="移出配队">✕</button></div>`;
    card.querySelector('.rm').onclick = () => {
      team[slot] = null;
      steps = steps.filter(s => s.char !== slot);
      renderSide(); render();
    };
    const cats = document.createElement('div');
    c.cats.forEach((cat, ci) => {
      const d = document.createElement('details');
      const parts = [];
      if (cat.grants && cat.grants.length) parts.push("给 " + cat.grants.join("/"));
      if (cat.lasting && cat.lasting.length) parts.push(cat.lasting.join("/"));
      const badge = parts.length ? ` <span class="give">${parts.join(" · ")}</span>` : "";
      // 搜索时按 label/action/desc 全文过滤，但**保留原始下标** ——
      // 拖拽要靠 data-i 回查 `cat.items[i]`，用过滤后的下标会拖错动作。
      const q = (sideQuery || "").trim().toLowerCase();
      const rows = cat.items.map((it, i) => [it, i]).filter(([it]) =>
        !q || `${it.label || ""} ${it.action || ""} ${it.desc || ""}`.toLowerCase().includes(q));
      if (!rows.length) return;                    // 这个分类一条都不匹配，整块不显示
      const head = q ? `${cat.label}（${rows.length}/${cat.items.length}）`
                     : `${cat.label}（${cat.items.length}）`;
      d.innerHTML = `<summary>${head}${badge}</summary>
        <div class="items">${rows.map(([it, i]) => {
          const tag = tagOf(it);
          const icon = it.icon >= 0
            ? `<span class="icw"><img class="ic" src="${pic(it.icon)}"><i class="tg">${esc(tag)}</i></span>`
            : `<div class="fb" style="width:26px;height:26px;font-size:10px;
                 background:${c.color}22;color:${c.color}">${esc(tag)}</div>`;
          const tip = `${it.action}${it.motion ? " · " + it.motion + "%" : ""}`
                    + (cat.skill ? `\n【${cat.skill}】` : "")
                    + (it.desc ? `\n${it.desc}` : "");
          // 自动触发的招式（震谐响应这类）**不能拖进轴**：它没有按键，
          // 拖进去 Director 会等一个永远不来的键，实战直接卡死。
          const autoTip = it.auto
            ? "\n\n【自动触发】这招不需要按键，前置条件满足时自己发生，排轴时不用放它"
            : "";
          return `<div class="it${it.auto ? ' auto' : ''}" draggable="${!it.auto}"
                       data-slot="${slot}" data-cat="${ci}" data-i="${i}"
                       title="${tip}${autoTip}">
                    ${icon}<span class="nm2">${it.label}</span>
                    ${it.auto ? '<span class="au">自动</span>' : ''}
                    ${it.motion ? `<span class="mo">${it.motion}%</span>` : ''}</div>`;
        }).join('')}</div>`;
      cats.appendChild(d);
    });
    card.appendChild(cats);
    box.appendChild(card);
  });
  box.querySelectorAll('.it').forEach(node => {
    node.addEventListener('dragstart', e => {
      const c = P.characters[team[+node.dataset.slot]];
      const item = c.cats[+node.dataset.cat].items[+node.dataset.i];
      e.dataTransfer.setData('text/plain',
        JSON.stringify({kind: 'new', slot: +node.dataset.slot, item}));
      e.dataTransfer.effectAllowed = 'copy';
    });
  });
}

// ---------- 时间轴 ----------
function layout(){
  let t = 0; const out = [];
  steps.forEach(s => { const d = dur(s); out.push({s, start: t, end: t + d}); t += d; });
  return {rows: out, total: t || 1};
}
//: 横轴方块的高度（轨道高度的百分比）。表达"这一招有多重"：
//: 普攻矮、大招几乎顶满 —— 90 步密排时，光看起伏就知道爆发点在哪。
// **像素，不是百分比**。以前这里是 `30 / 46 / 88` 然后拼成 `height: 30%`，
// 落在 36px 的泳道里就是 11px 的细条 —— 鼠标根本点不准，更别说拖。
// 现在的值要能塞进 52px 的泳道（`.lane` 的高度），并且最小 26px 保证可点。
const BLK_H = {basic: 26, heavy: 30, skill: 34, ult: 44, execution: 36,
               echo: 28, intro: 30, swap: 30, jump: 24, dodge: 24};
//: 标记按钮：`[flag, 短名, 悬浮说明]`。
//: `parallel`（并）= 和上一步同时按，运行时会开第二条时间轴；
//: `hold`（长）= 长按才认，短按不算；
//: `uncancellable`（锁）= 这一步没打完不能被打断。
const FLAG_BTNS = [
  ['parallel', '并', '和上一步同时按（前一步要是重击/长按，并行才真的触发）'],
  ['hold', '长', '长按才算，短按不推进'],
  ['uncancellable', '锁', '这一步没打完不能被打断'],
];
let sel = -1;                   // 当前选中的步（横轴和纵表共用）

function render(){
  const {rows, total} = layout();
  const lanes = el('#lanes'); lanes.innerHTML = '';
  team.forEach((idx, slot) => {
    if (idx === null) return;
    const c = P.characters[idx];
    const row = document.createElement('div');
    row.className = 'row';
    row.innerHTML = `<div class="who">${face(c, 22)}${c.cn}</div>
      <div class="lane" data-slot="${slot}"></div>`;
    lanes.appendChild(row);
  });
  rows.forEach((r, i) => {
    const lane = lanes.querySelector(`.lane[data-slot="${r.s.char}"]`);
    if (!lane) return;
    const b = document.createElement('div');
    b.className = 'blk' + (i === sel ? ' on' : '');
    b.dataset.i = i;
    b.draggable = true;
    b.style.left = (r.start / total * 100) + '%';
    b.style.width = Math.max(0.6, (r.end - r.start) / total * 100) + '%';
    b.style.height = (BLK_H[r.s.type] || 28) + 'px';
    b.style.background = COLORS[r.s.char % 3];
    b.title = `${i + 1}. ${r.s.label} · ${dur(r.s)}ms · ${(r.start/1000).toFixed(2)}s`;
    b.addEventListener('click', () => select(i, true));
    b.addEventListener('dragstart', e => {
      e.dataTransfer.setData('text/plain', JSON.stringify({kind: 'move', from: i}));
      b.classList.add('drag');
    });
    b.addEventListener('dragend', () => b.classList.remove('drag'));
    b.addEventListener('dblclick', () => { steps.splice(i, 1); if (sel >= steps.length) sel = -1; render(); });
    b.addEventListener('contextmenu', e => {
      e.preventDefault();
      openLoopMenu(e.clientX, e.clientY, i);
    });
    lane.appendChild(b);
  });
  el('#ticks').innerHTML = ticks(total);
  el('#stat').textContent = steps.length ? `${steps.length} 步 · ${(total/1000).toFixed(1)}s` : '';
  el('#emptyHint').style.display = steps.length ? 'none' : 'block';
  el('#table').style.display = steps.length ? 'flex' : 'none';
  el('#legend').innerHTML = team.map((idx, slot) => idx === null ? '' :
    `<span><i style="background:${COLORS[slot%3]}"></i>${P.characters[idx].cn}</span>`).join('');
  renderStage(total);
  renderTable();
  syncCutInputs();
}

// 顶部"循环起点"控件的回显。三种状态各自对应一段文案：
//   0      → 整条都循环（没有启动轴）
//   步数   → 全程启动轴（不循环）
//   其它   → 启动 N 步 + 循环 M 步
function syncCutInputs(){
  const box = el('#cutIn'), out = el('#cutOut');
  if (!box) return;
  box.max = steps.length;
  box.value = loopFrom;
  if (loopFrom >= steps.length) out.textContent = '不循环';
  else if (loopFrom <= 0) out.textContent = `循环 ${steps.length}`;
  else out.textContent = `循环 ${steps.length - loopFrom}`;
}

// ---------- 纵表：一步一行 ----------
// 横轴压缩到一屏就没法读细节了（90 步每步 11px），所以明细全放这里：
// 序号、谁、动作名、倍率、协奏。点一行 → 横轴对应方块高亮。
function renderTable(){
  const box = el('#rows');
  box.innerHTML = steps.map((s, i) => {
    const c = P.characters[team[s.char]];
    if (!c) return '';
    const tag = tagOf(s);
    // 有图也叠角标：普攻八条动作共用同一张通用图，不叠角标就分不出第几段
    const icon = s.icon >= 0
      ? `<span class="icw"><img src="${pic(s.icon)}"><i class="tg">${esc(tag)}</i></span>`
      : `<span class="noimg" style="background:${c.color}22;color:${c.color}">${esc(tag)}</span>`;
    // 老剧本很多步没有 action（黑话时代只存了"普攻"两个字）。标出来，
    // 不然资源列不动会让人以为算错了 —— 其实是不知道这一步是哪招。
    const vtag = s.variant ? `<span class="vtag">${esc(s.variant)}</span>` : '';
    const loose = s.bound === false ? ' unbound' : '';
    const loopMark = i === loopFrom && loopFrom > 0 && loopFrom < steps.length;
    const cls = 'tr' + (i === sel ? ' on' : '') + (loopMark ? ' start' : '');
    const short = aliases[s.char + 1] || initials(c.cn);
    return `<div class="${cls}" data-i="${i}" draggable="true">
      <span class="n">${i + 1}${loopMark ? ' ⟲' : ''}</span>
      <span class="who"><i style="background:${COLORS[s.char % 3]}"></i>${esc(short)}</span>
      <span class="act">${icon}<b class="nm2${loose}">${esc(s.label || s.action || '（未绑定动作）')}</b>${vtag}</span>
      <span class="flags">${FLAG_BTNS.map(([f, cn, why]) => {
        // 切人步不能并行（解析器 W007）—— 按钮置灰而不是隐藏，
        // 隐藏会让人以为"这个功能不存在"
        const no = f === 'parallel' && (s.type === 'intro' || s.type === 'swap');
        const on = (s.flags || []).includes(f);
        return `<button class="flg${on ? ' on' : ''}${no ? ' off' : ''}"
                        data-flag="${f}" ${no ? 'disabled' : ''}
                        title="${no ? '切人不能并行' : why}">${cn}</button>`;
      }).join('')}</span>
      <span class="m">${s.motion ? s.motion + '%' : '—'}</span>
      <span class="c${s.concert ? '' : ' zero'}">${s.concert ? '+' + s.concert : '—'}</span>
    </div>`;
  }).join('');
  // 标记按钮：点一下切换，只重画表格（不重画左栏，避免闪烁）
  box.querySelectorAll('.flg').forEach(btn => {
    btn.onclick = e => {
      e.stopPropagation();          // 别触发整行的"选中"
      const i = +btn.closest('.tr').dataset.i;
      const f = btn.dataset.flag;
      if (btn.disabled) return;
      const list = steps[i].flags || (steps[i].flags = []);
      const at = list.indexOf(f);
      if (at >= 0) list.splice(at, 1); else list.push(f);
      renderTable();
    };
  });

  box.querySelectorAll('.tr').forEach(tr => {
    tr.onclick = () => select(+tr.dataset.i, false);

    // ---- 表格行拖拽排序 ----
    //
    // 这是**唯一**能精确调顺序的地方。泳道上拖是"追加到末尾"
    // （那里按鼠标 x 算落点是灾难：方块连续铺满，落哪全看运气）。
    //
    // 拖到某行的**上半 / 下半**决定插在它前面还是后面 ——
    // 比"拖到两行之间的 1px 缝里"好瞄准得多。
    tr.addEventListener('dragstart', e => {
      e.dataTransfer.setData('text/plain', JSON.stringify({kind: 'move', from: +tr.dataset.i}));
      e.dataTransfer.effectAllowed = 'move';
      tr.classList.add('drag');
    });
    tr.addEventListener('dragend', () => {
      tr.classList.remove('drag');
      box.querySelectorAll('.drop-before,.drop-after').forEach(n =>
        n.classList.remove('drop-before', 'drop-after'));
    });
    tr.addEventListener('dragover', e => {
      e.preventDefault();
      const r = tr.getBoundingClientRect();
      const after = e.clientY > r.top + r.height / 2;
      tr.classList.toggle('drop-after', after);
      tr.classList.toggle('drop-before', !after);
    });
    tr.addEventListener('dragleave', () =>
      tr.classList.remove('drop-before', 'drop-after'));
    tr.addEventListener('drop', e => {
      e.preventDefault();
      e.stopPropagation();          // 别让泳道那层接走
      let p; try { p = JSON.parse(e.dataTransfer.getData('text/plain')); } catch { return; }
      if (p.kind !== 'move') return;
      const r = tr.getBoundingClientRect();
      let to = +tr.dataset.i + (e.clientY > r.top + r.height / 2 ? 1 : 0);
      if (p.from < to) to -= 1;     // 先删后插，下标要补偿
      if (to === p.from) return;
      const [moved] = steps.splice(p.from, 1);
      steps.splice(to, 0, moved);
      // 选中跟着走，否则光标停在一个和内容无关的序号上
      sel = to;
      render();
    });
  });
  // 逐行贴"未绑定"等于没贴（90 步里 73 步都是），改成顶部一句汇总
  const loose = steps.filter(s => s.bound === false).length;
  const note = el('#notice');
  note.textContent = loose
    ? `${loose} / ${steps.length} 步没绑定具体动作 —— 这条轴来自黑话时代，` +
      `倍率算不出来。从左边把动作拖进来替换，或在库里对上名字。`
    : '';
  note.style.display = loose ? 'block' : 'none';
}

function select(i, scrollTable){
  sel = i;
  document.querySelectorAll('.tr.on').forEach(x => x.classList.remove('on'));
  document.querySelectorAll('.blk.on').forEach(x => x.classList.remove('on'));
  const tr = document.querySelector(`.tr[data-i="${i}"]`);
  if (tr) {
    tr.classList.add('on');
    if (scrollTable) tr.scrollIntoView({block: 'nearest'});
  }
  const blk = document.querySelector(`.blk[data-i="${i}"]`);
  if (blk) blk.classList.add('on');
}

// ---------- 循环起点（启动轴 / 循环轴的分界） ----------
// `loopFrom` = 从第几步开始循环（0 起），和 storage/contracts.py 的 Routine 同义：
//   loopFrom = 0       整条都循环（没有启动轴）
//   loopFrom = 步数     全程启动轴（不循环）
// 编辑这一步是必须的：运行时剧本是两段数组，切分点错了不会报错，
// 只是每次循环都从头重放启动轴 —— 打起来像"提示卡住不动"。
function cutMs(){
  return steps.slice(0, Math.max(0, Math.min(loopFrom, steps.length)))
              .reduce((a, s) => a + dur(s), 0);
}
function renderStage(total){
  const st = el('#stage');
  if (!steps.length) { st.className = 'stage'; st.innerHTML = ''; return; }
  st.className = 'stage on';
  const pct = n => (n / total * 100).toFixed(3) + '%';
  const cut = cutMs();
  let h = '';
  if (loopFrom >= steps.length) {
    h += `<div class="seg op" style="left:0;right:0"></div>
          <span style="left:0">全程启动轴 · 不循环（${steps.length} 步）</span>`;
  } else if (loopFrom <= 0) {
    h += `<div class="seg lp" style="left:0;right:0"></div>
          <span style="left:0">整条都循环（${steps.length} 步）</span>`;
  } else {
    h += `<div class="seg op" style="left:0;width:${pct(cut)}"></div>
          <div class="seg lp" style="left:${pct(cut)};right:0"></div>
          <div class="cut" style="left:${pct(cut)}"></div>
          <span style="left:0">启动 ${loopFrom} 步</span>
          <span style="left:${pct(cut)}">循环 ${steps.length - loopFrom} 步</span>`;
  }
  st.innerHTML = h;
}
function openLoopMenu(x, y, i){
  const s = steps[i];
  const items = [
    [`从这一步开始循环（第 ${i + 1} 步起）`, () => { loopFrom = i; render(); }],
    ['不循环（全程启动轴）', () => { loopFrom = steps.length; render(); }],
    ['取消分界（整条都循环）', () => { loopFrom = 0; render(); }],
  ];
  const d = el('#menu');
  d.innerHTML = `<div class="mh">${i + 1}. ${s.label || s.action}</div>` +
    items.map((it, k) => `<button data-k="${k}">${it[0]}</button>`).join('');
  d.classList.add('on');
  const w = 200, h = 40 + items.length * 30;
  d.style.left = Math.min(x, innerWidth - w - 8) + 'px';
  d.style.top = Math.min(y, innerHeight - h - 8) + 'px';
  d.querySelectorAll('button').forEach(btn => {
    btn.onclick = () => { d.classList.remove('on'); items[+btn.dataset.k][1](); };
  });
}
document.addEventListener('mousedown', e => {
  const d = el('#menu');
  if (d.classList.contains('on') && !d.contains(e.target)) d.classList.remove('on');
});
function ticks(total){
  const s = total / 1000, step = s <= 10 ? 1 : (s <= 30 ? 5 : 10);
  let out = '', sec = 0;
  while (sec * 1000 <= total) {
    out += `<span style="left:${(sec*1000/total*100).toFixed(2)}%">${sec}s</span>`;
    sec += step;
  }
  return out;
}
function bindDrop(){
  const host = el('#lanes');
  host.addEventListener('dragover', e => e.preventDefault());
  host.addEventListener('drop', e => {
    e.preventDefault();
    let p; try { p = JSON.parse(e.dataTransfer.getData('text/plain')); } catch { return; }
    const laneEl = e.target.closest('.lane');
    if (!laneEl) return;

    // **从左侧拖进来 = 追加到末尾**，不看鼠标落在哪个 x。
    //
    // 以前按落点算插入位置（`x < (r.start+r.end)/2`），听起来"精准"，
    // 实际用起来是灾难：泳道里的方块是连续铺满的，鼠标落在哪完全靠运气，
    // 于是"拖 A3、A4、A2、A1"会变成 A3 A4 A2 A1 的乱序 ——
    // 而玩家心里想的就是"按顺序一个个放进来"。
    //
    // 想插到中间请用**下面的动作表拖行**（那个是显式排序，不会误触）。
    let at = steps.length;

    if (p.kind === 'new') {
      // 归属跟着动作走，不跟着泳道走 —— 赞妮的动作永远落在赞妮那行
      steps.splice(at, 0, {char: p.slot, type: p.item.type, action: p.item.action,
                           label: p.item.label, motion: p.item.motion,
                           icon: p.item.icon, variant: '', custom_icon: '',
                           concert: p.item.concert || 0, bound: true,
                           duration_ms: null, expected_events: [], flags: []});
    } else {
      // 拖的是**已有的方块**：挪到末尾（同样不看落点）。
      // 它在泳道里的位置本来就代表时间，想精确调顺序用下面的表格。
      const [moved] = steps.splice(p.from, 1);
      steps.push(moved);
    }
    render();
  });
}

// ---------- 配队弹窗 ----------
function openPicker(){
  pickSlot = team.findIndex(v => v === null);
  if (pickSlot < 0) pickSlot = 0;
  el('#mask').classList.add('on');
  el('#q').value = ''; drawSlots(); drawGrid('');
}
function drawSlots(){
  el('#slots').innerHTML = team.map((idx, i) => {
    const c = idx === null ? null : P.characters[idx];
    return `<div class="slot ${i === pickSlot ? 'on' : ''}" data-i="${i}">
      ${c ? face(c, 34) : ''}<span class="ph">${c ? c.cn : '空槽位'}</span></div>`;
  }).join('');
  el('#slots').querySelectorAll('.slot').forEach(s => {
    s.onclick = () => { pickSlot = +s.dataset.i; drawSlots(); };
  });
}
function drawGrid(q){
  const kw = q.trim().toLowerCase();
  el('#grid').innerHTML = P.characters.map((c, i) => {
    if (kw && !(c.cn.includes(kw) || c.en.toLowerCase().includes(kw))) return '';
    const tile = c.avatar >= 0 ? `<img src="${pic(c.avatar)}">`
      : `<div class="fb2" style="background:${c.color}22;color:${c.color}">${initials(c.cn)}</div>`;
    return `<div class="cell ${team.includes(i) ? 'sel' : ''}" data-i="${i}">
      ${tile}<span>${c.cn}</span></div>`;
  }).join('');
  el('#grid').querySelectorAll('.cell').forEach(cell => {
    cell.onclick = () => {
      const i = +cell.dataset.i;
      team = team.map(v => v === i ? null : v);
      team[pickSlot] = i;
      const next = team.findIndex(v => v === null);
      if (next >= 0) pickSlot = next;
      drawSlots(); drawGrid(el('#q').value); renderSide();
    };
  });
}

// ---------- 导入导出 ----------
// 编辑器格式**不是**运行时剧本：它多了 action/motion（给账本算伤害），
// 少了 next_char / 两段切分（运行时才知道）。中间那一步转换只在 Python 里做
// （storage/contracts.to_runtime）。所以「导出运行时剧本」必须走服务，
// 不在这里用 JS 再写一份 —— 两份转换逻辑一定会漂移，而且漂移时两边都不报错。
function payloadOf(name){
  const team_config = {};
  const al = {};
  team.forEach((idx, i) => {
    if (idx === null) return;
    const c = P.characters[idx];
    team_config[i + 1] = c.en;
    // 简称：老轴存过就用它，没存过按角色名首字补。
    // **空着不行** —— 运行时的悬浮窗会显示槽位号（"1"）而不是"爱"，
    // 不报错，只是看着像坏了。
    al[i + 1] = aliases[i + 1] || c.cn.replace(/·.*$/, '').slice(0, 1);
  });
  return {
    editor: 1, name,
    loop_from: loopFrom,
    // 开场在场的槽位 = 第一步是谁。写死 1 的话，从 2 号位起手的轴
    // 运行时会以为 1 号位在场，第一格提示就是错的（而且不报错）。
    initial_char: steps.length ? steps[0].char + 1 : 1,
    team_config, aliases: al,
    // 每一步都把 variant / custom_icon / duration_ms / flags 带回去。
    // 少带一个，保存之后运行时不会有任何报错，只是：
    //   parallel 没了 → 并行轨整个关掉，提示变慢
    //   variant 没了  → 图标退回通用图，重击看起来像普攻
    //   custom_icon 没了 → 手选的图标被 icon_for 的兜底值顶掉
    steps: steps.map(s => {
      const out = {
        char: P.characters[team[s.char]].en, type: s.type,
        action: s.action, motion: s.motion, label: s.label,
        custom_icon: s.custom_icon || '',
      };
      if (s.variant) out.variant = s.variant;
      if (s.duration_ms != null) out.duration_ms = s.duration_ms;
      if (s.expected_events && s.expected_events.length) out.expected_events = s.expected_events;
      (s.flags || []).forEach(f => { out[f] = true; });
      return out;
    }),
  };
}
function download(filename, obj){
  const blob = new Blob([JSON.stringify(obj, null, 2)], {type: 'application/json'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click(); URL.revokeObjectURL(a.href);
}
function exportJson(){
  download((curName || 'axis_editor') + '.editor.json', payloadOf(curName || '新轴'));
}
async function api(path, body){
  const opt = body === undefined ? {} :
    {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status));
  return j;
}
let flashTimer = null;
function flash(msg){
  const s = el('#stat');
  s.textContent = msg;
  clearTimeout(flashTimer);
  flashTimer = setTimeout(() => render(), 5000);
}
async function saveToProject(){
  if (!SERVER) return;
  if (!steps.length) { alert('轴是空的，先从左边拖几个动作进来'); return; }
  const name = (prompt('保存到项目，叫什么名字？', curName || '新轴') || '').trim();
  if (!name) return;
  try {
    const r = await api('/api/save', payloadOf(name));
    curName = name;
    flash(`已保存「${r.name}」· 启动 ${r.opener} 步 / 循环 ${r.loop} 步`);
  } catch (e) { alert('保存失败：' + e.message); }
}
async function exportRuntime(){
  if (!steps.length) { alert('轴是空的'); return; }
  const name = (prompt('运行时剧本的名字', curName || '新轴') || '').trim();
  if (!name) return;
  curName = name;
  try {
    const r = await api('/api/runtime', payloadOf(name));
    download(name + '.json', r.runtime);
    flash(`已导出运行时剧本 · 启动 ${r.opener} 步 / 循环 ${r.loop} 步`);
  } catch (e) { alert('导出失败：' + e.message); }
}
function applyEditor(d){
  team = [null, null, null];
  Object.keys(d.team_config || {}).forEach(k => {
    const i = P.characters.findIndex(c => c.en === d.team_config[k]);
    if (i >= 0) team[+k - 1] = i;
  });
  steps = (d.steps || []).map(s => {
    let slot = team.findIndex(v => v !== null && P.characters[v].en === s.char);
    if (slot < 0) slot = 0;
    return {
      char: slot, type: s.type, action: s.action, label: s.label || s.action,
      motion: s.motion || 0,
      icon: iconOf(s.char, s.action),
      concert: concertOf(s.char, s.action, s.type),
      // bound=false 是"这一步没绑到库里的具体动作"（黑话时代只存了"技能伤害"）。
      // 它和"这招确实 0 倍率"是两回事，界面要分开说，否则看着像算漏了。
      bound: s.bound !== false,
      // 这几项必须原样收着，保存时再原样吐回去（见 payloadOf 的注释）。
      variant: s.variant || '',
      custom_icon: s.custom_icon || '',
      duration_ms: s.duration_ms,
      expected_events: s.expected_events || [],
      flags: FLAGS.filter(f => s[f]),
    };
  });
  loopFrom = Math.max(0, Math.min(+d.loop_from || 0, steps.length));
  aliases = d.aliases || {};
  curName = d.name || '';
  renderSide(); render();
}
function importJson(file){
  const fr = new FileReader();
  fr.onload = () => {
    try { applyEditor(JSON.parse(fr.result)); }
    catch (err) { alert('这个文件读不出来：' + err.message); }
  };
  fr.readAsText(file);
}
async function openProject(){
  if (!SERVER) return;
  try {
    const r = await api('/api/routines');
    const box = el('#routineList');
    el('#openHint').textContent = r.routines.length ? `${r.routines.length} 条` : '';
    box.innerHTML = r.routines.length ? r.routines.map(x =>
      `<div class="ritem" data-n="${encodeURIComponent(x.name)}">
         <div class="grow"><b>${esc(x.name)}</b><br>
           <span>${esc(x.team || '未配置队伍')} · 启动 ${x.opener} / 循环 ${x.loop} 步</span></div>
       </div>`).join('')
      : `<div class="ritem"><span>项目里还没有轴。左边选角色，拖出动作后点「保存到项目」。</span></div>`;
    box.querySelectorAll('.ritem[data-n]').forEach(node => {
      node.onclick = async () => {
        const name = decodeURIComponent(node.dataset.n);
        try {
          const d = await api('/api/routine?name=' + encodeURIComponent(name));
          applyEditor(d.editor);
          el('#maskOpen').classList.remove('on');
          flash('已打开「' + name + '」');
        } catch (e) { alert('打不开：' + e.message); }
      };
    });
    el('#maskOpen').classList.add('on');
  } catch (e) { alert('读不到项目里的轴：' + e.message); }
}
function esc(s){
  return String(s == null ? '' : s).replace(/[&<>"]/g,
    c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
}

el('#btnPick').onclick = openPicker;
el('#btnClose').onclick = () => el('#mask').classList.remove('on');
el('#btnDone').onclick = () => { el('#mask').classList.remove('on'); renderSide(); render(); };
el('#q').oninput = e => drawGrid(e.target.value);
el('#btnExport').onclick = exportJson;
el('#sideQ').addEventListener('input', e => {
  sideQuery = e.target.value;
  renderSide();   // 只重画左栏：输入焦点在搜索框上，重画它不会失焦
});
el('#btnSave').onclick = saveToProject;
// 循环起点：输入就生效，不用点确定。夹到 [0, 步数]，
// 越界不报错（比如步数从 90 改成 3 之后输入框还留着 49）——
// 静默夹到边界比弹红框好，因为它只是个数字。
el('#cutIn').addEventListener('input', e => {
  const v = parseInt(e.target.value, 10);
  loopFrom = Number.isFinite(v) ? Math.max(0, Math.min(v, steps.length)) : 0;
  render();
});
el('#btnRuntime').onclick = exportRuntime;
el('#btnOpen').onclick = openProject;
el('#btnOpenClose').onclick = () => el('#maskOpen').classList.remove('on');
el('#btnClear').onclick = () => {
  if (!steps.length || confirm('清空这条轴？')) { steps = []; loopFrom = 0; aliases = {}; render(); }
};
el('#btnImport').onclick = () => el('#fileIn').click();
el('#fileIn').onchange = e => { if (e.target.files[0]) importJson(e.target.files[0]); e.target.value = ''; };
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  el('#mask').classList.remove('on');
  el('#maskOpen').classList.remove('on');
  el('#menu').classList.remove('on');
});
// 直接双击 HTML 打开（file://）时没有后端，「保存到项目」和「导出运行时剧本」
// 都做不了 —— 禁用并说清原因，比点了没反应好。
if (!SERVER) {
  ['#btnSave', '#btnRuntime', '#btnOpen'].forEach(s => {
    const b = el(s); b.disabled = true;
    b.title = '这个页面是直接打开的文件，连不上项目。请从主程序的「编辑轴」进入。';
  });
}
bindDrop(); renderSide(); render();
// 从主程序「编辑这条轴」进来时地址栏带 ?open=轴名，直接给打开
const openName = new URLSearchParams(location.search).get('open');
if (SERVER && openName) {
  api('/api/routine?name=' + encodeURIComponent(openName))
    .then(d => { applyEditor(d.editor); flash('已打开「' + openName + '」'); })
    .catch(e => alert('打不开「' + openName + '」：' + e.message));
}
"""


def render(payload: dict, server: bool = False) -> str:
    """
    `server=True` 表示这份页面是从本地服务打开的 —— 「保存到项目」「导出运行时剧本」
    才可用（它们要 POST 回 Python）。`file://` 打开的页面只能导出编辑器 JSON。

    替换顺序有讲究：`__DATA__` 必须**最后**替换。角色描述里可能正好含有
    `__JS__` / `__SERVER__` 这种字样，先替换数据会被后一步误伤。
    """
    data = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    page = (HTML.replace("__CSS__", CSS)
                .replace("__SERVER__", "true" if server else "false")
                .replace("__JS__", JS))
    return page.replace("__DATA__", data)


def write(out_path: str, durations: dict | None = None, server: bool = False) -> str:
    """`durations` 暂未使用 —— 时长走 JS 里的占位表，等标定完再统一接。"""
    page = render(build_payload(), server=server)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)
    return out_path
