# hekili —— 实时连招提示模块

游戏实战中提示下一步按键的悬浮窗引擎。**仅监听键鼠/手柄信号，不读内存、不注入游戏进程**；纯代码包，运行期数据全部位于 `data/`，不包含 `pipelines/` 依赖。

## 目录结构

| 路径 | 职责 |
|---|---|
| `api.py` | 外壳查询接口：剧本列表、磁盘→库单向同步、健康度检查与路径解析 |
| `controller.py` | 战斗会话控制器：串联 `Director`、输入监听线程与悬浮窗（素材工坊由外壳 `app/pages/hekili_page.py` 装配） |
| `core/director.py` | 连招状态机：启动/循环双轴、长短按手势判定、同键闸门、预输入缓冲与并行双轨 |
| `core/script_parser.py` | 剧本黑话字符串 ⇄ 动作数组解析与往返渲染 |
| `core/routine_lint.py` | 剧本体检器（加载前自动预检，也支持命令行 `python -m modules.hekili.core.routine_lint --all`） |
| `ui/overlay_window.py` | QPainter 自绘无边框胶囊悬浮窗与并行子轨小窗 |
| `ui/settings_window.py` | 键鼠 / 手柄按键绑定设置窗口 |
| `utils/` | `paths.py`（路径根）、`config_manager.py`（配置读写）、`input_listener.py`（底层监听）、`asset_manager.py`（图标三级降级解析）、`character_meta.py`（角色元素与中文名，只读 `combat.db`）、`logger.py` |

## 数据与规范

- 运行期配置与剧本位于 `data/config.json` 与 `data/configs/routines/`；
- 角色技能图标优先读 `data/icons/skills/`（官方扁平库）与 `data/icons/characters/`（头像与通用库）；
- 剧本语法与判定规则见 [docs/routine-syntax.md](../../docs/routine-syntax.md)；
- 单元测试：`python -m unittest discover -s tests/hekili -p "test_*.py"`。
