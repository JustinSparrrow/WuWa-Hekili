"""
录像逐帧动作时长标定器（零读内存、零封号风险）：
打开 60fps 游戏录像，逐帧标出「起手帧 / 可切人帧（cast_ms）/ 动画结束帧（anim_ms）」，
按 Enter 直接写入 `data/combat.db` 的 `observed_value`（`source='measured'`），
跨版本重建配表不丢失，排轴沙盘与实战闸门立即生效。

用法：
    python -m pipelines.assets.frame_timer data/video/demo.mp4 --char 琳奈 --slot basic --action 普攻·灵感碰撞·3级伤害
    python -m pipelines.assets.frame_timer data/video/demo.mp4 --char 琳奈   # 交互选择动作

按键说明：
    A / D        后退 / 前进 1 帧
    Z / C        后退 / 前进 5 帧
    Space        播放 / 暂停
    [            标记起手帧 (t0)
    ]            标记可切人 / 可取消帧 (cast_ms)
    \\            标记动画结束帧 (anim_ms)
    Enter        写入 combat.db（observed_value）
    Esc / Q      退出
"""

from __future__ import annotations

import argparse
import sys

from modules.storage import dao


def _choose_action(char_cn: str) -> tuple[str, str]:
    acts = dao.find_actions(char_cn, kind="dmg")
    if not acts:
        raise SystemExit(f"数据库里找不到角色 {char_cn!r} 的动作")
    print(f"\n=== {char_cn} 动作列表 ===")
    for idx, a in enumerate(acts, 1):
        print(f"  {idx:>2}. [{a.slot:<5}] {a.label} ({a.effective or 0:.1f}%)")
    raw = input("输入编号（或输入 slot|动作名）：").strip()
    if "|" in raw:
        sl, lb = raw.split("|", 1)
        return sl.strip(), lb.strip()
    pos = int(raw) - 1
    return acts[pos].slot, acts[pos].label


def run_timer(video_path: str, char_cn: str, slot: str, action: str) -> int:
    import cv2

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        print(f"打不开视频：{video_path}")
        return 1

    fps = cap.get(cv2.CAP_PROP_FPS) or 60.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    cur = 0
    playing = False
    f_start: int | None = None
    f_cast: int | None = None
    f_anim: int | None = None
    key_str = f"{slot}|{action}"

    def _read_at(idx: int):
        idx = max(0, min(idx, max(0, total - 1)))
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
        return idx, (frame if ok else None)

    cur, frame = _read_at(0)
    win = f"Frame Timer | {char_cn} | {key_str} ({fps:.2f}fps)"
    cv2.namedWindow(win, cv2.WINDOW_NORMAL)

    while True:
        if frame is not None:
            view = frame.copy()
            h, w = view.shape[:2]
            if w > 1280:
                scale = 1280 / w
                view = cv2.resize(view, (1280, int(h * scale)))
            cast_ms = round((f_cast - f_start) * 1000.0 / fps) if (f_start is not None and f_cast is not None and f_cast >= f_start) else None
            anim_ms = round((f_anim - f_start) * 1000.0 / fps) if (f_start is not None and f_anim is not None and f_anim >= f_start) else None
            hud1 = f"Frame {cur}/{total} ({cur / fps:.3f}s) | A/D:+-1  Z/C:+-5  Space:Play  [:Start  ]:Cast  \\:Anim  Enter:Save"
            hud2 = f"Start={f_start}  Cast={f_cast} ({cast_ms}ms)  Anim={f_anim} ({anim_ms}ms)"
            cv2.rectangle(view, (0, 0), (view.shape[1], 60), (18, 22, 29), -1)
            cv2.putText(view, hud1, (12, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (230, 232, 236), 1, cv2.LINE_AA)
            cv2.putText(view, hud2, (12, 48), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (140, 200, 232), 2, cv2.LINE_AA)
            cv2.imshow(win, view)

        wait = int(1000 / max(fps, 1)) if playing else 0
        k = cv2.waitKey(wait) & 0xFF
        if playing and k == 255:
            cur, frame = _read_at(cur + 1)
            if cur >= total - 1:
                playing = False
            continue
        if k in (27, ord("q"), ord("Q")):
            break
        if k == ord(" "):
            playing = not playing
        elif k in (ord("a"), ord("A")):
            playing = False
            cur, frame = _read_at(cur - 1)
        elif k in (ord("d"), ord("D")):
            playing = False
            cur, frame = _read_at(cur + 1)
        elif k in (ord("z"), ord("Z")):
            playing = False
            cur, frame = _read_at(cur - 5)
        elif k in (ord("c"), ord("C")):
            playing = False
            cur, frame = _read_at(cur + 5)
        elif k == ord("["):
            f_start = cur
        elif k == ord("]"):
            f_cast = cur
        elif k == ord("\\"):
            f_anim = cur
        elif k in (13, 10):
            if f_start is None or (f_cast is None and f_anim is None):
                print("请先用 [ 标记起手帧，并用 ] 或 \\ 标记结束帧")
                continue
            if f_cast is not None and f_cast >= f_start:
                c_ms = round((f_cast - f_start) * 1000.0 / fps)
                dao.set_observed(char_cn, "skill", key_str, "cast_ms", float(c_ms),
                                 source="measured", note=f"{fps:.1f}fps {f_start}->{f_cast}")
                print(f"[已入库] {char_cn} {key_str} cast_ms = {c_ms} ms")
            if f_anim is not None and f_anim >= f_start:
                a_ms = round((f_anim - f_start) * 1000.0 / fps)
                dao.set_observed(char_cn, "skill", key_str, "anim_ms", float(a_ms),
                                 source="measured", note=f"{fps:.1f}fps {f_start}->{f_anim}")
                print(f"[已入库] {char_cn} {key_str} anim_ms = {a_ms} ms")
            break

    cap.release()
    cv2.destroyAllWindows()
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="60fps 录像逐帧动作时长标定器")
    ap.add_argument("video", help="60fps 游戏录像路径")
    ap.add_argument("--char", required=True, help="角色中文名（如 琳奈）")
    ap.add_argument("--slot", default="", help="技能槽位（basic/skill/ult/forte/intro/echo）")
    ap.add_argument("--action", default="", help="库内动作名（留空则交互选择）")
    args = ap.parse_args(argv)

    slot, action = args.slot.strip(), args.action.strip()
    if not slot or not action:
        slot, action = _choose_action(args.char)
    return run_timer(args.video, args.char, slot, action)


if __name__ == "__main__":
    sys.exit(main())
