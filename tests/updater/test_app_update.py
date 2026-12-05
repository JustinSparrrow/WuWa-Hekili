"""
在线版本检查、数据包热更新与 --worker 子命令分发的单元测试。
"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.update_checker import (
    apply_datapack_zip,
    is_newer,
    local_data_version,
    parse_atom_feed,
    parse_releases,
    parse_version,
)


class TestVersionCompare(unittest.TestCase):
    def test_parse_version_normalizes_prefix_and_trailing_zeros(self):
        self.assertEqual(parse_version("v3.0.1"), (3, 0, 1))
        self.assertEqual(parse_version("v3.0.0"), (3,))
        self.assertEqual(parse_version("v3"), (3,))
        self.assertEqual(parse_version("data-3.9"), (3, 9))
        self.assertEqual(parse_version(""), (0,))

    def test_semantic_compare_handles_multidigit(self):
        self.assertTrue(is_newer("3.10.0", "3.2.0"))
        self.assertTrue(is_newer("v3.0.2", "3.0.1"))
        self.assertFalse(is_newer("v3.0", "3.0.0"))
        self.assertFalse(is_newer("3.0.1", "3.0.2"))


class TestParseReleases(unittest.TestCase):
    def test_splits_app_release_and_datapack_release(self):
        releases = [
            {
                "tag_name": "data-3.9",
                "draft": False,
                "prerelease": False,
                "html_url": "https://example.com/data-3.9",
                "body": "鸣潮 3.9 配表",
                "published_at": "2026-12-10T08:00:00Z",
                "assets": [
                    {
                        "name": "WuWa_Hekili_datapack.zip",
                        "browser_download_url": "https://example.com/dp.zip",
                        "size": 5_242_880,
                    }
                ],
            },
            {
                "tag_name": "v3.1.0",
                "draft": False,
                "prerelease": False,
                "html_url": "https://example.com/v3.1.0",
                "body": "新增热更新",
                "published_at": "2026-12-08T08:00:00Z",
                "assets": [],
            },
        ]
        res = parse_releases(releases, current_app="3.0.1", current_data="3.8")
        self.assertIsNotNone(res.app)
        self.assertTrue(res.app.has_update)
        self.assertEqual(res.app.latest, "3.1.0")
        self.assertIsNotNone(res.datapack)
        self.assertTrue(res.datapack.has_update)
        self.assertEqual(res.datapack.remote_version, "3.9")
        self.assertEqual(res.datapack.download_url, "https://example.com/dp.zip")

    def test_skips_draft_and_prerelease(self):
        releases = [
            {"tag_name": "v9.9.9", "draft": True, "prerelease": False, "assets": []},
            {"tag_name": "v9.9.8-beta", "draft": False, "prerelease": True, "assets": []},
            {"tag_name": "v3.0.1", "draft": False, "prerelease": False, "assets": []},
        ]
        res = parse_releases(releases, current_app="3.0.1", current_data="3.8")
        self.assertIsNotNone(res.app)
        self.assertFalse(res.app.has_update)
        self.assertIsNone(res.datapack)

    def test_parse_atom_feed_extracts_app_and_datapack(self):
        xml = """<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <id>tag:github.com,2008:Repository/123/data-3.9</id>
            <updated>2026-12-10T08:00:00Z</updated>
            <link rel="alternate" type="text/html" href="https://github.com/JustinSparrrow/WuWa-Hekili/releases/tag/data-3.9"/>
            <title>data-3.9</title>
          </entry>
          <entry>
            <id>tag:github.com,2008:Repository/123/v3.2.0-beta</id>
            <updated>2026-12-09T08:00:00Z</updated>
            <link rel="alternate" type="text/html" href="https://github.com/JustinSparrrow/WuWa-Hekili/releases/tag/v3.2.0-beta"/>
            <title>v3.2.0-beta</title>
          </entry>
          <entry>
            <id>tag:github.com,2008:Repository/123/v3.1.0</id>
            <updated>2026-12-08T08:00:00Z</updated>
            <link rel="alternate" type="text/html" href="https://github.com/JustinSparrrow/WuWa-Hekili/releases/tag/v3.1.0"/>
            <title>v3.1.0</title>
          </entry>
        </feed>"""
        res = parse_atom_feed(xml, current_app="3.0.1", current_data="3.8")
        self.assertIsNotNone(res.app)
        self.assertTrue(res.app.has_update)
        self.assertEqual(res.app.latest, "3.1.0")
        self.assertIsNotNone(res.datapack)
        self.assertTrue(res.datapack.has_update)
        self.assertEqual(res.datapack.remote_version, "3.9")
        self.assertTrue(res.datapack.download_url.endswith("/data-3.9/WuWa_Hekili_datapack.zip"))


class TestDataPackHotUpdate(unittest.TestCase):
    def _make_db(self, path: Path, version: str, obs_val: float | None = None) -> None:
        conn = sqlite3.connect(path)
        conn.executescript(
            """
            CREATE TABLE dataset (id INTEGER PRIMARY KEY AUTOINCREMENT, version TEXT);
            CREATE TABLE character (id INTEGER PRIMARY KEY AUTOINCREMENT, name_cn TEXT);
            CREATE TABLE observed_value (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                character TEXT, scope TEXT, key TEXT, field TEXT, value REAL
            );
            CREATE TABLE routine (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE, body TEXT
            );
            """
        )
        conn.execute("INSERT INTO dataset (version) VALUES (?)", (version,))
        conn.execute("INSERT INTO character (name_cn) VALUES (?)", ("散华",))
        if obs_val is not None:
            conn.execute(
                "INSERT INTO observed_value (character, scope, key, field, value) "
                "VALUES ('散华', 'skill', 'basic|普攻', 'cast_ms', ?)",
                (obs_val,),
            )
            conn.execute(
                "INSERT INTO routine (name, body) VALUES ('我的轴', '{}')"
            )
        conn.commit()
        conn.close()

    def test_apply_preserves_user_files_and_observed_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            live_data = root / "live_data"
            live_data.mkdir()

            # 现有用户数据：旧库 + config + user.db + 自定义轴
            self._make_db(live_data / "combat.db", "3.8", obs_val=420.0)
            (live_data / "config.json").write_text('{"keep": true}', encoding="utf-8")
            (live_data / "user.db").write_text("SECRET_USER_DB", encoding="utf-8")
            (live_data / "configs" / "routines").mkdir(parents=True)
            (live_data / "configs" / "routines" / "my.json").write_text("{}", encoding="utf-8")

            # 构造热更包（故意塞入非法路径尝试覆盖 config.json / user.db / 路径穿越）
            new_db = root / "new_combat.db"
            self._make_db(new_db, "3.9", obs_val=None)
            dp_zip = root / "dp.zip"
            with zipfile.ZipFile(dp_zip, "w") as zf:
                zf.write(new_db, "combat.db")
                zf.writestr("combat/scaling.json", '{"v": 3.9}')
                zf.writestr("icons/skills/test.png", b"PNGDATA")
                zf.writestr("config.json", '{"hacked": true}')
                zf.writestr("user.db", "WIPED")
                zf.writestr("../escape.txt", "NOPE")

            res = apply_datapack_zip(dp_zip, target_data_dir=live_data)
            self.assertTrue(res["replaced_db"])
            self.assertEqual(res["version"], "3.9")
            self.assertEqual(res["applied"], 3)
            self.assertEqual(res["skipped"], 3)

            # 个人文件毫发无损
            self.assertEqual((live_data / "config.json").read_text(encoding="utf-8"), '{"keep": true}')
            self.assertEqual((live_data / "user.db").read_text(encoding="utf-8"), "SECRET_USER_DB")
            self.assertTrue((live_data / "configs" / "routines" / "my.json").exists())
            self.assertFalse((root / "escape.txt").exists())

            # 新库升级到 3.9，且旧库的 observed_value 和 routine 完整保留
            self.assertEqual(local_data_version(live_data / "combat.db"), "3.9")
            conn = sqlite3.connect(live_data / "combat.db")
            try:
                obs = conn.execute("SELECT value FROM observed_value").fetchone()
                rt = conn.execute("SELECT name FROM routine").fetchone()
                self.assertEqual(obs[0], 420.0)
                self.assertEqual(rt[0], "我的轴")
            finally:
                conn.close()


class TestMainWorkerDispatch(unittest.TestCase):
    def test_worker_unknown_task_exits_2(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), "--worker", "no-such-task"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("未知", proc.stderr)

    def test_worker_updater_status_runs_without_qt(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), "--worker", "updater", "--status"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)


if __name__ == "__main__":
    unittest.main()
