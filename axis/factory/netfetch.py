"""
static.nanoka.cc 的下载层。角色、武器、声骸三个抓取器共用。

为什么用 curl 而不是 urllib
---------------------------
2026-11 实测：同一个 URL，urllib 持续超时（ReadTimeout / RemoteDisconnected），
curl 秒过。差别在 TLS 指纹，服务端按指纹限速，改 header 改不掉。
所以默认走 curl 子进程，系统没装 curl 才退回 urllib。

三个踩过的坑，改这里之前先看一遍
--------------------------------
1. `curl -w` 不能把状态码拼在 body 后面 —— 多行 JSON 用 rfind("\\n") 切会截断。
   必须 `-o 临时文件` + `-w` 只吐状态码。
2. `curl -m` 掐断传输时 `http_code` 仍然是 200（响应头早到了），
   不查 returncode 会把半截 JSON 当成功，然后在 json.loads 崩掉或静默入库半条数据。
3. 限速是按**连接**算的，不是按 IP 算总量：单连接 90~170 B/s，
   6 并发 60 秒能拿 5~7 个文件。所以批量必须并发，且边下边落盘
   （整批等完再写，一个慢连接就能拖死全批）。
"""

from __future__ import annotations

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
from concurrent.futures import ThreadPoolExecutor, as_completed

SITE = "https://ww.nanoka.cc"
CDN = "https://static.nanoka.cc"

# 站点对无 UA 的请求返回 403；有的 CDN 节点还看 Referer，一起带上
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"),
    "Referer": SITE + "/",
}

DELAY = 1.2        # 串行请求之间的间隔（并发模式不用）
RETRIES = 4        # 单条重试次数

# 并发度：单连接被限到 90~170 B/s，6 并发是试出来的平衡点。
# 再高收益递减且容易触发封禁。
WORKERS = 6
PER_TIMEOUT = 60   # 单请求超时（秒）。够慢速连接传完 30KB，又不至于卡死整批
ROUNDS = 3         # 整批重试轮数

_CURL_WARNED = False


class NotFound(Exception):
    """404。低星武器 / 部分声骸在镜像里没有详情，调用方要能区分「不存在」和「没下到」。"""


# ---------------------------------------------------------------- 单条

def curl_once(url: str, timeout: int = PER_TIMEOUT) -> bytes:
    """一次 curl。失败抛异常，由上层决定重试。"""
    exe = shutil.which("curl")
    if not exe:
        raise RuntimeError("系统里没有 curl")
    with tempfile.NamedTemporaryFile(delete=False, suffix=".curl") as tf:
        tmp = tf.name
    try:
        proc = subprocess.run(
            [exe, "-s", "-m", str(timeout), "--compressed",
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

    if code == "404":
        raise NotFound(url)
    # 退出码非 0 说明传输被截断，此时 http_code 往往仍是 200
    if proc.returncode != 0 or code != "200" or not body:
        raise RuntimeError(f"curl exit{proc.returncode}/http{code or '000'}")
    return body


def _urllib_once(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_bytes(url: str, retries: int = RETRIES) -> bytes:
    """单条下载，带退避重试。默认 curl，没装 curl 才用 urllib。"""
    last = None
    for attempt in range(retries):
        try:
            if shutil.which("curl"):
                return curl_once(url)
            global _CURL_WARNED
            if not _CURL_WARNED:
                print("  [warn] 系统没装 curl，退回 urllib（可能因指纹限速持续超时）")
                _CURL_WARNED = True
            return _urllib_once(url)
        except NotFound:
            raise
        except (urllib.error.URLError, urllib.error.HTTPError, OSError, RuntimeError) as exc:
            last = exc
            time.sleep(2.0 + attempt * 1.5)
    raise RuntimeError(f"请求失败（试了 {retries} 次）：{url} -> {last}")


def fetch_json(url: str):
    return json.loads(fetch_bytes(url).decode("utf-8"))


def detect_version() -> str:
    """
    读站点页面里内嵌的 data-url，把当前版本号抠出来。

    页面是 SvelteKit 渲染的，数据地址写在
        <script type="application/json" data-url="https://static.nanoka.cc/ww/3.8/en/character/1509.json">
    所以拉一次页面就知道线上是哪个版本，不用猜、也不用写死。
    """
    html = fetch_bytes(SITE + "/character/1509").decode("utf-8", "replace")
    m = re.search(r"static\.nanoka\.cc/ww/([\d.]+)/", html)
    if not m:
        raise RuntimeError("没能从站点页面解析出版本号，请用 --version 手动指定")
    return m.group(1)


# ---------------------------------------------------------------- 批量

def fetch_batch(items: list, save_dir: str | None = None,
                workers: int = WORKERS, rounds: int = ROUNDS,
                quiet: bool = False) -> dict:
    """
    并发抓一批 URL，返回 {key: 解析后的 JSON 或 None（404）}。

    每完成一条立刻写盘（给了 save_dir 的话）—— 限速环境下整批可能跑十几分钟，
    等全部跑完才落盘意味着中途任何中断都白干。

    分轮次是为了不浪费：第一轮失败的打到下一轮，成功的不会重复下载。
    限速断连很随机，重跑通常就过了。
    """
    if save_dir:
        os.makedirs(save_dir, exist_ok=True)

    result: dict = {}
    pending = list(items)
    total = len(items)
    done_n = 0

    for rnd in range(1, rounds + 1):
        if not pending:
            break
        if rnd > 1 and not quiet:
            print(f"  第 {rnd} 轮重试 {len(pending)} 条…", flush=True)
        failed = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(curl_once, u): (k, u) for k, u in pending}
            for fut in as_completed(futures):
                key = futures[fut][0]
                done_n += 1
                try:
                    data = json.loads(fut.result().decode("utf-8"))
                    result[key] = data
                    if save_dir:
                        with open(os.path.join(save_dir, f"{key}.json"), "w",
                                  encoding="utf-8") as f:
                            json.dump(data, f, ensure_ascii=False)
                    if not quiet:
                        print(f"  [{done_n}/{total}] {key} ok", flush=True)
                except NotFound:
                    result[key] = None
                    if not quiet:
                        print(f"  [{done_n}/{total}] {key} 404", flush=True)
                except Exception as exc:            # noqa: BLE001
                    failed.append((key, futures[fut][1]))
                    if not quiet:
                        print(f"  [{done_n}/{total}] {key} 失败 {type(exc).__name__}", flush=True)
        pending = failed
    for key, _ in pending:
        print(f"  !! {key} 反复失败，跳过", flush=True)
    return result
