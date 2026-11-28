# core —— 剧本解析与状态推进

不画界面、不读配置。给它一份剧本和一连串按键，它告诉你现在是第几步。

## 文件

| 文件 | 职责 |
|---|---|
| `script_parser.py` | 剧本语法 → `list[Action]`，带行列诊断 |
| `director.py` | 状态机：按键事件 → 推进/等待/跳过 |

## script_parser 的三条约定

**① 有损 `parse()` 和带诊断 `parse_with_diagnostics()` 是两个入口**

`parse()` 遇到未知字符会**跳过并继续**，永远返回能用的列表 —— 编辑器要的是
"尽量解析"，不能因为一个错字就整条丢掉。

需要提示用户哪里写错了，用 `parse_with_diagnostics()`，它带行列号。
**编辑器现在接的是 `parse()`，所以看不到诊断**（已知待办）。

**② `render()` 往返不保证完全一致**

`custom_icon` 解析不出来（要靠编辑器回填），`next_char` 必须是**整数槽位**
（写字符串会让整条动作被丢掉）。所以"解析 → 渲染 → 再解析"不能当作测试手段。

**③ 时长优先级三档**

```
剧本 duration_ms  >  character_durations[角色][类型]  >  durations_ms[类型]
```

第一档手填，后两档是经验值。动作时长没有任何数据源提供（见 `../README.md`）。

## director 的闸门逻辑

**闸门只在"连续同键"时关闭**：

```
_physical_key(basic) == _physical_key(heavy) == 'attack'
_needs_gate = 下一步同物理键 或 uncancellable
```

意思是「普攻 → 普攻」要等松手，但「普攻 → 共鸣技能」按下就推进。
一开始写成"所有动作都等松手"，结果是换键之后要等半秒才亮下一格，
看起来像卡住了。

**缓冲 250ms**（`timing.input_buffer_ms`）：
- 过期不推进 —— 治"键没按下去但状态空转"
- 同 action 合并 —— 治"连按把两段并成一段跑飞"

## 手势优先级

```
显式 hold  >  hold_time  >  类型默认
```

判 `bool` 必须在数字之前 —— `hold: false` 和 `hold: 0` 在 Python 里
`isinstance(x, int)` 都成立，顺序写反会让 `false` 被当成"按住 0 毫秒"。
