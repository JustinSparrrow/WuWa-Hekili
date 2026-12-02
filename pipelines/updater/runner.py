"""
鸣潮版本持续更新总控引擎（`pipelines/updater/runner.py`）。

设计目标
--------
鸣潮每版本都会新增角色、武器、声骸与技能图标，且本作依赖多个社区数据源
（nanoka.cc 解包配表、库街区 Wiki 技能文本与头像、WuwaLAB 60fps 帧数表、
以及人工维护的 `scaling.json` / `resources.json`）。不同数据源的更新节奏并不一致：

- **上游已更新**：自动增量拉取并重建 `data/combat.db`（自动保留 `observed_value` 实测值与用户覆盖）；
- **社区源暂未更新 / 不可达**：**保留本地现有数据不覆盖、不中断整个流程**，
  把未更新的数据源与缺失的角色清单汇总输出到控制台与 `data/combat/update_status.json`，
  一目了然告诉维护者“哪些地方目前社区还没更，等社区更新后再跑一次即可补齐”。

严格解耦
--------
各步骤通过独立子进程调用 `pipelines/combat/*` 与 `pipelines/assets/*`（单步超时或失败互不拖垮），
状态审计只依赖 `modules/storage/` 公开接口。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from modules.storage import dao
from modules.storage.connection import (
    avatars_dir,
    connect,
    data_dir,
    echo_icons_dir,
    repo_root,
    skill_icons_dir,
)

STATUS_FILE = data_dir() / "combat" / "update_status.json"


@dataclass
class StepResult:
    key: str
    name: str
    source: str
    status: str                  # ok | skipped | stale | failed
    detail: str
    duration_s: float = 0.0
    missing_items: list[str] = field(default_factory=list)


@dataclass
class UpdateReport:
    mode: str                    # status | check | update
    checked_at: str
    local_version: str
    remote_version: str | None
    steps: list[StepResult] = field(default_factory=list)
    gaps: dict[str, list[str]] = field(default_factory=dict)
    reminders: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "mode": self.mode,
            "checked_at": self.checked_at,
            "local_version": self.local_version,
            "remote_version": self.remote_version,
            "steps": [asdict(s) for s in self.steps],
            "gaps": self.gaps,
            "reminders": self.reminders,
        }


def local_db_version() -> str:
    """读取 `combat.db` 当前最新版本字符串。"""
    try:
        with connect(readonly=True) as conn:
            row = conn.execute(
                "SELECT version FROM dataset ORDER BY id DESC LIMIT 1"
            ).fetchone()
            return str(row["version"]) if row and row["version"] else "unknown"
    except Exception:                            # noqa: BLE001
        return "unknown"


def detect_remote_version() -> str | None:
    """探测 nanoka.cc 当前线上版本号；断网或被限速时安全返回 None。"""
    try:
        from pipelines.combat.netfetch import detect_version
        ver = detect_version()
        return str(ver) if ver else None
    except Exception:                            # noqa: BLE001
        return None


def audit_data_gaps() -> tuple[dict[str, list[str]], list[str]]:
    """
    离线体检当前本地所有数据源的滞后与缺口（不联网、毫秒级）。

    返回 `(gaps, reminders)`：
    - `gaps`: 按数据源分类的缺失角色/条目列表
    - `reminders`: 给维护者看的中文提醒条目（明确指出哪块需要等社区更新或手工补录）
    """
    gaps: dict[str, list[str]] = {}
    reminders: list[str] = []

    with connect(readonly=True) as conn:
        chars = [c for c in dao.list_characters(conn=conn) if c.name_en]
        all_cn = [c.name_cn for c in chars]

        # 1) Wiki 技能原文（延奏 / 固有 / 共鸣回路文本来源）
        wiki_path = data_dir() / "combat" / "wiki_skills.json"
        wiki_keys: set[str] = set()
        if wiki_path.is_file():
            try:
                raw = json.loads(wiki_path.read_text(encoding="utf-8"))
                for wk in raw:
                    norm = wk.replace("·", "").replace("-", "").strip()
                    wiki_keys.add(wk)
                    wiki_keys.add(norm)
            except (OSError, json.JSONDecodeError):
                pass
        miss_wiki = [
            cn for cn in all_cn
            if cn not in wiki_keys
            and cn.replace("·", "") not in wiki_keys
            and not cn.startswith("漂泊者")
        ]
        if miss_wiki:
            gaps["wiki_skills"] = miss_wiki
            reminders.append(
                f"【库街区 Wiki 未更新】{len(miss_wiki)} 个角色缺少延奏/固有/回路原文（暂保留旧数据）："
                + "、".join(miss_wiki[:8]) + (" 等" if len(miss_wiki) > 8 else "")
            )

        # 2) 社群 60fps 帧数表（WuwaLAB）
        frames = dao.load_community_frames()
        miss_frames = [cn for cn in all_cn if cn not in frames]
        if miss_frames:
            gaps["community_frames"] = miss_frames
            reminders.append(
                f"【社群帧数表 (WuwaLAB) 未收录】{len(miss_frames)}/{len(all_cn)} 个角色暂无 60fps 帧数"
                "（已自动回退到默认占场/实测值，等社区更新后重跑 updater 即可补齐）："
                + "、".join(miss_frames[:10]) + (" 等" if len(miss_frames) > 10 else "")
            )

        # 3) 官方扁平技能图标（data/icons/skills/）
        sk_dir = skill_icons_dir()
        have_skills = {p.name for p in sk_dir.glob("*.png")} if sk_dir.is_dir() else set()
        need_skills = [
            r["icon"].rsplit("/", 1)[-1] + ".png"
            for r in conn.execute(
                "SELECT DISTINCT icon FROM skill WHERE icon IS NOT NULL AND icon != ''"
            )
        ]
        miss_skills = sorted({f for f in need_skills if f not in have_skills})
        if miss_skills:
            gaps["skill_icons"] = miss_skills
            reminders.append(
                f"【技能图标缺失】{len(miss_skills)} 张官方技能图未落盘（执行 `updater --only icons` 可补抓）"
            )

        # 4) 角色头像（data/icons/avatars/）
        av_dir = avatars_dir()
        have_av = {p.stem.lower() for p in av_dir.glob("*.png")} if av_dir.is_dir() else set()
        miss_av = [
            f"{c.name_cn}({c.name_en.split(':')[0].strip()})"
            for c in chars
            if c.name_en.split(":")[0].strip().lower() not in have_av
        ]
        if miss_av:
            gaps["avatars"] = miss_av
            reminders.append(
                f"【角色头像缺失】{len(miss_av)} 个角色缺少头像（库街区 Wiki 更新立绘后重跑可补齐）："
                + "、".join(miss_av[:8])
            )

        # 5) 声骸图标（data/icons/echoes/，按需本地生成）
        ec_dir = echo_icons_dir()
        have_ec = {p.stem for p in ec_dir.glob("*.png")} if ec_dir.is_dir() else set()
        need_ec = [
            (str(r["game_id"]), str(r["name_cn"]))
            for r in conn.execute(
                "SELECT game_id, name_cn FROM echo "
                "WHERE dataset_id = (SELECT MAX(id) FROM dataset) AND game_id IS NOT NULL"
            )
        ]
        miss_ec = [nm for gid, nm in need_ec if gid not in have_ec]
        if miss_ec:
            gaps["echo_icons"] = miss_ec
            reminders.append(
                f"【声骸图标未全量缓存】本地缺 {len(miss_ec)}/{len(need_ec)} 张（`updater --only echo_icons` 可一键补齐）"
            )

        # 6) 非攻击缩放角色（scaling.json）人工核对提醒
        scaling_path = data_dir() / "combat" / "scaling.json"
        scaled_chars: set[str] = set()
        if scaling_path.is_file():
            try:
                sc = json.loads(scaling_path.read_text(encoding="utf-8"))
                scaled_chars = set((sc.get("characters") or {}).keys())
            except (OSError, json.JSONDecodeError):
                pass
        suspect_non_atk = []
        for c in chars:
            if c.name_cn in scaled_chars:
                continue
            rows = conn.execute(
                "SELECT desc FROM skill s JOIN character ch ON ch.id = s.character_id "
                "WHERE ch.name_cn = ? AND s.slot IN ('skill','ult','forte')",
                (c.name_cn,),
            ).fetchall()
            txt = " ".join((r["desc"] or "") for r in rows)
            if ("防御力" in txt and "伤害" in txt and "防御提升" not in txt) or (
                "生命上限" in txt and "造成" in txt and "回复" not in txt
            ):
                suspect_non_atk.append(c.name_cn)
        if suspect_non_atk:
            gaps["scaling_review"] = suspect_non_atk
            reminders.append(
                f"【人工复核建议】以下角色技能描述含生命/防御缩放字样但未登记在 scaling.json："
                + "、".join(suspect_non_atk[:8])
            )

    return gaps, reminders


def _run_module(mod: str, extra_args: list[str] | None = None,
                timeout: int = 300) -> tuple[int, str]:
    """在独立子进程中执行单个管线模块，隔离依赖并防止单步失败拖垮全局。"""
    cmd = [sys.executable, "-m", mod, *(extra_args or [])]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(repo_root()),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip()]
        tail = lines[-1] if lines else ""
        if proc.returncode != 0:
            err = [ln for ln in (proc.stderr or "").splitlines() if ln.strip()]
            tail = (err[-1] if err else tail) or f"exit {proc.returncode}"
        return proc.returncode, tail[:160]
    except subprocess.TimeoutExpired:
        return 124, f"超时（>{timeout}s），已保留本地旧数据"
    except Exception as e:                       # noqa: BLE001
        return 1, str(e)[:160]


# 全部可编排的更新阶段（按依赖顺序）
PIPELINE_STEPS: list[tuple[str, str, str, str, list[str], int]] = [
    # (key, 中文名, 数据源说明, python模块, 额外参数, 超时秒)
    ("combat",     "角色战斗配表",     "nanoka.cc 解包镜像",   "pipelines.combat.combat_fetcher",     [],          240),
    ("weapons",    "武器配表",         "nanoka.cc 解包镜像",   "pipelines.combat.weapon_fetcher",     [],          180),
    ("echoes",     "声骸与套装配表",   "nanoka.cc 解包镜像",   "pipelines.combat.echo_fetcher",       [],          180),
    ("build_db",   "重建 combat.db",   "本地解包 -> SQLite",   "pipelines.combat.build_combat_db",    [],          120),
    ("wiki",       "Wiki 技能与延奏",  "库街区 Wiki 社区",     "pipelines.combat.wiki_outro_fetcher", [],          240),
    ("icons",      "官方技能图标",     "nanoka.cc CDN",        "pipelines.assets.icon_refetch",       ["--retry"], 300),
    ("avatars",    "角色头像",         "库街区 Wiki 社区",     "pipelines.assets.avatar_fetcher",     [],          180),
    ("echo_icons", "声骸图标",         "nanoka.cc CDN",        "pipelines.assets.echo_icon_fetcher",  ["--retry"], 420),
    ("frames",     "社群 60fps 帧数",  "WuwaLAB 社群帧数表",   "pipelines.combat.frame_importer",     [],          180),
]


def run_update(*, mode: str = "update", only: set[str] | None = None,
               skip: set[str] | None = None, force: bool = False) -> UpdateReport:
    """
    执行统一版本检测 / 持续更新流程。

    - `mode='status'`: 纯离线检查各数据源缺口与滞后提醒（秒出）
    - `mode='check'` : 探测上游版本号 + 离线缺口体检（不修改任何文件）
    - `mode='update'`: 按依赖顺序执行全量或指定步骤；社区源失败/滞后时保留本地旧数据并记入提醒
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    local_ver = local_db_version()
    remote_ver = None if mode == "status" else detect_remote_version()

    report = UpdateReport(
        mode=mode,
        checked_at=now,
        local_version=local_ver,
        remote_version=remote_ver,
    )

    if mode in ("status", "check"):
        if mode == "check":
            if remote_ver is None:
                report.reminders.append("【上游探测失败】无法连接 nanoka.cc，当前仅展示本地数据覆盖状态。")
            elif remote_ver != local_ver:
                report.reminders.append(
                    f"【发现新版本】线上配表已更新至 v{remote_ver}（本地 v{local_ver}），"
                    "运行 `python -m pipelines.updater` 可一键更新。"
                )
            else:
                report.reminders.append(f"【配表已是最新】本地与线上均为 v{local_ver}。")
        gaps, gap_reminders = audit_data_gaps()
        report.gaps = gaps
        report.reminders.extend(gap_reminders)
        _save_status(report)
        return report

    # mode == "update"
    only_set = {x.strip().lower() for x in (only or set()) if x.strip()}
    skip_set = {x.strip().lower() for x in (skip or set()) if x.strip()}
    same_ver = (remote_ver is not None and remote_ver == local_ver and not force)

    for key, name, source, mod, args, timeout in PIPELINE_STEPS:
        if only_set and key not in only_set:
            continue
        if key in skip_set:
            report.steps.append(StepResult(key, name, source, "skipped", "用户指定跳过"))
            continue
        # 配表版本未变且未加 --force 时，跳过重抓 _raw 与重灌库，只继续补抓社区滞后项（wiki/帧数/图标）
        if same_ver and not only_set and key in ("combat", "weapons", "echoes", "build_db"):
            report.steps.append(StepResult(
                key, name, source, "skipped",
                f"线上与本地均为 v{local_ver}（加 --force 可强制重抓）",
            ))
            continue

        t0 = time.perf_counter()
        rc, detail = _run_module(mod, args, timeout=timeout)
        dur = round(time.perf_counter() - t0, 1)
        if rc == 0:
            report.steps.append(StepResult(key, name, source, "ok", detail or "完成", dur))
        else:
            # 社区源或网络失败 → 明确标 stale/failed，保留本地旧数据继续后续步骤
            st = "stale" if key in ("wiki", "avatars", "frames") else "failed"
            report.steps.append(StepResult(
                key, name, source, st,
                f"保留本地旧数据（原因：{detail}）", dur,
            ))

    # 更新后重新体检，把依然滞后的社区源精确汇总为提醒
    report.local_version = local_db_version()
    gaps, gap_reminders = audit_data_gaps()
    report.gaps = gaps
    report.reminders.extend(gap_reminders)
    _save_status(report)
    return report


def _save_status(report: UpdateReport) -> None:
    try:
        STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATUS_FILE.write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError:
        pass


def format_report(report: UpdateReport) -> str:
    lines = [
        "=" * 72,
        f"鸣潮数据持续更新报告  [{report.mode}]  {report.checked_at}",
        f"本地版本: v{report.local_version}"
        + (f"  |  线上版本: v{report.remote_version}" if report.remote_version else ""),
        "=" * 72,
    ]
    if report.steps:
        lines.append("\n[执行步骤]")
        icon_map = {"ok": "OK  ", "skipped": "SKIP", "stale": "WARN", "failed": "FAIL"}
        for s in report.steps:
            lines.append(
                f"  [{icon_map.get(s.status, s.status)}] {s.name:<14s} ({s.source}) "
                f"{s.duration_s:>5.1f}s  {s.detail}"
            )
    if report.reminders:
        lines.append("\n[数据源滞后与更新提醒]")
        for r in report.reminders:
            lines.append(f"  - {r}")
    else:
        lines.append("\n[数据源状态] 所有已接入数据源覆盖完整，无滞后项。")
    lines.append(f"\n状态快照已保存：{STATUS_FILE}")
    return "\n".join(lines)
