# hekili/assets — 纯界面资源

这里只放**画界面要用的图**，不放游戏数据。

```
assets/
├── input/                      按键提示小图（keyboard / xbox / ps）
├── kenney_input-prompts_1.4.1/ 按键图标的原始素材包（**不进发布包**）
└── ui.txt                      上面那个素材包的来源 URL
```

## 角色技能图标在哪

**不在儿，在 `data/icons/characters/`。**

判据是"这东西属不属于游戏数据"：

| | 归属 | 为什么 |
|---|---|---|
| 技能图标 | `data/icons/` | 从游戏里提取的**数据**，和配表同生命周期 |
| 按键图标 | `assets/input/` | **纯界面资源**，换个皮肤就要换 |
| 录屏 | `data/video/` | 素材工厂的输入，切完就没用 |

这么分的实际好处：**删掉整个 `assets/` 不会影响任何计算**。
以前角色图和按键图混在一起，改一张角色图不知道会不会影响打包、
换个按钮图也不知道会不会动到配表。

图标目录的唯一入口是 `storage.connection.icons_dir()`，详见 `data/icons/README.md`。

## 打包怎么处理

| 目录 | 落点 |
|---|---|
| `assets/input/` | `--add-data` → `_internal/assets/input`（`AssetManager.ui_path` 读这） |
| `data/icons/` | 组装阶段 `xcopy` → `exe/data/icons/`（和 `combat.db` 同根） |

**不要改 `_internal/assets` 这个落点** —— `AssetManager._ui_root()` 硬编码期望它。
改路径要同步改打包脚本和加载两端，漏一处就是"开发能跑、打包找不到图"。

## kenney 素材包

17M，是 `input/` 里那些按键图的来源（kenney.nl 的免费素材）。
成品图已经在 `input/` 下，所以这个包**不进发布包**，但留着方便以后补键位。
