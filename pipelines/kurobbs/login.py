"""
库街区登录：手机号 + 短信验证码 → 换 App 端 token。

为什么必须走短信
----------------
实测：网页登录拿到的 `user_token`（123 字符）调
`/aki/roleBox/akiBox/baseData` 返回 `10901 禁止访问`；换 `source: h5` 调同名接口直接 404。
`roleBox` 系列只认 **App 端** token —— 两套凭据是分开的。

而 `/user/sdkLogin` 的验证码**App 端与 Web 端通用**，所以取码这一步交给你：
在浏览器里点"获取验证码"（滑块由你拖），把手机收到的 6 位数字填进来即可。
我们不做验证码识别 —— 那既不可靠，也没必要。

⚠️ App 端同一账号**只允许一个有效会话**：换到新 token 后手机 App 上的登录会被踢掉。
这是库街区的设计，不是 bug。

用法
----
    python -m pipelines.kurobbs.login                          # 交互输入
    python -m pipelines.kurobbs.login --phone 138xxxx --code 123456
    python -m pipelines.kurobbs.login --check                  # 校验已保存的 token
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

from .client import TOKEN_FILE, KuroError, binds, sdk_login


def save(token: str, user: dict | None = None) -> None:
    os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
    # `kind` 不能省：v3.13 早期存过**网页** token（`user_token`），那个对角色接口无效。
    # 不标类型的话，界面会把过期凭据显示成"已登录"，白折腾一轮。
    payload = {"token": token, "kind": "app",
               "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    # 说明为什么不用反复登录：这份文件就是"缓存"，只要不被顶掉就一直有效
    if user:
        payload.update({"uid": user.get("userId"), "nickname": user.get("userName")})
    with open(TOKEN_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"token 已保存：{TOKEN_FILE}")
    if user:
        print(f"账号：{user.get('userName')}（uid={user.get('userId')}）")


def sms_login(phone: str, code: str) -> int:
    try:
        data = sdk_login(phone, code)
    except KuroError as e:
        print(f"登录失败：{e}")
        print("常见原因：验证码过期（重新获取）、手机号填错。")
        return 1
    save(data["token"], data)
    print("提示：手机 App 那边应该已经被踢下线了（单会话）。")
    return 0


def check() -> int:
    """拿已保存的 token 调一次最便宜的接口，判断还有没有效。"""
    try:
        rows = binds()
    except KuroError as e:
        print(f"token 无效或接口变了：{e}")
        return 1
    print(f"token 有效，绑定账号 {len(rows)} 个：")
    for r in rows:
        print(f"  {r.get('roleName')}  roleId={r.get('roleId')} "
              f"serverId={r.get('serverId')} uid={r.get('userId')}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phone", default="")
    ap.add_argument("--code", default="")
    ap.add_argument("--check", action="store_true", help="只校验已保存的 token")
    args = ap.parse_args()

    if args.check:
        return check()
    phone = args.phone or input("手机号：").strip()
    code = args.code or input("短信验证码：").strip()
    return sms_login(phone, code)


if __name__ == "__main__":
    sys.exit(main())
