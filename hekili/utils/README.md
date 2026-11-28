# utils —— 路径、日志、配置、素材、角色元数据

这里的东西谁都能用，所以**不能反依赖** `core/` 或 `ui/`。

## 文件

| 文件 | 职责 | 谁在用 |
|---|---|---|
| `paths.py` | **唯一定义** `package_root()` / `repo_root()` | 全项目 |
| `logger.py` | 日志（打包后 stdout 是 None，必须走这里） | 全项目 |
| `config_manager.py` | 用户配置读写 | 设置窗口 |
| `asset_manager.py` | 图标查找（带降级链和缓存） | 悬浮窗 |
| `character_meta.py` | 角色元素/稀有度/中文名 | 悬浮窗、启动菜单 |
| `input_listener.py` | 全局键盘钩子 | director |

## 两个根，别混

```python
package_root()   # hekili/ 或打包后的 exe 目录 → assets/configs/logs 挂这
repo_root()      # 仓库根（含 main.py 那级）   → 只有 tools/tests 用
```

`project_root()` 是 `package_root()` 的历史别名，25 处拼接靠它零改动。

**不要用 `dirname` 数层数**。文件挪一层，所有 `dirname(dirname(...))` 全部静默失效 ——
表现是"配置读不到"，但程序不报错，只是用了默认值。

## 打包后 stdout 是 None

`-w` 不弹控制台，`sys.stdout` 和 `sys.stderr` 都是 `None`。
任何 `print()` 都会抛 `AttributeError`。新增代码一律 `log.info/debug/error`。

`app.py` 开头有段 `open(os.devnull)` 兜底，那是给第三方库的 print 用的，
不要依赖它。

## character_meta 的两个数据源

```
data/combat.db 的 character 表   ← 优先
db_*.json（素材工厂产物）         ← 兜底
```

接库的理由：JSON 和库会各说各话。新角色进库但没重跑素材工厂时，
悬浮窗认不出这个人（退回金色），而 calc 算得好好的 —— 同一个角色
在两个模块里"存在性"不一致，这种 bug 最难查。

**元素/武器英文映射只能在代码里**：库里 `element` / `weapon_type` 表只有中文名，
而 UI 的配色函数要 `havoc` / `glacio`。6 元素 + 5 武器是游戏固定枚举，写死安全。

## asset_manager 的降级链

```
角色目录 → 变体关键字 → 默认关键字 → 跨目录借（重击借普攻）→ _general 通用库 → 兜底第一张
```

`explain_icon_path()` 会返回「命中方式」，`first` 表示"只是目录非空"，
拿到的可能不是这一步的图 —— 审计报告靠这个区分"找到"和"凑数"。
