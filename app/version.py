"""
应用版本号与在线更新源常量（全项目单一真值）。

打包时 `build.bat` 的 VERSION 应与此处的 `APP_VERSION` 保持一致。
"""

from __future__ import annotations

APP_VERSION = "3.0.1"

GITHUB_OWNER = "JustinSparrrow"
GITHUB_REPO = "WuWa-Hekili"

#: GitHub Releases Atom 订阅（无匿名 60 次/小时速率限制，作为首选版本检查源）
RELEASES_ATOM = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases.atom"
#: GitHub Releases JSON 接口（备用，含精确资产大小与完整 Release Notes）
RELEASES_API = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases?per_page=15"
RELEASES_PAGE = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases"
RELEASE_DOWNLOAD_BASE = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases/download"

#: 热更数据包在 Release 里的资产文件名（与 tools/build/make_datapack.py 对齐）
DATAPACK_ASSET = "WuWa_Hekili_datapack.zip"
DATAPACK_TAG_PREFIX = "data-"
