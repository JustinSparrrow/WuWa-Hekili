"""
把 `configs/routines/*.json` 导进 `routine` 表。

为什么要入库
------------
现在剧本选择窗靠 `os.listdir` 列目录。这有三个问题：

1. **文件名的排序就是展示顺序** —— 想按"最近用的"或"队伍"排，只能改文件名
2. **打包后目录可能是只读的**（装在 Program Files），下载的轴写不进去
3. **元数据要每次打开文件才看得到**（队伍成员、几步），列表一多就卡

入库之后，列表是查表 + 排序，内容是读 `raw_json`，文件只是导入导出用的载体。

`routine` 表不带 `dataset_id` —— 重建配表库时不会被清掉。角色用英文名文本
引用，不存 character_id（重建后 id 会重排，存 id 会让所有轴指错人且不报错）。

用法
----
    python -m tools.factory.routine_indexer            # 导入/更新
    python -m tools.factory.routine_indexer --dry-run  # 只看扫到几条
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.storage import connect                      # noqa: E402
from modules.storage.dao import count_steps              # noqa: E402

ROUTINES = ROOT / "hekili" / "configs" / "routines"


def _log(msg: str) -> None:
    print(msg, flush=True)


def scan(folder: Path = ROUTINES) -> list[dict]:
    """扫目录，返回待入库的字典列表（不碰库）。"""
    out = []
    if not folder.is_dir():
        return out
    for path in sorted(folder.glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            _log(f"  跳过 {path.name}：{e}")
            continue
        if not isinstance(raw, dict):
            continue
        name = raw.get("name") or path.stem
        out.append({
            "name": name,
            "file_name": path.name,
            "team_json": json.dumps(raw.get("team_config") or {}, ensure_ascii=False),
            "aliases_json": json.dumps(raw.get("team_aliases") or {}, ensure_ascii=False),
            "initial_char": int(raw.get("initial_char_index") or 1),
            "step_count": count_steps(raw),
            "raw_json": json.dumps(raw, ensure_ascii=False),
            "source": "local",
            "updated_at": datetime.fromtimestamp(path.stat().st_mtime)
                                  .isoformat(timespec="seconds"),
        })
    return out


def index(conn, rows: list[dict], *, dry_run: bool = False) -> int:
    """
    写库。用 `name` 做 upsert —— 同一个名字的轴反复导入只会更新，不会重复。

    **不删库里有但目录里没有的**：那可能是下载来还没落盘的，或者用户
    手动移动过文件。清理要单独做（`--prune`），不能默认删用户数据。
    """
    if dry_run:
        return len(rows)
    conn.executemany(
        """INSERT INTO routine
             (name, file_name, team_json, aliases_json, initial_char,
              step_count, raw_json, source, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(name) DO UPDATE SET
             file_name    = excluded.file_name,
             team_json    = excluded.team_json,
             aliases_json = excluded.aliases_json,
             initial_char = excluded.initial_char,
             step_count   = excluded.step_count,
             raw_json     = excluded.raw_json,
             updated_at   = excluded.updated_at""",
        [(r["name"], r["file_name"], r["team_json"], r["aliases_json"],
          r["initial_char"], r["step_count"], r["raw_json"],
          r["source"], r["updated_at"]) for r in rows])
    conn.commit()
    return len(rows)


def main() -> None:
    dry = "--dry-run" in sys.argv
    rows = scan()
    if not rows:
        _log(f"没有扫到剧本：{ROUTINES}")
        return
    for r in rows:
        _log(f"  {r['name']:<20}{r['file_name']:<28}{r['step_count']:>4} 步")

    with connect() as conn:
        n = index(conn, rows, dry_run=dry)
        _log(f"\n{'[预演] ' if dry else ''}写入/更新 {n} 条")
        if not dry:
            total = conn.execute("SELECT COUNT(*) FROM routine").fetchone()[0]
            _log(f"库里现有 {total} 条剧本")


if __name__ == "__main__":
    main()
