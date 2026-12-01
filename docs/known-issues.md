# 已知问题与演进方向

只保留**当前仍未解决**的问题与演进项，已修复的问题直接从此处清除。

---

## P1 · `calc` 建模局限（数据与机制层面）

1. **叠层与覆盖率尚未接入伤害计算**：`Effect.stacks` 与 `Effect.uptime` 目前仅作展示，伤害公式统一按单层 100% 覆盖结算；`modules/calc/core/resources.py` 的资源余额流尚未将 `affects` 注入 `damage.compute()`。
2. **动态转模机制未建模**：例如布兰特 / 守岸人 / 西格莉卡的共鸣效率转攻击/增伤、奥古斯塔溢出暴击转暴伤、陆·赫斯谐度增幅转加深等，目前跳过以免误判为固定常驻值。
3. **组队收益仅计队友延奏**：尚未计入队友武器/套装/共鸣链提供的全队光环。
4. **缺少游戏内实测面板锚点**：`python -m modules.calc.cli --verify` 仍有一条 `[ -- ]` 待填实测样本。
5. **非攻击缩放粒度**：`data/combat/scaling.json` 目前除莫宁配置了 per-skill `overrides` 外，其余生命/防御缩放角色仍为角色级统一缩放。

## P1 · `axis` 战斗轴演进方向

1. **Python 权威模拟引擎（`simulator.py`）待建设**：目前沙盘双时钟、切人 CD、协奏与大招能量模拟运行在前端 `web/editor.js`，后端 `ledger.py` 与 `resources.py` 各自为政。下一步应合并为统一的 Python 模拟器（通过 `/api/simulate` 供前端调用），补齐：
   - **循环连续性校验**：把 `loop_script` 连续跑 2 轮，验证首尾切人 CD / 协奏 / 能量是否闭合；
   - **技能自身 CD 追踪**：接入 `combat.db` 已有的 `skill_param(kind='cd')`；
   - **形态/状态机前置**：建显式 `data/combat/states.json` 校验前置形态；
   - **真实装备/队友账本**：将 `user.db` 玩家真实面板与动态资源效果接入账本。
2. **默认动作时长仍为占位值**：单招可在编辑器点 ✎ 填真实 `cast_ms` / `anim_ms` 写入 `observed_value`，但未填动作仍回退到类型默认占位表。
3. **老剧本迁移与攻略编译**：旧剧本约 70% 步骤未显式绑定库内 `action`（靠映射表兜底），攻略视频转写稿到结构化轴的半自动编译尚未落地。

## P2 · `hekili` 实战体验增强

- 手感参数（`timing.durations_ms` / `input_buffer_ms`）目前需编辑 `data/config.json`，尚未在设置窗口提供可视化滑块。
- 尚缺「暂停 / 跳过当前步」热键及练习结束后的一键校准结算面板。
- 尚未做高 DPI 缩放适配。
