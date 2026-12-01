"""
固有技能：角色点亮后**常驻**的被动，算自身伤害时必须计入。

数据在哪
--------
不在单独的页签里 —— wiki 把它塞在「共鸣回路」tab 的末尾，用一句
`分支强化：固有技能` 起头，后面跟若干「名字 + 描述」：

    分支强化：固有技能

    固有技能：凝冰

    施放变奏技能时，散华的共鸣技能伤害提升20%，持续8秒。

    固有技能: 瀑雪

    施放第5段普攻后，散华共鸣回路冰绽造成的伤害提升20%，持续8秒。

    等级
    Lv 1
    ...

三个格式坑：

1. **标记有两种写法**：「分支强化：固有技能」和「分支强化：固定技能」
   （今汐用的是后者，wiki 编辑时的笔误/别名，不兼容会漏整个角色）
2. **名字前缀的冒号半角全角混用**：`固有技能：凝冰` 和 `固有技能: 瀑雪`
3. **描述结束标记不统一**：有的写「等级」，有的写「技能数据」

为什么不进数据库
----------------
和延奏同一个理由：解包源的 `params` 是空数组，数值只在 wiki 的文本里。
`data/combat/wiki_skills.json` 已经把 7 个页签的全文存下来了，
这里只是从中切片，不需要再联网。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from functools import lru_cache

from modules.calc.sources import buff_parse as bp
from modules.storage.connection import data_dir

SRC = os.path.join(str(data_dir()), "combat", "wiki_skills.json")

# 「分支强化：固有技能」/「分支强化：固定技能」
_MARK = re.compile(r"分支强化\s*[：:]\s*(?:固有技能|固定技能)")

# 一条固有技能：名字（冒号后到行尾）+ 空行 + 描述，到下一个名字或数据表为止
# 同时兼容「固定技能」（丹瑾等角色在 wiki 里写的别名）
_ENTRY = re.compile(
    r"(?:固有技能|固定技能)\s*[：:]\s*([^\n]+?)\s*\n+([\s\S]+?)"
    r"(?=\n+\s*(?:固有技能|固定技能)\s*[：:]|\Z)"
)

# 数据表的起点（描述到此为止）
_DATA_START = re.compile(r"\n\s*(?:等级|技能数据)\s*\n")


@dataclass(frozen=True)
class Passive:
    """一个固有技能。"""
    character: str
    name: str
    text: str
    buffs: tuple[bp.Buff, ...] = ()

    @property
    def gains(self) -> tuple[bp.Buff, ...]:
        return tuple(b for b in self.buffs if b.is_multiplier and b.value is not None)

    def label(self) -> str:
        if not self.gains:
            return "—"
        return " / ".join(f"{b.label()} {b.value:g}%" for b in self.gains)


def extract_entries(loop_text: str | None) -> list[tuple[str, str]]:
    """
    从「共鸣回路」的全文里切出 `[(名字, 描述)]`。

    两种排版都要认，wiki 编辑者没统一过：

        固有技能：凝冰            ← 带前缀（散华、今汐）
        ─────────────
        织梦的芬芳                ← 光秃秃一个名字（莉莉）

    所以先试带前缀的正则，一条都没有再退回「短行 = 名字」的启发式。
    直接上启发式不行：描述里也会出现短句，会被误当成下一个名字。
    """
    if not loop_text:
        return []
    m = _MARK.search(loop_text)
    if not m:
        return []
    body = loop_text[m.end():]
    cut = _DATA_START.search(body)
    if cut:
        body = body[:cut.start()]

    out = []
    for mm in _ENTRY.finditer(body):
        name = mm.group(1).strip()
        desc = mm.group(2).strip()
        if name and desc:
            out.append((name, desc))
    if out:
        return out

    # 退回启发式：按空行切块，单行短块 = 技能名，其后长块 = 描述
    blocks = [b.strip() for b in re.split(r"\n\s*\n", body) if b.strip()]
    cur: list | None = None
    for b in blocks:
        lines = [x for x in b.split("\n") if x.strip()]
        is_name = len(lines) == 1 and len(b) <= 12 and not b.endswith("。")
        if is_name:
            if cur:
                out.append((cur[0], cur[1]))
            cur = [b, ""]
        elif cur is not None:
            cur[1] += ("\n" if cur[1] else "") + b
    if cur:
        out.append((cur[0], cur[1]))
    return [(n, d) for n, d in out if d.strip()]


@lru_cache(maxsize=2)
def load_all(path: str | None = None) -> tuple[Passive, ...]:
    """
    全部角色的固有技能。

    **必须缓存**：一次武器对比会调 `effects.collect` 二十多次，每次重读
    129 条 JSON 是纯浪费（实测 17ms/次 × 22 把 = 374ms，肉眼可见的卡）。
    返回 tuple 而不是 list —— 缓存对象被调用方原地修改会让后面全错。
    """
    p = path or SRC
    if not os.path.exists(p):
        return ()
    with open(p, encoding="utf-8") as f:
        raw = json.load(f)

    out: list[Passive] = []
    seen_chars: set[str] = set()
    for wiki_name, rec in raw.items():
        char_name = _db_name(wiki_name)
        # wiki 中漂泊者分男女两条，映射到同一个角色名；去重防止固有技能双倍叠加
        if char_name in seen_chars:
            continue
        seen_chars.add(char_name)
        loop = (rec.get("tabs") or {}).get("共鸣回路") or ""
        for name, desc in extract_entries(loop):
            out.append(Passive(
                character=char_name,
                name=name,
                text=desc,
                buffs=tuple(bp.text_buffs(desc)),
            ))
    return tuple(out)


def for_character(character: str) -> list[Passive]:
    return [p for p in load_all() if p.character == character]


def _db_name(wiki_name: str) -> str:
    """wiki 漂泊者分男女，库里合并（和 outro 同一套规则）。"""
    m = re.match(r"漂泊者-(男|女)-(.+)", wiki_name)
    return f"漂泊者·{m.group(2)}" if m else wiki_name
