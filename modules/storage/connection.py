"""
数据库连接与统一目录出口。

所有 SQL 读写经由 `modules/storage/dao.py` 执行，本文件提供：
- 路径根：`repo_root()` / `data_dir()` / `db_path()` / `user_db_path()` / `icons_dir()` / `out_dir()` / `report_out_dir()`
- 连接初始化：`connect()`（开启 WAL 与外键）、`connect_user()`（自动建表补列）、`ensure_schema()`、`recreate_views()`、`seed_static()`
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# 表结构和视图分开两个文件：表很少变，视图经常变（改查询口径不该改表）
SCHEMA_SQL = HERE / "schema.sql"
VIEWS_SQL = HERE / "views.sql"
#: 玩家账号数据单独一个库。**不进版本库** —— 里面是账号信息（UID / 角色 / 声骸）
USER_SCHEMA_SQL = HERE / "user_schema.sql"

# 静态数据：配表里没有、只能按游戏内数值手工维护的那部分（声骸词条池）。
# 单独一个文件而不用 Python 字符串，是为了能直接贴给游戏内面板核对。
SEED_ECHO_STATS_SQL = HERE / "seed_echo_stats.sql"


def repo_root() -> Path:
    """
    仓库根（含 main.py 的那一级）。

    storage 不能 import modules.hekili.utils.paths —— 那会让底层反过来依赖业务模块。
    所以这里自己向上找，判据跟 tools/ 那套 bootstrap 保持一致。
    打包后 sys.frozen 为真，资源在 exe 同级。
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    p = HERE
    while p != p.parent:
        if (p / "main.py").exists():
            return p
        p = p.parent
    return HERE.parent


def data_dir() -> Path:
    """数据根。配表快照（JSON / _raw）和库文件都在这下面。"""
    return repo_root() / "data"


def db_path() -> Path:
    """配表库。可重建，跟着仓库走。"""
    return data_dir() / "combat.db"


def user_db_path() -> Path:
    """
    玩家账号库。**和配表库故意分开**：

        combat.db  配表快照，删了能重抓，进版本库
        user.db    你的号上有什么（UID / 角色 / 共鸣链 / 声骸），不进版本库

    分开之后删配表不伤数据、清账号数据也不动配表，两个库的备份策略也不一样。
    """
    return data_dir() / "user.db"


def out_dir() -> Path:
    """所有生成物的根（仓库根 `out/`，打包后在 exe 同级）。"""
    return repo_root() / "out"


def report_out_dir() -> Path:
    """
    角色报表 / 体检页的统一输出目录（`out/report/`）。

    **这些网页之间有硬编码的相对跳转**：

        entry.py     → characters/<名>.html、character_atlas.html
        report.py    → ../index.html
        gen_review_page.py → 上面这几张

    所以它们必须共处一室，随便挪一个就会点出 404（而且不报错，只是点了没反应）。
    以前各自拼 `repo_root()/calc/out`，v3.50 把 calc 挪进 modules 之后，
    那个路径在仓库根下变成了一个**孤立的 `calc/` 目录** —— 看着像遗留代码。
    """
    return repo_root() / "out" / "report"


def icons_root() -> Path:
    """全项目图标根目录（`data/icons`，下分 `skills/`、`avatars/`、`general/` 三平级目录）。"""
    return data_dir() / "icons"


def skill_icons_dir() -> Path:
    """官方扁平技能图标目录（`data/icons/skills`）。"""
    return icons_root() / "skills"


def avatars_dir() -> Path:
    """角色头像扁平目录（`data/icons/avatars/<英文名>.png`）。"""
    return icons_root() / "avatars"


def general_icons_dir() -> Path:
    """全角色通用图标目录（`data/icons/general`，含武器普攻、跳跃、协奏值）。"""
    return icons_root() / "general"


def echo_icons_dir() -> Path:
    """声骸图标缓存目录（`data/icons/echoes/<phantomId>.png`）。"""
    return icons_root() / "echoes"


def icons_dir() -> Path:
    """兼容别名：返回图标根目录（`data/icons`）。"""
    return icons_root()


def connect(path: str | Path | None = None, readonly: bool = False) -> sqlite3.Connection:
    """
    打开数据库。WAL + 外键约束是必须的：

    - WAL 让"一个进程写、多个进程读"能同时进行，悬浮窗 30Hz 读的时候
      建库脚本不会把它锁死。
    - foreign_keys 默认是关的！不显式打开，ON DELETE CASCADE 完全不起作用，
      重建库时 skill_param 会留下一堆孤儿行。
    """
    p = Path(path) if path else db_path()
    if readonly:
        conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5.0)
    else:
        p.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(p, timeout=10.0)
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.row_factory = sqlite3.Row
    return conn


def ensure_schema(conn: sqlite3.Connection) -> None:
    """建表（IF NOT EXISTS，可重复执行）。"""
    conn.executescript(SCHEMA_SQL.read_text(encoding="utf-8"))


def connect_user(readonly: bool = False,
                 path: str | Path | None = None) -> sqlite3.Connection:
    """
    打开玩家账号库，**必要时自动建表**。

    第一次跑就是空文件，让调用方自己记得建表迟早会漏一次，
    症状是"查 user_character 报 no such table"。
    """
    p = Path(path) if path else user_db_path()
    if not readonly:
        p.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(p, readonly=readonly)
    if not readonly:
        conn.executescript(USER_SCHEMA_SQL.read_text(encoding="utf-8"))
        _add_missing_columns(conn)
        conn.commit()
    return conn


#: 加列只能靠 ALTER：`CREATE TABLE IF NOT EXISTS` 对已存在的表什么都不做，
#: 所以老库不会自动长出新列，必须在这里补一次。
_USER_COLUMNS = {
    "account": {"role_num": "INTEGER DEFAULT 0", "game_level": "TEXT"},
    "user_character": {},
    "user_echo": {"set_name": "TEXT", "set_pieces": "INTEGER DEFAULT 0"},
}


def _add_missing_columns(conn: sqlite3.Connection) -> None:
    for table, cols in _USER_COLUMNS.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for name, decl in cols.items():
            if name not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


def recreate_views(conn: sqlite3.Connection) -> None:
    """
    重建视图（DROP + CREATE）。表结构没变但口径变了时调这个。

    **先统一删掉库里所有视图，再执行 views.sql**。
    以前依赖每个视图自己在文件里写一句 `DROP VIEW IF EXISTS`，
    结果删视图时那两句跟着一起被删了 —— 视图就永远留在库里，
    `views.sql` 里也搜不到它，成了谁都发现不了的僵尸。

    现在 `views.sql` 只写 CREATE：想废弃一个视图，删掉它的 CREATE 就行，
    下次重建时这里会把它清掉。
    """
    for (name,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'view'").fetchall():
        conn.execute(f'DROP VIEW IF EXISTS "{name}"')
    conn.executescript(VIEWS_SQL.read_text(encoding="utf-8"))
    conn.commit()


def seed_static(conn: sqlite3.Connection) -> None:
    """
    写入静态数据（声骸词条池）。

    幂等：全部用 INSERT OR REPLACE + UNIQUE 约束，重跑不会重复也不会报错，
    改了数值重跑一次就生效。所以可以挂在每次建库流程里，不用单独跑。
    """
    conn.executescript(SEED_ECHO_STATS_SQL.read_text(encoding="utf-8"))
    conn.commit()
