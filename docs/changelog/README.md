# AI 改动记录（Changelog）

本目录记录**由 AI 助手参与的每一次代码改动**，区别于人工提交。

原始 v1.0 是作者手写的可运行版本（已备份在根目录 `WuWa_Hekili_v1.0/`），
从 v1.1 起的所有重构、修 bug、加功能都在这里留档，方便回溯"这行为什么变成这样"。

## 文件命名

```
v<主>.<次>-<一句话概括>.md
```

例：`v1.3-时间轴引擎.md`

- **主版本**：架构或规则发生根本变化的，升主版本
- **次版本**：修 bug、优化、加参数，递增次版本
- 一份文件对应一轮**完整可交付**的改动（能跑、能测、能回滚）

## 版本总览

| 版本 | 主题 | 触发原因 | 主要影响面 |
|---|---|---|---|
| [v1.1](v1.1-性能与稳定.md) | 内存与流畅度优化 | 作者要求"占内存更低、更流畅" | 资源层 / 悬浮窗 / 输入线程 / 启动流程 |
| [v1.2](v1.2-长短按判定.md) | 轻按与长按区分 | 重击与普攻共用一个键，轻按也被判成重击 | `director.py` / `input_listener.py` / 黑话语法 |
| [v1.3](v1.3-时间轴引擎.md) | 预输入 / 连按 / 并行双轨 | 程序把按键当施法，导致空转、跑飞、无法双键并行 | `director.py` / `overlay_window.py` / 剧本格式 |
| [v1.4](v1.4-同键缓冲规则.md) | 闸门只对同键生效 | 鸣潮换键优先级高，换键不该排队 | `director.py` / 测试 / README |
| [v1.5](v1.5-解析器分层与体检.md) | 解析器分层 + 剧本体检 | 作者提出「导演→剧本→演出」三层，指出转换层与道具层不完整 | `tools/script_parser.py`（后移至 core）/ `routine_lint.py`（新）/ `asset_manager.py` |
| [v1.6](v1.6-结构规范化.md) | 项目结构规范化（**破坏性**） | "软件最重要的是干净和一看即懂" | 全项目目录、import、素材路径 |
| [v1.7](v1.7-素材数据工具.md) | wiki 爬虫重写 + 角色数据补齐 | 裁图抄数据工作量太大，旧爬虫跑不通 | `tools/factory/wiki_spider.py`、`Character_Occupation.txt` |
| [v1.8](v1.8-技能图标来源.md) | 技能图标批量下载 + 角色档案拆分 | "图片总不能一帧一帧截吧" | `tools/factory/icon_fetcher.py`（新）、`build_db.py`（新）、`asset_manager.py` |
| [v2.0](v2.0-界面重制.md) | 界面重制（设计系统 + 全部窗口） | "pyqt 做不出好看的界面，来点鸣潮装饰，喜欢苹果那种风格" | `ui/theme.py`（新）、`ui/frame.py`（新）、全部 `ui/*.py`、`tools/preview_ui.py`（新） |
| [v2.1](v2.1-双主题.md) | 夜间 / 日间双主题 | "白色系我也喜欢，最好能自己选是否开夜间模式" | `ui/theme.py`（调色板化）、全部 `ui/*.py` 的颜色引用、`settings_window.py` |
| [v2.2](v2.2-素材工坊界面.md) | 素材工坊统一画风并并入主菜单 | "把留给用户自己抠图的程序界面也优化一下…直接并入主菜单吧" | `ui/asset_factory.py`（新）、`tools/factory/asset_factory_gui.py`（改启动器）、`start_menu.py`、`main.py` |
| [v2.3](v2.3-收尾与打包.md) | 收尾：README 重写 + 打包脚本重构 | "可以收尾了…重构 build.bat，生成新一版的" | `build.bat`（重写）、`tools/build/`（新）、`README.md`、`requirements.txt`、`utils/logger.py`、`config_manager.py`、`routine_uploader.py`、`main.py` |
| [v2.4](v2.4-角色战斗数据库.md) | 角色战斗数据库（**新模块**） | 讨论"智能写轴"时指出"得先有角色一手资料" | `tools/factory/combat_fetcher.py`（新）、`data/combat/`（新） |
| [v2.5](v2.5-战斗数据换成SQLite.md) | 战斗数据换成 SQLite | "直接建立一个数据库来保存角色数据，所以我们需要一个数据库设计" | `tools/factory/build_combat_db.py`（新）、`docs/combat-db-design.md`（新）、`data/combat.db` |
| [v3.0](v3.0-拆分为双子模块.md) | 拆成两个模块（**破坏性**） | "项目结构是不是有点臃肿了…把 hekili 打包进一个模块，另建一个做轴模拟" | 全项目目录、import 路径、`main.py`、`build.bat`、`hekili/utils/paths.py` |
| [v3.1](v3.1-武器数据与网络层.md) | 武器入库 + 网络层重写 | "我们能爬武器了吗？…武器是不是要新建一个啥的" | `axis/factory/weapon_fetcher.py`（新）、`gen_review_page.py`（新）、`combat_fetcher.py`（网络层）、`build_combat_db.py`（+2 表） |
| [v3.2](v3.2-数据层独立与声骸.md) | 数据层独立 + 声骸入库（**结构调整**） | "是不是真得把数据层独立出来…正规开发遇到这种模块化问题都是如何解决的" | `storage/`（新）、`axis/factory/netfetch.py`（新）、`echo_fetcher.py`（新）、`data/`（原 axis/data 上移） |
| [v3.3](v3.3-声骸词条池与cost补全.md) | 声骸词条池 + cost 补全 | "1、3、4cost的副词条都不一样…你抓的声骸记录的里面有cost记录吗" | `storage/seed_echo_stats.sql`（新）、`echo_fetcher.py`（+2 命令）、`schema.sql`（echo +cost_source）、`dao.py` |
| [v3.4](v3.4-外壳拆分与模块页面.md) | 主界面抽成 shell + 模块页面（**结构调整**） | "我们的主界面ui是不是得独立出来啊？这calc和axis都是要作为模块放进软件" | `shell/`（新）、`ui/`（新，共享表现层）、`hekili/api.py`（新）、`hekili/controller.py`（新）、`calc/api.py`（新） |
| [v3.5](v3.5-拉表页改成纯入口.md) | 拉表页只留入口，计算全交给网页 | "拉表没必要写qt了，就选择之后界面上来个打开网页" | `shell/pages/calc_page.py`（重写）、`calc/api.py`（收窄到 3 个函数） |
| [v3.6](v3.6-删掉calc门面.md) | 删掉 calc 门面，外壳直调 render | "不需要把 calc 做成对外接口的，没必要，我们这个是自用的" | `calc/api.py`（删除）、`calc/__init__.py`（去 re-export）、`shell/pages/calc_page.py`、4 份 README |
| [v3.7](v3.7-README重写.md) | 根 README 重写（411→135 行），深度内容搬进 docs/ | "正常的 README 只需要先写项目简介，然后项目亮点、项目更新现状，然后是快速开始" | `README.md`、`docs/` 新增 5 份、`docs/README.md` 重写、`hekili/README.md` |
| [v3.8](v3.8-组队收益与副词条控制.md) | 组队收益（`--team`）+ 副词条控制变量 | （事后补记，原话未留档）组队数要和单人数能对照 | `calc/analysis/team.py`（新）、`calc/cli.py`、`calc/analysis/damage.py`、`calc/sources/echo.py`、`calc/tests/test_team.py`（新） |
| [v3.10](v3.10-轴伤害账本与两个解析bug.md) | 轴伤害账本 + 修两个伤害类型解析 bug | "就按最大收益来，我看看我们程序做的轴怎么样" | `tools/checks/axis_ledger.py`（新）、`calc/sources/buff_parse.py`、2 份 calc 测试 |
| [v3.11](v3.11-攻略视频转文字.md) | 攻略视频取文字链路（字幕/本地转写）+ `playbook/` 目录 + 莉莉玩法档 | "能不能把我前面提到的棉被的攻略视频学下来，然后时间最近的游戏理解覆盖时间久远的" | `tools/_private/{bili_captions,asr}.py`（新）、`data/combat/playbook/`（新） |
| [v3.12](v3.12-攻略批量抓取与库审计.md) | 攻略视频批量抓取 + `playbook` 表 + 数据库结构审计与 ER 图 | "把棉被的视频都抓一遍吧，做成脚本放 tool 文件夹里面……哪些库没有作用或者没有内容" | `tools/factory/bili_playbook.py`（新）、`storage/{schema.sql,dao.py}`、`docs/db-schema.md`（新） |
| [v3.13](v3.13-账号数据与用户库拆分.md) | 账号页（库街区登录/同步）+ 用户库拆成 `data/user.db` | "把登录库街区这个功能放主界面客户端上……做好保密放到对应的位置" | `storage/user_schema.sql`（新）、`axis/kurobbs/{login,sync}.py`（新）、`shell/pages/account_page.py`（新）、`shell/app.py`、`.gitignore` |
| [v3.14](v3.14-代码清理与口径统一.md) | 清理死代码 + 统一时长/凭据两个口径 + 槽函数兜底 | "先整理代码，把前面写的有问题的、没有被调用的代码删掉，要时常看看自己代码是否优雅" | `hekili/controller.py`、`hekili/core/director.py`、`tools/preview_axis.py`、`shell/pages/account_page.py`、全库未使用 import |
| [v3.15](v3.15-攻略全量抓取与体检.md) | 攻略全量抓取（续跑 / 提速）+ 攻略档体检 | "把棉被所有攻略都跑下来，然后进行一个比对" | `tools/factory/bili_playbook.py`、`tools/checks/playbook_audit.py`（新）、`tools/README.md` |
| [v3.16](v3.16-步骤动作名字段.md) | 步骤加 `action` 字段（`[动作名]` 语法）+ 账本不再猜 | "先把步骤加 action 字段，账本那 27 步先按猜来" | `hekili/core/script_parser.py`、`tools/checks/{axis_ledger,routine_lint}.py`、`docs/routine-syntax.md` |
| [v3.17](v3.17-伤害类型以描述为准.md) | 伤害类型改读技能描述（193 段「视为其他伤害」） | "角色技能文本里面有很多种诸如此类的视作其他伤害，你都得修改过来" | `calc/sources/action_type.py`（新）、`storage/dao.py`、`tools/checks/axis_ledger.py`、`build.bat` |
| [v3.18](v3.18-三类伤害.md) | 伤害分三条轴（属性/类别/类型）+ 偏谐独立 + 修「X vs X伤害」 | "震谐都是有buff的啊……这部分错了我们上层建筑就全错了" | `calc/sources/{action_type,effects}.py`、`calc/analysis/damage.py`、`tools/checks/axis_ledger.py`、`docs/damage-formula.md` |
| [v3.19](v3.19-和椰果引擎对拍.md) | 和椰果引擎逐数对拍（49 组全一致）+ 白值取整 | "和椰果的拉表工具对比一下，我们是否正确" | `calc/core/panel.py`、`calc/core/zones.py`、`calc/analysis/verify.py`、`calc/tests/{test_zones,test_damage}.py`、`docs/damage-formula.md` |
| [v3.20](v3.20-十个乘区与轴逐步对拍.md) | 十个乘区全齐 + 点名加成按动作名匹配 + 轴逐步对拍 | "修复修复统统修复，必须和人家计算出来的一模一样" | `calc/core/zones.py`、`calc/analysis/damage.py`、`calc/sources/{effects,buff_parse}.py`、`tools/checks/axis_ledger.py` |
| [v3.21](v3.21-偏谐与同时视为.md) | 偏谐伤害走独立公式 + 「同时视为」双类型 | "偏谐和同时视为那两条也一起修了" | `calc/core/zones.py`、`calc/analysis/damage.py`、`calc/sources/action_type.py`、`tools/checks/axis_ledger.py` |
| [v3.22](v3.22-倍率与白值全量核对.md) | 61 角色白值+1117 条倍率全量对拍 + 补谐度破坏增幅 | "calc 真的万无一失了吗？" | `data/combat/tune_break.json`（新）、`calc/core/tune_break.py`（新）、`calc/analysis/damage.py`、`tools/_private/compare_db_with_ref.py`（新，不入库） |
| [v3.23](v3.23-加成归属与链精炼.md) | 加成归属四类系统性错误 + 升级口径 + 满链精5 对拍 + 效应结算 | "1、2、3、5马上解决" | `calc/sources/{buff_parse,effects}.py`、`calc/analysis/damage.py`、`calc/core/zones.py`、`tools/checks/axis_ledger.py`、`tools/_private/compare_buffs.py`（新，不入库） |
| [v3.24](v3.24-额外倍率规则.md) | 「倍率增加」与「额外造成」解析规则 + 剩余 extraRatio 是建模口径 | "可以，从第 1 类开始清" | `calc/sources/buff_parse.py`、`calc/tests/test_buff_parse.py` |
| [v3.25](v3.25-易伤穿透与链额外招式.md) | 易伤泛化 + 抗性穿透 + 最终伤害归属 + 链白给一招 | "B 和 A 一起做，先清便宜的那几批" | `calc/sources/buff_parse.py`、`calc/sources/chain.py`、`calc/analysis/damage.py`、`calc/sources/effects.py` |
| [v3.26](v3.26-额外倍率次数.md) | extraRatio 按触发次数取总量（2影×100 / 4次×419） | "继续，先把 extraRatio 的数量词做了" | `calc/sources/buff_parse.py`、`calc/tests/test_buff_parse.py` |
| [v3.27](v3.27-deepen对拍的重复枚举.md) | 对拍脚本去重：deepen 23 条里 19 条是逐层重复 | "继续，打 deepen 23 条" | `tools/_private/compare_buffs.py`（不入库） |
| [v3.28](v3.28-提升至只记补差.md) | 「由A提升至B」只记补差 B-A（A 是重复计算）+ 治疗/额外倍率归位 | "打，把 specialFinal1 的 8 条都清掉" | `calc/sources/buff_parse.py`、`calc/tests/test_buff_parse.py` |
| [v3.29](v3.29-公式图与特殊处理登记.md) | 公式图 + 特殊处理登记表 + 角色资源设计稿；发现 scaling.json 是空的 | "把计算公式这张图片加上…角色资源设计一下" | `calc/README.md`、`docs/diagrams/damage-formula.svg`（新）、`docs/axis-resources.md`（新） |
| [v3.30](v3.30-缩放可疑角色排除.md) | 4 个"缩放可疑"逐个排除：效应/治疗/转模，不是缩放问题 | "查下这 4 个角色在攻略里是怎么缩放的" | `data/combat/scaling.json`、`calc/README.md` |
| [v3.31](v3.31-对外提问清单.md) | 对外提问清单：A 机制 / B 数据 / C 实测 / D 工程，每条不读代码可回答 | "把问题具体总结一下，我拿去问知道的人" | `docs/open-questions.md`（新）、`docs/README.md` |
| [v3.32](v3.32-第二个参照实现与偏谐100倍.md) | 引入第二个参照实现，挖出偏谐高 100 倍（对拍抓不到） | "我拿问题去问问知道的人" | `calc/core/zones.py`、`calc/tests/test_zones.py`、`docs/{damage-formula,open-questions}.md` |
| [v3.33](v3.33-缩放属性落地.md) | 9 角色缩放落地 + per-skill 覆盖 + audit 阈值改比值 | "把角色资源这条设计一下"的后续 | `data/combat/scaling.json`、`calc/core/scaling.py`、`calc/analysis/{damage,audit}.py` |
| [v3.34](v3.34-资源余额流.md) | 资源余额流（只记账）：4 个资源能记，椿/绯雪不适合模型 | "哪里遇到问题整理出来告诉我" | `calc/core/resources.py`（新）、`data/combat/resources.json`（新）、`calc/tests/test_resources.py`（新）、`tools/checks/axis_ledger.py` |
| [v3.35](v3.35-抗性定论与资源填数.md) | A8 抗性定论（我们对了）+ A9 光噪 13 层封顶 + A10 资源填数 | "瓶颈问题核查与结论补充" | `calc/core/{zones,resources}.py`、`data/combat/resources.json`、`docs/damage-formula.md` |
| [v3.36](v3.36-四张结构图.md) | 四张结构图：产品流程 / 模块分层 / 表关系 / 类图 | "帮我做几张图" | `docs/diagrams/`（product-flow、module-layers、db-schema、calc-classes） |
| [v3.37](v3.37-轴契约层与转换器.md) | 轴契约层 Routine/ActionRef + 四向转换器（D1 打通） | "架构审视与演进建议" | `storage/contracts.py`（新）、`axis/convert.py`（新）、`calc/tests/test_convert.py`（新） |
| [v3.38](v3.38-闭环打通与帧数据调查.md) | `--loop-from` + Director 接契约 + 转换丢字段的 bug；wuwalab 有帧数据但无许可 | "①和②一起做；wuwalab 没有帧数表吗" | `storage/contracts.py`、`axis/convert.py`、`hekili/core/director.py`、`hekili/controller.py` |
| [v3.39](v3.39-网页编辑器接管编辑轴.md) | 网页编辑器接管「新建轴 / 编辑这条轴」+ 导出运行时剧本 + 循环起点；页面 18 MB → 2.95 MB | "实际运行起来编辑轴还是老一套，网页编辑器没运用到项目里" | `axis/serve.py`（新）、`shell/axis_editor.py`（新）、`axis/editor.py`、`storage/contracts.py`、`shell/pages/hekili_page.py` |
| [v3.40](v3.40-外部AI上下文包.md) | 把仓库压成 2 个 md 喂给外部 AI；落点从 `calc/out/` 改到根级 `out/` | "怎么给我看你的整体项目？" | `tools/build/pack_context.py`（新）、`.gitignore` |
| [v3.41](v3.41-编辑器修复与纵表.md) | 修"打开老轴再保存丢 parallel/variant/简称"；横轴改节奏色块 + 纵表；图标段号匹配 + 回退链 | 第三方对 `core.md` 的通读分析（作者转来） | `axis/convert.py`、`axis/editor.py`、`calc/tests/test_convert.py` |
| [v3.42](v3.42-图标认祖归宗.md) | 图标抓错源的根因：普攻是武器通用图，不是每段一张；补通用库 + 角标区分 | "技能图标完全对不上" | `axis/editor.py`、`data/icons/characters/_general/` |
| [v3.43](v3.43-结构归位与问题清单.md) | 跨模块产物从 `calc/out/` 挪到 `out/`；新增 `docs/known-issues.md` | "calc/out 能不能移到 data；整理代码结构；问题总结成 md" | `docs/known-issues.md`（新）、`tools/{preview_axis,open_axis_editor,checks/playbook_audit}.py`、`axis/timeline.py` |
| [v3.44](v3.44-裸切与协奏切人分开.md) | T1：新增 `type:'swap'`（裸切），和 `intro` 共用同一颗键、只在协奏账本分开 | 架构收口任务单 T1 | `storage/contracts.py`、`hekili/core/director.py`、`hekili/ui/overlay_window.py`、`axis/editor.py` |
| [v3.45](v3.45-T2轻量收口.md) | T2 轻量：删 2 个死视图 + `dao.action_time()`；视图重建改成统一先删；剧本磁盘→库单向同步 | "T2 只做轻量化收口，立刻转 T3" | `storage/views.sql`、`storage/connection.py`、`storage/dao.py`、`hekili/api.py` |
| [v3.46](v3.46-T3图标落库与扁平图库.md) | T3：`skill.icon` 落库（549/549）+ 扁平图库 437 张；缺图 31.7% → 7.9% | 架构收口任务单 T3 | `storage/schema.sql`、`axis/factory/{combat_fetcher,build_combat_db}.py`、`tools/factory/icon_refetch.py`（新）、`hekili/utils/asset_manager.py`、`axis/editor.py` |
| [v3.47](v3.47-axis职责归位.md) | `axis/factory` → 顶层 `factory/`、`axis/kurobbs` → 顶层 `kurobbs/`；axis 只剩编辑器 + 转换 + 预览 | "axis 里面很大一部分和 axis 没关系" | `axis/`、`factory/`、`kurobbs/`、`shell/pages/account_page.py`、`tools/build/pack_context.py` |
| [v3.48](v3.48-修静默算错与清废弃链路.md) | 修 `extraRatio` 漏乘（直伤链）、`MULTIPLIER_ZONES` 漏两项、两处前几轮引入的回归；删 uploader/selector 废弃链路 | 第三方审查报告 | `calc/analysis/damage.py`、`calc/sources/{buff_parse,effects}.py`、`hekili/{controller,core/script_parser}.py` |
| [v3.49](v3.49-六个小bug.md) | 区间提升 `b==2a` 误标 upgraded、两份回填合一、config 补默认键 + 写盘加锁、`on_tick` 兜底、头像路径剥冒号 | v3.48 的待办清单 | `calc/sources/buff_parse.py`、`hekili/utils/{config_manager,input_listener}.py`、`hekili/controller.py`、`shell/widgets.py` |
| [v3.50](v3.50-目录大重构.md) | 根目录收敛成 app / modules / pipelines + data / tests；四个根拆开（repo / data / app / package） | "我同意他的做法，按他的目录进行大更改" | 全仓库（6 批 git mv，96 文件改 import） |
| [v3.51](v3.51-修切人语义断裂与打包脱节.md) | 切人步 `next_char` 挂错位置导致实战卡死；`from_runtime` 角色归错；补端到端测试；build.bat 跟上重构；体检器搬进 modules | 第三方审查报告 | `modules/storage/contracts.py`、`modules/axis/convert.py`、`build.bat`、`tests/integration/`（新） |
| [v3.52](v3.52-六项专项.md) | 映射表原子替换、复合键名、素材工坊入库、编辑器注入真实时长、报表收口 `out/report/`；**顺带修了新图库运行时从未生效** | 专项报告 6 项 | `input_listener.py`、`dao.py`、`asset_factory/window.py`、`axis/{editor,serve}.py`、`report/*` |
| [v3.53](v3.53-编辑器拖声骸开不了实战.md) | 四层叠加：SYNTHETIC 写错 action / 空串撞检查 / 缺图判 error / **to_runtime 给每步塞猜出来的 custom_icon 挡死官方图标**；偏谐 enemy=None 口径 | 专项报告 | `editor.py`、`contracts.py`、`routine_lint.py`、`damage.py`、`zones.py` |
| [v3.54](v3.54-真机跑出来的三个问题.md) | 一条测试脏数据让整个图库失效；撤回 `variant` 让位；弹窗白底白字 | `python main.py` 真机日志 | `asset_manager.py`、`theme.py` |
| [v3.55](v3.55-真机体验修复.md) | 悬浮窗头像取成变奏图（v3.46 引入）；方块 11px→26~44px；循环起点提到顶部；左栏搜索 | 真机截图十一条 | `asset_manager.py`、`director.py`、`editor.py` |
| [v3.56](v3.56-拖拽按添加顺序.md) | 泳道拖入改为追加末尾（原按 x 坐标算插入位，必然乱序）；表格行拖拽排序（此前没实现） | "我应该按顺序添加" | `editor.py` |
| [v3.57](v3.57-处决与并行动作标记.md) | 加处决（全角色通用）+ 并/长/锁标记；查清「重击标 F」那个 F 是按键不是类型 | "加一个同时按" / "这个到底是重击还是f" | `editor.py` |
| [v3.58](v3.58-slot不是按键.md) | **`slot` 是技能页签不是物理按键**：按 label 重判 type；自动招式不可拖；协奏按 label 精确匹配；描述按招式分段 | 机制确认文档 | `editor.py` |

