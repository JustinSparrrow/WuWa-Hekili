"""
axis 模块核心单测：catalog / editor / admin / timeline / ledger / serve。

覆盖本次规整与修复的全部关键路径：
- `catalog`：动作装配、按键推断、`order=0` 排序、`type_override`、不回退槽位 max 协奏
- `editor` / `admin`：拆离 `web/` 后的模板渲染与脚本注入完整性
- `timeline`：复用 `contracts.from_runtime()`，切人步归属接替者、opener→loop 保留在场角色、支持 `swap`
- `ledger`：`action_type` 不被伤害类型覆盖、`swap`/`dodge` 跳过、`review()` 正常、`ledger_for_editor` 闭环
- `serve`：不依赖 `hekili`、`/api/ledger` 与 `/api/icon` 路径穿越拦截
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

_root = os.path.dirname(os.path.abspath(__file__))
while not os.path.exists(os.path.join(_root, "main.py")):
    _parent = os.path.dirname(_root)
    if _parent == _root:
        break
    _root = _parent
if _root not in sys.path:
    sys.path.insert(0, _root)

from modules.axis import admin, catalog, editor, ledger, serve, timeline  # noqa: E402


def _sample_runtime() -> dict:
    return {
        "name": "测试轴",
        "initial_char_index": 1,
        "team_config": {"1": "Sanhua", "2": "Rover"},
        "opener_script": [
            {"type": "skill", "action": "永恒霜落伤害", "desc": "E"},
            {"type": "swap", "next_char": 2, "desc": "裸切"},
            {"type": "dodge", "desc": "闪避"},
        ],
        "loop_script": [
            {"type": "basic", "desc": "普攻"},
            {"type": "intro", "next_char": 1, "action": "凛冽疾袭伤害", "desc": "变奏切散华"},
        ],
    }


class TestCatalogAndTemplates(unittest.TestCase):
    def test_character_payload_and_order_zero(self):
        data = catalog.character_payload("Sanhua")
        self.assertIsNotNone(data)
        self.assertEqual(data["character"]["cn"], "散华")
        self.assertTrue(data["character"]["cats"])
        # _sort_key 支持 order=0 排在未填 order 之前
        a = {"order": 0, "seg": 99, "label": "置顶"}
        b = {"order": None, "seg": 1, "label": "第一段"}
        self.assertLess(catalog._sort_key(a), catalog._sort_key(b))

    def test_editor_and_admin_render_web_templates(self):
        html = editor.render({"durations": {}, "char_durations": {}, "icons": [], "characters": []}, server=True)
        self.assertIn("const SERVER = true;", html)
        self.assertIn("const P = {", html)
        self.assertIn("btnLedger", html)
        self.assertNotIn("__CSS__", html)
        self.assertNotIn("__DATA__", html)

        admin_html = admin.render()
        self.assertIn("校正台", admin_html)
        self.assertNotIn("__CSS__", admin_html)
        self.assertNotIn("__DATA__", admin_html)

    def test_admin_order_validation(self):
        with self.assertRaises(ValueError):
            admin.save("Sanhua", "action", "basic|普攻第一段伤害", "order", "1-2")

    def test_lynae_subgroups_charge_and_estimates(self):
        """琳奈左栏按形态子分组排序，灵感碰撞归为蓄力重击，普攻带合理估算协奏与回能。"""
        data = catalog.character_payload("Lynae")
        self.assertIsNotNone(data)
        ch = data["character"]
        basic = next(cat for cat in ch["cats"] if cat["slot"] == "basic")
        items = basic["items"]
        # 常态普攻 1~3 段必须连续排在一起，不再与「绮彩巡游」交错
        subs = [it["sub"] for it in items]
        normal_idx = [i for i, s in enumerate(subs) if s == "常态"]
        self.assertEqual(normal_idx, list(range(len(normal_idx))))
        # 普攻·灵感碰撞·1~3级 必须归为 heavy + default_hold，且带官方解包真实协奏与回能（5.92/17.76/29.60）
        insp = [it for it in items if "灵感碰撞" in it["orig"]]
        self.assertEqual(len(insp), 3)
        self.assertAlmostEqual(insp[0]["concert"], 5.92, places=2)
        self.assertAlmostEqual(insp[1]["concert"], 17.76, places=2)
        self.assertAlmostEqual(insp[2]["concert"], 29.60, places=2)
        self.assertAlmostEqual(insp[2]["energy"], 8.22, places=2)
        for it in insp:
            self.assertEqual(it["type"], "heavy")
            self.assertTrue(it["default_hold"])
            self.assertEqual(it["concert_src"], "db")
            self.assertEqual(it["energy_src"], "db")
        # 幻光折跃（跳跃替换技）保留 jump 按键且有官方解包真实协奏/回能（5.40 / 2.25）
        forte = next(cat for cat in ch["cats"] if cat["slot"] == "forte")
        prism = [it for it in forte["items"] if "幻光折跃" in it["orig"]]
        self.assertTrue(prism)
        self.assertAlmostEqual(prism[0]["concert"], 5.40, places=2)
        self.assertAlmostEqual(prism[0]["energy"], 2.25, places=2)
        self.assertTrue(all(it["type"] == "jump" and it["concert_src"] == "db" for it in prism))

    def test_buff_extraction_covers_outro_and_ult(self):
        """自动提取琳奈延奏（14s 切人消失）与大招（30s 全队）Buff。"""
        from modules.axis import buffs as B
        list_b = B.extract_char_buffs("琳奈")
        outro_b = next((b for b in list_b if b["source"] == "outro"), None)
        self.assertIsNotNone(outro_b)
        self.assertEqual(outro_b["duration_ms"], 14000)
        self.assertTrue(outro_b["clear_on_swap"])
        ult_b = next((b for b in list_b if b["trigger"] == "ult"), None)
        self.assertIsNotNone(ult_b)
        self.assertEqual(ult_b["duration_ms"], 30000)
        self.assertEqual(ult_b["scope"], "team")
        self.assertNotIn("队伍", ult_b["summary"])

    def test_user_profiles_sync_safe(self):
        """load_user_profiles 安全读取账号同步面板（含主声骸与图标地址）；无异常。"""
        from modules.storage import dao
        profiles = dao.load_user_profiles()
        self.assertIsInstance(profiles, dict)
        for p in profiles.values():
            self.assertGreaterEqual(p["energy_regen"], 1.0)
            self.assertIn("main_echo", p)
            self.assertIn("main_echo_icon_url", p)

    def test_forte_circuit_extraction_universal(self):
        """全角色共鸣回路提取器能正确覆盖主流角色且无伪规则。"""
        from modules.axis import forte as F
        lynae = {g["name"]: g for g in F.extract_forte_gauges("琳奈")}
        self.assertIn("流光", lynae)
        self.assertIn("本色", lynae)
        self.assertEqual(lynae["本色"]["max"], 3.0)
        aem = {g["name"]: g for g in F.extract_forte_gauges("爱弥斯")}
        self.assertIn("同步率", aem)
        self.assertEqual(aem["同步率"]["max"], 200.0)
        sanhua = {g["name"]: g for g in F.extract_forte_gauges("散华")}
        self.assertIn("透视", sanhua)
        self.assertEqual(sanhua["透视"]["max"], 2.0)

    def test_energy_triggers_mornye_and_weapons(self):
        """固有技能与已装备武器的协奏/回能触发器能正确覆盖莫宁等全角色，且精确还原莫宁 100 协奏。"""
        from modules.axis import triggers as TR
        # 莫宁：固有·蓝图(变奏+20, 广域普攻3+20) + 异响空灵 R5(E+16)
        up = {"chain": 0, "weapon": "异响空灵", "weapon_refine": 5}
        ts = TR.extract_char_energy_triggers("莫宁", up)
        self.assertTrue(any(t["source"] == "passive" and t["trigger_type"] == "intro" and t["amount"] == 20.0 for t in ts))
        self.assertTrue(any(t["source"] == "passive" and t["trigger_type"] == "action" and "广域观测模式第三段" in t["trigger_match"] and t["amount"] == 20.0 for t in ts))
        self.assertTrue(any(t["source"] == "weapon" and t["trigger_type"] == "skill" and t["resource"] == "concerto" and t["amount"] == 16.0 for t in ts))

        # 验证截图同一套莫宁连招（裸切 A1 A2 A3 位势转换 R E 广域A1 A2 A3 反演）
        # 动作本身 72.09 + 固有《蓝图》广域A3(+20) + 异响空灵R5 E(+16) = 108.09 >= 100
        ch = catalog.character_payload("Mornye", inline=False)["character"]
        by_key = {(it["slot"], it["label"]): it for cat in ch["cats"] for it in cat["items"]}
        combo = [
            ("basic", "普攻第一段"), ("basic", "普攻第二段"), ("basic", "普攻第三段"),
            ("forte", "重击·位势转换"),
            ("ult", "技能"), ("skill", "分布式阵列"),
            ("basic", "普攻·广域观测模式第一段"), ("basic", "普攻·广域观测模式第二段"), ("basic", "普攻·广域观测模式第三段"),
            ("forte", "重击·反演"),
        ]
        base_conc = sum(by_key[k]["concert"] for k in combo)
        self.assertAlmostEqual(base_conc, 72.09, places=2)
        self.assertGreaterEqual(base_conc + 20.0 + 16.0, 100.0)

    def test_community_frames_loaded(self):
        """社群 60fps 帧数表已加载（扣除 timeStop 时停帧，避免 25s 轴膨胀成 46s）。"""
        from modules.storage import dao
        frames = dao.load_community_frames()
        self.assertGreaterEqual(len(frames), 40)
        ch = catalog.character_payload("Mornye", inline=False)["character"]
        framed = [it for cat in ch["cats"] for it in cat["items"] if it.get("dur_src") in ("frame", "obs")]
        self.assertGreaterEqual(len(framed), 10)
        ult = next(it for cat in ch["cats"] if cat["slot"] == "ult" for it in cat["items"])
        self.assertLessEqual(ult["cast_ms"], 1000)
        # 莫宁处决/谐度破坏增伤【干涉标记】应自动提取
        self.assertTrue(any(b["trigger"] == "execution" and "40%" in b["summary"] for b in ch["buffs"]))

    def test_fast_boot_payload_is_lightweight(self):
        """服务首屏轻量包只传目录与头像 URL，不含全量动作树，体积远小于离线包。"""
        boot = catalog.build_boot_payload()
        self.assertTrue(boot["lazy"])
        self.assertGreaterEqual(len(boot["characters"]), 60)
        self.assertTrue(all(not c["loaded"] and not c["cats"] for c in boot["characters"]))
        self.assertLess(len(json.dumps(boot, ensure_ascii=False)), 500_000)


class TestTimelineFixes(unittest.TestCase):
    def test_switch_owner_and_loop_preserves_active_char(self):
        built = timeline.build(_sample_runtime())
        by_en = {r["en"]: r["blocks"] for r in built["rows"]}
        # swap 切到 2 号位，必须落在 Rover 泳道，且 loop 第 0 步（无切人）继续属于 Rover
        rover_types = [b["type"] for b in by_en["Rover"]]
        self.assertEqual(rover_types, ["swap", "dodge", "basic"])
        # intro 切回 1 号位，必须落在 Sanhua 泳道
        sanhua_types = [b["type"] for b in by_en["Sanhua"]]
        self.assertEqual(sanhua_types, ["skill", "intro"])

    def test_write_bare_filename_does_not_fail(self):
        orig = os.getcwd()
        with tempfile.TemporaryDirectory() as td:
            try:
                os.chdir(td)
                out = timeline.write(_sample_runtime(), None, "bare.html")
                self.assertTrue(os.path.isfile(out))
            finally:
                os.chdir(orig)


class TestLedgerFixes(unittest.TestCase):
    def test_action_type_preserved_and_swap_dodge_skipped(self):
        raw = _sample_runtime()
        rows = ledger.ledger(raw)
        # swap 和 dodge 不应报 unmapped
        by_type = {r["action_type"]: r for r in rows}
        self.assertEqual(by_type["swap"]["conf"], "skipped")
        self.assertEqual(by_type["dodge"]["conf"], "skipped")
        # opener 末尾切到了 Rover，loop 第一步 basic 必须属于 Rover 而不是重置回散华
        loop_first = [r for r in rows if r["script"] == "loop_script"][0]
        self.assertNotEqual(loop_first["char"], "散华")
        # action_type 永不为 None
        for r in rows:
            self.assertIsNotNone(r["action_type"])
            self.assertEqual(r["type"], r["action_type"])

    def test_review_works_without_type_corruption(self):
        raw = {
            "name": "待复核",
            "initial_char_index": 1,
            "team_config": {"1": "Aemeath"},
            "opener_script": [{"type": "heavy", "variant": "heavy"}],
            "loop_script": [],
        }
        groups = ledger.review(raw)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["type"], "heavy")
        self.assertEqual(groups[0]["slot"], "basic")

    def test_ledger_for_editor_roundtrip(self):
        ed = {
            "editor": 1,
            "name": "单人测试",
            "loop_from": 0,
            "team_config": {"1": "Sanhua"},
            "steps": [
                {"char": "Sanhua", "slot": "basic", "type": "basic",
                 "action": "第一段伤害", "label": "普攻第一段"},
            ],
        }
        res = ledger.ledger_for_editor(ed)
        self.assertGreater(res["summary"]["total_damage"], 0)
        self.assertEqual(res["unmapped"], 0)


class TestServeEndpoints(unittest.TestCase):
    def test_ledger_and_icon_traversal(self):
        srv = serve.EditorServer()
        url = srv.start(0)
        try:
            # 1) POST /api/ledger
            body = json.dumps({
                "editor": 1,
                "name": "HTTP账本",
                "loop_from": 0,
                "team_config": {"1": "Sanhua"},
                "steps": [
                    {"char": "Sanhua", "slot": "basic", "type": "basic",
                     "action": "第一段伤害", "label": "普攻第一段"},
                ],
            }).encode("utf-8")
            req = Request(url + "api/ledger", data=body,
                          headers={"Content-Type": "application/json"}, method="POST")
            with urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertGreater(data["summary"]["total_damage"], 0)

            # 2) GET /api/char 懒加载角色详情（含共鸣回路与主声骸）
            with urlopen(url + "api/char?en=Lynae", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                cdata = json.loads(resp.read().decode("utf-8"))
                ch = cdata["character"]
                self.assertTrue(ch["loaded"])
                self.assertTrue(ch["forte"])
                self.assertTrue(ch["cats"])

            # 3) GET /api/account/status 与 POST /api/account/reload
            with urlopen(url + "api/account/status", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                st = json.loads(resp.read().decode("utf-8"))
                self.assertIn("summary", st)
            req_r = Request(url + "api/account/reload", data=b"{}",
                            headers={"Content-Type": "application/json"}, method="POST")
            with urlopen(req_r, timeout=5) as resp:
                self.assertEqual(resp.status, 200)

            # 4) /api/icon 与 /api/echo_icon 非法路径必须返回 404
            with self.assertRaises(HTTPError) as ctx:
                urlopen(url + "api/icon?p=../combat.db", timeout=5)
            self.assertEqual(ctx.exception.code, 404)
            with self.assertRaises(HTTPError) as ctx2:
                urlopen(url + "api/echo_icon?id=abc", timeout=5)
            self.assertEqual(ctx2.exception.code, 404)
        finally:
            srv.stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
