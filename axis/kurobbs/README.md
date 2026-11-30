# axis/kurobbs — 玩家账号数据（只读）

把**你自己号上**的角色与声骸练度拉下来，喂给轴模拟器回答一个具体问题：
**这套声骸的共鸣效率，够不够让这条轴每轮都把大招开出来。**

它和 `calc/` 的分工：

| | `calc/` | `axis/kurobbs/` |
|---|---|---|
| 输入 | 理论最优配装（裸装 + 最优词条） | **你号上真实穿着的声骸** |
| 回答 | 这套搭配理论上限多少 | 这条轴在你号上能不能打出来 |
| 数据源 | `data/combat.db`（解包） | 库街区账号接口 |

## 认证：只能短信验证码，网页登录没用

**实测过的死路**：网页登录拿到的 `user_token`（123 字符）调
`/aki/roleBox/akiBox/baseData` 返回 `10901 禁止访问`；换 h5 头的同名/相近接口直接 404。
`roleBox` 系列只认 **App 端** token（`source=android`）—— 两套凭据是分开的。

走法（`/user/sdkLogin`，社区文档确认 **验证码 App 端与 Web 端通用**）：

```bash
python -m axis.kurobbs.login --phone 138xxxx --code 123456   # 换 token
python -m axis.kurobbs.login --check                          # 校验
```

不带参数会交互式提示输入手机号和验证码。客户端左栏「账号数据」页就是这两个输入框。

取码由你自己在浏览器里做：打开 `www.kurobbs.com/mc/home/9` → 点右上角圆形头像 →
填手机号 → 「获取验证码」（可能要拖一下滑块）→ 短信里的 6 位数字填进来。
**网页上那个「登录」按钮不用点**，它换来的凭据读不到角色数据。

- 不做验证码识别：那既不可靠也没必要，短信码两端通用
- **登录会顶掉手机 App 的会话**（库街区单账号单会话），这是站点设计
- token 落 `.workbuddy/kuro/token.json`，**已 gitignore**，里面 `kind: app` 标明是 App 凭据；
  删掉即注销

## 接口链路（顺序不能变）

```
/user/role/findRoleList              → roleId / serverId（要 token）
/aki/roleBox/requestToken            → b-at 游戏访问令牌
/aki/roleBox/akiBox/refreshData      → 刷新缓存
/aki/roleBox/akiBox/roleData         → 角色列表（等级/共鸣链/武器类型）
/aki/roleBox/akiBox/getRoleDetail    → 单角色（共鸣链/武器/5 件声骸）
```

三个反直觉的点，都是实测踩出来的：

1. **跳过 `requestToken` 直接查 → `10900 角色查询失败`。** b-at 是前置条件，
   不是可选项。社区那份接口收集里没写这一步。
2. **`b-at` 和 `token` 不能同时带。** 两个都在 → `10000 参数错误`；
   只带 b-at → 200。所以 roleBox 系列的请求都要用 `_post(..., bat=bat)`，
   由 client 负责把 token 摘掉。
3. **`getRoleDetail` 的参数名**：`roleId` 是**账号的游戏角色 id**（119698328），
   `id` 才是角色 id（1502 = 漂泊者）。写成 `characterId` 会得到"查询的角色id不能为空"。

## 数据长什么样

`getRoleDetail` 返回里我们要的四块：

| 字段 | 内容 |
|---|---|
| `role` | level / chainUnlockNum（已解锁共鸣链数）/ breach（突破阶数） |
| `chainList[6]` | 每阶的名字、描述、`unlocked` |
| `weaponData` | `weapon.weaponName`、`resonLevel`（精炼）、`level` |
| `phantomData.equipPhantomList[5]` | cost / level / quality / `mainProps` / `subProps` / `phantomProp.name` / `fetterDetail`（套装名 + 件数） |

注意：**没装声骸的槽位是 `null`，不是空对象** —— 直接 `.get()` 会 AttributeError。

## 登录是一次性的

`token.json` 就是"缓存"，只要不被顶掉就一直有效，**不用每次登录**。
JWT 里没有 `exp`（只有 `created` / `userId`），过期由服务端控；
真正会让它失效的只有两种情况：自己重新登录换了新 token、或在别处登录同一账号。

## 接口现状（2026-11-30 匿名探测）

| 接口 | 匿名返回 | 结论 |
|---|---|---|
| `POST /user/role/list` | `code=220 访问令牌不能为空` | 账号绑定的游戏角色 → `roleId` / `serverId` 的来源 |
| `POST /aki/roleBox/akiBox/baseData` | 需 token | 角色基础数据 |
| `POST /aki/roleBox/akiBox/getRoleDetail` | `code=10000 角色id不能为空` | **存在**；声骸详情应该挂在这里，但参数名要拿真 token 试 |

公开资料（社区整理的 `Kuro-API-Collection`）只收录了 `baseData`，
`getRoleDetail` 的参数与返回结构没有文档 —— 所以 `client.py` 里把参数名
提成了常量 `PARAM_NAME`，第一次调用报错时改一行即可，不用改逻辑。

## 落库（`data/user.db`）

**单独一个库文件，不进版本库。** 里面是账号隐私：UID、你有哪些角色、角色几链、
声骸主副词条。`combat.db` 是可重建的配表快照，两者备份策略完全不同，混在一起迟早出事。

```
account           uid / nickname / role_id / server_id
user_character    character_key / level / chain_level / weapon_key / refine / level
user_echo         character_key / slot / echo_game_id / cost / rarity / level
                  main_stat / main_value / sub_stats_json
```

设计要点：

- `character_key` 用中文名、`echo_game_id` 用游戏内 id（文本），理由和 `observed_value` 一样：
  重建配表时自增 id 会重排，存 id 会指错声骸且不报错
- `raw_json` 存接口原文。**解析错了能从原文重来**，不用再联网（接口有风控）
- **技能等级不存**：只按满级算，存了没人读，反而多一个"是不是满级"的状态要判断
- 共鸣链要存：它改机制（例：莉莉 1/2/6 链各解锁一层加成上限）

## 文件

| 文件 | 作用 |
|---|---|
| `client.py` | 请求封装（请求头 / code 判定 / data 字符串二次解析）+ 三个接口 |
| `login.py` | 短信验证码换 App token（`--phone/--code/--check`） |
| `sync.py` | 拉数据 → 原文落盘 → 解析 → 写 `user.db`；`--dump` 只打印结构 |

界面入口：客户端左栏「账号数据」，按钮走 `QProcess` 调这两个模块
（子进程而不是线程：Playwright 自带事件循环，塞进 Qt 线程容易互相等待）。
打包版没有 python 可调，按钮会置灰 —— 这个功能本来就是开发阶段用的。

## 已知坑（写代码前先读）

1. **副属性两套百分比**：武器是 `is_ratio`(小数) / `is_percent`(万分比)，声骸词条也是同款陷阱，
   混了差 100 倍。解析时先看数值范围再决定乘不乘 100
2. **主词条按 cost 分池**（`echo_main_stat` 22 行），4C 生命 41.8% 和 1C 生命 22.8% 不是一个数
3. **匿名探测探不出参数名**：错误信息在鉴权之前就返回了，只能拿真 token 试
4. 库街区有风控，别并发、别高频；一次同步几十个请求足够，加 200ms 间隔
