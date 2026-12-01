# tools/ — 辅助工具

按**用途**分三个位置，不按文件类型。这些脚本都是独立运行的，不参与主程序。

```
tools/
├── scaffold.py          目录脚手架（铺/清素材目录）
├── factory/             素材与数据生产
│   ├── asset_factory_gui.py   录像裁图
│   ├── factory_config.json
│   ├── wiki_spider.py         角色资料（武器只有详情页有）
│   ├── icon_fetcher.py        技能图标（nanoka）
│   ├── avatar_fetcher.py      角色头像（库街区 wiki，67/67 全覆盖）
│   ├── bili_playbook.py       攻略视频批量转文字（B 站 → playbook/）
│   ├── playbook_fetcher.py    早期英文 wiki 轮换步骤（已不用于新角色）
│   └── db/characters/         爬下来的角色数据（半成品，基本都是空壳）
├── checks/              检查与观测：找出问题、量化性能
│   ├── routine_lint.py        剧本体检
│   ├── axis_ledger.py         轴伤害账本
│   ├── playbook_audit.py      攻略档体检（覆盖 / 内容 / 缺口）
│   ├── coverage.py            代码覆盖率
│   ├── mem_probe.py           外部进程内存采样
│   ├── mem_bench.py           内部压测
│   └── check_input_ids.py     按键图标 id 校验
└── build/               打包辅助（由根目录 build.bat 调用）
    ├── make_version.py
    ├── make_zip.py
    └── size_report.py
```

## factory/ — 素材生产

### `asset_factory_gui.py` — 素材工坊（启动器）

从录像批量裁图。打开视频 → 框选 8 个固定区域 → 暂停在关键帧按 `1`~`8` 键，
自动裁切并按序号命名入库（`normal.png` / `normal_2.png` / ...）。

```bash
python tools/factory/asset_factory_gui.py     # 独立开
```

**界面代码在 `ui/asset_factory.py`**，这个文件只是一层入口：
窗口已经并进主菜单的「素材工坊」，和其它窗口共用同一套设计系统（`ui.theme` + `ui/frame`）。
所以想改样子去改 `ui/asset_factory.py`，这里通常不用动。

配置存在 `factory_config.json`（框选区域 + 框选时的分辨率基准）。
换分辨率后再打开录像，区域会按比例自动重算，不用重画。

### `wiki_spider.py` — 角色数据爬虫（**已可用**）

从库街区 wiki 抓全部角色，产出项目需要的元数据。

```bash
python tools/factory/wiki_spider.py                # 抓全部（已抓过的跳过）
python tools/factory/wiki_spider.py --limit 5      # 先试水
python tools/factory/wiki_spider.py --force        # 全部重抓
python tools/factory/wiki_spider.py --headful      # 显示浏览器（排查用）
python tools/factory/wiki_spider.py --occupation   # 顺带生成 Character_Occupation.txt
python tools/factory/wiki_spider.py --name-map     # 只重建中英文名对照表
```

产出：

| 文件 | 内容 |
|---|---|
| `db/characters.json` | 65 个角色的中文名 / 武器 / 元素 / 稀有度 / 出生地 / item_id |
| `db/name_map.json` | 中文 → 英文名对照（素材目录用英文名，缺的需人工补） |
| `assets/characters/Character_Occupation.txt` | 角色 → 武器类型（**与原有条目合并，不会覆盖丢失**） |

**抓什么、不抓什么**：只抓项目用得上的——武器类型（决定普攻/重击落哪个通用库）、
元素、稀有度、中英文名。游戏数值（90 级属性、技能倍率、共鸣链）对"下一步按哪个键"
没有帮助，默认不抓。

站点是 React SPA，必须用 Playwright 渲染。选择器依赖当前页面结构
（`.role-tags .text-ellipsis`、`[class*='card-star-N']`），
**wiki 改版后要重新核对**，否则会静默抓空。

