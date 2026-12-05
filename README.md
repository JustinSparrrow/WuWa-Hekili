# WuWa Hekili · 鸣潮实战连招提示与合轴沙盘工具箱

<p align="center">
  <b>零读内存 · 零注入游戏进程 · 开源透明的鸣潮一站式战斗辅助工具</b><br>
  实时连招悬浮窗（Hekili 风格） · 可视化合轴沙盘 · 十乘区配装计算器 · 一键版本持续更新
</p>

> **安全声明**：本项目仅通过系统输入事件监听键鼠 / 手柄按键，**不读取游戏内存、不注入游戏进程、不识别游戏画面、不修改游戏文件**。全部源码开源可审，所有数据存储在本地。

> 当前版本：**v3.0.1**（2026-12-05） · 最近变更见 [docs/CHANGELOG.md](docs/CHANGELOG.md)

---

## 一、核心功能一览

### 1. 桌面主控台（日 / 夜双主题）
统一管理战斗轴、一键启动实战悬浮窗、打开浏览器合轴沙盘、生成交互式配装报表与同步库街区账号数据。

![桌面主控台](docs/images/main-window.png)

### 2. 极简实时连招悬浮窗（`modules/hekili`）
模仿魔兽世界 Hekili 插件的横向 4 格队列（`[历史] [当前] [下一个] [未来]`），只保留最核心的技能图标与右下角键鼠 / 手柄按键帽，不遮挡视野、不喧宾夺主；支持夜间金框 / 日间蓝框双主题、长短按手势判定、同键时间闸门、预输入缓冲以及蓄力期间并行插声骸的第二时间轨。

![极简悬浮窗双主题预览](docs/images/overlay-preview.png)

### 3. 可视化合轴沙盘（`modules/axis`）
在浏览器中拖拽任意角色招式编排 25s / 30s 循环轴，所见即所得，一键保存即变为实战剧本：
- **社群 60fps 真实帧数**：接入 WuwaLAB 社群帧数表（已自动扣除大招 / 处决 `timeStop` 时停帧，47 角色 868 条招式），支持玩家实测覆盖、60fps 帧数换算与三击秒表；
- **完整能量与机制推演**：官方解包命中协奏 / 基础回能 + 固有技能 / 已装备武器（按真实精炼 R1~R5）/ 已解锁共鸣链带 CD 触发器 + 前台 100% / 后台 50% × 真实共鸣效率回能；
- **全角色共鸣回路轨 & 全队 Buff 覆盖轨**：自动提取 55/61 角色共鸣回路槽位；同屏展示全队全部 Buff（已触发显示色条与切人切断红虚线，未触发灰显并标明触发条件）；
- **个人账号练度定制**：顶栏一键同步库街区账号，自动带入每个角色的真实共鸣效率、共鸣链、武器、套装与**实际穿戴的主声骸图标/技能**，伤害账本支持在「我的实装练度」与「裸装对比」间一键切换。

![合轴沙盘界面](docs/images/axis-sandbox.png)

### 4. 十乘区配装与伤害计算器（`modules/calc` + `modules/report`）
覆盖 61 个角色、94 把武器、187 个声骸与 37 套合鸣套装；完整实现直伤、偏谐（震谐 / 集谐 / 骇破）与异常效应三条伤害公式，支持单段伤害明细溯源、武器/声骸对比、组队留一法收益分析，并可生成离线静态 HTML 图鉴与角色配装交互网页。

---

## 二、快速开始与完整使用说明

### 方式 A：直接运行发布版 EXE（推荐普通玩家）
1. 在 [Releases](../../releases) 下载最新的 `WuWa_Hekili_v3.0.1_win64.zip` 并解压到任意**无中文特殊符号**的目录；
2. 双击运行 **`WuWa_Hekili.exe`**（Windows 会弹出 UAC 管理员权限确认，请点「是」——否则鸣潮窗口在前台时系统会拦截全局按键事件）；
3. 首次运行会在 `exe` 同级 `data/` 下自动生成 `config.json`（个人键位与手感配置）。

