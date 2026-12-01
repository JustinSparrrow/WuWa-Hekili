# hekili/tests — 悬浮窗模块的回归测试

```
hekili/tests/
├── test_script_parser.py    42 项  剧本解析 + 剧本体检
├── test_director_press.py   40 项  状态机：手势判定 / 时间轴 / 预输入 / 并行
└── test_managers.py          7 项  资源查找 / 配置管理
```

没有 pytest 依赖，纯 `unittest`：

```bash
# 单个文件（改了哪块跑哪块）
python hekili/tests/test_script_parser.py

# 全跑
python -m unittest discover -s hekili/tests -p "test_*.py"
```

环境：`F:\anaconda\envs\wuwahekili\python.exe`（PySide6 6.10.1）。
涉及 Qt 的测试会自己设 `QT_QPA_PLATFORM=offscreen`，不会弹窗。

`build.bat` 出包前会自动跑这三个，任一失败就中止。

## 各套测什么

### `test_script_parser.py`

| 分组 | 内容 |
|---|---|
| 旧语法兼容 | 12 项，保证现有剧本一个字不用改 |
| 新语法 | 8 项：注释 / 重复 / 并行 / 不可打断 / 自定义时长 |
| 诊断 | 7 项：未知字符带行列、报错不中断、起手角色不误报 |
| 往返 | 3 项：解析 → 还原字符串 → 再解析，字段必须一致 |
| 真实剧本 | 2 项：用仓库里的轴做回归，防止改解析器把轴改坏 |
| 体检 | 10 项：缺字段 / 槽位越界 / 图标不存在 / 时长非法 |

### `test_director_press.py`

手势（轻按/长按）、闸门开合、预输入兑现与过期、连按合并、
并行插入与关闭、回退、跨轴预览、角色级时长覆盖、整份轴自动演奏。

### `test_managers.py`

图标三级降级、缓存命中、配置读写与去重写盘。

## 为什么挪进 hekili/

以前在仓库根的 `tests/`。问题不是"放哪不好看"，是**归属不清**：
那个目录测的全是 hekili 的东西，但名字看着像"全项目测试"，
于是 calc 的验证逻辑没地方放，只能挂在 `calc --verify` 下（跑不了单测）。

现在按模块分：

| 模块 | 测试位置 | 运行环境 |
|---|---|---|
| hekili | `hekili/tests/` | 需要 PySide6 |
| calc | `calc/tests/` | 纯 stdlib，不需要 GUI |
| storage | 暂无独立测试 | 靠上面两个模块的测试间接覆盖 |

## 两个测试专属的开关

**① 路径必须"向上找 main.py"**

这个目录从 `tests/` 挪到 `hekili/tests/` 时，`dirname(dirname(__file__))`
直接指到了 `hekili/` 下面，import 全崩 —— 而报错信息只显示"找不到模块"。

统一写法：

```python
_root = os.path.dirname(os.path.abspath(__file__))
while not os.path.exists(os.path.join(_root, "main.py")):
    _parent = os.path.dirname(_root)
    if _parent == _root:
        break
    _root = _parent
sys.path.insert(0, _root)
```

**② `test_managers` 用 `AssetManager(..., use_db=False)`**

这组测试用临时目录造假的图标（`TestChar/normal_attack/normal.png`），
而 `AssetManager` 现在默认**查数据库**——临时文件不在库里，查不到。

所以强制走扫目录那条路。测的是**查找逻辑**（变体匹配 / 跨目录借 / 通用库兜底），
数据源那一层由 `tools/factory/icon_indexer.py` 的覆盖报告负责。

同理 `weapon_map` 库里没有 `TestChar`，靠 `Character_Occupation.txt` 补
（`load_mapping` 用 `setdefault`：库优先、txt 只补空缺）。

## 加测试的时机

改这几处**必须**补/跑测试：

| 改动位置 | 对应测试 |
|---|---|
| `core/director.py` 判定逻辑 | `test_director_press.py` |
| `core/script_parser.py` 语法 | `test_script_parser.py` |
| `utils/asset_manager.py` 查找顺序 | `test_managers.py`、`test_script_parser.py` 的体检分组 |
| `utils/asset_manager.py` 数据源（库/目录） | `test_managers.py` 的 `use_db` 分支 |
| `modules/hekili/core/routine_lint.py` 检查项 | `test_script_parser.py` 的体检分组 |

`_tmp/` 是测试的临时数据，已在 `.gitignore`（`**/_tmp/`），测试代码本身入库。
