"""
数据访问层：三个模块共用的唯一数据库出口。

    from modules.storage import dao, connect

    metas = dao.list_weapons(min_rarity=5, weapon_type="长刃")
    print(dao.weapon_effect(metas[0], refine=5))

规则只有三条：

1. **SQL 只写在 storage/ 里**。别的模块要数据就调这里，不要自己 connect。
   散出去之后，换库、改口径、加缓存都要改好几处，而且必然改漏。
2. **storage 不 import 任何业务模块**。它不知道 hekili 是什么、也不知道
   axis 在干什么，只认表和列。依赖方向只允许 `业务 → storage`。
3. **表结构以 schema.sql 为准**，视图以 views.sql 为准。改结构改文件，
   不要在 Python 里拼 DDL。
"""

from .connection import (connect, data_dir, db_path, ensure_schema,
                         recreate_views, repo_root, seed_static)
from .dao import (Action, CharacterMeta, Echo, EchoSet, MainStat, Weapon,
                  concert_profile, echo_cost_profile, find_actions, get_character,
                  inventory, list_characters, list_echo_sets, list_echoes,
                  list_main_stats, list_weapons, render_template, sub_stat_tiers,
                  weapon_effect)

__all__ = [
    "connect", "data_dir", "db_path", "ensure_schema", "recreate_views",
    "repo_root", "seed_static",
    "Action", "CharacterMeta", "Echo", "EchoSet", "MainStat", "Weapon",
    "concert_profile", "echo_cost_profile", "find_actions", "get_character",
    "inventory", "list_characters", "list_echo_sets", "list_echoes",
    "list_main_stats", "list_weapons", "render_template", "sub_stat_tiers",
    "weapon_effect",
]
