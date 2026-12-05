"""
在线版本检查与游戏数据包热更新模块（纯标准库，零 Qt 依赖）。

负责两件事，彼此完全独立：
1. **程序新版本检查**：查 GitHub Releases（排除 `data-*` 标签），按数字元组对比 `APP_VERSION`。
2. **游戏数据包热更新**：查 GitHub Releases 中最新的 `data-*` 标签（或任意附带 `WuWa_Hekili_datapack.zip`
   资产的 Release），下载解压覆盖 `data/` 中的 `combat.db`、`combat/*.json` 与图标，同时**完整保留**：
   - `data/config.json`（个人键位与手感）
   - `data/user.db`（库街区隐私账号库）
   - `data/kuro/`（登录凭据）
   - `data/configs/routines/`（用户战斗轴）
   - `combat.db` 中的 `observed_value`（玩家实测帧数/动作校正）与 `routine` 表索引
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import tempfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.version import (
    APP_VERSION,
    DATAPACK_ASSET,
    DATAPACK_TAG_PREFIX,
    RELEASE_DOWNLOAD_BASE,
    RELEASES_API,
    RELEASES_ATOM,
    RELEASES_PAGE,
)
from modules.storage.connection import data_dir, db_path

_VER_RE = re.compile(r"(\d+(?:\.\d+)*)")
_HEADERS = {
    "Accept": "application/vnd.github+json",
    "User-Agent": f"WuWa-Hekili/{APP_VERSION}",
}


@dataclass(frozen=True)
class AppUpdateInfo:
    """程序新版本信息。"""

    current: str
    latest: str
    tag: str
    url: str
    notes: str
    published_at: str = ""

    @property
    def has_update(self) -> bool:
        return is_newer(self.latest, self.current)


@dataclass(frozen=True)
class DataPackInfo:
    """线上游戏热更数据包信息。"""

    local_version: str
    remote_version: str
    tag: str
    asset_name: str
    download_url: str
    size_bytes: int
    page_url: str
    notes: str = ""

    @property
    def has_update(self) -> bool:
        if not self.remote_version:
            return False
        if not self.local_version:
            return True
        return is_newer(self.remote_version, self.local_version)


@dataclass(frozen=True)
class UpdateCheckResult:
    app: AppUpdateInfo | None = None
    datapack: DataPackInfo | None = None
    error: str = ""


def parse_version(text: str) -> tuple[int, ...]:
    """
    把 `'v3.0.1'` / `'data-3.9'` / `'3.10'` 规范成数字元组 `(3, 0, 1)`。

    末尾多余的 0 裁掉，使 `(3, 0)` 与 `(3, 0, 0)` 相等，避免 tag 写法差异引发误报。
    """
    m = _VER_RE.search(text or "")
    if not m:
        return (0,)
    parts = [int(x) for x in m.group(1).split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def is_newer(remote: str, local: str) -> bool:
    """远端版本号是否严格高于本地版本号。"""
    return parse_version(remote) > parse_version(local)


def local_data_version(db: Path | None = None) -> str:
    """读取本地 `combat.db` 的最新 `dataset.version`（如 `'3.8'`）。读不到返回空串。"""
    target = db or db_path()
    if not target.exists():
        return ""
    try:
        conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True, timeout=3.0)
        try:
            row = conn.execute(
                "SELECT version FROM dataset ORDER BY id DESC LIMIT 1"
            ).fetchone()
            return str(row[0]) if row and row[0] else ""
        finally:
            conn.close()
    except sqlite3.Error:
        return ""


def parse_releases(
    releases: list[dict],
    *,
    current_app: str = APP_VERSION,
    current_data: str | None = None,
) -> UpdateCheckResult:
    """从 GitHub Releases JSON 列表解析出最新程序版本与最新数据包版本（纯函数，便于单测）。"""
    cur_data = local_data_version() if current_data is None else current_data
    app_info: AppUpdateInfo | None = None
    dp_info: DataPackInfo | None = None

    for rel in releases:
        if not isinstance(rel, dict) or rel.get("draft") or rel.get("prerelease"):
            continue
        tag = str(rel.get("tag_name") or "").strip()
        if not tag:
            continue
        html_url = str(rel.get("html_url") or RELEASES_PAGE)
        notes = str(rel.get("body") or "").strip()
        published = str(rel.get("published_at") or "")[:10]
        assets = rel.get("assets") or []

        # 1) 寻找附带热更数据包的 Release（优先 data-* 标签，但也兼容挂在普通版本上的 datapack）
        if dp_info is None:
            for a in assets:
                name = str(a.get("name") or "")
                if name == DATAPACK_ASSET or (
                    tag.startswith(DATAPACK_TAG_PREFIX) and name.endswith(".zip")
                ):
                    dp_ver = tag[len(DATAPACK_TAG_PREFIX):] if tag.startswith(DATAPACK_TAG_PREFIX) else tag
                    dp_info = DataPackInfo(
                        local_version=cur_data,
                        remote_version=dp_ver.lstrip("vV"),
                        tag=tag,
                        asset_name=name,
                        download_url=str(a.get("browser_download_url") or ""),
                        size_bytes=int(a.get("size") or 0),
                        page_url=html_url,
                        notes=notes,
                    )
                    break

        # 2) 非 data-* 标签视为程序版本
        if app_info is None and not tag.startswith(DATAPACK_TAG_PREFIX):
            ver_num = tag.lstrip("vV")
            if _VER_RE.search(ver_num):
                app_info = AppUpdateInfo(
                    current=current_app,
                    latest=ver_num,
                    tag=tag,
                    url=html_url,
                    notes=notes,
                    published_at=published,
                )

        if app_info is not None and dp_info is not None:
            break

    return UpdateCheckResult(app=app_info, datapack=dp_info)


def _fetch_text(url: str, *, accept: str = "*/*", timeout: float = 8.0) -> str:
    headers = dict(_HEADERS, Accept=accept)
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def parse_atom_feed(
    xml_text: str,
    *,
    current_app: str = APP_VERSION,
    current_data: str | None = None,
) -> UpdateCheckResult:
    """
    解析 GitHub `releases.atom` XML 订阅。

    相比 `api.github.com`，Atom 订阅没有匿名 IP 60 次/小时的速率限制（不会触发 HTTP 403）。
    `data-*` 标签直接按 GitHub 固定规则构造 `WuWa_Hekili_datapack.zip` 下载地址。
    """
    cur_data = local_data_version() if current_data is None else current_data
    root = ET.fromstring(xml_text)
    ns = {"a": "http://www.w3.org/2005/Atom"}

    app_info: AppUpdateInfo | None = None
    dp_info: DataPackInfo | None = None

    for entry in root.findall("a:entry", ns):
        eid = (entry.findtext("a:id", "", ns) or "").strip()
        title = (entry.findtext("a:title", "", ns) or "").strip()
        updated = (entry.findtext("a:updated", "", ns) or "")[:10]
        link_el = entry.find("a:link", ns)
        href = link_el.attrib.get("href", RELEASES_PAGE) if link_el is not None else RELEASES_PAGE
        # tag 从 <id> tag:github.com,2008:Repository/<repo_id>/<tag> 或链接末尾提取
        tag = eid.rsplit("/", 1)[-1] if "/" in eid else title
        if not tag:
            continue
        # 跳过预发布（-alpha / -beta / -rc）
        if re.search(r"-(alpha|beta|rc)\b", tag, re.I):
            continue

        if dp_info is None and tag.startswith(DATAPACK_TAG_PREFIX):
            dp_ver = tag[len(DATAPACK_TAG_PREFIX):].lstrip("vV")
            dp_info = DataPackInfo(
                local_version=cur_data,
                remote_version=dp_ver,
                tag=tag,
                asset_name=DATAPACK_ASSET,
                download_url=f"{RELEASE_DOWNLOAD_BASE}/{tag}/{DATAPACK_ASSET}",
                size_bytes=0,
                page_url=href,
                notes="",
            )
        elif app_info is None and not tag.startswith(DATAPACK_TAG_PREFIX):
            # title 有时更精确（如 tag='v3', title='v3.0'），优先取含数字更完整的一边
            ver_src = title if _VER_RE.search(title) else tag
            ver_num = ver_src.lstrip("vV")
            if _VER_RE.search(ver_num):
                app_info = AppUpdateInfo(
                    current=current_app,
                    latest=ver_num,
                    tag=tag,
                    url=href,
                    notes="",
                    published_at=updated,
                )

        if app_info is not None and dp_info is not None:
            break

    return UpdateCheckResult(app=app_info, datapack=dp_info)


def check_updates(
    *,
    atom_url: str = RELEASES_ATOM,
    api_url: str = RELEASES_API,
    timeout: float = 8.0,
    current_app: str = APP_VERSION,
    current_data: str | None = None,
) -> UpdateCheckResult:
    """
    联机检查程序与数据包版本。

    优先走无速率限制的 `releases.atom`（避开公共出口/代理 IP 共享的 GitHub API 403 限流），
    失败时再回退到 GitHub REST API。网络异常不抛错，写入 `error`。
    """
    atom_err = ""
    try:
        xml_text = _fetch_text(atom_url, accept="application/atom+xml, application/xml", timeout=timeout)
        return parse_atom_feed(xml_text, current_app=current_app, current_data=current_data)
    except Exception as e:  # noqa: BLE001
        atom_err = str(e)

    try:
        payload = json.loads(_fetch_text(api_url, accept="application/vnd.github+json", timeout=timeout))
        if not isinstance(payload, list):
            return UpdateCheckResult(error="版本接口返回格式异常")
        return parse_releases(payload, current_app=current_app, current_data=current_data)
    except urllib.error.HTTPError as e:
        if e.code == 403:
            return UpdateCheckResult(error="GitHub 访问受限（HTTP 403），请稍后重试或直接前往 Releases 页")
        return UpdateCheckResult(error=f"GitHub 接口返回 HTTP {e.code}")
    except Exception as e:  # noqa: BLE001
        return UpdateCheckResult(error=f"检查更新失败：{e or atom_err}")


# ------------------------------------------------------------ 数据包热更新

#: 热更包允许写入 `data/` 下的白名单路径前缀（严格拦截任何用户隐私/配置文件）
_ALLOWED_PREFIXES = (
    "combat.db",
    "combat/",
    "icons/skills/",
    "icons/avatars/",
    "icons/general/",
    "icons/echoes/",
)


def _is_allowed_entry(rel: str) -> bool:
    norm = rel.replace("\\", "/").lstrip("/")
    if not norm or norm.endswith("/") or ".." in norm.split("/"):
        return False
    # 允许打包时顶层带一层 `data/` 前缀，也允许直接以 `combat.db` 开头
    if norm.startswith("data/"):
        norm = norm[5:]
    return any(norm == p or norm.startswith(p) for p in _ALLOWED_PREFIXES)


def _strip_data_prefix(rel: str) -> str:
    norm = rel.replace("\\", "/").lstrip("/")
    return norm[5:] if norm.startswith("data/") else norm


def _backup_user_tables(db: Path) -> tuple[list[tuple], list[tuple]]:
    """
    从旧 `combat.db` 提取玩家本地数据：`observed_value`（实测帧数/校正）与 `routine`（剧本索引）。
    热更覆盖新 `combat.db` 后再无损迁回，保证玩家标定过的帧数和轴列表不丢失。
    """
    if not db.exists():
        return [], []
    obs_rows: list[tuple] = []
    routine_rows: list[tuple] = []
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
    try:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()}
        if "observed_value" in tables:
            cols = [r[1] for r in conn.execute("PRAGMA table_info(observed_value)")]
            obs_rows = [tuple(r) for r in conn.execute(
                f"SELECT {', '.join(cols)} FROM observed_value"
            ).fetchall()]
            obs_rows.insert(0, tuple(cols))
        if "routine" in tables:
            cols = [r[1] for r in conn.execute("PRAGMA table_info(routine)")]
            routine_rows = [tuple(r) for r in conn.execute(
                f"SELECT {', '.join(cols)} FROM routine"
            ).fetchall()]
            routine_rows.insert(0, tuple(cols))
    finally:
        conn.close()
    return obs_rows, routine_rows


def _restore_user_tables(db: Path, obs_rows: list[tuple], routine_rows: list[tuple]) -> None:
    if not obs_rows and not routine_rows:
        return
    conn = sqlite3.connect(db, timeout=10.0)
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        for table, rows in (("observed_value", obs_rows), ("routine", routine_rows)):
            if len(rows) < 2:
                continue
            src_cols = rows[0]
            dst_cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            keep_idx = [i for i, c in enumerate(src_cols) if c in dst_cols and c != "id"]
            if not keep_idx:
                continue
            col_names = [src_cols[i] for i in keep_idx]
            placeholders = ", ".join("?" for _ in col_names)
            sql = f"INSERT OR REPLACE INTO {table} ({', '.join(col_names)}) VALUES ({placeholders})"
            for row in rows[1:]:
                conn.execute(sql, tuple(row[i] for i in keep_idx))
        conn.commit()
    finally:
        conn.close()


def apply_datapack_zip(
    zip_path: str | Path,
    target_data_dir: Path | None = None,
    *,
    on_progress: Callable[[str], None] | None = None,
) -> dict:
    """
    将热更数据包 zip 安全应用到 `data/` 目录。

    - 只写入白名单路径（`combat.db` / `combat/*.json` / `icons/*`），绝不触碰 `user.db`、`config.json`、`routines/`。
    - 替换 `combat.db` 前自动备份并恢复 `observed_value` 与 `routine` 表。
    - 清理旧的 `combat.db-wal` / `combat.db-shm`，避免 SQLite 读取残余 WAL 报错。
    """
    dest = Path(target_data_dir) if target_data_dir else data_dir()
    dest.mkdir(parents=True, exist_ok=True)
    log = on_progress or (lambda _msg: None)

    applied = 0
    skipped = 0
    replaced_db = False

    with tempfile.TemporaryDirectory(prefix="wuwa_dp_") as tmp:
        tmp_dir = Path(tmp)
        with zipfile.ZipFile(zip_path, "r") as zf:
            members = zf.infolist()
            log(f"校验数据包（共 {len(members)} 项）…")
            for info in members:
                if info.is_dir():
                    continue
                if not _is_allowed_entry(info.filename):
                    skipped += 1
                    continue
                rel = _strip_data_prefix(info.filename)
                out_file = tmp_dir / rel
                out_file.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, open(out_file, "wb") as dst:
                    shutil.copyfileobj(src, dst)

        # 1) 若包含新 combat.db，先备份玩家实测表并校验新库可打开，再原子替换
        staged_db = tmp_dir / "combat.db"
        if staged_db.exists():
            log("校验新配表库并保留本地实测数据…")
            test_conn = sqlite3.connect(f"file:{staged_db}?mode=ro", uri=True)
            try:
                test_conn.execute("SELECT COUNT(*) FROM character").fetchone()
            finally:
                test_conn.close()

            live_db = dest / "combat.db"
            obs_rows, routine_rows = _backup_user_tables(live_db)
            _restore_user_tables(staged_db, obs_rows, routine_rows)

            for suffix in ("-wal", "-shm"):
                sidecar = dest / f"combat.db{suffix}"
                if sidecar.exists():
                    try:
                        sidecar.unlink()
                    except OSError:
                        pass
            shutil.copy2(staged_db, live_db)
            replaced_db = True
            applied += 1

        # 2) 复制其余白名单文件（JSON / 图标）
        for path in tmp_dir.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(tmp_dir)
            if rel.as_posix() == "combat.db":
                continue
            dst_file = dest / rel
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dst_file)
            applied += 1

    new_ver = local_data_version(dest / "combat.db")
    log(f"热更完成：写入 {applied} 个文件，跳过 {skipped} 项，当前数据版本 {new_ver or '未知'}")
    return {
        "applied": applied,
        "skipped": skipped,
        "replaced_db": replaced_db,
        "version": new_ver,
    }


def download_and_apply_datapack(
    info: DataPackInfo,
    *,
    target_data_dir: Path | None = None,
    on_progress: Callable[[str], None] | None = None,
    timeout: float = 60.0,
) -> dict:
    """下载线上 `DataPackInfo` 对应的 zip 并热更到本地 `data/`。"""
    if not info.download_url:
        raise ValueError("数据包缺少下载地址")
    log = on_progress or (lambda _msg: None)
    size_txt = f"（{info.size_bytes / 1024 / 1024:.1f} MB）" if info.size_bytes else ""
    log(f"正在下载数据包 {info.asset_name}{size_txt}…")

    req = urllib.request.Request(info.download_url, headers=_HEADERS)
    with tempfile.NamedTemporaryFile(prefix="wuwa_dp_", suffix=".zip", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(tmp_path, "wb") as out:
            total = int(resp.headers.get("Content-Length") or info.size_bytes or 0)
            got = 0
            last_pct = -1
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                got += len(chunk)
                if total > 0:
                    pct = min(100, int(got * 100 / total))
                    if pct >= last_pct + 20:
                        last_pct = pct
                        log(f"下载进度：{pct}%（{got / 1024 / 1024:.1f} / {total / 1024 / 1024:.1f} MB）")
        return apply_datapack_zip(tmp_path, target_data_dir=target_data_dir, on_progress=log)
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
