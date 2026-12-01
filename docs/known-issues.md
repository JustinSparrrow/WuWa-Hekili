# 已知问题

按"坏了什么"排，不按发现顺序。每条写：现象 → 根因 → 方案 → 代价。

最后更新：v3.42 之后。

---

## ~~P0 · 图标和技能对不上号~~ ✅ v3.46 已修

> `skill.icon` 落库（549/549）+ 扁平图库 437 张，缺图 31.7% → 7.9%。
> 下面留着当"这类问题长什么样"的记录，不必再照着做。

## P0（已修）· 图标和技能对不上号

### 现象

编辑器里同一个槽位下，不同动作显示同一张图；有的动作显示的图和它根本不是一回事。

### 根因：三处，一层比一层深

**① 抓取在猜后缀，而解包数据里写着真实路径**

`tools/factory/icon_fetcher.py` 按 `SP_Icon<代号><后缀>` 猜（A1..A6 普攻、Y 技能、
C 解放、D 回路、QTE 变奏、T 延奏）。但解包原文 `skill_trees[].skill.icon` 里
**每个技能都写着完整路径**：

```
校准无垠（常态攻击）  → SkillIconNor/SP_IconNorKnife      ← 通用目录
飞至启明之时（解放）  → SkillIconAimisi/SP_IconAimisiC1
为寂静赋形（技能）    → SkillIconAimisi/SP_IconAimisiY
```

普攻指向 `Nor`（按武器的通用图），而脚本猜的是 `A1..A4` —— 那四张是**别的图**，
被当成"普攻 1~4 段"用了。v3.42 已经先把这个改掉（普攻走武器通用图），
但**抓取脚本本身还在猜**，其余槽位只是碰巧猜对。

**② `skill_icon` 表只有"文件在哪"，没有"属于哪个技能"**

```sql
skill_icon(dataset_id, character_id, category, file_name, rel_path)
skill(character_id, node, slot, type_cn, name, desc)
```

两张表**没有任何关联字段**。`skill` 没有 `icon` 列，`skill_icon` 没有 `skill_id`。
"图标对应谁"全靠目录名约定（`normal_attack` 对 `basic`、`resonance_skill` 对 `skill`），
而约定本身就是猜的。

`icon_indexer.py` 自己的注释里写过这个问题：

> `AssetManager` 在目录里找不到匹配名字的图时会**兜底拿第一张**，
> 这看着"有图"，其实拿的是别的技能的图，只有翻审计日志才看得出来

**③ 目录结构当接口用**

`data/icons/characters/<英文名>/<分类>/<文件名>` 是**约定**，不是**数据**。
换个命名规则、加个角色、漏一张图，所有消费方（AssetManager / 编辑器 /
素材工坊）各猜各的。

### 方案

**把"哪张图属于哪个技能"变成库里的字段，而不是命名约定。**

1. `skill` 表加 `icon TEXT`，存**游戏资源名**（`SP_IconAimisiY`），
   从 `skill_trees[].skill.icon` 提取（`路径.rpartition('.')[0].rsplit('/', 1)[-1]`）
2. `skill_icon` 表加 `skill_id INTEGER REFERENCES skill(id)`，
   NULL = 通用图（`_general/` 下的按武器图）
3. `icon_fetcher.py` 改成**按 `skill.icon` 下载**，落盘名就用资源名
   （或规范化后的名字），下载日志直接写 `skill_icon.skill_id`
4. `AssetManager` 查 `skill_icon` 表而不是 `os.listdir`

改完的效果：**给一个技能，一定能拿到属于它的那张图；没有就是没有，不会拿到别人的。**

### 代价

- `schema.sql` 加列 → 必须**删库重建**（项目规矩：SQLite 改不了约束，加列也走重建）
- 重建后要**重抓 61 角色 × 6~8 技能 ≈ 400 张图**，nanoka 限速，估计 10~30 分钟
- `AssetManager` / `icon_indexer` / 素材工坊三处要跟着改查法

### 关于"旧图全删"

可以删，但**先能重抓再删**。稳妥顺序：

```
1. 改完 schema + fetcher，跑一次抓取到 data/icons/_rebuild/
2. 抽查 5 个角色，确认新图确实对得上 skill.icon
3. 再删旧目录，把 _rebuild 改名过去
4. 重建库
```

一步删掉再抓的话，中途限速失败就是"一张图都没有"，而这时候编辑器、
悬浮窗、素材工坊全是空白。

---

## P1 · 协奏能量算不准

### 现象

有的步该有协奏值却显示 `—`，有的不该有却有；切人那一步的数值尤其可疑。

