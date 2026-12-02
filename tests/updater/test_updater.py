"""持续更新模块（`pipelines/updater`）单元测试。"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from pipelines.updater import runner


class TestUpdater(unittest.TestCase):
    def test_status_mode_offline_audit(self):
        """离线 --status 模式不联网、毫秒级产出完整报告与滞后提醒。"""
        rep = runner.run_update(mode="status")
        self.assertEqual(rep.mode, "status")
        self.assertIsNone(rep.remote_version)
        self.assertNotEqual(rep.local_version, "unknown")
        self.assertIsInstance(rep.gaps, dict)
        self.assertIsInstance(rep.reminders, list)
        text = runner.format_report(rep)
        self.assertIn("鸣潮数据持续更新报告", text)

    def test_check_mode_detects_new_version_without_mutating(self):
        """--check 模式发现新版本时只输出升级提醒，不执行任何子进程。"""
        with patch.object(runner, "detect_remote_version", return_value="9.9"), \
             patch.object(runner, "_run_module") as mock_run:
            rep = runner.run_update(mode="check")
        mock_run.assert_not_called()
        self.assertEqual(rep.remote_version, "9.9")
        self.assertTrue(any("发现新版本" in r for r in rep.reminders))

    def test_update_mode_keeps_local_data_when_community_stale(self):
        """社区数据源失败时标为 stale 并保留本地旧数据，不中断其余步骤。"""
        def fake_run(mod, extra_args=None, timeout=300):
            if "frame_importer" in mod:
                return 1, "WuwaLAB 尚未更新"
            return 0, "ok"

        with patch.object(runner, "detect_remote_version", return_value=runner.local_db_version()), \
             patch.object(runner, "_run_module", side_effect=fake_run):
            rep = runner.run_update(mode="update", only={"wiki", "frames"})

        by_key = {s.key: s for s in rep.steps}
        self.assertEqual(by_key["wiki"].status, "ok")
        self.assertEqual(by_key["frames"].status, "stale")
        self.assertIn("保留本地旧数据", by_key["frames"].detail)

    def test_update_mode_skips_raw_rebuild_when_version_unchanged(self):
        """线上与本地版本相同时，未传 --force 自动跳过重抓配表，仅补抓社区滞后源。"""
        called = []

        def fake_run(mod, extra_args=None, timeout=300):
            called.append(mod)
            return 0, "ok"

        with patch.object(runner, "detect_remote_version", return_value=runner.local_db_version()), \
             patch.object(runner, "_run_module", side_effect=fake_run):
            rep = runner.run_update(mode="update", skip={"echo_icons", "icons"})

        skipped = {s.key for s in rep.steps if s.status == "skipped"}
        self.assertTrue({"combat", "weapons", "echoes", "build_db"}.issubset(skipped))
        self.assertIn("pipelines.combat.frame_importer", called)


if __name__ == "__main__":
    unittest.main()