> **从 v3.0 升级**：解压新包后，把旧包的 `data/config.json` 与 `data/configs/routines/` 拷到新包同名位置，即可保留键位与自定义轴；`data/combat.db` 请使用新包自带的。

#### 系统要求与安装提示
- **系统**：Windows 10 / 11 64 位；首次启动需要管理员权限（全局按键监听的前置条件）。
- **SmartScreen 提示**：exe 未做数字签名，首次运行可能提示「Windows 已保护你的电脑」，点「更多信息 → 仍要运行」即可。
- **杀软误报**：全局键鼠钩子 + 未签名 PyInstaller 程序可能被 360 / Defender 误报，可添加信任，或直接用源码运行（全部代码可自行审计）。
- **显示**：建议游戏使用「窗口化 / 无边框窗口」模式；2K/4K 与高 DPI 缩放适配仍在完善，若悬浮窗位置异常欢迎在 Issues 反馈。
- **打包版能力边界**：EXE 版现已支持库街区账号一键同步、启动自动检查新版本与在线热更游戏数据包（`WuWa_Hekili_datapack.zip`）；仅全量爬虫重建需源码版运行 `python -m pipelines.updater`。

### 方式 B：从源码运行（推荐开发者 / 需要一键库街区同步与版本更新）
环境要求：**Windows 10/11 + Python 3.11+**（推荐使用 conda 环境）。

```bash
git clone <你的仓库地址>
cd WuWa_Hekili
pip install -r requirements.txt
python main.py
```

---

### 分步使用指南

#### Step 1 · 绑定键位与选择设备
- 在主窗口进入 **「连招提示」→ 右侧「按键绑定」**（或右键悬浮窗 →「按键设置」）；
- 选择你的操作设备（**键鼠** 或 **Xbox 手柄**），核对普攻、共鸣技能、共鸣解放、声骸、跳跃、闪避、切人 1/2/3 与处决按键，保存即刻生效。

#### Step 2 · 同步个人账号练度（可选，EXE 版与源码版均支持）
- 进入主窗口 **「账号数据」** 页，按页面指引从库街区获取 6 位短信验证码完成 App 端登录，点「同步数据」即可将你的角色面板、共鸣链、武器与 5 件声骸写入本地隐私库 `data/user.db`（已加入 `.gitignore`，绝不上传）；
- 同步完成后，打开合轴沙盘顶栏点 **「账号练度」**，即可直接套用真实共鸣效率、主声骸图标与实装伤害账本。

#### Step 3 · 在合轴沙盘里排轴 / 改轴
1. 在主窗口 **「连招提示」** 页点击 **「新建轴」** 或选中一条轴点 **「编辑这条轴」**，浏览器会自动打开本地合轴沙盘（也可独立运行 `python tools/open_axis_editor.py`）；
2. 左侧点 **「＋ 选择配队」** 选好 3 名角色，把动作从左栏拖到右侧泳道末尾即可追加，下方表格拖行调整顺序，双击方块或右键删除；
3. 观察时间轴下方 4 条实时辅助轨：
   - **资源 / 能量**：核对每轮切人前协奏是否满 `100`、大招能量是否循环；
   - **共鸣回路**：核对同步率 / 焰光 / 离火 / 实论数据等专属回路余额；
   - **Buff 覆盖**：检查延奏 / 大招 / 武器 / 套装 / 处决增伤是否覆盖到主 C 爆发期，以及是否因提前切人被红虚线切断；
4. 点顶栏 **「保存到项目」**，回到主窗口即自动出现在剧本列表中。

