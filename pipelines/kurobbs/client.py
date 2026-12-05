"""
库街区数据接口的薄封装。只做三件事：带对请求头、解 code、把 data 那层字符串 JSON 解开。

链路（顺序不能变，2026-11-30 实测）
----------------------------------
    /user/role/findRoleList         roleId / serverId（要 token）
    /aki/roleBox/requestToken       换 b-at
    /aki/roleBox/akiBox/refreshData 刷新缓存
    /aki/roleBox/akiBox/roleData    角色列表
    /aki/roleBox/akiBox/getRoleDetail  单角色（共鸣链 / 武器 / 5 件声骸）

两个坑：跳过 requestToken 必得 `10900`；`b-at` 与 `token` 同带必得 `10000 参数错误`。
"""

from __future__ import annotations

import json
import os
import sys
import time

API = "https://api.kurobbs.com"


def _resolve_token_file() -> str:
    """
    凭据文件路径。

    - 打包版（`sys.frozen`）：放 exe 同级 `data/kuro/token.json`，不能落进 `_internal/`
    - 源码版：沿用历史 `.workbuddy/kuro/token.json`；若该处没有但 `data/kuro/token.json` 有，也兼容读取
    """
    if getattr(sys, "frozen", False):
        return os.path.join(os.path.dirname(sys.executable), "data", "kuro", "token.json")
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    legacy = os.path.join(repo, ".workbuddy", "kuro", "token.json")
    modern = os.path.join(repo, "data", "kuro", "token.json")
    if os.path.exists(legacy) or not os.path.exists(modern):
        return legacy
    return modern


TOKEN_FILE = _resolve_token_file()

#: 客户端自报的 devCode，服务端"必须但不校验"（社区结论），固定一个即可
DEV_CODE = "073A9EFAC18FC50616DD15808DAE719DBCB904B7"

#: App 端请求头。`roleBox` 系列只认 App 端（`source=android`），网页 token 打过去是 `10901`。
APP_HEADERS = {
    "source": "android",
    "osversion": "Android",
    "countrycode": "CN",
    "model": "23127PN0CC",
    "lang": "zh-Hans",
    "version": "2.2.0",
    "versioncode": "2200",
    "Accept-Encoding": "gzip",
    "User-Agent": "okhttp/3.11.0",
}


class KuroError(RuntimeError):
    """库街区返回 code != 200。带上原始 msg —— 它的提示比我们猜的有用。"""


def load_token_info() -> dict | None:
    """
    读本地凭据。返回 None = 没有 / 读不出来；否则至少含 token / kind / saved_at。

    **这是全项目唯一一处解析凭据文件的地方**。界面要区分"没登录"和"文件坏了"，
    自己再拿 `os.path.exists(TOKEN_FILE)` 判一下，不要另写一份 json.load。

    token 是 JWT，但 payload 里**只有 `created` 和 `userId`，没有 `exp`** ——
    会话过期由服务端控制，本地算不出来。所以这里只能给"存于什么时候"，
    是否还有效要靠 `login --check` 或一次真实请求来确认。
    """
    if not os.path.exists(TOKEN_FILE):
        return None
    try:
        with open(TOKEN_FILE, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    return d if d.get("token") else None


def load_token() -> str:
    if not os.path.exists(TOKEN_FILE):
        raise SystemExit("没有 token。先跑：python -m pipelines.kurobbs.login")
    with open(TOKEN_FILE, encoding="utf-8") as f:
        return json.load(f)["token"]


def _post(path: str, body: dict, *, token: str | None = None, bat: str | None = None,
          retries: int = 2) -> dict:
    """
    `token=None` 表示"用已保存的"，`token=""` 表示**根本不带 token**
    （登录接口就是这样）。两者必须分开 —— 用 `token or load_token()` 会把空串
    当成"没传"，于是登录请求里混进一个过期 token。

    用 urllib 而不是 requests：项目没装 requests，而这些接口没有 TLS 指纹限制
    （对 nanoka 才必须用 curl）。
    """
    import urllib.parse
    import urllib.request

    data = urllib.parse.urlencode(body).encode()
    headers = dict(APP_HEADERS)
    headers.update({
        "token": load_token() if token is None else token,
        "devCode": DEV_CODE,
        "distinct_id": _distinct_id(),
        "Content-Type": "application/x-www-form-urlencoded",
    })
    if not headers["token"]:
        del headers["token"]          # 登录接口不带 token，别塞一个过期的进去
    if bat:
        # 带了游戏访问令牌就**必须摘掉 token**：两个同时在场，服务端返回
        # `10000 参数错误`（试了一整轮才定位到）。只带 b-at 才 200。
        headers.pop("token", None)
        headers["b-at"] = bat
    req = urllib.request.Request(API + path, data=data, headers=headers)
    last = None
    for _ in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                payload = json.loads(r.read().decode("utf-8", "replace"))
            break
        except Exception as e:                    # 网络抖动重试，业务错误不重试
            last = e
            time.sleep(1.2)
    else:
        raise KuroError(f"{path} 请求失败：{last}")

    code = payload.get("code")
    if code != 200:
        raise KuroError(f"{path} -> code={code} msg={payload.get('msg')}")
    data = payload.get("data")
    # 库街区有一半接口把 data 再序列化成字符串，不认这一层会一直拿到 str
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError:
            pass
    return data


def _distinct_id() -> str:
    """
    设备标识。服务端要求它存在，但**不校验具体值**（社区结论）。
    存一份到 token.json 旁边，让同一个"设备"前后一致 —— 每次随机更像异常登录。
    """
    import uuid
    path = os.path.join(os.path.dirname(TOKEN_FILE), "device.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)["distinct_id"]
    except (OSError, KeyError, json.JSONDecodeError):
        did = str(uuid.uuid4())
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"distinct_id": did}, f)
        return did


