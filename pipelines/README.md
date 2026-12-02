# pipelines —— 数据生产管线

集中放置所有**离线数据抓取、配表建库、图标素材生产与账号同步**管线。日常运行与单元测试不依赖本目录，`modules/*` 业务包亦严禁反向 import 本目录。

## 三条独立管线

### 1. `pipelines/combat/` —— 战斗配表、攻略与建库
| 文件 | 职责 |
|---|---|
| `netfetch.py` | 基于 `curl` 子进程的限速容错抓取层 |
| `combat_fetcher.py` | 抓取角色技能配表原文至 `data/combat/_raw/` |
| `weapon_fetcher.py` | 抓取武器白值、副属性与精炼模板 |
| `echo_fetcher.py` | 抓取声骸与套装效果 |
| `wiki_outro_fetcher.py` | 抓取库街区 Wiki 技能页全文（延奏与固有技能文本）至 `data/combat/wiki_skills.json` |
| `wiki_spider.py` | 抓取角色基础档案（元素、武器、稀有度）至 `db/characters.json` 与 `db/name_map.json` |
| `bili_playbook.py` | B 站攻略视频字幕/转写采集至 `data/combat/playbook/` |
| `build_combat_db.py` | 从 `data/combat/_raw/` 重建 `data/combat.db`（22 表 4 视图 + 静态词条池） |
| `frame_importer.py` | 从社群 60fps 帧数表（WuwaLAB）同步角色动作占场/动画时长至 `data/combat/frames_community.json` |
| `routine_indexer.py` | 扫描 `data/configs/routines/` 同步剧本索引至 `combat.db` |
| `gen_review_page.py` | 生成数据核对网页 |
| `db/` | 开发期角色映射表（`characters.json` / `code_map.json` / `name_map.json`） |

### 2. `pipelines/assets/` —— 图标抓取、索引与录像裁图素材工坊
| 文件 | 职责 |
|---|---|
| `icon_refetch.py` | 按 `combat.db` 的 `skill.icon` 批量下载官方扁平技能图标至 `data/icons/skills/` |
| `echo_icon_fetcher.py` | 按 `combat.db` 的 `echo.icon` 批量下载全量 187 个声骸图标至 `data/icons/echoes/` |
| `icon_indexer.py` | 扫描 `data/icons/` 建立 `skill_icon` 索引与覆盖报告 |
| `avatar_fetcher.py` | 从库街区 Wiki 下载角色头像至 `data/icons/avatars/<英文名>.png` |
| `window.py` | 素材工坊 GUI（隔离 `cv2` 依赖，从录像框选 8 个 ROI 按 `1~8` 裁切入库；由外壳 `app/pages/hekili_page.py` 按需打开） |
| `frame_timer.py` | 60fps 录像逐帧动作时长标定器（标起手/可切人/收尾帧，直写 `combat.db` `observed_value`） |
| `factory_config.json` | 素材工坊 ROI 坐标与基准分辨率配置 |

### 3. `pipelines/kurobbs/` —— 库街区玩家账号同步
| 文件 | 职责 |
|---|---|
| `login.py` / `browser.py` | 手机号 + 短信验证码获取库街区 App Token |
| `client.py` | 库街区游戏数据接口封装 |
| `sync.py` | 拉取玩家角色真实面板、共鸣链、武器与声骸，写入隐私库 `data/user.db`（gitignore） |
