# WuWa_Hekili · 鸣潮连招提示器

一个给《鸣潮》用的 [Hekili](https://www.curseforge.com/wow/addons/hekili) 式悬浮窗。
**它不替你按键**，只在屏幕上告诉你下一步按哪个键、现在能不能按。

动作游戏里"我按了键"和"角色打出动作"从来不是一件事：角色有前摇、判定、后摇，
动作播完之前游戏要么把输入暂存、要么直接丢弃。所以这个工具做的不是"记录你按了什么"，
而是给每一次按键配一个**和游戏时间线对齐的模型** —— 提示慢了半拍会拖节奏，
快了会抢在角色前面，这两件事它都得能调。

![演示](docs/images/demo-v1.png)

> 上图是 v1.0 的四格界面，现在的胶囊面板已经完全不一样了，留图只为说明形态。

---

## 项目内容

- **悬浮窗**：一整块胶囊面板，左边角色头像 + 元素徽记，右边四格时间轴，
  最右侧是「启动轴 24/49 / 切 · 琳奈 / 长按 0.5s」这类当前状态。
  圆角、玻璃、噪点、金色描边全部 QPainter 自绘，不用 QtWebEngine（省 100MB）。
- **预输入 / 连按 / 并行**：按早了先存着等闸门开，狂按 5 下只推 1 格，
  蓄力中可以在第二条时间轴上插入声骸 —— 三件事都有独立的可调参数。
- **长短按区分**：普攻与重击共用一个攻击键，按按住时长区分，松手瞬间判定，零待机开销。
- **双轴**：自动区分「启动轴」与「循环轴」，启动完无缝进循环。
- **剧本用一行字符串写**：`a e r q z / a2 e3+ / z&q / r! / a{620}`，
  解析带行列号诊断，认识不了的字符会报错而不是静默消失。
- **配装计算**：61 角色 / 98 武器 / 187 声骸入库，命令行算完整伤害链
  （增伤、加深、防御、抗性、暴击期望），网页拉表对比武器与面板。
- **素材工坊**：自己录了像就自己补素材，打开录像、框 8 个区域、停在关键帧按 `1`~`8` 自动裁切入库。
- **夜间 / 日间双主题**：夜间墨黑玻璃 + 香槟金（打游戏用），日间冷灰蓝白 + 钢蓝（录屏调轴用）。

自带 531 张图标（技能 + 头像）、61 个角色档案（元素、武器、星级零缺失）。

---

## 更新现状

| 模块 | 状态 | 说明 |
|---|---|---|
| `app/` 桌面外壳 | **可用** | 主窗口、导航、共享 UI 与模块装配，见 [app/README.md](app/README.md) |
| `modules/hekili/` 实时连招提示 | **可用** | 悬浮窗、并行双轨、长短按与设置窗口，见 [hekili/README.md](modules/hekili/README.md) |
| `modules/calc/` 配装计算 | **可用** | 十乘区伤害链、武器/套装对比与组队收益，见 [calc/README.md](modules/calc/README.md) |
| `modules/axis/` 合轴沙盘 | **可用** | 双时钟排轴沙盘、官方解包协奏/回能、账号同步充能、Buff 覆盖轨、动作校正台与伤害账本，见 [axis/README.md](modules/axis/README.md) |
| `modules/storage/` 数据层 | **可用** | `combat.db`（22 表 4 视图）+ 独立隐私库 `user.db` + 跨模块契约，见 [storage/README.md](modules/storage/README.md) |
| `modules/report/` 静态报表 | **可用** | 交互式角色/图鉴/延奏 HTML 报表，见 [report/README.md](modules/report/README.md) |
| `pipelines/` 数据与更新管线 | **可用** | 一键版本持续更新（含社区滞后源保留与提醒）、配表/帧数/图标抓取与库街区同步，见 [pipelines/README.md](pipelines/README.md) |

- **版本持续更新**：鸣潮更新新版本后，直接运行 `python -m pipelines.updater` 即可自动检测并增量同步配表、Wiki、图标与社群帧数；社区尚未更新的部分会自动保留旧数据并输出缺口提醒（`--status` 可离线秒查）。
- **发布版**：v2.3（源码主干已完成模块化重构、配装计算精度修复、合轴沙盘升级与版本持续更新模块，可从源码运行或执行 `build.bat` 打包）。
- **测试**：450+ 项（`storage` / `calc` / `axis` / `hekili` / `updater` / `integration`），见 [tests/README.md](tests/README.md)，打包前自动全跑。
- **已知局限与下一步**：见 [docs/known-issues.md](docs/known-issues.md)。

---

## 快速开始

### 一、直接用发布包

1. 到 [Releases](https://github.com/JustinSparrrow/WuWa-Hekili/releases) 下载 `WuWa_Hekili_v2.3_win64.zip`
2. 解压到一个独立目录（比如 `D:\Games\WuWa_Hekili`）。升级时只覆盖 `WuWa_Hekili.exe`
   和 `_internal/`，`config.json` 与 `configs/routines/` 是你自己的东西，留在原处
3. 右键 `WuWa_Hekili.exe` →「以管理员身份运行」（原因见下方注意事项）
4. 首次运行会在 exe 旁边生成 `config.json`

跑起来之后路径都一样：主界面 →「连招提示」→ 选一条轴 →「开始」，悬浮窗出现在屏幕上方。
游戏记得先改成无边框窗口（见注意事项第 2 条），不然它被游戏画面挡住了。

### 二、从源码运行

要求 **Windows 10 / 11** + **Python 3.11 及以上**（numpy 2.x 从 3.11 起才有 wheel）。

```bash
git clone https://github.com/JustinSparrrow/WuWa-Hekili.git
cd WuWa-Hekili
pip install -r requirements.txt
python main.py
```

`python main.py` 要在**管理员终端**里跑。用 VS Code / PyCharm 调试时，编辑器本身也要以管理员身份启动 ——
子进程继承父进程权限，光在编辑器里点「以管理员身份运行脚本」没有用。

要自己打包 exe：`build.bat`（会自动跑 371 项测试，不过就不出包）。细节见 [docs/build.md](docs/build.md)。

---

## 注意事项

这几条不照做会**直接导致功能不可用**，不是优化建议：

| 事项 | 不这么做会怎样 |
|---|---|
| **以管理员身份运行** | 鸣潮（含 ACE 反作弊）以高权限运行，普通权限下的底层键盘钩子收不到前台游戏的按键 —— 悬浮窗会永远停在第一步不动 |
| **游戏显示模式改成「无边框窗口」或「窗口化」** | 独占全屏下 Windows 不允许别的程序在游戏上渲染覆盖层，悬浮窗看不见（不是没启动） |
| **只支持 Windows** | 输入监听走 `keyboard` / `pygame` 的 Windows 接口，Linux / macOS 上装不上也跑不了 |
| **不要删 `config.json` 和 `configs/routines/`** | 前者是你的按键映射和手感参数，后者是你的轴；删了要重新配、重新写 |
| **杀软报毒时加白名单** | PyInstaller 打包 + 底层键盘钩子这个组合是误报高发区，加白名单即可，不需要关杀软 |

**安全声明**：本工具只监听键鼠 / 手柄信号，**不读取、不修改、不注入游戏进程**，属绿色辅助。
但任何覆盖层在反作弊系统下都存在理论上的误判风险，请自行评估后使用。

---

## 文档导航

根目录 README 只讲"怎么用起来"，其余细节各自有落点：

| 想知道什么 | 去哪看 |
|---|---|
| 目录怎么分层、依赖方向、四条硬约定 | [docs/project-structure.md](docs/project-structure.md) |
| `storage/` 怎么用（两个库、表/视图/DAO 分工） | [storage/README.md](modules/storage/README.md) |
| `axis/` 能干什么（合轴沙盘、校正台、伤害账本） | [axis/README.md](modules/axis/README.md) |
| 轴怎么写（黑话语法、判定规则、时间轴原理） | [docs/routine-syntax.md](docs/routine-syntax.md) |
| `config.json` 每个字段什么意思、时长怎么调准 | [docs/config.md](docs/config.md) |
| 怎么打包、产物布局为什么不能改 | [docs/build.md](docs/build.md) |
| 项目目录结构与模块依赖边界 | [docs/project-structure.md](docs/project-structure.md) |
| 已知局限与后续演进方向 | [docs/known-issues.md](docs/known-issues.md) |
| 伤害公式（增伤、加深、防御、抗性怎么乘） | [docs/damage-formula.md](docs/damage-formula.md) |
| 数据库表与视图结构 | [docs/db-schema.md](docs/db-schema.md) |

---

## 致谢

- UI 参考：[World of Warcraft - Hekili Addon](https://www.curseforge.com/wow/addons/hekili)
- 轴逻辑参考：Bilibili UP 主 [Hagoromogizune](https://www.bilibili.com/video/BV14erDB4E14/)
- 时间轴布局参考：**DreamForge**（社区排轴工具，"每个角色一行、横轴是时间"的那种图，
  `axis/timeline.py` 的可视化思路来自它）
- 攻略档内容：Bilibili UP 主 [叫我棉被](https://space.bilibili.com/6014992) ——
  `data/combat/playbook/` 里的角色打法整理自他的攻略视频（原文与时间戳都留着）
- 按键素材：[Xelu Controller Prompts](https://thoseawesomeguys.com/prompts/)
- 技能图标：社区解包镜像 `static.nanoka.cc`
- 角色资料：[鸣潮 WIKI](https://wiki.kurobbs.com/mc/home)

## 贡献者

- **作者**：玩法设计、数据核对、真机验证
- **[DeepSeek](https://github.com/deepseek-ai)**（AI 协作）：设计讨论、代码实现、文档撰写

**AI 协作说明**：本项目的设计讨论、代码实现与文档撰写由作者与 DeepSeek 协作完成。
GitHub 的 Contributors 面板只统计"提交作者"，所以协作关系写在这里 —— 它比头像更可信，
也不会因为邮箱没绑定账号就消失。

## License

[PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0)。

- **可以**：阅读、fork、修改、自用；个人研究与娱乐、业余爱好、非商业组织与教育机构的使用
- **需要单独授权**：商业用途、打包进以营利为目的的产品、转载到商业渠道

完整条款见 [LICENSE](LICENSE)。
