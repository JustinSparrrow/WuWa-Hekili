# calc/tests — 配装计算模块的测试

```
calc/tests/
├── test_zones.py        14 项  乘区公式边界值（纯函数，无依赖）
├── test_buff_parse.py   20 项  文本解析（每条都是真实踩过的坑）
├── test_echo.py         14 项  声骸：底值 / 套装 / 词条分路
├── test_damage.py       17 项  伤害链：缩放 / 条件匹配 / 覆盖率
├── test_chain.py         9 项  共鸣链：判定顺序 / 阶数过滤 / 作用域
├── test_outro.py        15 项  延奏：伤害类型三维度 / 视为改写 / 变体
├── test_compare.py      16 项  对比：决策指标不是攻击 / pp 与 % 的刻度 / 差值方向
├── test_support.py      13 项  拐力：通用与特化分离 / 元素与打法过滤
├── test_audit.py        11 项  体检：阈值 / 英文 slot / 不存在的角色
└── test_verify.py       10 项  自检框架：三态判定 / 待填项不算失败
```

纯 `unittest`，**不需要 PySide6**（系统 python 就能跑）：

```bash
python calc/tests/test_zones.py
python -m unittest discover -s calc/tests -p "test_*.py"
```

**这里没有 `__init__.py`**：测试是**一组平铺的文件**，不是包。
每个文件都能单独运行、单独定位失败，和 Java 里 `src/test/java` 下一个类一个测试
文件是一回事。加了 `__init__.py` 之后 `discover` 会把它当包处理，
好处只有"能 `from tests.xxx import`"，而我们从不跨文件 import 测试 ——
没有收益，反而让 IDE 把它显示成模块而不是测试目录。

## 写什么：错过的才写

这里的用例不是覆盖率驱动。每条都对应一次**真实出错**，注释里写着当时的现象。
理由很直接——这套代码的错误表现几乎都是「数字差一点，但不报错」：

- 把「暴击伤害提升」判成增伤 → 数值一样，乘区不同，伤害分布全错
- 「每层」当成频率词 → 整条倍率提升丢失，那个角色莫名变弱
- 全角 `％` 没归一化 → 整条 buff 静默消失
- 固定攻击塞进百分比 → 面板虚高几点，看着完全正常

这些都不会抛异常，所以只能靠**边界值**钉住。

## 和 `analysis/verify.py` 的分工

| | 查什么 | 形态 |
|---|---|---|
| `calc --verify` | 27 项自洽性检查 | 命令行自检，出一张表给人看 |
| `calc/tests/` | 单点行为 | 单元测试，CI/出包用 |

两者有重叠（都覆盖乘区公式），但**不是重复**：
`verify` 是"跑一遍看整体合不合理"，给开发时随手用；
单测是"改一行就能确认有没有弄坏"，粒度更细、失败时定位更准。

`verify` 的 27 项里大部分是"数据层"检查（武器解析数、角色覆盖），
那些不适合写成单测（依赖真实配表），留在 `verify` 里。

## 依赖真实配表

除了 `test_zones`（纯数学），其余都读 `data/combat.db`。
**库不存在时这些测试会失败** —— 这是有意的：算出来的数来自库，
库没了测什么都是假的。

如果只是想验证公式改对没改对，跑 `test_zones.py` 就够了。

## 加测试的时机

| 改动位置 | 对应测试 |
|---|---|
| `core/zones.py` 公式 | `test_zones.py` |
| `sources/buff_parse.py` 判定顺序/正则 | `test_buff_parse.py` |
| `sources/echo.py` 底值/套装/映射 | `test_echo.py` |
| `core/scaling.py`、`analysis/damage.py` | `test_damage.py` |
| `core/panel.py` 的 flat 通路 | `test_echo.py` 的 `test_fixed_atk_not_in_percent` |

改判定顺序或正则时**先跑 `test_buff_parse.py`** —— 那里 20 条全是顺序敏感的，
最容易一改弄坏三条而自己不知道。
