# docs/ — 文档

根目录 README 只讲"怎么用起来"，细节都在这里。按"你要解决什么问题"找：

| 文件 | 什么时候看 |
|---|---|
| [project-structure.md](project-structure.md) | 想知道目录怎么分层、依赖方向、四条硬约定、素材取舍 |
| [diagrams/](diagrams/README.md) | **想一眼看懂**：产品流程 / 模块分层 / 表关系 / 类图 / 伤害公式 |
| [routine-syntax.md](routine-syntax.md) | 要写轴，或者要改判定逻辑（闸门 / 缓冲 / 并行） |
| [config.md](config.md) | 要调手感参数，或者疑惑"提示总是慢半拍" |
| [build.md](build.md) | 要打包，或者打包出来的东西跑不起来 |
| [design-decisions.md](design-decisions.md) | 想提"能不能读内存 / 识别屏幕 / 每个角色一个类" |
| [known-issues.md](known-issues.md) | **想知道现在哪儿坏了**：现象 / 根因 / 方案 / 代价，按影响排 |
| [gaps-assessment.md](gaps-assessment.md) | 想知道还差什么、下一步该做哪个（活文档，带状态） |
| [damage-formula.md](damage-formula.md) | 想核对伤害怎么算出来的 |
| [combat-db-design.md](combat-db-design.md) | 要改表结构或加字段 |
| [db-schema.md](db-schema.md) | 想一眼看清 23 张表的关系，或者怀疑某张表是空的 / 没人用 |
| [changelog/](changelog/README.md) | 想知道"这行代码为什么是这样" |

## changelog/ vs gaps-assessment.md

这两类东西用途完全不同，不要混着写：

| | `changelog/` | `known-issues.md` | `gaps-assessment.md` | `open-questions.md` |
|---|---|---|---|---|
| 性质 | **已发生的事实** | **知道坏了、还没修** | **还没做的事** | **要问别人的事** |
| 有没有方案 | — | 有，带代价 | 通常有 | 等着别人答 |
| 更新方式 | 只增不改，写错了新开一份 | 随进度更新状态 | 问到了就划掉 |
| 读它的时机 | "这行为什么是这样" | "下一步该做什么" | "这个我查不到，能问谁" |
| 单位 | 一次可交付的改动 | 一个能力缺口 | 一个需要外部信息的问题 |

`open-questions.md` 是**对外**的：每条要能在不读代码的情况下被回答，
所以必须写清「现象 → 试过什么 → 卡在哪 → 想问什么」。
它和 `gaps-assessment.md` 的分界是：**这条缺的是"我们没做"还是"我们不知道"**。
前者进 gaps，后者进 open-questions。

`changelog/` 的每份记录有固定的六段：**背景 / 根因 / 改法 / 文件清单 / 验证 / 遗留风险**。
其中"根因"要求贴关键代码行，"验证"要求给得出具体数字 —— 不能写"感觉快了很多"。

> **别在文档里写"我们做了 X"而代码没做**。v3.5 的记录里写了"re-export 已去掉"，
> 但 `calc/__init__.py` 里还在，直到 v3.6 才真删。要么改代码要么改文档，
> 不能只改其中一边。

## demo_v1/ 与 images/

- `demo_v1/`：v1.0 的演示素材。文件名里的 `v1` 指的是**版本**，不是 changelog 的第一个条目。
- `images/`：文档引用的截图（如 `icon-sources.png`）。
- `ui/`：`tools/preview_ui.py` 产出的界面截图，用来对比改版前后。

## 写文档的原则

1. **代码是事实，文档是解释**。文档里的路径、字段名必须能在代码里搜到。
2. **不留过期的断言**。改了代码发现文档对不上，要么改文档，要么标注"已过期"。
3. **不要为每个目录都写 README**。README 应该出现在"有人要遵守约定"的地方
   （`assets/` 有命名约定、`configs/` 有格式约定、`tools/` 有归属约定）。
   纯代码包（`core/` `ui/` `utils/`）的说明写在 `__init__.py` 的 docstring 里 ——
   IDE 能看到，`help()` 能查，也不会和代码脱节。
