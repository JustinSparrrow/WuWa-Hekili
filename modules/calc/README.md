# calc —— 配装与伤害计算模块

纯标准库数值计算引擎（零 Qt 依赖），把 `combat.db` 中的白值、倍率、武器、声骸、固有、共鸣链与延奏换算为可溯源的面板与期望伤害。

## 分层结构（单向向下依赖）

```text
cli.py  →  analysis/  →  sources/  →  core/  →  modules/storage
```

| 目录 | 职责 |
|---|---|
| `core/` | 纯数学公式与数据模型：`zones.py`（十个乘区 + 直伤/偏谐/效应三条公式）、`panel.py`（面板与技能树属性映射）、`build.py`、`scaling.py`（攻/生/防缩放配置）、`tune_break.py`、`resources.py` |
| `sources/` | 文本与配表解析，统一产出带来源/条件/作用域的 `Effect`：`buff_parse.py`、`action_type.py`（伤害类别与偏谐/效应归属）、`echo.py`（声骸词条与 2+5 件套生效）、`passive.py`、`chain.py`、`outro.py`、`effects.py` |
| `analysis/` | 伤害与对比分析：`damage.py`（单段明细与溯源）、`compare.py`（武器/套装对比）、`support.py`（拐力排序）、`team.py`（组队留一法收益）、`audit.py`（61 角色体检）、`verify.py`（公式边界自检） |
| `cli.py` | 命令行工具（静态 HTML 报表渲染已独立至 `modules/report/`） |

## 常用命令

```bash
python -m modules.calc.cli 散华 --dmg --motion 300 --focus 共鸣技能伤害
python -m modules.calc.cli 散华 --compare --echo 凌冽决断之心
python -m modules.calc.cli --verify     # 27 项公式边界与不变量自检
python -m modules.calc.cli --audit      # 61 个角色数据与量级体检
```

## 公式与测试

- 完整伤害公式见 [docs/damage-formula.md](../../docs/damage-formula.md) 与 [damage-formula.svg](../../docs/diagrams/damage-formula.svg)。
- 测试命令：`python -m unittest discover -s tests/calc -p "test_*.py"`。
