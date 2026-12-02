"""
鸣潮版本持续更新模块（`pipelines/updater`）。

对外唯一入口：
    python -m pipelines.updater --check     # 只检测上游版本与滞后清单，不改任何文件
    python -m pipelines.updater             # 一键更新：拉取最新配表/Wiki/图标/帧数并重建库
    python -m pipelines.updater --status    # 离线查看本地各数据源覆盖缺口（无需联网）
"""
