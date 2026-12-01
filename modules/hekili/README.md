# hekili —— 连招提示悬浮窗

游戏里看下一个该按什么键。**只监听键盘，不读游戏内存**（腾讯 ACE 内核 + 行为分析，
读内存会被封）；也不做视觉识别（成本高于收益）。

```
导演（core/director）  →  剧本（configs/routines）  →  演出（ui/overlay_window）
   状态机：现在该做哪一步       JSON：这个角色怎么循环      窗口：把它画出来
```

## 分层

| 目录 | 职责 | 不碰什么 |
|---|---|---|
| `api.py` | 外壳要用的那几个函数（剧本列表/健康度/路径解析/导出） | 不写业务逻辑，只做查询和拼装 |
| `controller.py` | 起/停战斗：director + 悬浮窗 + 输入线程 | 不认识主窗口，结束只发信号 |
| `core/` | 剧本解析 + 推进状态机 | 不画界面、不读配置文件 |
| `ui/` | 这个模块自己的窗口（悬浮窗 / 编辑器 / 设置 / 素材工坊） | 不判断"下一步是什么" |
| `utils/` | 路径、日志、配置、素材、角色元数据 | 不含业务逻辑 |
| `configs/` | 剧本 JSON、用户配置 | 不放代码 |

**为什么 director 和 overlay 要分开**：状态机可以脱离窗口单测
（`tests/test_director_press.py` 就是这么跑的），界面可以换皮肤而不动逻辑。
混在一起之后，改配色要启动整个事件循环才能看效果。

**为什么主界面和「连招提示」页面不在这里**：它们在 `shell/`。
`calc` / `axis` 也要进同一个程序，主界面不能住在某一个模块的包里。
判据是"窗口的生死跟着谁"—— 悬浮窗跟 director 同生共死，所以留在这里；
主界面跟着用户点导航走，所以归外壳。

## 数据从哪来

| 数据 | 来源 | 备注 |
|---|---|---|
| 角色元素/稀有度/中文名 | `data/combat.db` 的 `character` 表 | **数据库优先**，读不到退回 `db_*.json` |
| 技能图标 | `data/combat.db` 的 `skill_icon` 表 + `data/icons/` | 索引查库，文件在数据集 |
| 武器类型 | `character.weapon_type` | 库优先，`Character_Occupation.txt` 只补空缺 |
| 剧本 | `data/combat.db` 的 `routine` 表 | 文件保留为导出载体 |
| 动作时长 | ⚠️ **没有可靠来源** | 见「动作时长」一节 |

### 图标在 `data/` 下，不在 `hekili/assets/` 下

```
data/
├── combat.db          配表
├── combat/            JSON 快照
├── video/             素材工厂的输入（录屏）
└── icons/characters/  角色技能图标   ← 这里
```

**判据是"这东西属不属于游戏数据"**：

- 技能图标 = 从游戏里提取的**数据**，和配表同生命周期 → `data/`
- 按键图标 = **纯界面资源**，换个皮肤就要换 → 留在 `hekili/assets/input/`

混在一起的代价：改一张角色图不知道会不会影响打包，换个按钮图也不知道会不会动到配表。
分开之后，`hekili/assets/` 只有"画界面要用的东西"，删掉整个目录都不会影响计算。

**统一入口是 `storage.connection.icons_dir()`**，不要各处拼路径。
开发期它指仓库 `data/`，打包后指 `exe/data/`；自己拼 `os.path.dirname(__file__)`
会指到 `_internal` 里，表现是"开发能跑、打包找不到图"。

### 图标为什么改成查库

以前 `AssetManager` 直接 `os.listdir`。改成查 `skill_icon` 表，**降级链一行没动**：

```
变体匹配 → 默认关键字 → 跨目录借（重击借普攻）→ _general 通用库 → 兜底第一张
```

换的只是"候选文件从哪来"。好处不是快（扫目录也不慢），是**目录结构不再是接口**：

- 换命名规则、加子目录、换大小写，只改入库脚本（`tools/factory/icon_indexer.py`），不动运行时
- 目录里多一个 `readme.txt`、`.DS_Store`、备份 png，不会让查找结果漂移
- 想知道"谁缺图"，查表就行，不用挨个 ls

有一层坑要记住：assets 目录名是**拼音**（`Xin`/`ZheZhi`），库里的 `name_en` 是
**罗马音**（`Hsin`/`Zhezhi`）。映射走 `character.code`（就是拼音），
忽略大小写能对上绝大部分，剩下 `luno`→尤诺 这种手工兜底。见 indexer 的 `_ALIAS`。

### 动作时长：一个必须承认的空白

剧本里的 `duration_ms` 决定"这个动作播多久"（松手后多久推进下一步）。
**这个数据哪里都没有**：

- wiki 技能页只有倍率百分比（`48.71%`），不写动作多长
- 解包 `_raw/*.json` 里 `frame` / `anim` / `duration` 字段**零命中**（全库搜过）
- `skill_param.kind='duration'` 是**状态持续**（「护盾持续30秒」），不是动作时长

所以 `duration_ms` 只能**人工实测**：录屏逐帧量，或者用打桩机掐表。
`action_time` 表建好了但默认是空的，等着填。

现在剧本靠三档兜底（`script_parser` 的优先级）：
剧本 `duration_ms` > `character_durations[角色][类型]` > `durations_ms[类型]`。
后两档是手写的经验值，能用但谈不上准。

## 两个环境变量式的坑

**① 打包后 `stdout` 是 `None`**

`-w` 打包不弹控制台，`print()` 会直接抛异常。新增代码一律用 `log.*`，
不要在 GUI 线程里 print。

**② 路径有两个根**

`utils/paths.py` 里 `package_root()` 是 exe 目录（或 `hekili/`），
`repo_root()` 是仓库根。`configs` / `assets` / `logs` 挂在 `package_root()`，
只有 `tools/` 和 `tests/` 用 `repo_root()`。**不要用 `dirname` 数层数**。

## 相关

- 剧本语法（黑话 / 闸门 / 时间轴）：`../docs/routine-syntax.md`
- 剧本 JSON 字段与配置约定：`configs/README.md`
- 界面风格约定：`../ui/theme.py` 开头、`../ui/README.md`
- 主窗口与页面：`../shell/README.md`
- 计算相关（配装/伤害）在 `../calc/`，两边没有互相 import
