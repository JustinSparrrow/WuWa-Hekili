"""
玩家账号库（`data/user.db`）的表结构与读写。

钉住三件事：

1. **两个库是分开的** —— 账号数据不能落进 `combat.db`，那个库跟着仓库走。
   这条测试用临时路径建库，顺便验证 `connect_user(path=...)` 真的能脱离默认位置。
2. **一个人只有一个角色行、一套声骸** —— 靠 UNIQUE 约束 + ON CONFLICT 覆盖。
   不加约束的后果是每次同步都多一行，界面上的"角色数"越同步越大。
3. **声骸按槽位覆盖** —— 同一槽位换了一件，必须替换而不是追加。

运行：
    python -m unittest discover -s storage/tests -p "test_*.py"
"""

import os
import sys
import tempfile
import unittest

_root = os.path.dirname(os.path.abspath(__file__))
while not os.path.exists(os.path.join(_root, "main.py")):
    _parent = os.path.dirname(_root)
    if _parent == _root:
        break
    _root = _parent
sys.path.insert(0, _root)

from modules.storage import connection, dao                             # noqa: E402


class TestUserDb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "user.db")
        self.conn = connection.connect_user(path=self.path)

    def tearDown(self):
        self.conn.close()

    def test_schema_created(self):
        names = {r[0] for r in self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertEqual(names, {"account", "user_character", "user_echo"})

    def test_account_is_single_row(self):
        dao.save_account("100000001", "测试", "role-1", "1", conn=self.conn)
        dao.save_account("100000001", "改名了", "role-1", "1", conn=self.conn)
        rows = self.conn.execute("SELECT nickname FROM account").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], "改名了")

    def test_character_upsert_not_append(self):
        dao.upsert_user_character("莉莉", level=80, chain_level=2, conn=self.conn)
        dao.upsert_user_character("莉莉", level=90, chain_level=6, conn=self.conn)
        chars = dao.list_user_characters(conn=self.conn)
        self.assertEqual(len(chars), 1)
        self.assertEqual(chars[0].chain_level, 6)
        self.assertEqual(chars[0].level, 90)

    def test_echo_replaced_per_slot(self):
        dao.upsert_user_echo("莉莉", 1, name_cn="解形煞", cost=3, conn=self.conn)
        dao.upsert_user_echo("莉莉", 1, name_cn="无归的谬误", cost=4,
                             sub_stats=[{"name": "暴击", "value": 6.3}],
                             conn=self.conn)
        echoes = dao.list_user_echoes("莉莉", conn=self.conn)
        self.assertEqual(len(echoes), 1)
        self.assertEqual(echoes[0].name_cn, "无归的谬误")
        self.assertEqual(echoes[0].cost, 4)
        self.assertEqual(echoes[0].sub_stats[0]["value"], 6.3)

    def test_counts(self):
        dao.upsert_user_character("莉莉", conn=self.conn)
        dao.upsert_user_echo("莉莉", 1, conn=self.conn)
        dao.upsert_user_echo("莉莉", 2, conn=self.conn)
        c = dao.user_data_counts(conn=self.conn)
        self.assertEqual((c["characters"], c["echoes"]), (1, 2))


if __name__ == "__main__":
    unittest.main()
