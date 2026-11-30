# axis —— 战斗轴模块

**判断"这条轴能不能打出来、能打多少"**，以及为此准备数据。它不负责提示 ——
提示是 `hekili/` 的事。

```
hekili/   照着剧本提示"下一步按哪个键"。它不判断剧本对不对
axis/     判断"这条轴上每一步打得出来吗、打多少伤害"、把数据抓进来
calc/     单人伤害链（增伤/加深/防御/抗性/暴击期望）
storage/  三者共用的唯一 SQL 出口
```

这个边界不是洁癖：`hekili` 要能在没有库的情况下跑（打包版就是），
`axis` 要能在没有窗口的情况下跑（它要能在 CI 里单测）。共用一个 `import` 就绑死了。

## 目录

| 位置 | 干什么 | 什么时候用 |
|---|---|---|
| `factory/netfetch.py` | `static.nanoka.cc` 下载层（curl 子进程 + 并发） | 抓数据时 |
| `factory/combat_fetcher.py` | 角色技能数值 → `_raw` JSON | 版本更新 |
| `factory/weapon_fetcher.py` | 武器数值与特效 | 同上 |
| `factory/echo_fetcher.py` | 声骸本体 / 套装 / 套装效果 / 所属关系 | 同上 |
| `factory/wiki_outro_fetcher.py` | 库街区 wiki 的技能文本（补配表里"有模板没数值"的缺口） | 延奏缺文本时 |
| `factory/build_combat_db.py` | `_raw` → `data/combat.db` | 每次抓完 |
| `factory/gen_review_page.py` | 把库导成能翻的 HTML 检查页（一次性审阅用） | 想肉眼核数据 |
| `kurobbs/` | 玩家账号（登录 / 同步 / 浏览器），写 `data/user.db` | 「账号数据」页 |
| `timeline.py` | 剧本 + 时长表 → 时间轴 HTML（不 import hekili） | `tools/preview_axis.py` |
| `editor.py` | 单页 HTML 排轴编辑器（选配队 → 拖图标 → 导出 JSON） | `tools/open_axis_editor.py` |

入口都在 `tools/`，不在这里 —— 这样 `python -m axis.xxx` 不会变成第二套 CLI。

## 现在能用的三件事

```bash
# 1) 把一条剧本铺成时间轴（每个角色一行，悬停看数值）
python tools/preview_axis.py hekili/configs/routines/爱琳莫轮椅轴.json

# 2) 打开排轴编辑器（选配队 → 从动作树拖到时间轴 → 导出 JSON）
python tools/open_axis_editor.py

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
                         routine JSON  ←  editor / 手写  ←─────┘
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
5. **剧本只记 `type` + `variant`**（图标编号），不表达"具体动作"。后果有两层：
   ① 剧本翻成库里的动作必须靠人写映射表（账本因此有 27 步靠猜）；
   ② "换成倍率更高的动作"在剧本里写不出来 —— 要优化轴，先给步骤加可选的 `action` 字段。

## 还没有的

- **模拟器本体**：把步骤按资源（协奏能量 / CD / 形态）铺开，判断"这一步此刻打得出来吗"。
  它缺的不是时间（轴长已经定调不管），是 `能量收支` 与 `形态前置` 两条规则。
- **`steps → DSL` 序列化**：编辑器导出的 JSON 还是 `{char, action, label}`，
  运行时 `opener_script` 要 `next_char`（槽位号）+ `desc/variant/custom_icon`，中间差一层转换。
- **攻略 → 步骤的编译**：见 `data/combat/playbook/README.md` 与
  `tools/checks/playbook_audit.py`，方向和缺口都在那儿。
