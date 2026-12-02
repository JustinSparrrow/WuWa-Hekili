# pipelines —— 数据生产与版本持续更新管线

集中管理所有**离线抓取、建库、图标素材生产、账号同步与版本持续更新**逻辑。运行期业务模块（`modules/*`）严禁反向 import 本目录。

## 一键持续更新（推荐入口）

鸣潮每版本都会新增角色/武器/声骸，且不同社区数据源更新节奏不同。无需再逐个手动跑脚本，统一使用 `pipelines/updater/`：

```bash
python -m pipelines.updater --status               # 离线秒查本地数据源覆盖与滞后清单
python -m pipelines.updater --check                # 探测线上新版本 + 体检缺口（不修改文件）
python -m pipelines.updater                        # 一键增量更新（版本相同自动跳过重抓配表，补抓社区滞后源）
python -m pipelines.updater --force                # 强制全量重抓并重建 combat.db
python -m pipelines.updater --only frames,icons    # 只更新指定阶段
```

**社区滞后保护机制**：当库街区 Wiki 或 WuwaLAB 社群帧数表尚未更新新角色时，更新模块会自动**保留本地现有数据不覆盖、不中断流程**，并在控制台与 `data/combat/update_status.json` 中明确提醒哪些数据源仍滞后、涉及哪些角色。

---

## 子目录职责

### 1. `pipelines/updater/` —— 版本持续更新总控
| 文件 | 职责 |
|---|---|
| `runner.py` | 串联 9 个更新阶段（子进程隔离防单点拖垮）、版本探测、6 维离线数据滞后体检与状态快照输出 |
| `__main__.py` | 命令行总入口（`--status` / `--check` / `--force` / `--only` / `--skip`） |

### 2. `pipelines/combat/` —— 战斗配表、帧数与建库
| 文件 | 职责 |
|---|---|
| `netfetch.py` | 基于 `curl` 的限速容错网络抓取层 |
| `combat_fetcher.py` | 抓取角色技能配表原文至 `data/combat/_raw/` |
| `weapon_fetcher.py` | 抓取武器白值、副属性与精炼模板 |
| `echo_fetcher.py` | 抓取声骸与套装效果 |
| `build_combat_db.py` | 从 `_raw/` 重建 `data/combat.db`（含 `action_hit_resource` 官方命中协奏/回能落库） |
| `wiki_outro_fetcher.py` | 抓取库街区 Wiki 技能页原文（延奏/固有/回路）至 `data/combat/wiki_skills.json` |
| `wiki_spider.py` | 抓取角色基础档案至 `db/{characters,name_map}.json` |
| `frame_importer.py` | 从 WuwaLAB 社群帧数表同步 60fps 动作占场/动画时长（自动扣除 `timeStop` 时停帧）至 `data/combat/frames_community.json` |
| `bili_playbook.py` | B 站攻略视频字幕/转写采集至 `data/combat/playbook/` |
| `routine_indexer.py` | 扫描 `data/configs/routines/` 同步剧本索引至 `combat.db` |

### 3. `pipelines/assets/` —— 图标抓取、录像标定与素材工坊
| 文件 | 职责 |
|---|---|
| `icon_refetch.py` | 按 `combat.db` 的 `skill.icon` 批量下载官方扁平技能图标至 `data/icons/skills/` |
| `avatar_fetcher.py` | 从库街区 Wiki 下载角色头像至 `data/icons/avatars/<英文名>.png` |
| `echo_icon_fetcher.py` | 按 `combat.db` 的 `echo.icon` 批量下载全量 187 个声骸图标至 `data/icons/echoes/` |
| `frame_timer.py` | 60fps 录像逐帧动作时长标定器（标起手/可切人/收尾帧，直写 `observed_value`） |
| `window.py` | 素材工坊 GUI（隔离 `cv2` 依赖，由外壳 `app/pages/hekili_page.py` 按需打开） |
| `factory_config.json` | 素材工坊 ROI 坐标与基准分辨率配置 |

### 4. `pipelines/kurobbs/` —— 库街区玩家账号同步
| 文件 | 职责 |
|---|---|
| `login.py` | 手机号 + 短信验证码换取库街区 App Token |
| `client.py` | 库街区游戏数据接口封装 |
| `sync.py` | 拉取玩家角色真实面板、共鸣链、武器与 5 件声骸，写入隐私库 `data/user.db` |
