# axis —— 战斗轴模块

**判断"这条轴能不能打出来、能打多少"**，以及为此准备数据。它不负责提示 ——
提示是 `hekili/` 的事。

```
hekili/   照着剧本提示"下一步按哪个键"。它不判断剧本对不对
axis/     判断"这条轴上每一步打得出来吗、打多少伤害"
calc/     单人伤害链（增伤/加深/防御/抗性/暴击期望）
factory/  把游戏数据抓进来、建成 combat.db（不参与运行时）
kurobbs/  玩家自己的账号数据（写 user.db）
storage/  以上共用的唯一 SQL 出口
```

这个边界不是洁癖：`hekili` 要能在没有库的情况下跑（打包版就是），
`axis` 要能在没有窗口的情况下跑（它要能在 CI 里单测）。共用一个 `import` 就绑死了。

## 目录

| 位置 | 干什么 | 什么时候用 |
|---|---|---|
| `timeline.py` | 剧本 + 时长表 → 时间轴 HTML（不 import hekili） | `tools/preview_axis.py` |
| `editor.py` | 单页排轴编辑器（选配队 → 拖动作 → 设循环起点 → 导出） | 见下 |
| `serve.py` | 编辑器的本地服务：页面「保存到项目」走它写 `configs/routines/` | 主程序点「新建轴」 |
| `convert.py` | 编辑器格式 ⇄ 契约 ⇄ 运行时剧本 | 命令行 / 服务 |

入口都在 `tools/`，不在这里 —— 这样 `python -m modules.axis.xxx` 不会变成第二套 CLI。

**抓取和建库不在这个模块**。`factory/`（配表抓取与建库）和 `kurobbs/`（玩家账号）
v3.47 已经移到仓库顶层 —— 它们和"轴"没有关系，放在 `axis/` 下面纯粹是历史遗留。
`axis/` 现在只剩四件事：**排轴编辑器**（`editor` / `serve`）、
**格式转换**（`convert`）、**时间轴预览**（`timeline`）。

**编辑器是主入口**：`hekili` 页面的「新建轴 / 编辑这条轴」开的都是它
（`shell/axis_editor.py` 起服务 + 开浏览器），不再是黑话对话框。

## 现在能用的三件事

```bash
# 1) 把一条剧本铺成时间轴（每个角色一行，悬停看数值）
python tools/preview_axis.py hekili/configs/routines/爱琳莫轮椅轴.json

# 2) 打开排轴编辑器（起本地服务 + 开浏览器；页面里能直接保存回项目）
python tools/open_axis_editor.py
python tools/open_axis_editor.py --static    # 单文件 HTML，不能保存

# 3) 算这条轴打多少（剧本 → 库里的动作 → 倍率 → calc 的加成链）
python tools/checks/axis_ledger.py hekili/configs/routines/爱琳莫轮椅轴.json
```

三者的输入是同一个 **routine JSON**（`opener_script` / `loop_script` 是步骤列表，
`team_config` 是槽位 → 英文名）。账本里带 `?` 的动作是**靠猜**的，
那是"剧本不表达具体动作"留下的账，见下面的硬规则。

## 数据流

```
static.nanoka.cc  ──┐                     data/combat.db
wiki.kurobbs.com  ──┼─→  data/combat/_raw/  ─→  build_combat_db.py  ─→  22 表 6 视图
B 站攻略视频      ──┘        （唯一原料）                              （可重建的派生物）
                                                              │
       routine JSON  ←  editor（浏览器）  ←────────────────────┘
             │              │
             │        serve.py → 写 configs/routines/ + 入库
             │
       timeline / ledger / 运行时提示
```

**`_raw/` 不是缓存，别删**：库里只存满级（Lv10 / Lv90），等级曲线只有 `_raw` 里那几列。

## 硬规则（违反会静默出错）

1. **不 import `hekili.ui`**。只允许 `hekili.utils` 里不依赖 Qt 的三件：
   `paths` / `logger` / `config_manager`。模拟要能脱离窗口单测。
2. **SQL 只在 `storage/dao.py`**。这里写一句 `SELECT`，改表结构时就会漏改。
3. **时长口径只有一份**：`hekili.core.director.read_durations()`。时间轴的横轴和
   实战的闸门必须是同一张表 —— 各读一份就会出现"预览里能接上、实战接不上"。
4. **抓取一律 curl 子进程**。`urllib` 对 `static.nanoka.cc` 100% 超时（TLS 指纹限速）；
   `-m` 掐断时 http_code 仍是 200，要查 `returncode`（28/143）；限速按连接算，6 并发快 10 倍。
5. **运行时剧本只记 `type` + `variant`**（图标编号），**编辑器产出的轴带 `action`**
   （库内动作名，如 `普攻·爱弥斯第一段伤害`）。两者都合法：`to_runtime` 原样保留
   `action`，`hekili` 不读它、账本读它。**老剧本没有 `action`** ——
   黑话时代存的是"技能伤害"这种名字，90 步里 73 步对不上库里的任何一条，
   账本只能猜（倍率算 0）。要让它准，只能在编辑器里重排。

## 还没有的

- **模拟器本体**：把步骤按资源（协奏能量 / CD / 形态）铺开，判断"这一步此刻打得出来吗"。
  它缺的不是时间（轴长已经定调不管），是 `能量收支` 与 `形态前置` 两条规则。
- **时长没接进编辑器**：页面上的方块宽度还是 JS 里的占位表（`DUR`），
  没走 `durations_ms`。等标定完再统一接。
- **攻略 → 步骤的编译**：见 `data/combat/playbook/README.md` 与
  `tools/checks/playbook_audit.py`，方向和缺口都在那儿。