## 每份记录必含的六段

1. **背景 / 触发** — 谁提的、现象是什么、为什么必须改
2. **根因** — 改之前的代码为什么会产生这个现象（贴关键行）
3. **改法** — 改成了什么，以及为什么选这个方案而不是别的
4. **改动文件清单** — 逐文件说明动了什么
5. **验证** — 跑了哪些测试、实测数字
6. **遗留 / 风险** — 这次故意没做的、以及改完可能引入的新问题

## 维护约定

- **只增不改**：已发布的记录不要回头修改结论。发现写错了，新开一份记录说明修正。
- **改动结论必须能被验证**：写"快 24 倍"就要能指出是哪个 benchmark 跑出来的。
- **诚实记录失败**：方案试过但回退的，也写进去（附原因），避免下次重踩。

## 与代码的对应关系

| 功能点 | 落点文件 |
|---|---|
| 状态机 / 时间轴 / 手势裁决 | `core/director.py` |
| 黑话 → JSON 剧本（分层解析） | `core/script_parser.py` |
| 按键感知 / 按压时长测量 | `utils/input_listener.py` |
| 设计系统（颜色/字体/形状/面板绘制） | `ui/theme.py` |
| 管理窗口无边框外壳 | `ui/frame.py` |
| 悬浮窗 / 并行小窗 / 动画 | `ui/overlay_window.py`、`ui/widgets.py` |
| 角色元素 / 中文名查询 | `utils/character_meta.py` |
| UI 预览与截图 | `tools/preview_ui.py`（产出 `docs/ui/*.png`） |
| 图标查找与缓存 | `utils/asset_manager.py` |
| 剧本体检 / 素材审计 | `tools/checks/routine_lint.py` |
| 素材目录脚手架 | `tools/scaffold.py` |
| 角色数据爬取 | `tools/factory/wiki_spider.py`（产出 `factory/db/characters.json`） |
| 内存观测 | `tools/checks/mem_probe.py`（外部进程）、`mem_bench.py`（内部压测） |
| 回归测试 | `tests/test_script_parser.py`、`test_director_press.py`、`test_managers.py` |
| 打包 | `build.bat` + `tools/build/`（版本信息 / 压缩 / 体积统计） |
