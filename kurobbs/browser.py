"""
【当前没有被主程序调用】

登录已经改走 `login.py`（短信验证码换 App token），同步走 `sync.py` + urllib，
主程序不再需要 Playwright。**但这个文件不删** —— 它实现的是"独立 profile 启动
浏览器"那套规则（永远不用用户真实 profile，见 MEMORY.md），
那是踩过"清空整库 cookie"的坑之后才定下来的，删了以后重写要再踩一遍。
目前只有 `tools/_private/` 里的抓取脚本会用到它。

---

找到系统上真实的浏览器，用它启动一个带独立 profile 的窗口。

为什么不用 `channel="msedge"`
-----------------------------
Playwright 解析 channel 时依赖 `%PROGRAMFILES%` 这类环境变量。在某些 shell / 子进程里
这些变量缺失，它会拼出 `undefined\\Program Files\\...\\msedge.exe`，然后报
"Chromium distribution 'msedge' is not found" —— 报错里那个 `undefined` 就是线索。

为什么不写死 `C:\\Program Files (x86)\\...`
-------------------------------------------
那是**猜安装位置**：换个非默认盘、装成 32 位/64 位、用户级安装，全都不对。
"程序装在哪"在 Windows 上是注册表记着的事实，去问它，不要枚举。

查找顺序（按可信度）
--------------------
1. 环境变量 `MSEDGE_PATH` / `CHROME_PATH` —— 给人一个显式覆盖的口子
2. 注册表 `App Paths\\msedge.exe`（HKLM + HKCU，64/32 位视图各看一遍）
3. `shutil.which` —— PATH 里有就能找到
4. 平台约定目录，用环境变量拼（`%PROGRAMFILES%` 缺了就跳过，不硬编码盘符）

一个都没找到就用 Playwright 自带的 chromium，并说清楚后果（可能没有登录态）。
"""

from __future__ import annotations

import os
import shutil
import sys

#: 想指定就用它，例如 MSEDGE_PATH=D:\Apps\Edge\msedge.exe
ENV_HINTS = (("msedge", "MSEDGE_PATH"), ("chrome", "CHROME_PATH"))


def _from_registry() -> str | None:
    """Windows：App Paths 是"这个 exe 装在哪"的权威登记处。"""
    if sys.platform != "win32":
        return None
    try:
        import winreg
    except ImportError:
        return None

    key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"
    roots = (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER)
    views = (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY)
    for root in roots:
        for view in views:
            try:
                with winreg.OpenKey(root, key, 0, winreg.KEY_READ | view) as k:
                    path, _ = winreg.QueryValueEx(k, "")
                    if path and os.path.exists(path):
                        return path
            except OSError:
                continue
    return None


def _from_convention() -> str | None:
    """最后的手段：按平台惯例拼，但每一段都来自环境变量或已知常量。"""
    if sys.platform == "win32":
        bases = [os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMFILES"),
                 os.environ.get("LOCALAPPDATA")]
        for b in bases:
            if not b:
                continue
            p = os.path.join(b, r"Microsoft\Edge\Application\msedge.exe")
            if os.path.exists(p):
                return p
        return None
    if sys.platform == "darwin":
        for p in ("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"):
            if os.path.exists(p):
                return p
        return None
    return shutil.which("msedge") or shutil.which("google-chrome") or shutil.which("chromium")


def edge_path() -> str | None:
    """返回可执行的浏览器路径；找不到返回 None（调用方退回 Playwright 自带的）。"""
    for kind, env in ENV_HINTS:
        p = os.environ.get(env)
        if p and os.path.exists(p):
            print(f"[browser] 用 {env} 指定的 {kind}：{p}")
            return p

    p = _from_registry()
    if p:
        print(f"[browser] 注册表找到 Edge：{p}")
        return p

    p = shutil.which("msedge") or shutil.which("google-chrome") or shutil.which("chromium")
    if p:
        print(f"[browser] PATH 里找到：{p}")
        return p

    p = _from_convention()
    if p:
        print(f"[browser] 按平台惯例找到：{p}")
        return p
    return None


def launch(pw, profile: str, *, headless: bool,
           user_agent: str | None = None, viewport: dict | None = None):
    """
    用指定 profile 启动浏览器，返回 context。

    `viewport` 传了才固定：不传的话窗口大小变化会让截图/布局检查每次不一样。
    """
    os.makedirs(profile, exist_ok=True)
    kw: dict = {"headless": headless,
                "args": ["--no-first-run", "--no-default-browser-check"]}
    if user_agent:
        kw["user_agent"] = user_agent
    if viewport:
        kw["viewport"] = viewport

    exe = edge_path()
    if exe:
        return pw.chromium.launch_persistent_context(profile, executable_path=exe, **kw)

    print("[browser] 没找到系统浏览器，退回 Playwright 自带 chromium"
          "（和你的日常浏览器无关，登录态也是独立的）。")
    try:
        return pw.chromium.launch_persistent_context(profile, **kw)
    except Exception as e:
        raise SystemExit(
            f"启动浏览器失败：{e}\n"
            "两条路：装一个 Edge/Chrome，或用 MSEDGE_PATH 指定 msedge.exe 的路径。")