#### Step 4 · 实战启动连招悬浮窗
1. 在 **「连招提示」** 页选中目标轴，点击 **「开始实战」**（或双击列表项）；
2. 悬浮窗出现后可左键拖动到屏幕顺眼的位置（位置会自动记住），右键菜单可随时切换 **夜间 / 日间模式** 或返回主菜单；
3. 切入鸣潮游戏窗口，按提示逐格按键即可自动丝滑推进：
   - **长按 / 重击**：按住超过阈值后松手推进，按太短会红框抖动提醒；
   - **回退**：实战打乱节奏时按回退键即可退回上一步重新对齐。

#### Step 5 · 命令行配装计算与报表（进阶）
```bash
python -m modules.calc.cli 散华 --dmg --motion 300 --focus 共鸣技能伤害
python -m modules.calc.cli 散华 --compare --echo 凌冽决断之心
python -m modules.calc.cli --verify     # 27 项伤害公式边界自检
python -m modules.calc.cli --audit      # 61 角色数据与量级体检
```

---

## 三、鸣潮新版本持续更新（一键更新模块）

游戏每次大版本更新后，**无需逐个手动运行不同爬虫**，统一使用持续更新模块 `pipelines/updater/`：

```bash
python -m pipelines.updater --status               # 离线秒查本地 6 维数据源覆盖与滞后清单
python -m pipelines.updater --check                # 探测线上版本 + 缺口体检（不修改文件）
python -m pipelines.updater                        # 一键增量更新（版本相同自动跳过重抓配表，补抓社区源）
python -m pipelines.updater --force                # 强制全量重抓并重建 data/combat.db
python -m pipelines.updater --only frames,icons    # 仅更新指定阶段
```

> **社区数据源滞后保护**：若库街区 Wiki 或 WuwaLAB 社群帧数表尚未跟进新角色，更新模块会**自动保留本地旧数据不覆盖、不中断流程**，并在报告及 `data/combat/update_status.json` 中清晰列出滞后的数据源与角色名单，等社区更新后再运行一次即可补齐。

---

## 四、自己编译 EXE

项目根目录提供开箱即用的 Windows 打包脚本 [build.bat](build.bat)（**GBK 编码**），打包前会自动跑通全部 452 项回归测试并校验所有运行期资源：

```bat
set PYTHON_EXE=F:\anaconda\envs\wuwahekili\python.exe
build.bat
```

