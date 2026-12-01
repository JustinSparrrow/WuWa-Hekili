import os
import sys

from modules.hekili.utils.config_manager import config
from modules.hekili.utils.logger import log

#: 运行时动作类型 → `skill` 表的槽位。查不到 `skill.icon` 时走老的目录扫。
#:
#: `heavy` 归 `basic`（游戏里重击和普攻是同一个技能的不同分支）、
#: `execution` 归 `forte`（剧本叫"处决"，库里叫"共鸣回路"）。
#: `echo` / `jump` / `dodge` 不在表里 —— 它们不是技能，用通用图。
SLOT_OF_TYPE = {
    "basic": "basic", "heavy": "basic",
    "skill": "skill", "ult": "ult",
    "execution": "forte",
    "intro": "intro", "swap": "intro",
}

# 用于区分「缓存里存了 None」和「缓存里还没有这个 key」的哨兵对象
_MISS = object()


class AssetManager:
    """
    资源解析器：负责把「角色 + 动作 + 变体」翻译成具体的图标文件路径。

    性能设计（v1.1 优化重点）
    ------------------------
    悬浮窗每推进一格，就要为 4 个槽位各取一次技能图标和一次按键图标。
    旧实现每次都走 os.listdir + os.path.exists，单次推进约产生 8~12 次磁盘
    系统调用；连续普攻时每秒可推进数次，磁盘 IO 成为明显卡顿来源。

    现在所有解析结果都会被缓存：
      - `_icon_cache`   : 技能大图路径
      - `_button_cache` : 右下角按键小图路径
    缓存 key 里包含了 config 中参与判定的值（文件夹名 / 默认关键字 / 按键文件名），
    所以用户改了按键映射或素材映射后，key 自然会失配，无需手动清缓存。
    目录内容（新增 png）在运行期间不会变化；确需刷新时调用 `clear_cache()`。
    """

    # 共用同一颗物理键的动作：keymaps 里只登记了左边那个，右边要借。
    # 目前只有「重击」借「普攻」——游戏里都是攻击键，靠按住时长区分。
    KEY_FAMILY = {"heavy": "basic"}

    def __init__(self, asset_path=None, *, use_db=True):
        """
        :param asset_path: 图标目录。**默认走 `storage.connection.icons_dir()`**
                           （`data/icons/characters`），只在测试里显式传临时目录。
        :param use_db: 是否从数据库查图标索引。默认 True。
                       设为 False 时退回扫目录 —— 测试用临时目录造图时走这条，
                       也用于"库读不到"的容错路径。

        图标在 `data/` 下而不是 `hekili/assets/` 下：它是**入库数据的实体**，
        和 `video/`、`combat/` 平级。`assets/` 只留按键图标那种纯 UI 资源。
        """
        self.use_db = use_db
        if asset_path is not None:
            self.path = os.path.abspath(asset_path)
        else:
            from modules.storage.connection import icons_root
            self.path = str(icons_root())

        self.ui_path = self._ui_root()

        # 兼容新三目录布局（data/icons/{skills,avatars,general}）与测试临时目录旧布局
        if os.path.isdir(os.path.join(self.path, "skills")):
            self.icons_root = self.path
            self.skill_path = os.path.join(self.path, "skills")
            self.avatar_path = os.path.join(self.path, "avatars")
            self.general_path = os.path.join(self.path, "general")
        else:
            self.icons_root = os.path.dirname(self.path)
            self.skill_path = os.path.join(self.icons_root, "skills")
            self.avatar_path = os.path.join(self.icons_root, "avatars")
            self.general_path = os.path.join(self.path, "_general")

        self.weapon_map = {}
        self.load_mapping()
        self.folder_map = config.get("assets.folder_mapping", {})

        self._icon_cache = {}
        self._button_cache = {}
        self._skill_cache = {}
        self._avatar_files = None
        self._index_cache = None

    @staticmethod
    def _ui_root() -> str:
        """
        按键图标根（`app/assets/input`）—— 纯 UI 资源，跟**界面**走不跟模块走。

        打包后在 `_internal/app/assets/input`。
        以前它挂在 `hekili/assets/` 下面，但按键图标是界面资源，
        不该属于"连招提示"这个业务模块 —— 换掉 hekili 那套界面之后它还得在。
        """
        if getattr(sys, 'frozen', False):
            exe_root = os.path.dirname(sys.executable)
            return os.path.join(exe_root, "_internal", "app", "assets", "input")
        from modules.hekili.utils.paths import repo_root
        return os.path.join(str(repo_root()), "app", "assets", "input")

    # ------------------------------------------------------------------ 配置

    def load_mapping(self):
        """
        角色英文名 → 武器类型（英文）。

        **库优先**，`Character_Occupation.txt` 只补库里没有的条目。
        那份 txt 是素材工厂的副产物，改个角色就要重新生成，而且和库里的
        `weapon_type` 是两份数据 —— 迟早对不上（新角色进库但忘了跑工厂）。

        但 txt 不能直接删：测试用临时目录造 `TestChar=sword` 这类假角色，
        库里没有，全靠这份 txt 才能测到"通用库按武器细分"那条路径。
        """
        if self.use_db:
            try:
                from modules.hekili.utils import character_meta
                for en, info in character_meta.all_info().items():
                    w = info.get("weapon")
                    if w:
                        self.weapon_map[en] = w
                log.debug(f"已加载 {len(self.weapon_map)} 个角色武器映射（combat.db）")
            except Exception as e:                # noqa: BLE001
                log.error(f"加载角色武器映射失败（退回 txt）: {e}")
        self._load_mapping_from_txt()

    def _load_mapping_from_txt(self):
        """
        补读 txt。**用 setdefault**：库里的值优先，txt 只补空缺。

        反过来（txt 覆盖库）会让一个漏改的旧文件悄悄改掉武器类型，
        表现是"某个角色的普攻图标突然借错了武器"。
        """
        map_file = os.path.join(self.path, "Character_Occupation.txt")
        if not os.path.exists(map_file):
            return
        try:
            added = 0
            with open(map_file, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    for d in ["=", ":", "："]:
                        if d in line:
                            parts = line.split(d, 1)
                            k, v = parts[0].strip(), parts[1].strip()
                            if k not in self.weapon_map:
                                self.weapon_map[k] = v
                                added += 1
                            break
            if added:
                log.debug(f"txt 补充 {added} 个角色武器映射")
        except Exception as e:                    # noqa: BLE001
            log.error(f"加载角色武器映射失败: {e}")

    def clear_cache(self):
        """素材目录发生变化（如用素材工厂新增了图标）后调用，强制下次重新加载。"""
        self._icon_cache.clear()
        self._button_cache.clear()
        # `_skill_cache` 也要清：素材工坊换完图或重建库之后，
        # 之前查过（可能是 None）的结果会一直命中，新图永远不出现。
        self._skill_cache.clear()
        self._avatar_files = None
        self._index_cache = None

    # -------------------------------------------------------------- 图标索引

    def _icon_index(self) -> dict:
        """
        从数据库加载图标索引，一次全读进内存（几百行）。

        结构：`{中文名 | None: {category: [(file_name, rel_path), ...]}}`
        `None` 是通用库（`_general/`），`category` 可能是 `normal_attack/sword`
        这种带层级的路径。

        用**中文名**做键而不是 id：`SkillIcon.character` 就是中文名，
        而剧本传进来的是英文名（`Aemeath`），转换走 `character_meta.name_cn`，
        省得再维护一套 id 映射。

        **读不到库时返回空 dict**，调用方会退回扫目录 —— 打包漏库、
        库损坏、老版本没有这张表，这三种情况都不该让悬浮窗白屏。
        """
        if self._index_cache is not None:
            return self._index_cache
        if not self.use_db:
            self._index_cache = {}
            return self._index_cache

        index: dict = {}
        try:
            from modules.storage import dao
            for icon in dao.list_skill_icons():
                index.setdefault(icon.character, {}).setdefault(
                    icon.category, []).append((icon.file_name, icon.rel_path))
            for per in index.values():
                for cat in per:
                    per[cat].sort()
            n = sum(len(v) for per in index.values() for v in per.values())
            log.debug(f"图标索引加载：{n} 张（combat.db）")
        except Exception as e:                    # noqa: BLE001
            log.warning(f"图标索引读库失败，退回扫目录: {e}")
            index = {}

        self._index_cache = index
        return index

    def _files_of(self, char_name: str | None, category: str) -> list[tuple[str, str]]:
        """
        某个角色某个分类下的 `[(文件名, 相对路径)]`。

        `char_name=None` 表示通用库。库读不到时退回扫目录，保持老行为。
        """
        index = self._icon_index()
        if index:
            key = None
            if char_name:
                from modules.hekili.utils.character_meta import name_cn
                key = name_cn(char_name) or char_name
            hit = index.get(key, {}).get(category, [])
            if hit:
                return hit
            # **索引里没有这一项时也要扫盘**。
            # 以前是"表非空就完全信表" —— 一条脏数据（哪怕只是测试写进去的一行）
            # 就能让所有磁盘图集体失效，日志刷一屏"图标缺失"，而图明明在。
            # 一个索引的局部缺失不该升级成全局失效。
        return self._scan_dir(char_name, category)

    def _scan_dir(self, char_name, category) -> list[tuple[str, str]]:
        """兜底：直接扫磁盘（支持新 `general/` 与测试旧 `_general/`）。"""
        if char_name:
            d = os.path.join(self.path, char_name, category)
        else:
            d = os.path.join(self.general_path, category)
        if not os.path.isdir(d):
            return []
        out = []
        for f in sorted(os.listdir(d)):
            if f.lower().endswith(".png"):
                rel = os.path.relpath(os.path.join(d, f), self.icons_root)
                out.append((f, rel.replace(os.sep, "/")))
        return out

    def _pick(self, files: list[tuple[str, str]], variant=None,
              default_keyword=None) -> tuple[str | None, str, str]:
        if not files:
            return None, "missing", ""
        if variant:
            for name, rel in files:
                if variant.lower() in name.lower():
                    return self._abs(rel), "variant", rel
        if default_keyword:
            for name, rel in files:
                if default_keyword.lower() in name.lower():
                    return self._abs(rel), "keyword", rel
        return self._abs(files[0][1]), "first", files[0][1]

    def _abs(self, rel_path: str) -> str:
        """相对路径（相对 `data/icons`）→ 绝对路径。"""
        return os.path.join(self.icons_root, rel_path.replace("/", os.sep))

    # -------------------------------------------------------------- 基础查找


    # ---------------------------------------------------------------- 对外 API

    def get_icon_path(self, char_name, action_type, variant=None, force_general=False, custom_icon=None):
        """
        获取技能图标路径（带缓存）。

        强化版图标查找：支持跨文件夹自动降级
        查找顺序：角色专属文件夹 -> 跨文件夹兜底(重击找普攻) -> _general 通用库

        :return: 图标绝对路径；彻底找不到时为 None
        """
        return self.explain_icon_path(char_name, action_type, variant,
                                      force_general, custom_icon)["path"]

    def explain_icon_path(self, char_name, action_type, variant=None,
                          force_general=False, custom_icon=None):
        """
        与 get_icon_path 相同，但额外告诉你这张图是**怎么来的**。

        做轴的人最常遇到的问题不是"找不到图"，而是"图找错了但没人告诉我"。
        旧的查找逻辑在专属目录里挑不到合适变体时，会直接拿目录里排第一张，
        表面看是"有图"，实际可能是完全不相干的动作。

        :return: dict，含
                 path   : 绝对路径或 None
                 source : 命中来源
                          custom            剧本指定 custom_icon 且命中
                          exclusive:variant 专属目录 + 变体精确命中（最理想）
                          exclusive:keyword 专属目录 + 默认关键字命中
                          exclusive:first   专属目录 + 随便拿了第一张（可疑）
                          heavy_fallback    重击没有素材，借用普攻的图
                          general           掉到 _general 通用库
                          loose:first       角色目录下兜底随便一张
                          missing           完全没有
                 detail : 人话说明
        """
        # ① `skill.icon`：唯一权威来源
        #
        # 解包原文里每个技能都写着用哪张图（`SkillIconAimisi/SP_IconAimisiB1`），
        # 建库时落进了 `skill.icon`。以前靠目录名约定去猜，猜错了一大片：
        # `SP_Icon<代号>A1..A4` 被当成"普攻 1~4 段"，实际那四张是别的图，
        # 而普攻在游戏里只有一张按武器的通用图（`SkillIconNor/SP_IconNorKnife`）。
        #
        # `custom_icon` 存在时让位（作者手选的比规范重要）；
        # `force_general` 存在时也让位（"别用专属图"是明确指令）。
        # **`variant` 不让位**（v3.53 试过，改回来了）。
        #
        # 曾经的想法：`skill.icon` 每槽只有一张，带 variant 的步应该去旧图库取
        # `skill_3.png`。实际跑起来发现旧图库的 `skill_3.png` 是当年**猜后缀**
        # 猜出来的，根本不是"第 3 段"的图；而官方图（`SP_IconAimisiB1`）是确定的。
        # 让位等于用"来路不明的图"换掉"确定的图"，而且日志上看着还挺正常。
        #
        # 素材工坊裁变体图的需求是真的，但解法不该是让位给一个不可靠的图库 ——
        # 那是"给素材工坊的图加更高优先级"要解决的事，另开一轮。
        if not custom_icon and not force_general:
            hit = self._skill_icon_path(char_name, action_type)
            if hit:
                return {"path": hit, "source": "skill_icon",
                        "detail": f"{char_name} 的 {action_type}: 按 skill.icon 命中 "
                                  f"{os.path.basename(hit)}"}

        folder_name = self.folder_map.get(action_type, action_type)
        keyword = config.get(f"assets.default_filename.{action_type}", action_type)

        # 缓存 key 包含所有会影响解析结果的输入，配置改动会自动 miss
        cache_key = (char_name, folder_name, variant, keyword, force_general, custom_icon)
        cached = self._icon_cache.get(cache_key, _MISS)
        if cached is _MISS:
            cached = self._resolve_icon(char_name, action_type, folder_name, variant, keyword,
                                        force_general, custom_icon)
            self._icon_cache[cache_key] = cached

        path, source = cached
        return {"path": path, "source": source,
                "detail": self._explain_source(char_name, action_type, variant, source, path)}

    def get_avatar_path(self, char_name):
        """
        角色头像（优先 `data/icons/avatars/<英文名>.png`，兼容测试旧结构），没有返回 None。
        """
        if not char_name:
            return None
        key = ("avatar", char_name)
        if key in self._icon_cache:
            return self._icon_cache[key]

        folder = str(char_name).split(":")[0].strip()
        hit = None
        if os.path.isdir(self.avatar_path):
            direct = os.path.join(self.avatar_path, f"{folder}.png")
            if os.path.isfile(direct):
                hit = direct
            else:
                if self._avatar_files is None:
                    self._avatar_files = {
                        f.lower(): os.path.join(self.avatar_path, f)
                        for f in os.listdir(self.avatar_path)
                        if f.lower().endswith(".png")
                    }
                hit = self._avatar_files.get(f"{folder}.png".lower())
        if hit is None:
            legacy = os.path.join(self.path, folder, "character", "avatar.png")
            if os.path.isfile(legacy):
                hit = legacy
        self._icon_cache[key] = hit
        return hit

    def _skill_icon_path(self, char_name, action_type):
        """
        按 `skill.icon` 查扁平图库，返回绝对路径或 None。

        图库是 `data/icons/skills/<资源名>.png`，和旧的
        `characters/<英文名>/<分类>/` 并存 —— 新图优先，查不到（图还没抓、
        或者这个动作不是技能）时返回 None，交给老逻辑兜底。
        """
        slot = SLOT_OF_TYPE.get(action_type)
        if not slot or not char_name:
            return None

        key = (char_name, slot)
        if key in self._skill_cache:
            return self._skill_cache[key]

        path = None
        if self.use_db:
            try:
                from modules.storage import dao
                ref = dao.skill_icon(char_name, slot)
                if ref:
                    cand = os.path.join(self.skill_path, ref.rsplit("/", 1)[-1] + ".png")
                    if os.path.isfile(cand):
                        path = cand
            except Exception as e:                    # noqa: BLE001
                log.warning(f"按 skill.icon 查图失败（退回目录扫描）: {e}")

        self._skill_cache[key] = path
        return path

    @staticmethod
    def _explain_source(char_name, action_type, variant, source, path):
        """把来源代号翻译成一句人话，供审计工具直接展示。"""
        label = f"{char_name} 的 {action_type}"
        if variant:
            label += f"[{variant}]"
        base = os.path.basename(path) if path else ""

        if source == "custom":
            return f"{label}: 使用剧本指定的图标 {base}"
        if source == "exclusive:variant":
            return f"{label}: 专属目录精确命中 {base}"
        if source == "exclusive:keyword":
            return f"{label}: 专属目录按默认关键字命中 {base}"
        if source == "exclusive:first":
            return (f"{label}: 专属目录里没有匹配 {variant or '该动作'} 的图，"
                    f"取了第一张 {base} —— 可能是错的动作")
        if source == "heavy_fallback":
            return f"{label}: 没有重击素材，借用普攻图 {base}"
        if source == "general":
            return f"{label}: 掉到通用库 {base}（角色专属素材缺失）"
        if source == "loose:first":
            return f"{label}: 只在角色目录下兜底取了一张 {base}"
        return f"{label}: 没有找到任何可用图标，界面会退化为文字"

    def _resolve_icon(self, char_name, action_type, folder_name, variant, keyword,
                      force_general, custom_icon):
        """
        真正的磁盘查找逻辑，只在缓存未命中时执行。

        :return: (路径 或 None, 来源代号)，来源代号见 explain_icon_path 的说明
        """
        # 1. 剧本里写死了图标文件名：支持相对 icons_root 路径（skills/...）或旧单文件名
        if custom_icon:
            rel_cand = os.path.join(self.icons_root, custom_icon.replace("/", os.sep))
            if os.path.isfile(rel_cand):
                return rel_cand, "custom"
            skill_cand = os.path.join(self.skill_path, custom_icon)
            if os.path.isfile(skill_cand):
                return skill_cand, "custom"
            for cat in (folder_name, "normal_attack", "resonance_skill"):
                for name, rel in self._files_of(char_name, cat):
                    if name == custom_icon:
                        return self._abs(rel), "custom"
            log.warning(f"剧本指定的图标不存在: {char_name}/{custom_icon}，已改用自动查找")

        if not force_general:
            # 2. 角色专属
            path, kind, _ = self._pick(self._files_of(char_name, folder_name),
                                       variant, keyword)
            if path:
                return path, f"exclusive:{kind}"

            # 3. 跨目录降级：重击(heavy)没素材时，借用普攻的图
            if "heavy" in action_type or (variant and "heavy" in variant.lower()):
                path, kind, _ = self._pick(self._files_of(char_name, "normal_attack"),
                                           variant, "normal")
                if path:
                    return path, "heavy_fallback"

        # 4. 通用库 _general：普攻/重击再按武器类型细分
        general_cat = None
        if action_type in ("basic", "heavy"):
            weapon = self.weapon_map.get(char_name)
            if weapon:
                general_cat = f"normal_attack/{weapon}"
        else:
            general_cat = folder_name

        if general_cat:
            path, kind, _ = self._pick(self._files_of(None, general_cat),
                                       variant, keyword)
            if path:
                return path, "general"

        # 5. 最后兜底：角色目录下随便找一张（处决/闪避除外，它们宁可显示黑框）
        if not force_general:
            path, _, _ = self._pick(self._files_of(char_name, folder_name))
            if path and action_type not in ("execution", "dodge"):
                return path, "loose:first"

        log.warning(f"图标缺失: {char_name}-{action_type}-{variant} "
                    f"(force_general={force_general})，界面将退化为文字")
        return None, "missing"

    def get_button_path(self, action_type, target_index=None):
        """
        获取右下角「按键提示」小图路径（带缓存）。

        :param target_index: 切人动作的目标槽位(1/2/3)，用于区分十字键/数字键方向
        """
        device = config.get("settings.current_device", "xbox")

        lookup_key = action_type
        # 裸切(swap)和协奏切人(intro)在界面上是同一件事：显示"切到的那个人"。
        # 按键图也只有一套（intro_1/2/3），没有 swap_N。
        if action_type in ("intro", "swap") and target_index is not None:
            lookup_key = f"intro_{target_index}"

        # 先按精细 key 取，取不到再退回动作类型本身
        btn_filename = config.get(f"keymaps.{device}.{lookup_key}")
        if not btn_filename:
            btn_filename = config.get(f"keymaps.{device}.{action_type}")

        # 重击和普攻共用同一颗攻击键（鼠标左键 / 手柄 X），keymaps 里只登记了 basic，
        # 所以重击格以前右下角是空的 —— 提示「重击」却不告诉你按哪个键。
        if not btn_filename:
            family = self.KEY_FAMILY.get(action_type)
            if family:
                btn_filename = config.get(f"keymaps.{device}.{family}")

        if not btn_filename:
            return None

        # key 里带设备名和文件名，切设备 / 改映射后天然失效
        cache_key = (device, btn_filename)
        cached = self._button_cache.get(cache_key, _MISS)
        if cached is not _MISS:
            return cached

        path = os.path.join(self.ui_path, device, f"{btn_filename}.png")
        result = path if os.path.exists(path) else None
        self._button_cache[cache_key] = result
        return result
