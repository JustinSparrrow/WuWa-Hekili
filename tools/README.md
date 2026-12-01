# tools/ — 开发与运维工装

这里只放**独立运行的开发、检查、预览与打包辅助脚本**，不参与主程序运行。
所有数据抓取、配表建库与素材工坊均已归口到 `pipelines/`（`pipelines/combat/`、`pipelines/assets/`、`pipelines/kurobbs/`）。

```text
tools/
├── open_axis_editor.py      起本地服务并打开排轴编辑器（注入真实手感时长）
├── preview_axis.py          把剧本渲染为只读时间轴网页（out/axis_<名>.html）
├── preview_ui.py            悬浮窗 UI 截图与桌面实时预览（底图在 tools/assets/backdrop.jpg）
├── scaffold.py              角色素材目录脚手架
├── assets/backdrop.jpg      UI 预览背景帧
├── checks/                  检查、账本与性能压测
│   ├── axis_ledger.py       轴伤害账本 CLI（核心逻辑在 modules/axis/ledger.py）
│   ├── playbook_audit.py    攻略档覆盖率与内容体检
│   ├── coverage.py          单元测试覆盖率统计
│   ├── check_input_ids.py   按键图标 id 校验
│   ├── mem_probe.py         外部进程内存采样
│   └── mem_bench.py         内部连招推进内存压测
└── build/                   打包与上下文打包辅助
    ├── make_version.py      生成 PyInstaller VSVersionInfo
    ├── make_zip.py          逐文件容错打包 zip
    ├── size_report.py       发布包体积统计
    └── pack_context.py      打包仓库代码/文档上下文
```

## 常用命令

```bash
# 剧本体检
python -m modules.hekili.core.routine_lint --all

# 轴伤害账本
python tools/checks/axis_ledger.py data/configs/routines/爱琳莫轮椅轴.json

# 覆盖率报告
python tools/checks/coverage.py --html

# 打开排轴编辑器 / 只读时间轴预览
python tools/open_axis_editor.py
python tools/preview_axis.py data/configs/routines/爱琳莫轮椅轴.json

# 悬浮窗 UI 预览
python tools/preview_ui.py --shot
```
