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
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from modules.axis import convert, editor
from modules.storage import dao
from modules.storage.contracts import to_runtime

#: 剧本目录。根查找只走 `package_root()`（唯一实现，别在这里数 dirname）：
#: 开发期是 `hekili/`，打包后是 exe 同级，两边都对。
from modules.hekili.utils.paths import package_root

ROUTINES = package_root() / "configs" / "routines"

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
        """角色/动作数据变了（重抓过配表），下次请求重新生成页面。"""
        self._html = None

    # ------------------------------------------------------------ 页面

    def page(self) -> str:
        if self._html is None:
            self._html = editor.render(
                editor.build_payload(self._durations, self._char_durations),
                server=True)
        return self._html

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
