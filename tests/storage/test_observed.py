"""
实测参数（`observed_value`）的读写。

为什么单独测
------------
沙盘里填的"这招 0.3 秒就能切人、animation 1.4 秒"**只存在于这张表**：
它不参与配表重建，是玩家唯一的劳动成果。写入路径要是错了（键拼错、upsert 不生效、
`None` 没删掉），表现是"填了、看起来存了、重开就没了"，最难查。

这里用**内存库**跑，不碰 `data/combat.db` —— 测试污染生产数据比测试失败更糟。
"""

import os
import sqlite3
import sys
import unittest

_here = os.path.dirname(os.path.abspath(__file__))
_root = _here
while not os.path.exists(os.path.join(_root, "main.py")):
    _parent = os.path.dirname(_root)
    if _parent == _root:
        break
    _root = _parent
if _root not in sys.path:
    sys.path.insert(0, _root)

from modules.storage import dao                        # noqa: E402
from modules.storage.connection import SCHEMA_SQL      # noqa: E402


class TestObserved(unittest.TestCase):
    KEY = "forte|重斩·终夜伤害"

    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA_SQL.read_text(encoding="utf-8"))

    def tearDown(self):
        self.conn.close()

    def _obs(self):
        return dao.find_observed("赞妮", conn=self.conn)

    def test_write_and_read(self):
        dao.set_observed("赞妮", "skill", self.KEY, "cast_ms", 300, conn=self.conn)
        dao.set_observed("赞妮", "skill", self.KEY, "anim_ms", 1400, conn=self.conn)
        got = self._obs()[("skill", self.KEY)]
        self.assertEqual(got, {"cast_ms": 300.0, "anim_ms": 1400.0})

    def test_upsert_overwrites(self):
        """同一个键再写一次是**改**不是插一条，否则读回来会随机取到旧值。"""
        dao.set_observed("赞妮", "skill", self.KEY, "cast_ms", 300, conn=self.conn)
        dao.set_observed("赞妮", "skill", self.KEY, "cast_ms", 260, conn=self.conn)
        self.assertEqual(self._obs()[("skill", self.KEY)]["cast_ms"], 260.0)
        n = self.conn.execute("SELECT COUNT(*) FROM observed_value").fetchone()[0]
        self.assertEqual(n, 1)

    def test_none_deletes_only_that_field(self):
        """
        `None` = "清掉，回到解包值"，不是"设成 0"。

        设成 0 的话，"占场 0ms"会被当成真值用，整条轴的时间全塌成 0。
        """
        dao.set_observed("赞妮", "skill", self.KEY, "cast_ms", 300, conn=self.conn)
        dao.set_observed("赞妮", "skill", self.KEY, "anim_ms", 1400, conn=self.conn)
        dao.set_observed("赞妮", "skill", self.KEY, "cast_ms", None, conn=self.conn)
        self.assertEqual(self._obs()[("skill", self.KEY)], {"anim_ms": 1400.0})

    def test_concert_lives_on_param_layer(self):
        """
        协奏必须写 `param` 层：`v_action` 的 COALESCE 就是按这个键覆盖的。
        写到 `skill` 层的话，沙盘能读、账本读不到，两边差几点而且都"合理"。
        """
        dao.set_observed("赞妮", "param", self.KEY, "concert", 8, conn=self.conn)
        self.assertEqual(self._obs()[("param", self.KEY)]["concert"], 8.0)
        self.assertNotIn(("skill", self.KEY), self._obs())

    def test_keys_are_scoped_by_character(self):
        dao.set_observed("赞妮", "skill", self.KEY, "cast_ms", 300, conn=self.conn)
        self.assertEqual(dao.find_observed("菲比", conn=self.conn), {})


if __name__ == "__main__":
    unittest.main()


class TestOverrides(unittest.TestCase):
    """
    校正台的覆盖（改名/分组/图标）和沙盘的实测参数**共用同一批行**。

    分开靠两件事：字段白名单、以及"键里有没有 `|`"。
    搞错的后果是静默的：把 `alias` 当成 `cast_ms` 读，占场时长会变成 0；
    反过来更糟 —— 改名了，但玩家量了半天的时长跟着键一起失效。
    """

    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA_SQL.read_text(encoding="utf-8"))

    def tearDown(self):
        self.conn.close()

    def test_alias_and_cast_live_on_the_same_key(self):
        key = "basic|第一段伤害"
        dao.set_observed("赞妮", "skill", key, "alias", None,
                         value_text="3A", conn=self.conn)
        dao.set_observed("赞妮", "skill", key, "cast_ms", 300, conn=self.conn)

        ov = dao.find_overrides("赞妮", conn=self.conn)
        # 覆盖只认显示字段：cast_ms 不许被当成"名字"
        self.assertEqual(ov[("action", key)], {"alias": "3A"})
        # 实测参数那边也只认数字字段，alias 不许混进去
        obs = dao.find_observed("赞妮", conn=self.conn)
        self.assertEqual(obs[("skill", key)], {"cast_ms": 300.0})

    def test_category_label_uses_character_layer(self):
        dao.set_observed("赞妮", "character", "forte", "label", None,
                         value_text="重斩", conn=self.conn)
        ov = dao.find_overrides("赞妮", conn=self.conn)
        self.assertEqual(ov[("category", "forte")], {"label": "重斩"})

    def test_clearing_override_restores_default(self):
        key = "basic|第一段伤害"
        dao.set_observed("赞妮", "skill", key, "alias", None,
                         value_text="3A", conn=self.conn)
        dao.set_observed("赞妮", "skill", key, "alias", None, conn=self.conn)
        self.assertEqual(dao.find_overrides("赞妮", conn=self.conn), {})
