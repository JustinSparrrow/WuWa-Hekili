# data/combat — 角色战斗数据库

由 `tools/factory/combat_fetcher.py` 生成。**不要手改这里的 JSON**，
`--rebuild` 会整个覆盖。要调结构就改抓取器里的 `extract()`，然后重抽。

## 来源

`static.nanoka.cc`（鸣潮解包配表镜像），中文，当前版本 3.8。
每个文件都带 `source` 字段记着版本、语言、原始 URL 和抓取时间，
所以任何时候都能判断"这份数据有多旧"。

## 目录

```
index.json               65 条索引（61 个角色 + 4 条漂泊者皮肤重复）
characters/<中文名>.json  61 个角色，这是主数据
_raw/<数字id>.json        原始 JSON 缓存，可删（删了 --rebuild 就失效）
```

`index.json` 里带 `alias_of` 的是重复条目，指向主角色那份文件。
14xx/15xx/16xx 尾号相邻的两个 id 常常是同一角色的两套外观。

## 单角色字段

```jsonc
{
  "id": "1509",
  "name": "琳奈",
  "code": "LinNai",              // 拼音代号，可能为 null（跟素材目录关联用）
  "rarity": 5,
  "element": {"key": 5, "name": "衍射"},
  "weapon":  {"key": 3, "name": "佩枪"},
  "tags": ["快速协奏", "普攻伤害", "伤害加深"],   // 角色定位
  "base_stats": {"hp": 12237.5, "atk": 375.0, "def": 1197.78},  // 90 级

  "skills": [
    {
      "node": "1",
      "slot": "basic",           // basic/heavy/skill/ult/intro/outro/forte/passive/tune_break
      "type": "常态攻击",         // 原始中文枚举
      "name": "泛彩流光",
      "desc": "短按或长按施放普攻，进行最多3段的连续攻击……",  // 已去富文本标签
      "params": [
        {
          "label": "普攻第二段伤害",
          "kind": "dmg",          // dmg/concert/cd/energy/sta/duration/other
          "values": ["26.35%+...", ...],   // 20 个等级的原值
          "lv10_num": null,       // 纯数值时给 float，多段表达式是 null
          "mult_lv10": {          // 仅 dmg 且可解析时给
            "hits": 3,            // 段数 = 打几下
            "total": 157.17,      // 总倍率
            "parts": [{"v": 52.39, "n": 3}]
          }
        }
      ]
    }
  ],

  "traits": [{"name": "攻击提升", "value": "1.80%"}],   // 突破自带属性
  "chains": [{"level": 1, "name": "…", "desc": "…", "params": ["120%", "100%"]}],
  "source": {"site": "static.nanoka.cc", "version": "3.8", "lang": "zh",
             "url": "…", "fetched_at": "2026-11-28T…"}
}
```

### 几个使用上的注意

**`slot` 不等于动作。** 一个"常态攻击"节点里混着普攻 1-4 段、重击、空中攻击、
闪避反击。要定位具体动作得看 `params[].label`。剧本里的 `basic` 第 3 段
对应的是 label 为「普攻第三段伤害」的那条，不是 `slot == basic` 的第 3 个元素。

**`hits` 是段数，不是等级。** `27.95%*2` 表示这一招打 2 下，每下 27.95%。
剧本里的 `a*3` 走的是这个字段。

**`values` 保留了 20 级。** 只取 `[9]`（Lv10）就够日常用，但共鸣链会加技能等级，
留全量免得以后重抓。

## 已知缺口（数据里压根没有，不是漏抓）

| 缺什么 | 影响 | 怎么补 |
|---|---|---|
| 动作时长（帧） | 无法算轴的绝对长度 | 只能实测，Hekili 录制能补 |
| 多数普攻/技能的协奏能量 | 攒能量节奏算不准 | 游戏里看协奏条实测 |
| 延奏增益数值 | 增益窗口算不了 | 在 `desc` 自然语言里，需解析或手工 |

延奏、变奏、大招的协奏值是有的：全库 **变奏统一 10、解放统一 20**（少数例外）。
换人节奏可以先按这个估。

## 更新

```bash
python tools/factory/combat_fetcher.py            # 全量，已缓存跳过
python tools/factory/combat_fetcher.py --overwrite # 版本更新后重抓
python tools/factory/combat_fetcher.py --rebuild   # 改了抽取逻辑，本地重抽
```

版本号自动从站点页面探测，不用手动改。
