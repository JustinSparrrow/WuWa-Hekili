# docs/diagrams — 图

代码之外的"一眼看懂"。每张图都指得回具体文件，不是示意图。

| 文件 | 说什么 | 什么时候看 |
|---|---|---|
| [product-flow.svg](product-flow.svg) | 配装 → 排轴 → 算伤 → 实战，四步与各自的产物 | 想知道"这工具到底怎么用" |
| [module-layers.svg](module-layers.svg) | shell / 三个业务模块 / storage 的分层与**禁止方向** | 要加新功能，先确认该放哪个模块 |
| [db-schema.mmd](db-schema.mmd) | 核心表关系（mermaid `erDiagram`） | 要改表结构或加字段 |
| [project-classes.svg](project-classes.svg) | **全项目**的类与分层（shell / 三模块 / storage / 库） | 想一次看清有哪些类、谁调谁 |
| [calc-classes.svg](calc-classes.svg) | `calc` 的三个核心类与**字段级**数据流 | 要动计算公式 |
| [damage-formula.svg](damage-formula.svg) | 三条伤害公式与十区对照 | 要核对某个乘区 |

## 各自的重点

### product-flow — 四个阶段的产物

```
配装  → Build（角色/武器/声骸/链/精炼）
排轴  → routine JSON（steps）
算伤  → 每步倍率 × 十区 → 总伤害
实战  → Director 逐帧推进 + 悬浮窗提示
```

虚线回路是实际使用中最常发生的事：**算完不满意就回去改轴**。

### module-layers — 一条硬规则的可视化

三个业务模块（`hekili` / `axis` / `calc`）**互相不 import**。

不是洁癖：同一件事（比如"这个动作算哪个伤害类型"）在两个模块里各写一套，
早晚会漂成两个答案，而且**不会报错**。所以只能往一个地方放，
或者各写各的但承认它们是不同的东西。

`ui` 不在图上：它是共享表现层，谁都能 import 它，它不 import 任何业务。

### db-schema — 只看引用关系

22 张表一次画完会糊。这张图只画**核心引用链**：

```
character → skill → skill_param      （技能与倍率）
character → chain / character_trait  （共鸣链与固有）
weapon → weapon_refine               （武器精炼）
echo_set → echo_set_member ← echo    （声骸套装）
```

没画进来的：6 张元数据表（`element`/`weapon_type`/`echo_intensity`/`skill_icon`/
`dataset`/`observed_value`）、3 张业务表（`routine`/`playbook`/`character_tag`）。

用 mermaid 而不是手绘 SVG，是因为**表结构会变**——改一行 `.mmd` 就够，
不用重新算坐标。

### project-classes — 全景

四层从上到下：`shell` 装配 → `hekili`/`axis`/`calc` 三个业务模块 → `storage` → 两个库。

**只画类名和一句话职责，不画字段**。字段在 `calc-classes.svg` 里，
因为全景图塞字段会糊，而且字段变了你得重画整张图。

三个业务模块之间**没有箭头**——这是有意的，它们不许互相 import。
如果你在这张图上看到跨模块的连线，说明代码违反约定了。

`ui`（theme / GlassWindow / Card）不在图上：它是共享表现层，
谁都能 import 它，它不 import 任何业务，不参与这张图表达的数据流。

### calc-classes — 数据怎么流过计算

```
Build ──compute_panel()──▶ Panel ──compute()──▶ DamageResult
  │                          ▲
  └─ 拥有 EchoPlan            └─ Effect[]（加成条目按 zone 汇总）
```

两个容易忽略的字段：

- `Panel.base_atk` 是**取整后**的白值（配表里 35/61 个角色是 x.5）
- `DamageResult.raw` 是未取整的中间量，`total` 只是给人看的 ——
  拿 `total` 去乘 12000% 的倍率会差 6 点

## 画图的规矩

1. **图上每个数字都要能在代码里搜到**。搜不到就别画。
2. **不画"应该怎样"**。只画现在怎样，打算做的写进 changelog 的"遗留"。
3. 结构图（模块、类、表）放这里；**流程解释**放对应的 README ——
   图是索引，不是正文。