### 根因：两条，都和"游戏机制没建对"有关

**① 普攻/技能本来就没有固定协奏值**

`v_action` 里 `kind='concert'` 只有 283 条（61 角色），且**只有两类**：

```
变奏 +10    共鸣解放 +20
```

鸣潮的协奏能量靠**造成伤害累积**，不是"某技能 +N"。配表里没有普攻的协奏值，
不是数据缺失，是这玩意儿根本不在配表里。现在编辑器把所有非 intro/ult 步
都显示 `—`，这是**对的**。

**② "切人"有两种，剧本表达不了**

| 类型 | 机制 | 协奏 |
|---|---|---|
| 简单切人 | 直接换人，下一个角色不接变奏 | 不消耗 |
| 延奏 + 变奏 | 当前角色打出延奏，下一个角色接变奏 | **消耗 100 点** |

库里 61/61 角色都有 `slot='outro'`（延奏技能），但运行时剧本只有 `type: 'intro'`，
**没有任何字段说明"这次切人接没接延奏"**。

所以编辑器现在按 `type='intro'` 一律给 `+10`，把简单切人也算成了变奏。

### 方案（✅ v3.44 已落地）

新增 `type: 'swap'`（裸切），和 `intro`（协奏切人）**共用同一颗物理键**：

```
intro  满 100 协奏时切人：前人延奏 -100 + 本人变奏 +10
swap   不满 100 切人：    不耗不回
```

**没采用「`type: 'outro'` 拆两步」**：玩家只按一下切人键，拆成 `outro` + `intro`
两步会让提示要求连推两格，实战跟不上。`swap` 的写法保住了"一次按键 = 一格"。

运行时链路上 15 处 `type == "intro"` 已改成 `SWITCH_TYPES` 集合判断
（`_key_matches` / `_physical_key` / 头像 / 按钮 / 并行禁止）。

### 还剩什么

**协奏账本本身还不存在** —— `axis_ledger.py` 和 `resources.py` 都没有协奏概念。
T1 只是把语义定下来，要等 T4 的 `/api/simulate` 接上 `v_concert`，
"swap 不扣协奏"才是一个可验证的断言。

反过来说：**先做 T4 再做 T1 的话，协奏条会整片算错且不报错**（所有切人按 -100 记）——
顺序不能换。

---

## P1 · 时长全是占位值

### 现象

编辑器时间轴的总长（41.8s）和逐步宽度都是假的 —— JS 里的 `DUR` 表：

```js
basic:290, heavy:700, skill:520, ult:1100, echo:520, execution:600, jump:280, dodge:320
```

所有普攻都按 290ms 算，不管第几段；所有大招都按 1100ms，不管是谁的。

### 根因

`durations_ms` 从 v1.x 起就是手填的占位值。v3.9 试过拿社区帧数据填，
整条路线回退（`.workbuddy/backup/2026-11-29-1641-时间回退/`）。

### 选项

| 来源 | 可行性 | 问题 |
|---|---|---|
| 社区帧数据库（wuwalab） | 数据最全 | **无开源许可**；且按"动作"分，我们的 `durations_ms` 按"类型"分，结构对不上 |
| 自录视频逐帧标定 | 合法、可控 | 慢；要"能接下一段"不是动画全长；顿帧只在命中时发生，得打怪 |
| 继续占位 | 零成本 | 时间轴永远只是"示意图" |

**推荐**：先不追全量。挑**一条轴**（爱琳莫），自录一遍，标出几个关键衔接点，
把 `basic/skill/ult` 三个类型的值校准。轴的其他步用类型默认值兜着。

理由：轴长已经不是指标（v3.29 定调"不管轴长了"），**只有闸门需要准**。
闸门只关心"按下一键之前要等多久"，三个类型各一个值就够用了。

---

## P2 · 代码结构：三处角色混淆

### ① `calc/out` 被当成全项目垃圾桶

**不能挪到 `data/`。** `data/` 是**输入**（`_raw` 解包原文、`combat.db`、`icons`、
录像），`out/` 是**输出**。混在一起会重演 v3.x 那次教训 ——
当年生成物落在 `docs/` 下，结果 61 个角色页每次数据变动都产生成片 diff，
还分不清哪些删了会丢（`docs/.gitignore` 里还留着那段注释）。

v3.40 已经建了根级 `out/`。v3.42 把跨模块的四个产物搬了过去：

```
out/axis_editor.html          ← axis（tools/open_axis_editor.py）
out/axis_<轴名>.html          ← axis（tools/preview_axis.py）
out/playbook_audit.md         ← tools/checks/playbook_audit.py
out/context/                  ← tools/build/pack_context.py
```

