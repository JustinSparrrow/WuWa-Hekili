"""
把库街区账号数据同步进 `data/user.db`。

接口链路（2026-11-30 实测，**顺序不能变**）
------------------------------------------
    /user/role/findRoleList            拿 roleId / serverId（要 token）
    /aki/roleBox/requestToken          换 b-at 游戏访问令牌
    /aki/roleBox/akiBox/refreshData    刷新缓存
    /aki/roleBox/akiBox/roleData       角色列表（等级 / 共鸣链 / 武器类型）
    /aki/roleBox/akiBox/getRoleDetail  单角色详情（共鸣链 / 武器 / 5 件声骸）

两个关键坑：

1. **跳过 requestToken 直接查，一定是 `10900 角色查询失败`。** b-at 是前置条件。
2. **b-at 和 token 不能同时带**。两个都在时返回 `10000 参数错误`；只带 b-at 才 200。
   所以 roleBox 系列都走 `_post(..., bat=bat)`，由 client 把 token 摘掉。

`getRoleDetail` 的参数名反直觉：`roleId` 是**账号的游戏角色 id**（119698328），
`id` 才是角色 id（1502 = 漂泊者）。

用法
----
    python -m pipelines.kurobbs.sync              # 同步全部角色
    python -m pipelines.kurobbs.sync --limit 3    # 只同步前 3 个（试水）
    python -m pipelines.kurobbs.sync --dump       # 只打印结构，不写库
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

from modules.storage import dao

from .client import (TOKEN_FILE, KuroError, binds, refresh_data, request_token,
                     role_detail, role_list)

RAW_DIR = os.path.join(os.path.dirname(TOKEN_FILE), "raw")


def dump(kind: str, payload) -> str:
    """原文落盘。文件名带时间戳，重抓不覆盖旧的 —— 对比结构变化时很有用。"""
    os.makedirs(RAW_DIR, exist_ok=True)
    path = os.path.join(RAW_DIR, f"{kind}.{time.strftime('%Y%m%d-%H%M%S')}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return path


def summarize(obj, depth: int = 0, prefix: str = "") -> list[str]:
    """结构摘要：只看键名和类型，不看值。结构未知时靠它定位字段。"""
    out = []
    pad = "  " * depth
    if isinstance(obj, dict):
        for k, v in list(obj.items())[:24]:
            if isinstance(v, (dict, list)):
                extra = f"（{len(v)} 项）" if isinstance(v, list) else ""
                out.append(f"{pad}{prefix}{k}: {type(v).__name__}{extra}")
                if depth < 2:
                    out.extend(summarize(v, depth + 1, ""))
            else:
                out.append(f"{pad}{prefix}{k}: {type(v).__name__} = {str(v)[:40]}")
    elif isinstance(obj, list) and obj:
        out.extend(summarize(obj[0], depth, "[0]."))
    return out


def _num(v) -> float:
    """`"44.0%"` / `"150"` → 44.0 / 150.0。取不到返回 0。"""
    if v is None:
        return 0.0
    try:
        return float(str(v).replace("%", "").strip())
    except ValueError:
        return 0.0


def parse_role(detail: dict) -> tuple[dict, list[dict]]:
    """
    拆 `getRoleDetail` 的返回 → (角色字段, 声骸列表)。

    结构照真实响应写：
      role        → level / chainUnlockNum（已解锁共鸣链数）
      weaponData  → weapon.name / resonLevel（精炼）/ level
      phantomData.equipPhantomList[5] → cost / level / quality /
                                        mainProps / subProps / phantomProp / fetterDetail
    """
    role = detail.get("role") or {}
    weapon = detail.get("weaponData") or {}
    w = weapon.get("weapon") or {}

    char = {
        "level": int(role.get("level") or 0),
        "chain_level": int(role.get("chainUnlockNum") or 0),
        "weapon_key": w.get("weaponName"),
        "weapon_refine": int(weapon.get("resonLevel") or 0),
        "weapon_level": int(weapon.get("level") or 0),
    }

    echoes = []
    for i, e in enumerate((detail.get("phantomData") or {}).get("equipPhantomList") or [], 1):
        if not isinstance(e, dict):      # 没装声骸的槽位是 null，不是空字典
            continue
        mains = e.get("mainProps") or []
        main = mains[0] if mains else {}
        prop = e.get("phantomProp") or {}
        fetter = e.get("fetterDetail") or {}
        echoes.append({
            "slot": i,
            "name_cn": prop.get("name"),
            "echo_game_id": str(prop.get("id") or ""),
            "cost": int(e.get("cost") or 0),
            "rarity": int(e.get("quality") or 0),
            "level": int(e.get("level") or 0),
            "main_stat": main.get("attributeName"),
            # 主词条值是 "44.0%" 这种带百分号的字符串，存成数字；
            # 百分比含义由属性名承载（"暴击伤害"本身即百分比），不做归一化
            "main_value": _num(main.get("attributeValue")),
            "sub_stats": [{"name": x.get("attributeName"),
                           "value": _num(x.get("attributeValue"))}
                          for x in (e.get("subProps") or [])],
            "set_name": fetter.get("name"),
            "set_pieces": int(fetter.get("num") or 0),
        })
    return char, echoes


def sync(limit: int = 0, dump_only: bool = False, commit: bool = True) -> int:
    rows = binds()
    print(f"绑定账号 {len(rows)} 个")
    total = 0

    for r in rows:
        uid = str(r.get("userId") or "")
        role_id, server_id = str(r.get("roleId")), str(r.get("serverId"))
        nick = r.get("roleName") or ""
        print(f"  {nick}  uid={uid} roleId={role_id} serverId={server_id}")
        if commit:
            dao.save_account(uid, nick, role_id, server_id,
                             role_num=int(r.get("roleNum") or 0),
                             game_level=str(r.get("gameLevel") or ""))

        try:
            bat = request_token(role_id, server_id)
            refresh_data(role_id, server_id, bat)
            chars = role_list(role_id, server_id, bat)
        except KuroError as e:
            print(f"    拿角色列表失败：{e}")
            continue
        print(f"    角色 {len(chars)} 个（b-at 已生效）")

        if dump_only:
            print(f"    roleList 原文 -> {dump(f'rolelist_{role_id}', chars)}")
            if chars:
                for line in summarize(chars[0])[:14]:
                    print("      " + line)

        picked = chars[:limit] if limit else chars
        for idx, c in enumerate(picked, 1):
            cid, cname = c.get("roleId"), c.get("roleName")
            try:
                detail = role_detail(role_id, server_id, cid, bat)
            except KuroError as e:
                print(f"    [{idx}/{len(picked)}] {cname} 详情失败：{e}")
                continue

            if dump_only:
                if idx == 1:
                    print(f"    detail 原文 -> {dump(f'detail_{cid}', detail)}")
                    for line in summarize(detail)[:18]:
                        print("      " + line)
                continue

            char, echoes = parse_role(detail)
            if commit:
                dao.upsert_user_character(
                    cname, raw=json.dumps(detail, ensure_ascii=False), **char)
                for e in echoes:
                    dao.upsert_user_echo(
                        cname, e["slot"], name_cn=e["name_cn"],
                        echo_game_id=e["echo_game_id"], cost=e["cost"],
                        rarity=e["rarity"], level=e["level"],
                        main_stat=e["main_stat"], main_value=e["main_value"],
                        sub_stats=e["sub_stats"], set_name=e["set_name"],
                        set_pieces=e["set_pieces"],
                        raw=json.dumps(e, ensure_ascii=False))
            total += 1
            print(f"    [{idx}/{len(picked)}] {cname} Lv{char['level']} "
                  f"链{char['chain_level']} 武器{char['weapon_key']}+{char['weapon_refine']} "
                  f"声骸{len(echoes)}件")
            time.sleep(0.15)                     # 库街区有风控，别贴脸打

    counts = dao.user_data_counts()
    print(f"\n当前 user.db：{counts['characters']} 个角色 / {counts['echoes']} 件声骸")
    return 0 if (total or dump_only) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="只同步前 N 个角色（0=全部）")
    ap.add_argument("--dump", action="store_true", help="只打印结构，不写库")
    args = ap.parse_args()
    try:
        return sync(limit=args.limit, dump_only=args.dump)
    except KuroError as e:
        print(f"失败：{e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
