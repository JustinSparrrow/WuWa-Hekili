# 打包

```bash
build.bat                 # 正常打包，出目录 + zip
build.bat --no-zip        # 只出目录
build.bat --keep-temp     # 保留 build/ 与 .spec 方便排查
```

打包前会自动跑一遍全量回归测试（`python -m unittest discover -s tests -p "test_*.py"`），不过就不出包。
版本号只在 `build.bat` 顶部改一处（`set VERSION=`）。

如果系统里有多个 Python，先 `set PYTHON_EXE=<python.exe 的完整路径>` 再运行。

## 产物布局

```text
WuWa_Hekili_v<VERSION>/
├── WuWa_Hekili.exe              主程序
├── README.md                    使用说明
├── docs/                        使用说明配图与核心文档（README 相对链接依赖）
│   ├── images/                  主控台 / 悬浮窗 / 沙盘截图
│   └── *.md                     更新日志（CHANGELOG.md）、构建、配置、伤害公式、数据库等
├── data/
│   ├── config.json              首次运行自动生成
│   ├── combat.db                配表数据库
│   ├── configs/routines/        用户剧本
│   └── icons/                   角色头像与技能图标
└── _internal/
    ├── app/assets/input/        按键提示图
    ├── modules/axis/web/        排轴编辑器与校正台前端模板
    └── pipelines/assets/        素材工坊 ROI 配置（factory_config.json）
```

> **这个布局不能随意改**：`data_root()` 打包后返回 exe 同级 `data/`；`app_root()` 与模板文件通过 `--add-data` 落在 `_internal/` 下，脚本末尾会自动校验这些关键目录与文件是否齐全。

## `build.bat` 必须存成 GBK

Windows `cmd` 用 936 代码页解析批处理文件，UTF-8 保存会把中文注释当命令执行。编辑时请保持 GBK（CP936）与 CRLF 换行。

## 压缩与无控制台提示

- 压缩走 `tools/build/make_zip.py`（遇到被杀软短暂占用的 dll 会重试并在缺失 dll/pyd 时返回失败）。
- `-w` 打包后 `sys.stdout` / `sys.stderr` 是 `None`，运行期日志一律走 `modules.hekili.utils.logger.log`。
