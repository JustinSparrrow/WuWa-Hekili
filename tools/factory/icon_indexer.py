"""
扫技能图标，写进 `skill_icon` 表，并报告缺失。

为什么需要这个
--------------
图标文件由素材工厂下到 `data/icons/characters/<英文名>/<分类>/*.png`，
但**没有任何地方记录"谁有什么、谁缺什么"**。

结果是：
- 想知道某个角色是不是缺图，得挨个 ls
- 打包时不知道资源全不全
- 更隐蔽的：`AssetManager` 在目录里找不到匹配名字的图时会**兜底拿第一张**，
  这看着"有图"，其实拿的是别的技能的图，只有翻审计日志才看得出来

所以这张表不是给运行时查的（运行时直接扫目录更快更灵活），
是给**人和脚本**查的。

用法
----
    python -m tools.factory.icon_indexer            # 扫描 + 入库 + 出报告
    python -m tools.factory.icon_indexer --dry-run  # 只看报告，不写库
    python -m tools.factory.icon_indexer --missing  # 只列缺失项
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.storage import connect                      # noqa: E402

# 分类目录名，和 `pipelines/asset_factory/window.py` 的 CATEGORIES 一致。
# 不 import 那边是为了让这个脚本能独立跑（asset_factory 依赖 PySide6）。
CATEGORIES = (
    "normal_attack", "jump", "resonance_skill", "resonance_liberation",
    "echo", "character", "forte_circuit", "concerto_energy",
)
GENERAL = "_general"          # 全角色共用的图（协奏值）

from modules.storage.connection import icons_dir
ASSETS = icons_dir()

# assets 目录名和库里的英文名**不是同一套**：
#
#     库里 name_en（罗马音）      assets 目录（拼音）      中文
#     Hsin                      Xin                    心
#     Rebecca                   Libeika                丽贝卡
#     Aalto                     Qiushui                秋水
#     Zhezhi                    ZheZhi                 折枝
#
# 好在 `character.code` 就是拼音，忽略大小写能对上 8 个。
# 剩下对不上的手工兜底 —— 素材工厂当时起名时没统一过，别指望规则能猜全。
_ALIAS = {
    "luno": "尤诺",      # code 是 Younuo，素材目录写成 luno
}


def _log(msg: str) -> None:
    print(msg, flush=True)


def build_lookup(conn) -> tuple[dict, dict]:
    """
    建三套索引：`name_en` / `code` / 中文名，都指向 character_id。

    三级匹配是有顺序的：罗马音精确 → 拼音忽略大小写 → 中文名。
    只用其中一套都会漏掉一批（见上面的表）。
    """
    ds = conn.execute("SELECT MAX(id) FROM dataset").fetchone()[0]
    by_en: dict[str, int] = {}
    by_code: dict[str, int] = {}
    by_cn: dict[str, int] = {}
    for r in conn.execute(
            "SELECT id, name_cn, name_en, code FROM character WHERE dataset_id = ?",
            (ds,)):
        if r["name_en"]:
            by_en[r["name_en"]] = r["id"]
        if r["code"]:
            by_code[r["code"].lower()] = r["id"]
        if r["name_cn"]:
            by_cn[r["name_cn"]] = r["id"]
    return by_en, by_code, by_cn


def resolve(assets_name: str, by_en: dict, by_code: dict, by_cn: dict) -> int | None:
    """assets 目录名 → character_id。三级匹配，对不上返回 None。"""
    if assets_name in by_en:
        return by_en[assets_name]
    key = assets_name.lower()
    if key in by_code:
        return by_code[key]
    cn = _ALIAS.get(key)
    if cn:
        return by_cn.get(cn)
    return None


def scan(assets: Path = ASSETS) -> dict[str, dict[str, list[str]]]:
    """
    扫目录：`{目录名: {分类: [文件名, ...]}}`。

    两种结构：

        <角色英文名>/<分类>/*.png          一层，分类 = 文件夹名
        _general/<分类>[/<武器>]/*.png     可嵌套，分类 = 相对路径

    `_general/normal_attack/sword/` 这种按武器细分的层级要保留 ——
    通用普攻图是按武器类型分开的（长剑角色借不到拳套角色的图），
    拍平了就没法区分。

    只认 `.png`，和 AssetManager 的判据一致：那里也只挑 png，
    多扫进来的 jpg 会让"有图"和"能加载"对不上。
    """
    out: dict[str, dict[str, list[str]]] = {}
    if not assets.is_dir():
        return out

    for char_dir in sorted(assets.iterdir()):
        if not char_dir.is_dir():
            continue
        per_cat: dict[str, list[str]] = {}

        if char_dir.name.startswith("_"):
            # 通用库：递归，分类 = 子目录相对路径（顶层文件归到 ""）
            for root, _dirs, files in os.walk(char_dir):
                rel = os.path.relpath(root, char_dir).replace(os.sep, "/")
                cat = "" if rel == "." else rel
                pngs = sorted(f for f in files if f.lower().endswith(".png"))
                if pngs:
                    per_cat[cat] = pngs
        else:
            for cat in CATEGORIES:
                d = char_dir / cat
                if not d.is_dir():
                    continue
                files = sorted(f.name for f in d.iterdir()
                               if f.is_file() and f.suffix.lower() == ".png")
                if files:
                    per_cat[cat] = files

        if per_cat:
            out[char_dir.name] = per_cat
    return out


def index(conn, mapping: dict, *, dry_run: bool = False) -> tuple[int, int]:
    """
    写库。返回 `(写入条数, 匹配到角色数)`。

    **整表重建**而不是增量：图标是文件系统的镜像，文件删了之后
    增量更新会留下幽灵记录。这个表很小（几百行），全删重插最省心。
    """
    by_en, by_code, by_cn = build_lookup(conn)
    ds = conn.execute("SELECT MAX(id) FROM dataset").fetchone()[0]
    if ds is None:
        return 0, 0

    rows = []
    matched = set()
    general = 0
    for name, per_cat in mapping.items():
        if name.startswith("_"):
            # 通用库：character_id 留 NULL。SQLite 的外键不校验 NULL，
            # 正好用来表达"这条图不属于任何角色"。
            cid = None
        else:
            cid = resolve(name, by_en, by_code, by_cn)
            if cid is None:
                continue
            matched.add(cid)
        for cat, files in per_cat.items():
            for fn in files:
                rel = f"characters/{name}/{cat}/{fn}" if cat else f"characters/{name}/{fn}"
                rows.append((ds, cid, cat, fn, rel))
                if cid is None:
                    general += 1

    if dry_run:
        return len(rows), len(matched)

    conn.execute("DELETE FROM skill_icon WHERE dataset_id = ?", (ds,))
    conn.executemany(
        "INSERT INTO skill_icon (dataset_id, character_id, category, file_name, rel_path) "
        "VALUES (?, ?, ?, ?, ?)", rows)
    conn.commit()
    return len(rows), len(matched)


def report(conn, mapping: dict, *, only_missing: bool = False) -> None:
    """缺失报告：哪些角色哪些分类一张图都没有。"""
    by_en, by_code, by_cn = build_lookup(conn)
    ds = conn.execute("SELECT MAX(id) FROM dataset").fetchone()[0]
    chars = list(conn.execute(
        "SELECT id, name_cn, name_en FROM character WHERE dataset_id = ? "
        "ORDER BY name_cn", (ds,)))

    # assets 目录名 → character_id 反查，用来判断"这个角色有没有目录"
    dir_of: dict[int, str] = {}
    unmatched = []
    for name in mapping:
        cid = resolve(name, by_en, by_code, by_cn)
        if cid is None:
            unmatched.append(name)
        else:
            dir_of[cid] = name

    no_dir = [r["name_cn"] for r in chars if r["id"] not in dir_of]
    _log(f"═══ 图标覆盖 · {len(chars)} 个角色 ═══")
    _log(f"  assets 目录：{len(mapping)} 个，其中对不上角色 {len(unmatched)} 个"
         + (f" —— {', '.join(unmatched)}" if unmatched else ""))
    _log(f"  完全没有目录：{len(no_dir)} 个"
         + (f" —— {', '.join(no_dir[:10])}" if no_dir else ""))

    _log(f"\n  {'分类':<24}{'有图的角色':>10}{'缺':>6}")
    for cat in CATEGORIES:
        n = sum(1 for cid in dir_of if mapping.get(dir_of[cid], {}).get(cat))
        _log(f"  {cat:<24}{n:>10}{len(dir_of) - n:>6}")

    _log("\n  逐角色缺失（只列关键分类 普攻/共鸣技能/共鸣解放）：")
    key_cats = ("normal_attack", "resonance_skill", "resonance_liberation")
    rows = []
    for r in chars:
        d = dir_of.get(r["id"])
        per = mapping.get(d, {}) if d else {}
        miss = [c for c in key_cats if not per.get(c)]
        if miss:
            rows.append((r["name_cn"], d or "（无目录）", miss))
    for cn, d, miss in rows[:20]:
        _log(f"    {cn:<10}{d:<14}{', '.join(miss)}")
    if len(rows) > 20:
        _log(f"    … 另 {len(rows) - 20} 个")


def report_general(mapping: dict) -> None:
    """
    `_general` 目录：全角色共用的图（协奏值、通用跳跃、通用普攻）。

    它不挂在任何角色下，所以不计入上面的覆盖率 —— 但缺了它，
    没有专属图的角色会彻底没图标。单独报一段。
    """
    per = mapping.get(GENERAL, {})
    if not per:
        _log(f"\n  ⚠ 没有 {GENERAL} 目录 —— 缺专属图的角色会没有图标")
        return
    _log(f"\n  {GENERAL}（全角色共用）：")
    for cat, files in sorted(per.items()):
        _log(f"    {cat:<24}{len(files)} 个")


def main() -> None:
    dry = "--dry-run" in sys.argv
    only_missing = "--missing" in sys.argv

    mapping = scan()
    if not mapping:
        _log(f"没有扫到图标目录：{ASSETS}")
        return

    with connect() as conn:
        n_rows, n_chars = index(conn, mapping, dry_run=dry)
        _log(f"{'[预演] ' if dry else ''}写入 {n_rows} 条，"
             f"匹配到 {n_chars} 个角色\n")
        report(conn, mapping, only_missing=only_missing)
        report_general(mapping)


if __name__ == "__main__":
    main()