`calc/out/` 现在只剩 calc 自己的：`index.html` / `character_atlas.html` /
`character_table.html` / `weapon_table.html` / `echo_table.html` / `outro.html` /
`characters/`。

**规则**：产出物归谁，就落在谁那儿；跨模块的落 `out/`。

> **机制教训（v3.45）**：`recreate_views()` 原来只 `executescript(views.sql)`，
> 靠每个视图自己写 `DROP VIEW IF EXISTS`。删视图时那句跟着一起删，
> 视图就永远留在库里，而 `views.sql` 里也搜不到它 —— 僵尸，谁都发现不了。
> 已改成"先统一删库里所有视图，再执行 views.sql"。以后废弃视图只要删掉它的 CREATE。

### ② `calc` 里有一半不是"算伤害"

| 目录 | 行数 | 是什么 | 和计算的关系 |
|---|---|---|---|
| `calc/core/` | 1141 | 面板、乘区、资源、缩放 | **就是计算** |
| `calc/sources/` | 2325 | 技能文本 → 结构化 buff | 计算链路的入口 |
| `calc/analysis/` | 1247 | 伤害链 + 审计/对比/自检 | 前半计算，后半是**开发期校验** |
| `calc/render/` | 1222 | 生成 HTML 报表 | **完全无关**，是表现层 |
| `calc/cli.py` | 548 | 命令行 | 入口 |

`render/` 占了 19% 的代码，一行伤害都不算。但它**不该搬走** ——
`shell/pages/calc_page.py` 直接调它，注释写着"用 Qt 重画一遍等于把
`calc/render/report.py` 再实现一次"。它是产品功能，只是**不属于"计算"**。

**建议**（没做，因为要动 import 链）：

- `calc/render/` → 顶层 `report/` 包，`calc` 只留计算。好处是依赖方向更清楚：
  `report → calc`（报表读计算结果），而不是现在这样混在一个包里
- `calc/analysis/{audit,compare,verify}.py` → `tools/checks/`。这三个是
  **开发期校验**（对拍、自检、异常倍率审计），不是用户会点到的功能
- `calc/cli.py` → 保留。它是"把 calc 当独立工具跑"的入口，和 `tools/` 那批
  脚本性质一样，但离 calc 更近

### ③ `hekili/ui/routine_uploader.py` 是死代码

入口已被网页编辑器取代（v3.39），只剩 `RoutineSelector` 的"编辑"还连着它。
删之前要先把选择器也切到网页，否则那条路会断。

---

## 附二 · v3.48 修掉的四个静默错误

| 问题 | 后果 |
|---|---|
| `damage.compute()` 直伤链漏乘 `extraRatio` | 有额外倍率的技能伤害算低，不报错 |
| `MULTIPLIER_ZONES` 漏 `resPen` / `extraRatio` | gains / summary / support / team 静默丢弃这两类条目 |
| `AssetManager.clear_cache()` 漏清 `_skill_cache` | 素材工坊换图后新图不出现 |
| `ScriptWriter.render()` 跳过 `swap` | 导出的黑话少一步 |

后两条是 v3.44 / v3.46 引入的。**加新动作类型时，`LETTERS` / `TYPE_CN` /
`ICON_PREFIX` / `DURATIONS` 这几张平行的表要一起过一遍** —— 没有一处能兜住另一处。

## 附三 · v3.51 修掉的「跨模块语义断裂」

| 问题 | 后果 |
|---|---|
| 切人步的 `next_char` 挂在前一步上 | **实战永久卡死**：Director 等一个 `intro_None` 的键 |
| `from_runtime` 先填角色再更新 `current` | 切人步归给切出前的旧角色，图标/协奏/伤害全错人 |
| 漏拖切人步却照样导出 | 运行时停在旧角色不动，JSON 看起来一切正常 |

三条的共同点：**导出 JSON 字段齐全、单测全绿**。因为没人把
"编辑器 → 契约 → Director"串起来跑一遍。已补 `tests/integration/`。

## 附：这份清单里所有问题的共同点

**用"约定"代替"数据"。**

- 图标：靠目录名约定（`normal_attack` ↔ `basic`），不靠字段
- 协奏：靠 `type='intro'` 猜"是不是延奏切人"
- 时长：靠类型占位值代替真实动作时长
- 结构：靠"这个文件大概属于哪"代替明确的输入/输出边界

约定的问题是**违反时不报错**，只是结果悄悄变错。这个项目从 v1.x 起
一直在和这类问题打交道（见 `docs/design-decisions.md`），这份清单只是
还没解决的那一批。