def sdk_login(mobile: str, code: str) -> dict:
    """
    用短信验证码换 **App 端 token**。

    `code` 就是手机上收到的那个短信码 —— **App 端与 Web 端通用**，
    所以可以在网页登录框里点"获取验证码"，把码拿到这里用。

    注意：App 端同一账号只允许一个有效会话，**换到新 token 后，
    手机 App 上的登录会被踢掉**。这是库街区的设计，不是我们的 bug。
    """
    data = _post("/user/sdkLogin",
                 {"mobile": mobile, "code": code, "devCode": DEV_CODE, "gameList": ""},
                 token="")                      # 登录接口本身不需要 token
    if not isinstance(data, dict) or not data.get("token"):
        raise KuroError(f"sdkLogin 返回里没有 token：{str(data)[:120]}")
    return data


def binds() -> list[dict]:
    """账号绑定的游戏角色列表（鸣潮 = gameId 3）。roleId / serverId 的来源。"""
    data = _post("/user/role/findRoleList", {"gameId": 3})
    return data if isinstance(data, list) else (data.get("list") or [])


def request_token(role_id: str, server_id: str) -> str:
    """
    换"游戏访问令牌"（响应里的 `accessToken`，后续以 `b-at` 头出现）。

    这一步是角色数据的**前置条件**：跳过它直接查 baseData，会得到
    `10900 角色查询失败`。而带上 b-at 之后，请求里就不能再有 `token` 了。
    """
    d = _post("/aki/roleBox/requestToken",
              {"serverId": server_id, "roleId": role_id})
    bat = (d or {}).get("accessToken") if isinstance(d, dict) else None
    if not bat:
        raise KuroError(f"requestToken 没给 accessToken：{str(d)[:120]}")
    return bat


def refresh_data(role_id: str, server_id: str, bat: str) -> dict:
    """刷新账号的游戏数据缓存。查详情前调一次，服务端才会给最新值。"""
    return _post("/aki/roleBox/akiBox/refreshData",
                 {"gameId": 3, "serverId": server_id, "roleId": role_id}, bat=bat)


def role_list(role_id: str, server_id: str, bat: str) -> list[dict]:
    """账号下的**全部角色**：等级、元素、共鸣链阶数、武器类型、练度。"""
    d = _post("/aki/roleBox/akiBox/roleData",
              {"gameId": 3, "serverId": server_id, "roleId": role_id}, bat=bat)
    return (d or {}).get("roleList") or []


def role_detail(role_id: str, server_id: str, character_id: int, bat: str) -> dict:
    """
    单个角色的详情：共鸣链、武器、**五件声骸（主副词条 + 套装）**。

    参数名容易搞错：`roleId` 是**账号的游戏角色 id**，`id` 才是角色（1502 = 漂泊者）。
    名字写成 `characterId` 会得到 `查询的角色id不能为空`。
    """
    return _post("/aki/roleBox/akiBox/getRoleDetail",
                 {"serverId": server_id, "roleId": role_id, "id": character_id},
                 bat=bat)