`name_map.json` 里留空的条目是有意的：英文名不确定就留空，
`--occupation` 会在文件末尾把这些角色列出来。猜错会让剧本选到错的素材目录，
比留空更难查。

### `icon_fetcher.py` — 技能图标批量下载（**解决"没图"**）

**不要手工一帧一帧截图。** 这个从解包资源镜像批量取游戏原生图标。

```bash
python tools/factory/icon_fetcher.py --list         # 先看计划
python tools/factory/icon_fetcher.py --limit 3      # 试水
python tools/factory/icon_fetcher.py                # 全量（约 2 分钟）
python tools/factory/icon_fetcher.py --char 爱弥斯   # 单个角色
python tools/factory/icon_fetcher.py --tint         # 按元素着色
python tools/factory/icon_fetcher.py --overwrite    # 覆盖已有文件（默认跳过）
```

来源是 `static.nanoka.cc`（社区维护的鸣潮解包 UI 资源镜像），
路径规律 `SkillIcon<拼音代号>/SP_Icon<拼音代号><后缀>.webp`，128×128 带 alpha。

**后缀和项目目录的对应**（实测 6 个角色交叉验证）：

| 后缀 | 落到 |
|---|---|
| `A1..A6` | `normal_attack/normal.png`、`normal_2.png`… |
| `Y` / `Y1` | `resonance_skill/skill.png` |
| `C1..C2` | `resonance_liberation/liberation.png` |
| `D1..D2` | `forte_circuit/forte.png` |
| `QTE` | `character/intro.png` |
| `T` | `character/outro.png` |
| `B1..B6` | 角色没有 A 系列时，顶替 `normal_attack` |

`A` 是技能栏图标（几何/武器形），`B` 是技能演示图（角色动作剪影）。
大部分角色有 A，但赞妮这类一个 A 都没有，只能用 B 兜底。

具体哪个角色有哪些后缀不固定（忌炎 10 张、爱弥斯 17 张），工具会逐个探测。

### `bili_playbook.py` — 攻略视频批量转文字（**替代手工听写**）

把某个 UP 主的鸣潮攻略视频抓成带时间戳的文字稿，落到 `data/combat/playbook/`。
默认 UP 是叫我棉被（mid `6014992`，3061 个投稿里 109 部是鸣潮）。

```bash
# 1) 先看清单（不下载任何东西，结果写 _index.json 供后续复用）
python tools/factory/bili_playbook.py --mid 6014992 --mode list

# 2) 抓最近 10 部（默认只取官方字幕，没有就跳过 —— 很快）
python tools/factory/bili_playbook.py --mid 6014992 --limit 10

# 3) 没字幕的也抓：下音频 + 本地转写（贪心解码约 0.2 倍实时，15 分钟片子 3 分钟）
python tools/factory/bili_playbook.py --mid 6014992 --limit 3 --asr --db

# 4) 只抓某段时间的
python tools/factory/bili_playbook.py --mid 6014992 --since 2026-08-01 --until 2026-11-30 --asr

# 5) 全量角色攻略（64 部 / 17.4 小时音频）。**可随时 Ctrl-C，再跑同一条会续**
python tools/factory/bili_playbook.py --mid 6014992 --limit 0 --asr --db --char-only
```

**结果落在哪**

| 产物 | 位置 | 说明 |
|---|---|---|
| 原文 | `playbook/_raw/<bvid>.<标题>.<caption\|asr>.txt` | 带 `[mm:ss.ss]` 时间戳，**不改**，有错也留着 |
| 元信息 | `playbook/_meta.json` | 按角色名索引；含 `published_at`（**视频发布日**，不是抓取日） |
| 清单 | `playbook/_index.json` | 全部命中视频 + 日期，用来决定抓哪些 |
| 索引表 | `combat.db` 的 `playbook` 表 | 只在 `--db` 时写；正文仍在文件里 |

**四条注意**

