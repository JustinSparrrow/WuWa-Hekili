# docs/ — 项目文档

根目录 [README.md](../README.md) 讲「怎么用起来」，架构、公式与维护细节都在这里：

| 文件 | 什么时候看 |
|---|---|
| [project-structure.md](project-structure.md) | 目录分层、依赖方向、模块归属与硬约定 |
| [damage-formula.md](damage-formula.md) | 伤害计算十个乘区与三条公式（附 [公式图](diagrams/damage-formula.svg)） |
| [db-schema.md](db-schema.md) | `combat.db` 22 张表与 4 个视图关系（附 [ER 图](diagrams/db-schema.mmd)） |
| [routine-syntax.md](routine-syntax.md) | 剧本语法、闸门、缓冲与并行轨判定规则 |
| [config.md](config.md) | `data/config.json` 字段说明与手感时长调校 |
| [build.md](build.md) | PyInstaller 打包流程与发布目录布局 |
| [design-decisions.md](design-decisions.md) | 核心设计取舍与外部参照物许可边界 |
| [known-issues.md](known-issues.md) | 当前已知局限与后续演进方向 |

## 文档维护原则

1. **代码是事实，文档是解释**：路径、字段与模块名必须与当前代码一致，不留历史流水账。
2. **变更历史走 Git**：不再单独堆叠按版本的历史 changelog 文档。
