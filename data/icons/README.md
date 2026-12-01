# data/icons — 图标资源库

图标按用途拆为三个平级目录（由 `modules/storage/connection.py` 统一提供路径出口）：

```text
data/icons/
├── skills/      官方扁平技能图标（437 张，按 combat.db 的 skill.icon 精确绑定）
├── avatars/     角色头像（58 张，扁平命名 <英文名>.png，供首页/悬浮窗/排轴编辑器复用）
└── general/     全角色通用图标（16 张：5 种武器普攻、通用跳跃、协奏值）
```

## 批量更新命令

```bash
python pipelines/assets/icon_refetch.py      # 补全官方扁平技能图标（skills/）
python pipelines/assets/avatar_fetcher.py    # 补全角色头像（avatars/）
```
