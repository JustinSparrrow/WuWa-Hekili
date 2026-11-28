"""
鸣潮角色战斗数据库构建器 —— 把解包镜像里的技能数值抽成可计算的库。

为什么需要这个
--------------
Hekili 现有的 tools/factory/db/characters.json 只有元素、武器、稀有度这类
"给头像配颜色"用的资料，对写轴零价值。要判断一条轴能不能打出来，需要的是
动作级的数值：这一招回多少协奏能量、冷却多久、倍率多少、几段判定。

这些数据全在 static.nanoka.cc（和 icon_fetcher 用的是同一个解包镜像），
只是路径不同：

    {NANOKA}/ww/<版本>/character.json            65 个角色的索引
    {NANOKA}/ww/<版本>/zh/character/<数字id>.json  单角色全量数据（中文）
    {NANOKA}/ww/<版本>/en/character/<数字id>.json  英文版

单角色 JSON 里的 skill_trees 是关键，每个节点长这样：

    skill.type   "常态攻击" / "共鸣技能" / "共鸣解放" / "变奏技能" ...
    skill.level  { "普攻第一段伤害": {param: [[20 个等级的值]]},
                   "协奏能量回复":   {param: [["10", "10", ...]]},
                   "冷却时间":       {param: [["8", ...]]} }

type 是中文枚举，正好对上剧本里的 basic/skill/ult/intro/outro/forte，
不需要任何 NLP。level 里的参数名是结构化的，"按名字取数"就行。

为什么只要中文版
----------------
en 版的 type 是 "Normal Attack"，还要多一层映射，而且技能名、参数标签
全是英文，落到本项目（全中文语境）反而更麻烦。zh 版体积也小三分之一。
实测 zh 路径是 /zh/ 不是 /cn/，写错会 404。

两个必须处理的坑
----------------
1. 版本号硬编码在路径里（/ww/3.8/），3.7 就是 404。所以不能写死，得从
   站点页面 <script data-url="...ww/3.8/en/..."> 里读当前版本。
2. 限速很紧。连续请求会被直接断连（urllib 报 RemoteDisconnected，不是
   404），所以只能串行 + 请求间 sleep + 失败退避重试。

为什么原始 JSON 也要存一份
--------------------------
抽取层的 schema 一定会被现实修正两次以上。存了原始数据，改 schema 只需
重跑本地抽取（秒级）；不存就得重新下载 65 个文件（限速下十分钟起步，
还随时可能中途断）。_raw 目录可以随时删，删了只是失去这个便利。

用法
----
    python tools/factory/combat_fetcher.py --list           # 只看索引，不下载
    python tools/factory/combat_fetcher.py --limit 3        # 先试 3 个
    python tools/factory/combat_fetcher.py --char 琳奈       # 只抓一个
    python tools/factory/combat_fetcher.py                  # 全量（已存在的跳过）
    python tools/factory/combat_fetcher.py --overwrite      # 重抓
    python tools/factory/combat_fetcher.py --rebuild        # 只重跑抽取，不联网
    python tools/factory/combat_fetcher.py --show 琳奈       # 看落库结果
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
# 独立运行：就地向上找到项目根（含 main.py）并加入 import 路径，再复用统一根查找。
_root = HERE
while True:
    _root = os.path.dirname(_root)
    if os.path.exists(os.path.join(_root, "main.py")) or _root == os.path.dirname(_root):
        break
sys.path.insert(0, _root)

from hekili.utils.logger import log                        # noqa: E402
from hekili.utils.paths import repo_root                   # noqa: E402

# 数据跟着模块走：本文件在 axis/factory/，上一级就是 axis/。
# 不要用 project_root()——那是 hekili 的资源根，跟本模块无关。
AXIS_DIR = os.path.dirname(HERE)
# 拼音代号 / 英文名映射表仍留在 tools/factory/db：它是开发期产物，跨模块共用
TOOLS_DB = os.path.join(str(repo_root()), "tools", "factory", "db")

# ---------------------------------------------------------------- 常量

SITE = "https://ww.nanoka.cc"
CDN = "https://static.nanoka.cc"

# 站点对无 UA 的请求返回 403；有的 CDN 节点还看 Referer，一起带上
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"),
    "Referer": SITE + "/",
}

DB_DIR = TOOLS_DB
CODE_MAP_JSON = os.path.join(DB_DIR, "code_map.json")   # 中文名 -> 拼音代号

OUT_DIR = os.path.join(AXIS_DIR, "data", "combat")
RAW_DIR = os.path.join(OUT_DIR, "_raw")
CHAR_DIR = os.path.join(OUT_DIR, "characters")
INDEX_JSON = os.path.join(OUT_DIR, "index.json")

# 请求间隔：实测连发会断连，1.2s 比较稳，全量 65 个约 2 分钟
DELAY = 1.2
RETRIES = 4

# urllib 降级到 curl 只提示一次（模块级状态，避免每个文件都刷一行日志）
_CURL_WARNED = False

# skill.type 中文枚举 -> 剧本里的 slot（core/script_parser.py 的 action type）
SKILL_TYPE_MAP = {
    "常态攻击": "basic",
    "重击": "heavy",
    "共鸣技能": "skill",
    "共鸣解放": "ult",
    "变奏技能": "intro",
    "延奏技能": "outro",
    "共鸣回路": "forte",
    "固有技能": "passive",
    "谐度破坏": "tune_break",
}

# 元素 / 武器 的数字枚举。这两个表是从 65 个角色交叉验证出来的，无冲突：
# 拿索引里的数字 + characters.json 里的中文名批量对拍，每个数字只落到一个中文名。
ELEMENT_MAP = {1: "冷凝", 2: "热熔", 3: "导电", 4: "气动", 5: "衍射", 6: "湮灭"}
WEAPON_MAP = {1: "长刃", 2: "迅刀", 3: "佩枪", 4: "臂铠", 5: "音感仪"}

# 参数标签分类。顺序有讲究：先长后短，否则"共鸣能量"会被"能量"抢走，
# "协奏能量回复"会被"能量"抢走。另外同一概念在解包文本里有简写
# （"冷却时间" / "技能冷却"、"持续时间" / "持续时长"），所以用短词兜底。
PARAM_KINDS = [
    ("协奏能量", "concert"),
    ("共鸣能量", "energy"),
    ("冷却", "cd"),
    ("耐力", "sta"),
    ("持续", "duration"),
    ("伤害", "dmg"),
    ("倍率", "dmg"),
]

_CUS_RE = re.compile(r"\{Cus:[^}]*\}")
_TAG_RE = re.compile(r"<[^>]{1,200}>")
_MULT_OK = re.compile(r"^[\d.+*]+$")


# ---------------------------------------------------------------- 清洗

def clean_text(s: str | None) -> str:
    """
    去掉解包文本里的富文本标记，只留人话。

    <color=Highlight>颜料</color>  ->  颜料
    <te href=150904>颜料</te>      ->  颜料
    {Cus:Ipt,Touch=Tap PC=Press}   ->  （删掉，这是键位提示，不进库）
    """
    if not s:
        return ""
    s = _CUS_RE.sub("", s)
    s = _TAG_RE.sub("", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def classify_param(label: str) -> str:
    """按标签名判断这个参数是干嘛的。判不出来就归 other，后面人工认领。"""
    for key, kind in PARAM_KINDS:
        if key in label:
            return kind
    return "other"


def parse_multiplier(text: str) -> dict | None:
    """
    解析倍率表达式，拆出段数和总倍率。

        "43.35%"              -> hits 1, total 43.35
        "27.95%*2"            -> hits 2, total 55.90
        "26.35%+26.35%+26.35%" -> hits 3, total 79.05
        "38.00%+7.60%*5+50.66%" -> hits 7, total 126.66

    段数（hits）就是剧本里 a*3 的那个 3，也是"这一招打几下"的唯一可靠来源。
    非倍率字符串（"25"、"1.80%" 这种单值）也能解析，调用方按 kind 决定要不要用。
    """
    if not isinstance(text, str):
        return None
    # 注意是 replace 不是 rstrip：多段表达式长这样 "13.10%*7"，
    # 百分号在中间，只去尾部会把 *7 前面的 % 留下来，正则直接不匹配。
    s = text.replace("%", "").strip()
    if not s or not _MULT_OK.match(s):
        return None
    hits = 0
    total = 0.0
    parts = []
    for term in s.split("+"):
        term = term.strip()
        if not term:
            continue
        try:
            if "*" in term:
                base, count = term.split("*", 1)
                base_f, count_i = float(base), int(count)
                hits += count_i
                total += base_f * count_i
                parts.append({"v": base_f, "n": count_i})
            else:
                base_f = float(term)
                hits += 1
                total += base_f
                parts.append({"v": base_f, "n": 1})
        except ValueError:
            return None
    if not parts:
        return None
    return {"hits": hits, "total": round(total, 4), "parts": parts}


# ---------------------------------------------------------------- 网络

def _request_curl(url: str) -> bytes:
    """
    用系统 curl 子进程发请求 —— 这是默认通道，不是兜底。

    为什么：2026-11 实测 static.nanoka.cc 对 urllib 的请求持续超时
    （ReadTimeout / RemoteDisconnected），同一个 URL 换成 curl 秒过。
    差别在 TLS 指纹和连接方式，服务端按指纹限速，改 header 改不掉。
    所以默认走 curl，只有在系统没有 curl 时才退回 urllib。

    为什么用临时文件而不是 -w 拼在 stdout 后面：body 是多行 JSON，
    状态码拼在尾部后没法可靠切分（rfind 换行会切掉最后一行）。
    -o 写文件、-w 只吐状态码，两者互不干扰。
    """
    exe = shutil.which("curl")
    if not exe:
        raise RuntimeError("系统里没有 curl")
    last = ""
    for attempt in range(RETRIES):
        with tempfile.NamedTemporaryFile(delete=False, suffix=".curl") as tf:
            tmp = tf.name
        try:
            proc = subprocess.run(
                [exe, "-s", "-m", "180", "--compressed",
                 "-A", HEADERS["User-Agent"],
                 "-H", f"Referer: {HEADERS['Referer']}",
                 "-o", tmp, "-w", "%{http_code}", url],
                capture_output=True,
            )
            code = proc.stdout.decode("ascii", "replace").strip()
            body = b""
            if os.path.exists(tmp):
                with open(tmp, "rb") as f:
                    body = f.read()
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass

        # 关键：curl 被 -m 截断时 https_code 仍然是 200（响应头早就到了），
        # 只有退出码能反映"传输没完成"。不查它就会拿到半截 JSON。
        if proc.returncode != 0:
            if proc.returncode == 22:      # curl 22 = HTTP 4xx/5xx（-f 才触发）
                raise urllib.error.HTTPError(url, int(code or 0), "HTTP error", None, None)
            last = f"exit{proc.returncode}/http{code or '000'}"
            log.debug(f"curl 中断 {last}（第 {attempt + 1} 次）：{url}")
            time.sleep(2.0 + attempt * 1.5)
            continue

        if code == "200" and body:
            return body
        if code == "404":
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        last = code or "000"
        log.debug(f"curl {last}（第 {attempt + 1} 次）：{url}")
        time.sleep(2.0 + attempt * 1.5)
    raise RuntimeError(f"curl 拿不到（最后一次 {last}）：{url}")


def _request(url: str) -> bytes:
    """带退避重试的 GET。默认 curl，没装 curl 才用 urllib。"""
    if shutil.which("curl"):
        return _request_curl(url)

    global _CURL_WARNED
    if not _CURL_WARNED:
        log.warning("系统没装 curl，退回 urllib（可能因指纹限速持续超时）")
        _CURL_WARNED = True

    last = None
    for attempt in range(RETRIES):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read()
        except (urllib.error.URLError, urllib.error.HTTPError, OSError) as exc:
            last = exc
            if isinstance(exc, urllib.error.HTTPError) and exc.code == 404:
                raise
            time.sleep(2.0 + attempt * 1.5)
    raise RuntimeError(f"请求失败（试了 {RETRIES} 次）：{url} -> {last}")


def fetch_json(url: str):
    return json.loads(_request(url).decode("utf-8"))


def detect_version() -> str:
    """
    读站点页面里内嵌的 data-url，把当前版本号抠出来。

    页面是 SvelteKit 渲染的，数据请求地址写在
        <script type="application/json" data-url="https://static.nanoka.cc/ww/3.8/en/character/1509.json">
    这个属性里。所以只需要拉一次页面，就能知道现在线上是哪个版本，
    不用猜、也不用在代码里写死。
    """
    html = _request(SITE + "/character/1509").decode("utf-8", "replace")
    m = re.search(r"static\.nanoka\.cc/ww/([\d.]+)/", html)
    if not m:
        raise RuntimeError("没能从站点页面里解析出版本号，请用 --version 手动指定")
    return m.group(1)


# ---------------------------------------------------------------- 抽取

def _num(v):
    """把 "10" / "43.35%" 转成 float；解析不出就原样返回字符串，别丢数据。"""
    if not isinstance(v, str):
        return v
    try:
        return float(v.rstrip("%").strip())
    except ValueError:
        return v


def extract_params(level: dict | None) -> list:
    """
    把 skill.level 那坨 {序号: {name, param}} 摊平成列表。

    param 是双层数组（[[20 个等级的值]]），个别技能有多组，所以取第一组
    并保留全部 20 个等级 —— 升级、共鸣链加等级都要用到，只存 lv10 以后得重抓。
    """
    if not level:
        return []
    out = []
    for key in sorted(level.keys(), key=lambda k: int(k) if str(k).isdigit() else 0):
        item = level.get(key) or {}
        label = item.get("name") or ""
        rows = item.get("param") or []
        values = rows[0] if rows and isinstance(rows[0], list) else []
        kind = classify_param(label)
        # 有些伤害条目的标签里没有"伤害"二字：「普攻·幻光折跃·第1段」
        # 「绮彩巡游·闪避反击」。它们的值仍然是百分比倍率，按值补判一次，
        # 但要把治疗/回复类排除掉——那些也带 %，却不是伤害。
        if kind == "other" and len(values) > 9 and "%" in str(values[9]):
            if not any(k in label for k in ("治疗", "回复", "护盾", "吸血", "消耗")):
                kind = "dmg"
        rec = {"label": label, "kind": kind, "values": values}
        if values:
            rec["lv10_num"] = _num(values[9]) if len(values) > 9 else None
            if kind == "dmg" and len(values) > 9:
                rec["mult_lv10"] = parse_multiplier(values[9])
        out.append(rec)
    return out


def extract_traits(raw: dict) -> list:
    """
    突破自带属性（暴击提升 1.20% 之类）。

    这些节点的 skill.type 是 None、level 是空的，光看名字像是噪音，
    但算伤害时要加进去。单独收一块，别跟技能混在一起。
    """
    out = []
    for _, node in (raw.get("skill_trees") or {}).items():
        sk = node.get("skill") or {}
        if sk.get("type"):
            continue
        name = sk.get("name") or ""
        vals = sk.get("param") or []
        if not name or not vals:
            continue
        out.append({"name": name, "value": vals[0] if vals else None})
    return out


def extract(raw: dict, code: str | None, version: str) -> dict:
    """把 nanoka 的原始 JSON 抽成战斗模型。只留跟"能不能打出来/打多少"有关的字段。"""
    skills = []
    for node_id, node in sorted(
        (raw.get("skill_trees") or {}).items(),
        key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0,
    ):
        sk = node.get("skill") or {}
        stype = sk.get("type")
        if not stype or stype not in SKILL_TYPE_MAP:
            continue
        skills.append({
            "node": node_id,
            "slot": SKILL_TYPE_MAP[stype],
            "type": stype,
            "name": sk.get("name") or "",
            "desc": clean_text(sk.get("desc")),
            "params": extract_params(sk.get("level")),
        })

    chains = []
    for lv_key, ch in sorted(
        (raw.get("chains") or {}).items(),
        key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0,
    ):
        chains.append({
            "level": int(lv_key) if str(lv_key).isdigit() else lv_key,
            "name": ch.get("name") or "",
            "desc": clean_text(ch.get("desc")),
            "params": ch.get("param") or [],
        })

    lv90 = ((raw.get("stats") or {}).get("6") or {}).get("90") or {}
    tags = [t.get("name") for t in (raw.get("tag") or {}).values() if t.get("name")]

    return {
        "id": str(raw.get("id") or ""),
        "name": raw.get("name") or "",
        "code": code,
        "nick_name": raw.get("nick_name") or "",
        "rarity": raw.get("rarity"),
        "element": {"key": raw.get("element"), "name": ELEMENT_MAP.get(raw.get("element"))},
        "weapon": {"key": raw.get("weapon"), "name": WEAPON_MAP.get(raw.get("weapon"))},
        "tags": tags,
        "base_stats": {
            "hp": lv90.get("life"),
            "atk": lv90.get("atk"),
            "def": lv90.get("def"),
        },
        "skills": skills,
        "traits": extract_traits(raw),
        "chains": chains,
        "source": {
            "site": "static.nanoka.cc",
            "version": version,
            "lang": "zh",
            "url": f"{CDN}/ww/{version}/zh/character/{raw.get('id')}.json",
            "fetched_at": datetime.now().isoformat(timespec="seconds"),
        },
    }


# ---------------------------------------------------------------- 落盘

def _load_code_map() -> dict:
    try:
        with open(CODE_MAP_JSON, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def _load_name_map() -> dict:
    """中文名 -> 项目英文名。只给 --list 显示用，落库不依赖它。"""
    try:
        with open(os.path.join(DB_DIR, "name_map.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def _short(obj: dict) -> dict:
    """索引里只放定位信息，别把几十 KB 的技能详情塞进去。"""
    return {
        "id": obj["id"],
        "name": obj["name"],
        "code": obj.get("code"),
        "element": (obj.get("element") or {}).get("name"),
        "weapon": (obj.get("weapon") or {}).get("name"),
        "rarity": obj.get("rarity"),
        "skills": len(obj.get("skills") or []),
        "file": f"characters/{obj['name']}.json",
        "fetched_at": (obj.get("source") or {}).get("fetched_at"),
    }


def _save_raw(raw: dict) -> None:
    os.makedirs(RAW_DIR, exist_ok=True)
    with open(os.path.join(RAW_DIR, f"{raw.get('id')}.json"), "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False)


def build_all(version: str) -> dict:
    """
    扫 _raw 统一抽取落库。

    为什么要统一抽、而不是边下边抽：索引里有 4 组同名条目 —— 漂泊者的
    导电/气动/衍射/湮灭各有一个"皮肤重复"的 id（如 1604 和 1605），名字、
    技能名、每一级的数值完全一致，只有 icon/background/voices/skin 不同。
    边下边抽的话后一个会直接覆盖前一个的文件，而且不知道发生过覆盖。
    所以按名字分组，留 id 小的那份，其它在索引里标 alias_of。
    """
    if not os.path.isdir(RAW_DIR):
        print(f"没有原始缓存：{RAW_DIR}")
        return {}
    codes = _load_code_map()
    groups: dict[str, list] = {}
    for fn in sorted(os.listdir(RAW_DIR)):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(RAW_DIR, fn), encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        name = raw.get("name") or str(raw.get("id"))
        groups.setdefault(name, []).append(raw)

    os.makedirs(CHAR_DIR, exist_ok=True)
    index: dict = {}
    dup = 0
    for name, raws in groups.items():
        raws.sort(key=lambda r: int(r.get("id") or 0))
        obj = extract(raws[0], codes.get(name), version)
        with open(os.path.join(CHAR_DIR, f"{name}.json"), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
        index[str(obj["id"])] = _short(obj)
        for extra in raws[1:]:
            rec = _short(obj)
            rec["alias_of"] = str(obj["id"])
            rec["dup_id"] = str(extra.get("id"))
            index[str(extra.get("id"))] = rec
            dup += 1

    write_index(index, version)
    print(f"抽取 {len(groups)} 个角色，{dup} 条同名重复记作别名")
    return index


def write_index(index: dict, version: str) -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    payload = {
        "source": {
            "site": "static.nanoka.cc",
            "version": version,
            "lang": "zh",
            "built_at": datetime.now().isoformat(timespec="seconds"),
        },
        "count": len(index),
        "characters": dict(sorted(index.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0)),
    }
    with open(INDEX_JSON, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def load_index() -> dict:
    try:
        with open(INDEX_JSON, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {"characters": {}, "source": {}}


# ---------------------------------------------------------------- 命令

def cmd_list(version: str) -> None:
    idx = fetch_json(f"{CDN}/ww/{version}/character.json")
    codes = _load_code_map()
    en2cn = {v: k for k, v in _load_name_map().items()}
    rows = sorted(idx.items(), key=lambda kv: int(kv[0]))
    print(f"线上版本 {version}，共 {len(rows)} 个角色\n")
    print(f"{'id':>6}  {'英文名':<26} {'元素':<6} {'武器':<6} 中文名 / 拼音代号")
    print("-" * 74)
    for cid, v in rows:
        en = str(v.get("en"))
        cn = en2cn.get(en, "")
        print(f"{cid:>6}  {en[:26]:<26} "
              f"{ELEMENT_MAP.get(v.get('element'), '?'):<6} "
              f"{WEAPON_MAP.get(v.get('weapon'), '?'):<6} "
              f"{cn or '?'} / {codes.get(cn) or '-'}")
    print("\n提示：中文名来自 name_map.json，拼音代号来自 code_map.json。")
    print("      '?' 或 '-' 只是映射缺一条，不影响抓数值（落库时中文名以线上 JSON 为准）。")


def cmd_fetch(version: str, limit: int | None, only: str | None,
              overwrite: bool) -> None:
    idx = fetch_json(f"{CDN}/ww/{version}/character.json")

    targets = sorted(idx.items(), key=lambda kv: int(kv[0]))
    if only:
        hit = None
        for cid, v in targets:
            if only in (str(v.get("en")), str(cid)):
                hit = (cid, v)
                break
        if not hit:
            # 索引里没有中文名，--char 也可能给的是中文，得逐个开文件确认
            print(f"索引里没有 {only}，试按中文名找已落库的文件：")
            path = os.path.join(CHAR_DIR, f"{only}.json")
            if os.path.exists(path):
                print("  已存在，用 --overwrite 重抓")
            else:
                print("  没找到")
            return
        targets = [hit]
    if limit:
        targets = targets[:limit]

    total = len(targets)
    ok = skipped = failed = 0
    failures = []
    t0 = time.time()

    for i, (cid, meta) in enumerate(targets, 1):
        en = meta.get("en") or cid
        raw_path = os.path.join(RAW_DIR, f"{cid}.json")

        # 断点续传按 _raw 判断：它用数字 id 命名，比中文文件名稳
        if not overwrite and os.path.exists(raw_path):
            skipped += 1
            print(f"[{i}/{total}] {en:<24} 已缓存，跳过")
            continue

        try:
            raw = fetch_json(f"{CDN}/ww/{version}/zh/character/{cid}.json")
            _save_raw(raw)
            ok += 1
            print(f"[{i}/{total}] {en:<24} 下载 -> {raw.get('name')}")
        except Exception as exc:                      # noqa: BLE001
            failed += 1
            failures.append((cid, en, str(exc)[:80]))
            print(f"[{i}/{total}] {en:<24} 失败：{str(exc)[:80]}")
        time.sleep(DELAY)

    build_all(version)
    dt = time.time() - t0
    print(f"\n下载完成：新增 {ok}，缓存 {skipped}，失败 {failed}，用时 {dt:.0f}s")
    if failures:
        print("\n失败清单（重跑同一条命令会自动补）：")
        for cid, en, err in failures:
            print(f"  {cid} {en}: {err}")


def cmd_rebuild(version: str) -> None:
    """不联网，只用 _raw 里的缓存重新抽取。schema 改了就靠这个迭代（秒级）。"""
    build_all(version)


def cmd_show(name: str) -> None:
    path = os.path.join(CHAR_DIR, f"{name}.json")
    if not os.path.exists(path):
        # 也允许用数字 id / 拼音代号查；别名条目会指到主角色那份文件
        for cid, rec in (load_index().get("characters") or {}).items():
            if name in (cid, rec.get("code")):
                path = os.path.join(OUT_DIR, rec.get("file") or "")
                alias = rec.get("alias_of")
                if alias:
                    print(f"（{cid} 是 {alias} 的重复条目，显示主条目）\n")
                break
    if not os.path.exists(path):
        print(f"没找到 {name}")
        return
    with open(path, encoding="utf-8") as f:
        obj = json.load(f)
    print(f"{obj['name']}（{obj.get('code') or '无代号'}） "
          f"{obj['element']['name']} / {obj['weapon']['name']} / {obj['rarity']}★")
    print(f"定位：{'、'.join(obj.get('tags') or []) or '无'}")
    print(f"满级：HP {obj['base_stats']['hp']}  ATK {obj['base_stats']['atk']}  "
          f"DEF {obj['base_stats']['def']}")
    print(f"\n技能 {len(obj['skills'])} 个：")
    for sk in obj["skills"]:
        print(f"\n  [{sk['slot']}] {sk['name']}（{sk['type']}）")
        for p in sk["params"]:
            lv10 = p.get("values", [None] * 10)[9] if len(p.get("values") or []) > 9 else None
            mult = p.get("mult_lv10") or {}
            # 单段倍率写出来是废话（65.48% 就是 1 段），只有多段才值得标出来
            extra = f"  [{mult['hits']} 段, 合计 {mult['total']}%]" if mult.get("hits", 0) > 1 else ""
            print(f"      {p['kind']:<9} {p['label']:<22} Lv10={lv10}{extra}")
    if obj.get("chains"):
        print(f"\n共鸣链：")
        for ch in obj["chains"]:
            print(f"  {ch['level']}. {ch['name']}  {ch.get('params')}")


def main() -> None:
    ap = argparse.ArgumentParser(description="构建鸣潮角色战斗数据库")
    ap.add_argument("--list", action="store_true", help="只看线上索引，不下载")
    ap.add_argument("--limit", type=int, help="只抓前 N 个")
    ap.add_argument("--char", help="只抓指定角色（英文名或数字 id）")
    ap.add_argument("--overwrite", action="store_true", help="重抓已存在的")
    ap.add_argument("--rebuild", action="store_true", help="只用 _raw 缓存重抽，不联网")
    ap.add_argument("--show", metavar="中文名", help="打印已落库的角色摘要")
    ap.add_argument("--version", dest="version", help="手动指定版本号（默认自动探测）")
    args = ap.parse_args()

    if args.show:
        cmd_show(args.show)
        return

    version = args.version or detect_version()
    log.info(f"nanoka 版本 {version}")

    if args.rebuild:
        cmd_rebuild(version)
    elif args.list:
        cmd_list(version)
    else:
        cmd_fetch(version, args.limit, args.char, args.overwrite)


if __name__ == "__main__":
    main()