1. 必须先跑一次 `python tools/_private/bili_captions.py --login` 扫码（独立 profile，不碰你自己的浏览器）
2. 棉被的视频**基本都没有官方字幕**，所以要出稿就得带 `--asr`
3. **续跑靠 `_meta.json` + `_raw/` 双判**：两份都在才算抓过。所以中断不会重跑已出稿的，
   也不会漏掉"跑到一半被杀"的那一部。`--force` 才是重抓
4. 转写出来的术语一定错（声骸→深海、解形煞→解型杀），按 `data/combat/playbook/README.md`
   的校正规则过一遍再用；**没校正的稿子只能当参考，不能直接进上下文**

**耗时参考**：贪心（`--beam 1`，默认）约 0.2 倍实时，`beam 5` 要 0.45 倍 ——
实测 15 分钟片子前者 3 分钟、后者 7 分钟，而术语照样要靠校正表，所以默认贪心。

**抓完看什么**：`python tools/checks/playbook_audit.py --write` —— 谁有稿、讲全了没有、
哪些标题里的角色库里根本没有（见下一节）。

### `build_db.py` — 拆角色档案

把 `characters.json` 拆成每个角色一份 `db/characters/db_<中文名>.json`：
基础资料 + **实际扫到的素材清单** + `asset_source`（`nanoka` / `manual` / `mixed` / `none`）。

```bash
python tools/factory/build_db.py --char 爱弥斯
```

比起一个大 json，拆开的好处是改一个角色只 diff 几十行，也不会把手工补的
`note` / `basic_mechanism` 冲掉（脚本会保留旧文件里的非空字段）。

## checks/ — 检查与观测

### `coverage.py` — 覆盖率（JaCoCo 的等价物）

```bash
python tools/checks/coverage.py                  # 终端表
python tools/checks/coverage.py --html           # 另出 htmlcov/index.html
python tools/checks/coverage.py --branch         # 分支覆盖（更慢）
python tools/checks/coverage.py --suites calc    # 只跑一套
python tools/checks/coverage.py --fail-under 60  # 低于阈值返回 1
```

对应关系：`.coverage` ≈ `jacoco.exec`（已 ignore）、`--html` ≈ JaCoCo 的报告、
`--xml` 出 Cobertura 格式（CI/Sonar 认）。

**默认不设阈值。** 这个项目的错误模式是「数字差一点但不报错」，
覆盖率只用来找盲区（"这个文件一行没测过"），拿它当门槛只会逼出一堆
`assertIsNotNone` 式的空测试。

按套算 source：只跑 `--suites calc` 就只量 `calc`，否则总量会被一堆
没跑的包稀释成没有意义的数字。

### `routine_lint.py` — 剧本体检（**最常用**）

```bash
python modules/hekili/core/routine_lint.py configs/routines/爱琳莫轮椅轴.json
python modules/hekili/core/routine_lint.py --all                # 全部剧本
python modules/hekili/core/routine_lint.py <剧本> --ignore-custom   # 查自动降级路径
python modules/hekili/core/routine_lint.py --assets-only        # 素材覆盖率
```

检查：必需字段、动作类型白名单、`next_char` 越界、角色目录是否存在、
`custom_icon` 文件是否存在、`variant` 与图标编号冲突、`duration_ms` 合理性、
素材来源分级（专属/借图/通用/兜底/缺失）、武器映射覆盖率。

退出码 0 = 无 error，1 = 有 error，可以直接接 git hook 或打包脚本。
主程序加载剧本前也会自动跑一遍（`main._preflight`），只拦 error。

### `playbook_audit.py` — 攻略档体检（**抓完必看**）

```bash
python tools/checks/playbook_audit.py            # 控制台摘要
python tools/checks/playbook_audit.py --write    # 另存 calc/out/playbook_audit.md
```

抓 60 部视频不难，难的是判断"这堆稿子里谁能用"。不体检就会按**文件数**自欺：
60 个 txt 看着丰收，能用的可能只有 20 个。它查四件事：

