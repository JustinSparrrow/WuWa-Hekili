"""
一键打包「游戏热更数据包」（`WuWa_Hekili_datapack.zip`）。

鸣潮大版本更新后，在仓库运行完 `python -m pipelines.updater` 后执行本脚本：

    python tools/build/make_datapack.py
    python tools/build/make_datapack.py --out out/WuWa_Hekili_datapack.zip

然后把产出的 `WuWa_Hekili_datapack.zip` 上传到 GitHub Release（标签如 `data-3.9`）。
用户端 EXE 会在首页自动检测到新数据包，一键热更并保留个人键位、轴与实测帧数，
无需重新下载 120+ MB 整包。

安全边界：绝不打入 `user.db`、`config.json`、`kuro/`、`configs/routines/`、`observed_value` 以外的隐私文件；
并对 `combat.db` 做副本清理（清空 `routine` / `observed_value`），确保不把作者本机的私人剧本或实测表带出去。
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.version import DATAPACK_ASSET  # noqa: E402
from modules.storage.connection import data_dir  # noqa: E402

_COMBAT_JSONS = (
    "wiki_skills.json",
    "frames_community.json",
    "scaling.json",
    "resources.json",
    "tune_break.json",
)
_ICON_DIRS = ("skills", "avatars", "general", "echoes")


def _clean_combat_db(src_db: Path, dst_db: Path) -> str:
    """复制 `combat.db` 并清空本机私有表（`routine` / `observed_value`），返回配表版本号。"""
    shutil.copy2(src_db, dst_db)
    conn = sqlite3.connect(dst_db)
    try:
        conn.execute("PRAGMA journal_mode = DELETE")
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()}
        for tbl in ("routine", "observed_value"):
            if tbl in tables:
                conn.execute(f"DELETE FROM {tbl}")
        conn.commit()
        conn.execute("VACUUM")
        row = conn.execute(
            "SELECT version FROM dataset ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return str(row[0]) if row and row[0] else "unknown"
    finally:
        conn.close()


def build_datapack(out_zip: Path, *, include_icons: bool = True) -> dict:
    src_data = data_dir()
    src_db = src_data / "combat.db"
    if not src_db.exists():
        raise FileNotFoundError(f"找不到 {src_db}")

    out_zip.parent.mkdir(parents=True, exist_ok=True)
    count = 0

    with tempfile.TemporaryDirectory(prefix="wuwa_mkdp_") as tmp:
        clean_db = Path(tmp) / "combat.db"
        ver = _clean_combat_db(src_db, clean_db)

        with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED,
                             compresslevel=6) as zf:
            zf.write(clean_db, "combat.db")
            count += 1

            for name in _COMBAT_JSONS:
                p = src_data / "combat" / name
                if p.exists():
                    zf.write(p, f"combat/{name}")
                    count += 1

            if include_icons:
                for sub in _ICON_DIRS:
                    d = src_data / "icons" / sub
                    if not d.is_dir():
                        continue
                    for f in sorted(d.rglob("*")):
                        if f.is_file():
                            rel = f.relative_to(src_data).as_posix()
                            zf.write(f, rel)
                            count += 1

    h = hashlib.sha256(out_zip.read_bytes()).hexdigest()
    size_mb = out_zip.stat().st_size / 1024 / 1024
    return {
        "path": str(out_zip),
        "version": ver,
        "files": count,
        "size_mb": round(size_mb, 2),
        "sha256": h,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="打包游戏热更数据包 WuWa_Hekili_datapack.zip")
    ap.add_argument("--out", default=str(_ROOT / "out" / DATAPACK_ASSET),
                    help="输出 zip 路径")
    ap.add_argument("--no-icons", action="store_true",
                    help="只打 combat.db 与 JSON（更小，约 1 MB）")
    args = ap.parse_args(argv)

    info = build_datapack(Path(args.out), include_icons=not args.no_icons)
    print(f"[datapack] OK -> {info['path']}")
    print(f"  配表版本 : {info['version']}（建议 Release tag：data-{info['version']}）")
    print(f"  文件数量 : {info['files']}")
    print(f"  文件大小 : {info['size_mb']} MB")
    print(f"  SHA-256  : {info['sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
