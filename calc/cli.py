"""
calc 的命令行入口。

    python -m calc.cli 琳奈               # 生成单个角色的拉表页
    python -m calc.cli 琳奈 --weapon 停驻之烟
    python -m calc.cli --all             # 全部 61 个角色
    python -m calc.cli --panel 琳奈       # 只在终端打印面板数字，不出页面
    python -m calc.cli --atlas           # 单页查询界面（推荐，日常用这个）

页面对着 docs/characters/<角色名>.html，可以直接双击打开。
"""

from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
_root = HERE
while True:
    _root = os.path.dirname(_root)
    if os.path.exists(os.path.join(_root, "main.py")) or _root == os.path.dirname(_root):
        break
sys.path.insert(0, _root)

from calc import atlas                                               # noqa: E402
from calc.panel import panel_for                                     # noqa: E402
from calc.report import OUT_DIR, write_character                     # noqa: E402
from storage import dao                                              # noqa: E402


def cmd_panel(name: str, weapon: str | None) -> None:
    p = panel_for(name, weapon)
    if p is None:
        print(f"库里没有 {name}")
        return
    ch = dao.get_character(name)
    print(f"═══ {name}（{ch.element} · {ch.weapon_type}）═══")
    print(f"  基础攻击 {p.base_atk:g}   面板攻击 {p.atk:g}（加成 {p.atk_pct:g}%）")
    print(f"  暴击率 {p.crit_rate:g}%   暴击伤害 {p.crit_dmg:g}%   "
          f"共鸣效率 {p.energy_regen:g}%")
    print(f"  生命 {p.hp:g}   防御 {p.defense:g}")
    print(f"  暴击期望倍率 ×{p.crit_multiplier:.3f}")
    if p.sources.get("detail"):
        print("\n  加成来源：")
        for src, fld, val in p.sources["detail"]:
            print(f"    {src:<20} {fld:<12} +{val:g}")


def main() -> None:
    ap = argparse.ArgumentParser(description="角色面板计算与拉表页生成")
    ap.add_argument("character", nargs="?", help="角色中文名")
    ap.add_argument("--all", action="store_true", help="生成全部角色")
    ap.add_argument("--weapon", help="指定武器（默认取该类型白值最高的五星）")
    ap.add_argument("--panel", action="store_true", help="只在终端打印面板，不出页面")
    ap.add_argument("--atlas", action="store_true",
                    help="生成单页查询界面（所有角色嵌在一个 HTML 里）")
    args = ap.parse_args()

    if args.atlas:
        path = atlas.write()
        print(f"已生成：{path}")
        print(f"大小 {os.path.getsize(path) / 1024 / 1024:.2f} MB")
        return

    if args.all:
        names = [c.name_cn for c in dao.list_characters()]
        ok = 0
        for i, n in enumerate(names, 1):
            path = write_character(n, args.weapon)
            if path:
                ok += 1
                print(f"[{i}/{len(names)}] {n}")
        print(f"\n生成 {ok} 个页面 -> {OUT_DIR}")
        return

    if not args.character:
        ap.print_help()
        return

    if args.panel:
        cmd_panel(args.character, args.weapon)
        return

    path = write_character(args.character, args.weapon)
    if path is None:
        print(f"库里没有 {args.character}")
        return
    print(f"已生成：{path}")


if __name__ == "__main__":
    main()