1. **覆盖**：库里 61 个角色，谁有成品 md、谁只有原稿、谁完全没有
2. **内容**：每份稿命中了多少个机制组（形态/资源/循环/切人/取消/生存/配装/数值），
   同一角色多份稿的差集（"老稿讲了、最新没讲"的是哪些）
3. **新旧**：排序键是 `published_at`（视频发布日），不是 `fetched_at`
4. **缺口**：标题像角色攻略、但库内对不上任何人 —— 版本领先于数据

**为什么不数"招式名命中"**：实测两份稿都是 0/N。口播不说全名（"先放个技能"
而不是"坠于幻梦摇篮"），转写还会写错；这个数只反映文体，不反映质量。

### `mem_probe.py` — 外部进程内存采样

```bash
python tools/checks/mem_probe.py --list --name python
python tools/checks/mem_probe.py --pid 12345 --seconds 120
python tools/checks/mem_probe.py --pid 12345 --until-exit --csv out.csv
```

采 `PrivateUsage`（真实占用，判断泄漏只看它）、工作集、句柄数、线程数，
用最小二乘算斜率给出"稳定 / 轻微增长 / 疑似泄漏"的结论。

### `mem_bench.py` — 内部压测

```bash
python tools/checks/mem_bench.py --rounds 8000
```

离屏跑 N 次连招推进，分段采样私有内存，对比 Qt 控件数 / 动画对象数 / Python 堆。
**分段增量越来越小 = 缓存填满后收敛（正常）；每段等量增长 = 线性泄漏。**

### `check_input_ids.py` — 按键图标 id 校验

核对 `config.json` 里 `keymaps` 引用的图标文件是否都在 `assets/ui/<device>/` 下存在。

## build/ — 打包辅助

这三个脚本不单独用，是 `build.bat` 的三步。拆出来的统一原因是：
**它们都需要一堆引号和转义，塞在 bat 里既难读又容易在本地代码页下出错。**

| 脚本 | 作用 | 为什么不在 bat 里做 |
|---|---|---|
| `make_version.py` | 生成 `VSVersionInfo`，让 exe 属性里显示版本号 | 那个文件是 Python 字面量，bat 拼不出来 |
| `make_zip.py` | 逐文件压缩 + 占用重试 + 完整性判定 | 系统压缩命令遇到被占用的 dll 会整体失败，**且退出码仍是 0** |
| `size_report.py` | 统计发布目录体积 | 只是不想在 bat 里拼一长串 shell 命令 |

```bash
# 一般不用直接调，直接跑根目录的 build.bat
python tools/build/make_version.py 2.3 build/version_info.txt
python tools/build/make_zip.py WuWa_Hekili_v2.3 WuWa_Hekili_v2.3_win64.zip
python tools/build/size_report.py WuWa_Hekili_v2.3
```

`make_zip.py` 有个关键行为：**跳过的文件里有 dll/pyd 就返回失败**。
少了动态库的包等于发了个双击就跑不起来的包，这种情况不能当成功。

## scaffold.py — 素材目录脚手架

```bash
python tools/scaffold.py --list                # 现状：谁有素材、谁空壳
python tools/scaffold.py --create Aemeath      # 给某角色铺 9 个标准子目录
python tools/scaffold.py --create-all          # 全部铺一遍
python tools/scaffold.py --prune --dry-run     # 预演清理空目录
python tools/scaffold.py --prune               # 清理（只删完全空的）
```

## 约定

- 工具脚本**不 import 主程序的 UI**，最多依赖 `core/` 和 `utils/`。
  这样可以在没有窗口的环境（CI、纯命令行）里跑。
- 需要项目根目录时**向上找 `main.py`**，不要按 `dirname` 次数写死——
  这些脚本被移动过位置（`tools/` → `tools/checks/`），按层级算会静默算错。
- 新增工具请放进 `factory/` 或 `checks/`，不要堆在 `tools/` 根下。
