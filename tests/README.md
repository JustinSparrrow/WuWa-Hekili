# tests —— 单元测试与集成测试

目录结构与 `modules/` 严格一一镜像，统一通过一条命令运行全量测试：

```bash
python -m unittest discover -s tests -p "test_*.py"
```

## 目录分工

| 目录 | 覆盖范围 |
|---|---|
| `tests/storage/` | 剧本轴数统计、`user.db` 隔离建库、`observed_value` 实测与校正覆盖 |
| `tests/calc/` | 十乘区边界与对拍、面板/固定值、词条解析、伤害归属、声骸 2+5 件套、固有/共鸣链/延奏、拐力、组队留一法、资源余额与 61 角色体检 |
| `tests/axis/` | 编辑器 ⇄ 契约 ⇄ 运行时往返转换、`catalog` 分组/官方 `_raw` 协奏与回能、`buffs` 自动提取、`ledger`、`timeline`、`admin` 与 `serve` HTTP 接口 |
| `tests/hekili/` | `Director` 长短按/闸门/缓冲/并行双轨、黑话解析器往返、配置与素材三级降级解析 |
| `tests/updater/` | 持续更新模块（`pipelines/updater`）离线缺口审计、版本探测与社区滞后保护 |
| `tests/integration/` | 排轴编辑器导出 → 契约转换 → `Director` 实战完整跑通的端到端测试 |

覆盖率统计：`python tools/checks/coverage.py --html`。
