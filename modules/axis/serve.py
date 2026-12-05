"""
排轴编辑器的本地服务：把网页和项目接起来。

为什么必须起服务
----------------
网页能拖能算，但它**写不进 `configs/routines/`**。`file://` 打开的页面没有
文件系统权限，只能"下载一份 json 再手动搬进目录"——那就是老流程，而且搬错
位置不会报错，只表现为"我保存了但列表里没有"。

起一个只监听 `127.0.0.1` 的小服务之后，网页上点「保存到项目」就是一次 POST：

    POST /api/save → axis.convert.from_editor → contracts.to_runtime
                   → 写 configs/routines/<名字>.json + 写库 → 通知外壳刷新

**转换只有一份实现**（`storage/contracts.py`）。如果让 JS 自己拼运行时剧本，
两份逻辑迟早漂移；漂移时两边都不报错，只是打起来提示顺序不对。

这个文件**不 import Qt**：`tools/` 下的脚本用系统 python 也能起它。
保存后的通知走构造时传进来的 `on_saved` 回调，由外壳负责转成 Qt 信号。

安全
----
- 只绑 127.0.0.1，外网连不进来
- 校验 `Host` 头。防的是 DNS rebinding：恶意网页把自己的域名解析到 127.0.0.1，
  浏览器就认为同源，可以替你调接口改剧本。校验之后这条路走不通
- 端口交给系统分配（传 0），不写死 —— 写死就会在"上一次没退干净"时起不来
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import Request, urlopen

from modules.axis import admin, catalog, convert, editor, ledger
from modules.storage import dao
from modules.storage.connection import data_dir, repo_root
from modules.storage.contracts import to_runtime

#: 剧本目录。只走 `storage.connection.data_dir()`，避免 `axis` 越界 import `hekili`。
ROUTINES = data_dir() / "configs" / "routines"

#: 文件名里不能出现的字符（Windows 更严，直接按最严的来）。
_BAD_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def safe_name(name: str) -> str:
    return _BAD_NAME.sub("_", (name or "").strip())[:80] or "未命名"


class EditorServer:
    """一个后台线程里的 http 服务。`start()` 之后 `url` 可用。"""

    def __init__(self, on_saved=None, host: str = "127.0.0.1",
                 durations: dict | None = None, char_durations: dict | None = None):
        self._on_saved = on_saved
        self._host = host
        # 手感时长表由外壳注入（`axis` 不能 import `hekili`）。
        # 不注入的话时间轴用兜底值，和实战闸门对不上。
        self._durations = durations
        self._char_durations = char_durations
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._html: str | None = None
        self._char_cache: dict[str, dict] = {}
        self._echo_urls: dict[str, str] | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------ 生命周期

    def start(self, port: int = 0) -> str:
        if self._httpd is not None:
            return self.url
        handler = _make_handler(self)
        # `port=0` 交给系统分配。写死端口在"上一次没退干净"时直接起不来，
        # 而那个报错（Address already in use）对用户毫无意义。
        self._httpd = ThreadingHTTPServer((self._host, port), handler)
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, name="axis-editor-http", daemon=True)
        self._thread.start()
        return self.url

    def stop(self) -> None:
        if self._httpd is None:
            return
        self._httpd.shutdown()
        self._httpd.server_close()
        self._httpd = None
        self._thread = None

    @property
    def url(self) -> str:
        if self._httpd is None:
            raise RuntimeError("服务还没启动")
        port = self._httpd.server_address[1]
        return f"http://{self._host}:{port}/"

    def invalidate(self) -> None:
        """角色/动作/账号数据变了，清空页面与角色详情缓存。"""
        with self._lock:
            self._html = None
            self._char_cache.clear()
            self._echo_urls = None

    # ------------------------------------------------------------ 页面与懒加载

    def page(self) -> str:
        with self._lock:
            if self._html is None:
                self._html = editor.render(
                    catalog.build_boot_payload(self._durations, self._char_durations),
                    server=True)
            return self._html

    def char_detail(self, name_en: str) -> dict:
        """按需加载单个角色的动作树 / Buff / 共鸣回路（URL 图标模式，~10ms）。"""
        with self._lock:
            hit = self._char_cache.get(name_en)
            if hit is not None:
                return hit
        data = catalog.character_payload(name_en, include_hidden=False, inline=False)
        if data is None:
            raise FileNotFoundError(f"没有这个角色：{name_en}")
        with self._lock:
            self._char_cache[name_en] = data
        return data

    def echo_icon_bytes(self, pid: str) -> bytes:
        """
        获取主声骸图标（按 `phantomId` 缓存到 `data/icons/echoes/<pid>.png`）。
        只接受 `user.db` 中登记的官方 `web-static.kurobbs.com` URL，绝不代拉任意外部地址。
        """
        pid = (pid or "").strip()
        if not pid.isdigit():
            raise FileNotFoundError("非法的声骸 ID")
        os.makedirs(catalog.ECHO_ICON_DIR, exist_ok=True)
        local = os.path.join(catalog.ECHO_ICON_DIR, f"{pid}.png")
        if os.path.isfile(local):
            with open(local, "rb") as f:
                return f.read()

        with self._lock:
            if self._echo_urls is None:
                self._echo_urls = {
                    str(p.get("main_echo_id")): str(p.get("main_echo_icon_url"))
                    for p in dao.load_user_profiles().values()
                    if p.get("main_echo_id") and p.get("main_echo_icon_url")
                }
            url = self._echo_urls.get(pid, "")

        if not url.startswith("https://web-static.kurobbs.com/"):
            raise FileNotFoundError("找不到该声骸的官方图标地址")

        req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=8) as resp:
            body = resp.read()
        if not body or len(body) > 2 * 1024 * 1024:
            raise FileNotFoundError("声骸图标下载异常")
        with open(local, "wb") as f:
            f.write(body)
        return body

    # ------------------------------------------------------------ 账号同步

    def account_status(self) -> dict:
        """当前 `data/user.db` 同步状态与各角色摘要。"""
        boot = catalog.build_boot_payload(self._durations, self._char_durations)
        return {
            "summary": boot["account_summary"],
            "characters": [
                {
                    "en": c["en"],
                    "cn": c["cn"],
                    "energy_regen": c["energy_regen"],
                    "ult_cost": c["ult_cost"],
                    "synced": c["synced"],
                    "account": c["account"],
                }
                for c in boot["characters"]
            ],
        }

    def reload_account(self) -> dict:
        """重新读取本地 `data/user.db`（在主程序账号页刚同步完后使用）。"""
        self.invalidate()
        return self.account_status()

    def sync_account(self) -> dict:
        """
        调用 `--worker kurobbs-sync` 从库街区刷新最新角色/装备/声骸到 `data/user.db`。
        走子进程而非直接 import，既保持 `axis` 零依赖 `pipelines/`，又兼容打包后的单 EXE。
        """
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--worker", "kurobbs-sync"]
        else:
            cmd = [sys.executable, str(repo_root() / "main.py"), "--worker", "kurobbs-sync"]
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        proc = subprocess.run(
            cmd,
            cwd=str(repo_root()),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        out_tail = "\n".join((proc.stdout or "").splitlines()[-12:])
        err_tail = "\n".join((proc.stderr or "").splitlines()[-8:])
        if proc.returncode != 0:
            msg = err_tail or out_tail or f"退出码 {proc.returncode}"
            if "token" in msg.lower() or "未登录" in msg or "凭据" in msg:
                raise ValueError("尚未登录库街区 App 凭据，请先在主程序「账号数据」页完成短信登录")
            raise RuntimeError(f"同步失败：{msg}")
        self.invalidate()
        res = self.account_status()
        res["log"] = out_tail
        return res

    # ------------------------------------------------------------ 业务

    def _save(self, payload: dict, *, write: bool) -> dict:
        """
        编辑器 payload → 运行时剧本。

        `write=False` 只转换不落盘（「导出运行时剧本」用它 ——
        用户可能只是想拿走一份去别处用，不该顺手在项目里留一条）。
        """
        routine = convert.from_editor(payload)
        runtime = to_runtime(routine)
        name = safe_name(routine.name)
        runtime["name"] = name

        if write:
            ROUTINES.mkdir(parents=True, exist_ok=True)
            path = ROUTINES / f"{name}.json"
            with open(path, "w", encoding="utf-8") as f:
                json.dump(runtime, f, ensure_ascii=False, indent=4)
            # 文件是导出载体，库才是列表的数据源。只写文件的话，
            # 列表页要等下一次扫描才看得到 —— 表现为"保存成功但列表里没有"。
            dao.save_routine(name, runtime, file_name=f"{name}.json")
            if self._on_saved:
                try:
                    self._on_saved(name)
                except Exception:                 # noqa: BLE001
                    pass                          # 通知失败不影响已保存的事实

        return {
            "name": name,
            "opener": len(routine.opener),
            "loop": len(routine.loop),
            "runtime": runtime,
        }

    #: 沙盘允许从网页直接改的动作参数。**全部写进 `observed_value`** ——
    #: 那张表不参与配表重建，所以"量一次，所有轴、以后每个版本都还在"。
    _ACTION_FIELDS = ("cast_ms", "anim_ms", "can_quickswap", "energy")

    def action_meta(self, payload: dict) -> dict:
        """
        网页点 ✎ 改一个动作的占场 / 动画 / 协奏 / 回能 → 写库并回读。

        为什么必须落库：这些数字是玩家在游戏里数出来的（"这招 0.3 秒就能切人"），
        只放内存里，刷新一下就得重填。
        `value=None` 表示"清掉，回到解包值"，不是"设成 0"。
        """
        en = str(payload.get("char") or "")
        ch = dao.get_character_by_en(en) if en else None
        if ch is None:
            raise ValueError(f"认不出角色 {en!r}")
        explicit_key = str(payload.get("key") or "").strip()
        if explicit_key and "|" in explicit_key:
            key = explicit_key
        else:
            slot = str(payload.get("slot") or "").strip()
            # 库内动作名优先，合成动作（声骸/跳跃）没有 action、只有原始名
            label = str(payload.get("action") or payload.get("orig") or payload.get("label") or "").strip()
            if not slot or not label:
                raise ValueError("缺 slot / 动作名 —— 定位不到库里那一条")
            key = f"{slot}|{label}"

        def num(v):
            if v is None or v == "":
                return None
            return float(v)

        for f in self._ACTION_FIELDS:
            if f in payload:
                dao.set_observed(ch.name_cn, "skill", key, f, num(payload[f]))
        # 协奏走 `param` 层：`v_action` 的 COALESCE 就是这个键，
        # 写这里账本和沙盘读到的才是同一个数。
        if "concert" in payload:
            dao.set_observed(ch.name_cn, "param", key, "concert", num(payload["concert"]))

        self.invalidate()                  # 下次刷新页面要看到新数值
        obs = dao.find_observed(ch.name_cn)
        params = dict(obs.get(("skill", key), {}))
        params.update(obs.get(("param", key), {}))
        return {"key": key, "params": params}

    # ------------------------------------------------------------ 校正台

    def override(self, payload: dict) -> dict:
        """
        改一个动作的显示名/分组/图标/排序/隐藏。

        写完 `invalidate()`：编辑器那份 HTML 是缓存过的，
        不失效的话"改完名字回去看还是老样子"，人会以为没保存。
        """
        r = admin.save(str(payload.get("char") or ""),
                       str(payload.get("kind") or "action"),
                       str(payload.get("key") or ""),
                       str(payload.get("field") or ""),
                       payload.get("value"))
        self.invalidate()
        return r

    def reset_override(self, payload: dict) -> dict:
        r = admin.reset(str(payload.get("char") or ""),
                        str(payload.get("kind") or "action"),
                        str(payload.get("key") or ""))
        self.invalidate()
        return r

    def admin_char(self, name_en: str, include_hidden: bool) -> dict:
        return admin.payload(name_en, include_hidden=include_hidden)

    def routines(self) -> list[dict]:
        out = []
        for r in dao.list_routines():
            try:
                opener, loop = dao.count_axes(r.raw)
            except Exception:                     # noqa: BLE001
                opener = loop = 0
            team = " / ".join(v for v in (r.team or {}).values() if v)
            out.append({"name": r.name, "team": team,
                        "opener": opener, "loop": loop})
        return out

    def editor_payload(self, name: str) -> dict:
        """
        项目里的一条剧本 → 编辑器格式。

        优先读文件（用户可能刚在别处改过）；文件不在就把库里的 raw 顶上。
        """
        path = ROUTINES / f"{safe_name(name)}.json"
        raw: dict | None = None
        if path.exists():
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
        else:
            row = dao.get_routine(name)
            if row is not None:
                raw = row.raw
        if raw is None:
            raise FileNotFoundError(f"找不到剧本 {name}")
        return convert.to_editor(convert.from_runtime(raw))


def _make_handler(ctx: EditorServer):
    """把服务实例塞进 handler 类。子类化而不是全局变量，两个实例不会串。"""

    class Handler(BaseHTTPRequestHandler):
        server_version = "AxisEditor/1"
        protocol_version = "HTTP/1.1"

        # ---- 静音：默认实现往 stderr 写，windowed 打包后 stderr 是 None
        def log_message(self, fmt, *args):        # noqa: A003
            pass

        # ---- 工具
        def _origin_ok(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].lower()
            return host in ("127.0.0.1", "localhost", "[::1]")

        def _json(self, code: int, obj) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._raw(code, body, "application/json; charset=utf-8")

        def _raw(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _icon(self, rel: str) -> None:
            """
            发一张图标（校正台的图片选择器用）。

            `rel` 来自网页，**必须锁在 icons 目录里**：允许 `..` 就等于把
            整个磁盘读给任何能打开这个端口的人 —— 它只绑 127.0.0.1，
            但同机的其它网页也能请求它。
            """
            rel = (rel or "").replace("\\", "/").lstrip("/")
            parts = [p for p in rel.split("/") if p]
            if not parts or ".." in parts or not parts[-1].lower().endswith(".png"):
                return self._json(404, {"error": "路径不合法"})
            path = os.path.join(catalog.ICON_ROOT, *parts)
            if not os.path.isfile(path):
                return self._json(404, {"error": "没有这张图"})
            with open(path, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "max-age=3600")
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > 8 * 1024 * 1024:
                raise ValueError("请求体大小不对")
            return json.loads(self.rfile.read(n).decode("utf-8"))

        # ---- 路由
        def do_GET(self):                         # noqa: N802
            if not self._origin_ok():
                return self._json(403, {"error": "host 不对"})
            u = urlparse(self.path)
            try:
                if u.path in ("/", "/index.html"):
                    return self._raw(200, ctx.page().encode("utf-8"),
                                     "text/html; charset=utf-8")
                if u.path in ("/admin", "/admin/"):
                    return self._raw(200, admin.render().encode("utf-8"),
                                     "text/html; charset=utf-8")
                if u.path == "/api/char":
                    name = (parse_qs(u.query).get("en") or [""])[0]
                    return self._json(200, ctx.char_detail(name))
                if u.path == "/api/echo_icon":
                    pid = (parse_qs(u.query).get("id") or [""])[0]
                    body = ctx.echo_icon_bytes(pid)
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "max-age=86400")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if u.path == "/api/account/status":
                    return self._json(200, ctx.account_status())
                if u.path == "/api/admin/characters":
                    return self._json(200, {"characters": admin.characters()})
                if u.path == "/api/admin/icons":
                    return self._json(200, {"icons": admin.icon_files()})
                if u.path == "/api/admin/char":
                    q = parse_qs(u.query)
                    name = (q.get("en") or [""])[0]
                    hidden = (q.get("all") or ["0"])[0] in ("1", "true")
                    return self._json(200, ctx.admin_char(name, hidden))
                if u.path == "/api/icon":
                    return self._icon((parse_qs(u.query).get("p") or [""])[0])
                if u.path == "/api/routines":
                    return self._json(200, {"routines": ctx.routines()})
                if u.path == "/api/routine":
                    name = (parse_qs(u.query).get("name") or [""])[0]
                    return self._json(200, {"editor": ctx.editor_payload(name)})
            except FileNotFoundError as e:
                return self._json(404, {"error": str(e)})
            except Exception as e:                # noqa: BLE001
                return self._json(500, {"error": f"{type(e).__name__}: {e}"})
            self._json(404, {"error": "没有这个地址"})

        def do_POST(self):                        # noqa: N802
            if not self._origin_ok():
                return self._json(403, {"error": "host 不对"})
            u = urlparse(self.path)
            try:
                payload = self._body()
                if u.path == "/api/save":
                    r = ctx._save(payload, write=True)
                    return self._json(200, {k: r[k] for k in ("name", "opener", "loop")})
                if u.path == "/api/runtime":
                    return self._json(200, ctx._save(payload, write=False))
                if u.path == "/api/ledger":
                    return self._json(200, ledger.ledger_for_editor(
                        payload, use_account=bool(payload.get("use_account"))))
                if u.path == "/api/account/reload":
                    return self._json(200, ctx.reload_account())
                if u.path == "/api/account/sync":
                    return self._json(200, ctx.sync_account())
                if u.path == "/api/action_meta":
                    return self._json(200, ctx.action_meta(payload))
                if u.path == "/api/admin/override":
                    return self._json(200, ctx.override(payload))
                if u.path == "/api/admin/reset":
                    return self._json(200, ctx.reset_override(payload))
            except ValueError as e:
                return self._json(400, {"error": str(e)})
            except Exception as e:                # noqa: BLE001
                return self._json(500, {"error": f"{type(e).__name__}: {e}"})
            self._json(404, {"error": "没有这个地址"})

    return Handler


_singleton: EditorServer | None = None


def open_editor(routine_name: str | None = None, on_saved=None,
                durations: dict | None = None,
                char_durations: dict | None = None) -> str:
    """
    起服务（或复用已起的）并用系统浏览器打开。返回打开的 URL。

    `routine_name` 给了就自动打开那条轴 —— 从「编辑这条轴」进来时用。
    """
    global _singleton
    if _singleton is None:
        _singleton = EditorServer(on_saved=on_saved,
                                  durations=durations, char_durations=char_durations)
    else:
        if on_saved is not None:
            _singleton._on_saved = on_saved
        # 每次打开都刷一遍：用户可能刚在设置里调过手感
        if durations is not None:
            _singleton._durations = durations
            _singleton._char_durations = char_durations
            _singleton.invalidate()
    url = _singleton.start()
    if routine_name:
        url += "?open=" + quote(routine_name)
    webbrowser.open(url)
    return url


def shutdown() -> None:
    global _singleton
    if _singleton is not None:
        _singleton.stop()
        _singleton = None


def main(argv: list[str] | None = None) -> int:
    """命令行直接起一个（开发时用，不需要开 Qt）。"""
    import argparse
    import time

    ap = argparse.ArgumentParser(prog="python -m modules.axis.serve",
                                 description="起排轴编辑器的本地服务")
    ap.add_argument("--open", dest="name", default=None, help="自动打开哪条轴")
    ap.add_argument("--port", type=int, default=0, help="端口，默认随机（0）")
    ap.add_argument("--print-only", action="store_true", help="只打印地址，不开浏览器")
    args = ap.parse_args(argv)

    srv = EditorServer(on_saved=lambda n: print(f"[saved] {n}", flush=True))
    url = srv.start(args.port)
    print(url, flush=True)
    if args.name:
        url += "?open=" + quote(args.name)
    if not args.print_only:
        webbrowser.open(url)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        srv.stop()
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
