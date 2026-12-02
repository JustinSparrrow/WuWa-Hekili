# tools —— 开发辅助与打包工具

仅面向开发与发版的独立脚本，**不被主程序或任何 `modules/*` import**。

```text
tools/
├── open_axis_editor.py      启动本地合轴沙盘服务并在浏览器打开
├── preview_axis.py          为指定剧本生成只读时间轴网页（out/axis/）
├── preview_ui.py            不进游戏直接预览悬浮窗样式与动画
├── assets/backdrop.jpg      preview_ui.py 的静态背景图
├── build/                   PyInstaller 打包辅助（被 build.bat 调用）
│   ├── make_version.py      生成 exe 版本元数据
│   ├── make_zip.py          打开发布压缩包
│   ├── pack_context.py      打包上下文快照
│   └── size_report.py       分析打包产物各目录体积
└── checks/                  开发期校验与压测脚本
    ├── axis_ledger.py       命令行版轴伤害账本（核心在 modules/axis/ledger.py）
    ├── check_input_ids.py   核对 app/assets/input/ 按键图命名
    ├── coverage.py          生成全项目测试覆盖率报告
    ├── mem_bench.py         长时间推进内存基准压测
    ├── mem_probe.py         运行态内存探针
    └── playbook_audit.py    攻略转写目录覆盖审计
```

> 数据抓取与版本持续更新脚本已统一迁至 [pipelines/](../pipelines/README.md)，通过 `python -m pipelines.updater` 一键触发。
