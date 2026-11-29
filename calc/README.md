# calc —— 把配表数字算成「这套配装能打多少」

一条命令算一个角色，或者比两套配装哪个强。

```bash
python -m calc.cli 散华 --dmg --motion 300 --focus 共鸣技能伤害
python -m calc.cli 散华 --compare --echo 凌冽决断之心
python -m calc.cli --audit          # 61 个角色谁的数据坏了
```

## 分层

依赖只能朝下，**不允许反向**：

```
cli  →  render  →  analysis  →  sources  →  core  →  storage
```

**没有门面文件，外壳直接调 `render`。** `shell/pages/calc_page.py` 只做两件事：
`write_character(角色)` 生成单角色页、`write_atlas()` 生成对比页，拿到路径丢给浏览器。

以前有个 `calc/api.py` 包了三个函数，纯粹是转发 —— 已删。判据是**谁会因此改代码**：

- 门面的价值来自"有不归你管的消费者"。Spring 里 `ServiceImpl` 背后可能被十几个
  模块调、还可能有外部系统按接口签名对接，抽接口是为了"契约不变、实现随便换"。
- 这里是自用的：全项目只有 `calc_page.py` 一个调用点，3 行代码。calc 内部要改名，
  改这 3 行比把门面一起改再检查门面有没有漂移更快。
- 顺带一提，那个门面里"函数内 import"也是空转 —— calc 是纯标准库（连 numpy 都不用），
  延迟 import 没省下任何启动时间。

同理 `calc/__init__.py` 不做 re-export：`calc.Panel` 和 `calc.core.panel.Panel`
同时存在，只会让人多花一秒确认它们是不是同一个东西。

| 层 | 干什么 | 不干什么 |
|---|---|---|
| `core/` | 公式、面板、配装模型。纯计算，输入数字输出数字 | 不读文本、不查库里的效果表 |
| `sources/` | 从文本/配表里把效果捞出来，统一成 `Effect` | 不算伤害 |
| `analysis/` | 做判断：哪套强、能打多少、组队收益、数据有没有坏 | 不排版 |
| `render/` | 生成 HTML | 不做任何计算 |

为什么分这么细：`core` 改一版公式，`sources` 和 `render` 一行都不用动；
反过来 `sources` 换一个解析规则，`core` 也不知道。混在一起的话，
改「暴击期望怎么算」要翻遍 5 个文件才敢动手。

`core/build.py → sources/echo.py` 是唯一的跨层引用，用 `TYPE_CHECKING`
挡掉了运行时依赖 —— 配装模型只需要 `EchoPlan` 的**类型**，实际调用的是
`slots` / `set_counts()` 这些方法，鸭子类型足够。

## 三个最容易搞错的地方

**① 伤害不是都乘攻击**

卡提希娅普攻第一段 4.78%，按攻击算是 14.9 点伤害，按生命上限才正常。
缩放属性见 `core/scaling.py`，**wiki 和配表都不提供**，只能人工维护
`data/combat/scaling.json`。配错了差 20~60 倍且不报错。

**② 限定类加成不能无条件算**

「共鸣技能伤害 +22.5%」对普攻无效。`sources/effects.py` 的 `matches()`
负责这件事，没指定打法时限定类一律不算。

**③ 条件性加成不能当常驻**

穗穗「使**该次攻击**暴击率 +80%，冷凝伤害 +240%，每25秒最多触发1次」
按常驻算，裸伤会从 295 虚高到 1393。`conditional=True` 的默认不计入。

## 相关文档

- 公式来源与边界值：`docs/damage-formula.md`、`analysis/verify.py`（27 项自检）
- 改动记录：`docs/changelog/`
- 生成物落 `calc/out/`（已 gitignore），不要放进 `docs/`
