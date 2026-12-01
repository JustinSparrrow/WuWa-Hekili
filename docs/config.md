# 配置

`data/config.json` 在数据目录下（打包后在 exe 同级的 `data/`），首次运行自动生成。**不入版本库** ——
每个人的按键映射、窗口位置、手感参数都不一样。

```jsonc
{
  "settings": {
    "current_device": "xbox",   // "xbox" / "keyboard"
    "theme": "dark",            // "dark" / "light"
    "window_opacity": 0.9,
    "heavy_hold_time": 0.5,     // 长按阈值(秒)
    "strict_tap_check": true    // 期望普攻时，按住太久是否判为打出重击
  },
  "timing": {
    "enabled": true,            // 总开关。false 退化成"按一下就推一格"
    "input_buffer_ms": 250,     // 预输入寿命
    "enable_parallel": true,
    "auto_parallel": [],        // 全局允许并行的组合；默认空，靠剧本写
    "durations_ms": {           // 每类动作的占位时长（手感参数，不是游戏数据）
      "basic": 290, "heavy": 700, "skill": 520, "ult": 1100,
      "echo": 520, "execution": 600, "dodge": 320, "jump": 280, "intro": 500
    },
    "character_durations": {    // 角色级覆盖，只写和全局不一样的
      "Lynae": { "heavy": 780 }
    }
  },
  "controller": { "buttons": {}, "axes": {}, "hat_": {} },
  "assets": { "folder_mapping": {}, "default_filename": {} },
  "keymaps": { "xbox": {}, "keyboard": {} }
}
```

## 时长优先级

**剧本单步 `duration_ms` > `character_durations[角色][类型]` > `durations_ms[类型]`**

三层从窄到宽，窄的优先。所以想让"某一步"特殊就写进剧本，
想让"某个角色"特殊就写进 `character_durations`，其余走全局。

## `durations_ms` 只管同键连打

换键的步子在 v1.3 之后完全不看这张表 —— 游戏会让新动作直接打断旧动作
（见 [routine-syntax.md](routine-syntax.md) 的闸门规则）。

所以基本只需要调 `basic`，它就是"一段普攻占多久"：

- 提示**慢半拍**（角色已经打完，格子还没跳）→ 调小
- 提示**抢在角色前面**（格子跳了但你还没来得及按下一步）→ 调大

只有声明了 `"uncancellable": true` 的动作才会让别的键也等。

## 怎么把时长调到准

1. 把 `timing.enabled` 改成 `false`，正常打两三局。
2. 关掉悬浮窗时，日志里会打一行 `[Timing] 本局观测到的动作节奏(毫秒)`。
3. 把数字填回 `durations_ms`，再把 `enabled` 打开。

关闭时间轴时的间隔就是你的自然节奏，虽然混了反应时间，但比凭空猜准得多。
这条流程目前还得手抄日志 —— 后续演进见 [known-issues.md](known-issues.md)。