产物会输出到 `WuWa_Hekili_v3.0.1\` 目录及 `WuWa_Hekili_v3.0.1_win64.zip` 压缩包（详见 [docs/build.md](docs/build.md)）。

---

## 五、项目结构与文档导航

| 模块 | 状态 | 说明与文档 |
|---|---|---|
| `app/` 桌面外壳 | **可用** | 主窗口、导航、共享 UI 与模块装配，见 [app/README.md](app/README.md) |
| `modules/hekili/` 实时连招提示 | **可用** | 极简 4 格悬浮窗、并行双轨、长短按与设置窗口，见 [modules/hekili/README.md](modules/hekili/README.md) |
| `modules/axis/` 合轴沙盘 | **可用** | 极速懒加载沙盘、社群 60fps 帧数、账号同步、动态主声骸、共鸣回路与 Buff 轨，见 [modules/axis/README.md](modules/axis/README.md) |
| `modules/calc/` 配装计算 | **可用** | 十乘区伤害链、武器/套装对比与组队收益，见 [modules/calc/README.md](modules/calc/README.md) |
| `modules/report/` 静态报表 | **可用** | 离线交互式角色 / 图鉴 / 延奏 HTML 报表，见 [modules/report/README.md](modules/report/README.md) |
| `modules/storage/` 数据契约层 | **可用** | `combat.db` + 独立隐私库 `user.db` + 跨模块纯数据契约，见 [modules/storage/README.md](modules/storage/README.md) |
| `pipelines/` 数据与持续更新 | **可用** | 一键版本更新总控、解包建库、图标抓取、录像标定与库街区同步，见 [pipelines/README.md](pipelines/README.md) |

**核心参考文档**：
- 顶层架构与模块解耦规范：[docs/project-structure.md](docs/project-structure.md)
- 完整伤害公式与十乘区推导：[docs/damage-formula.md](docs/damage-formula.md)（[流程图](docs/diagrams/damage-formula.svg)）
- 数据库表结构与口径说明：[docs/db-schema.md](docs/db-schema.md)
- 剧本语法与配置项参考：[docs/routine-syntax.md](docs/routine-syntax.md) · [docs/config.md](docs/config.md)
- 已知局限与后续规划：[docs/known-issues.md](docs/known-issues.md)
- 单元测试套件（452 项）：[tests/README.md](tests/README.md)

---

## 六、常见问题（FAQ）

- **Q：游戏里按了键悬浮窗没反应？**
  A：鸣潮以管理员权限运行时，普通权限程序收不到全局按键事件。请确认以管理员身份运行 `WuWa_Hekili.exe`（源码运行请使用管理员终端）。
- **Q：打包版 EXE 可以直接同步库街区吗？**
  A：可以。程序通过单 EXE `--worker` 子命令在本地执行库街区登录与同步，凭据保存在 `data/kuro/token.json`，角色与声骸数据写入 `data/user.db`，全程本地存储。
- **Q：某些动作的时长和自己手感略微差半拍怎么办？**
  A：在合轴沙盘左栏点动作右侧的 `✎`，输入 60fps 帧数或用内置秒表三击实测并保存，一次标定所有轴永久生效。
- **Q：杀软报毒 / Windows 提示「不安全的文件」怎么办？**
  A：程序未做数字签名，又会监听全局键鼠事件，容易被启发式规则误报。可在杀软中添加信任；不放心就直接从源码运行，全部代码可自行审计。
- **Q：打包版怎么更新鸣潮新版本数据与程序新版本？**
  A：首页启动时会自动后台检查 GitHub Releases：有程序新版本会在顶部弹出提醒条并跳转下载；有新的游戏数据包（`data-*` Release 附带的 `WuWa_Hekili_datapack.zip`）会在首页亮出「热更数据包」按钮，一键下载覆盖配表与图标，同时自动保留个人键位、自定义轴与实测帧数。如需自行全量爬取，可在源码版运行 `python -m pipelines.updater`，再用 `python tools/build/make_datapack.py` 生成数据包。
- **Q：怎么确认自己下载的是最新版？**
  A：Release 页面、本 README 顶部与 `WuWa_Hekili.exe` 文件属性里的版本号应一致（当前 v3.0.1）；下载后可核对 Release 说明中的 SHA-256。

---

## 七、更新日志

最近版本要点（完整历史见 [CHANGELOG.md](docs/CHANGELOG.md)）：

- **v3.0.1（2026-12-05）**：修复珂莱塔「末路见行」被误判为共鸣技能的问题，旧轴打开时按新配表自动重判类型；合轴沙盘支持 0.1×–2× 连续缩放；发布包补齐 `docs/` 配图与核心文档（修复 v3.0 包内 README 图片裂图）；配表更新至 3.8。
- **v3.0（2026-12-03）**：合轴沙盘 + 十乘区配装计算 + 实时连招提示三件套正式集成发布。

---

## 八、致谢与贡献者

- **数据与社区致谢**：配表解包镜像 [nanoka.cc](https://ww.nanoka.cc)、库街区官方 Wiki、60fps 帧数源 [WuwaLAB](https://wuwalab.com) / [wuthering-waves-optimizer](https://github.com/ryanbenson/wuthering-waves-optimizer)、按键提示图素材 [Kenney Input Prompts](https://kenney.nl/assets/input-prompts)。
- **贡献者**：Justin Sparrrow · DeepSeek（架构重构、计算精度审计、合轴沙盘与持续更新模块联合开发）。
- **开源协议**：本项目基于 [LICENSE](LICENSE) 开源，仅供个人学习与游戏交流，严禁商业用途。
