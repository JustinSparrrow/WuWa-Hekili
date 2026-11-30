# 打包

```bash
build.bat                 # 正常打包，出目录 + zip
build.bat --no-zip        # 只出目录
build.bat --keep-temp     # 保留 build/ 与 .spec 方便排查
```

打包前会自动跑一遍 309 项测试（hekili 89 + calc 208 + storage 12），不过就不出包。
版本号只在 `build.bat` 顶部改一处（`set VERSION=`）。

如果系统里有多个 Python，先 `set PYTHON_EXE=<python.exe 的完整路径>` 再运行。

## 产物布局

```
WuWa_Hekili_v2.3/
├── WuWa_Hekili.exe         主程序
├── config.json             首次运行自动生成
├── configs/routines/       剧本（放 exe 同级）
└── _internal/
    ├── assets/input/       按键提示图
    ├── assets/             其它随包资源
    └── tools/factory/      素材工坊 ROI 配置
```

> **这个布局不能随意改**：`hekili/utils/paths.py::package_root()` 在打包后返回
> **exe 所在目录**，所以 `configs` 必须在 exe 同级；而 `--add-data` 默认落在 `_internal` 下，
> `assets` 正好是 `asset_manager` 期望的位置。脚本最后会自检这几处文件是否齐全。

## `build.bat` 必须存成 GBK

cmd 用 936 代码页解析批处理文件，UTF-8 保存会把中文注释当命令执行 ——
`chcp 65001` 也救不了，因为解析发生在 `chcp` 生效之前。
编辑时用 `io.open(..., encoding='gbk')` 读、写回时 `newline='\r\n'`。

## 压缩不要用系统命令

用 `tools/build/make_zip.py`。`tar` / `Compress-Archive` 遇到被占用的 dll 会
**整体失败却仍然返回 0**，产出的包缺文件而你毫不知情。

## windowed 打包后没有 stdout

`-w` 打包后 `sys.stdout` / `sys.stderr` 是 `None`，任何 `print()` 都会自己抛异常。
新增代码一律走 `hekili.utils.logger.log.*`。
