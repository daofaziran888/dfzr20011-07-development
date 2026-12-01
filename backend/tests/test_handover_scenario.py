"""巡护交接回执场景测试：按题面脚本验证 16-22 桩班次交接全链路。

覆盖：
- 旧班手机发出交班请求（已巡桩/河湾、待巡桩/河湾写清）；
- 河长临时改派下午班，两边手机收到同一河段交班消息；
- 下午班到 18 桩后交付回执，签收手续是继续登记的唯一权限依据；
- 同一手续重发只产生一个回执（幂等）；
- 同一段未走河岸只有实际接班手续上的接班人可登记，旧班越权被拒；
- 界桩签到永久归属实际走到的人，改班后仍可从原河段/原路线回看 17 桩巡护人；
- 晚班另办新手续，派发单现行班次再次切换。
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def fresh_store(tag: str):
    """创建独立测试 Store 单例（与 test_business 同一套隔离手法）。"""
    db_path = tempfile.mktemp(suffix=f"_handover_{tag}.sqlite3")
    db_file = Path(db_path)
    db_file.unlink(missing_ok=True)
    os.environ["WORKBENCH_DB"] = db_path
    import app.store as sm

    sm.store.path = db_file
    sm.store.__init__()
    return sm.store, db_file


from app.services.handover import (  # noqa: E402
    HandoverService,
    SCENARIO_DISPATCH_NO,
    SCENARIO_ROUTE_NO,
    SCENARIO_OLD,
    SCENARIO_PM,
    SCENARIO_NIGHT,
    SCENARIO_DOC_AM,
    SCENARIO_DOC_NIGHT,
)
from app.services import service_for  # noqa: E402

try:  # TestClient 依赖 httpx；精简环境下跳过 HTTP 层用例
    import httpx  # noqa: F401
    from fastapi.testclient import TestClient  # noqa: F401

    HAS_TEST_CLIENT = True
except Exception:  # pragma: no cover
    HAS_TEST_CLIENT = False


class TestHandoverScenarioService(unittest.TestCase):
    """服务层完整脚本：每一条业务不变量都有断言。"""

    @classmethod
    def setUpClass(cls):
        cls.store, cls.db_file = fresh_store("service")
        cls.svc = HandoverService()
        cls.state = cls.svc.bootstrap_scenario()

    @classmethod
    def tearDownClass(cls):
        cls.db_file.unlink(missing_ok=True)

    def test_01_scenario_base_data(self):
        """场景引导：16-22 界桩、在途任务（旧班张巡护）、16/17 既有签到。"""
        state = self.svc.scenario_state()
        self.assertIsNotNone(state["route"])
        self.assertEqual(state["route"]["登记编号"], SCENARIO_ROUTE_NO)
        stations = {s["桩号"]: s for s in state["stations"]}
        self.assertEqual(set(stations), {str(n) for n in range(16, 23)})
        self.assertEqual(state["current_shift"]["当前班次"], SCENARIO_OLD["shift"])
        self.assertEqual(state["current_shift"]["现行接班人"], SCENARIO_OLD["name"])
        walkers17 = stations["17"]["实际巡护人"]
        self.assertEqual(walkers17, [SCENARIO_OLD["name"]])
        # 16、17 的签到在引导时已记在旧班名下
        self.assertEqual(stations["16"]["实际巡护人"], [SCENARIO_OLD["name"]])
        checkins = self.svc.list_checkins({"河段": state["scenario"]["section"]})
        self.assertTrue(any(c["桩号"] == "17" and c["签到人"] == "张巡护" for c in checkins))

    def test_02_old_phone_sends_handover_request(self):
        """旧班手机发出交班请求：清单完整，状态待签收，两手机各收同一消息。"""
        ok, msg, data = self.svc.send_request({
            "手续编号": SCENARIO_DOC_AM,
            "route_no": SCENARIO_ROUTE_NO,
            "dispatch_no": SCENARIO_DISPATCH_NO,
            "交班人": SCENARIO_OLD["name"],
            "交班手机": SCENARIO_OLD["phone"],
            "交班班次": SCENARIO_OLD["shift"],
            "接班人": SCENARIO_PM["name"],
            "接班手机": SCENARIO_PM["phone"],
            "接班班次": SCENARIO_PM["shift"],
            "河长": "王河长",
            "已巡桩号": ["16", "17"],
            "待巡桩号": ["18", "19", "20", "21", "22"],
            "已巡河湾": ["石桥湾"],
            "待巡河湾": ["芦花湾", "螺蛳湾", "月牙湾"],
            "交接说明": "16、17桩已巡；18桩方向及三个河湾待走",
            "time": "2026-12-01 09:10:00",
        })
        self.assertTrue(ok, msg)
        receipt = data["receipt"]
        self.assertEqual(receipt["status"], "待签收")
        self.assertEqual(receipt["已巡桩号"], ["16", "17"])
        self.assertEqual(receipt["待巡河湾"], ["芦花湾", "螺蛳湾", "月牙湾"])
        self.assertEqual(len(data["messages"]), 2)
        # 两边手机先后收到同一河段、同一手续的交班消息
        old_msgs = self.svc.list_messages({"phone": SCENARIO_OLD["phone"]})
        pm_msgs = self.svc.list_messages({"phone": SCENARIO_PM["phone"]})
        self.assertTrue(old_msgs and pm_msgs)
        self.assertTrue(all(m["手续编号"] == SCENARIO_DOC_AM for m in old_msgs + pm_msgs))
        self.assertTrue(all(m["河段"] == "淠河湾段（桩号16-22）" for m in old_msgs + pm_msgs))
        # 送达顺序单调
        seqs = [m["送达顺序"] for m in old_msgs + pm_msgs]
        self.assertEqual(seqs, sorted(seqs))

    def test_03_river_chief_reassigns_to_afternoon(self):
        """河长临时改派：派发单现行班次切到下午班，手续接班人同步。"""
        ok, msg, data = self.svc.reassign({
            "dispatch_no": SCENARIO_DISPATCH_NO,
            "新责任人": SCENARIO_PM["name"],
            "新班次": SCENARIO_PM["shift"],
            "接班手机": SCENARIO_PM["phone"],
            "河长": "王河长",
            "原因": "旧班在河湾方向设备失联，临时改派下午班",
            "time": "2026-12-01 09:20:00",
        })
        self.assertTrue(ok, msg)
        shift = self.svc.current_shift(SCENARIO_DISPATCH_NO)
        self.assertEqual(shift["当前班次"], "下午班")
        self.assertEqual(shift["现行接班人"], "李巡护")
        self.assertTrue(any(h["动作"] == "临时改派" and h["新责任人"] == "李巡护"
                           for h in shift["班次流转"]))
        receipt = self.svc.find_receipt(SCENARIO_DOC_AM)
        self.assertEqual(receipt["接班人"], "李巡护")
        self.assertEqual(receipt["接班班次"], "下午班")
        self.assertTrue(receipt["改派记录"])

    def test_04_two_people_sequentially_checkin_station_18(self):
        """权限与路线变化窗口：两人依次签到18桩，各记各的名下。"""
        ok1, m1, d1 = self.svc.checkin({
            "桩号": "18", "route_no": SCENARIO_ROUTE_NO,
            "签到人": SCENARIO_OLD["name"], "班次": SCENARIO_OLD["shift"],
            "签到手机": SCENARIO_OLD["phone"], "签到类型": "界桩签到（离线补传）",
            "手续编号": SCENARIO_DOC_AM, "time": "2026-12-01 09:35:00",
        })
        self.assertTrue(ok1, m1)
        ok2, m2, d2 = self.svc.checkin({
            "桩号": "18", "route_no": SCENARIO_ROUTE_NO,
            "签到人": SCENARIO_PM["name"], "班次": SCENARIO_PM["shift"],
            "签到手机": SCENARIO_PM["phone"], "签到类型": "到场签到",
            "手续编号": SCENARIO_DOC_AM, "time": "2026-12-01 09:50:00",
        })
        self.assertTrue(ok2, m2)
        rows = self.svc.list_checkins({"桩号": "18"})
        self.assertEqual([c["签到人"] for c in rows], ["张巡护", "李巡护"])
        self.assertNotEqual(d1["checkin"]["id"], d2["checkin"]["id"])

    def test_05_afternoon_delivers_receipt_after_arriving_18(self):
        """下午班已到18桩后交付回执：签收成立，回执编号唯一。"""
        ok, msg, data = self.svc.accept_receipt(SCENARIO_DOC_AM, {
            "签收人": SCENARIO_PM["name"], "phone": SCENARIO_PM["phone"],
            "桩号": "18", "time": "2026-12-01 10:00:00",
        })
        self.assertTrue(ok, msg)
        receipt = data["receipt"]
        self.assertEqual(receipt["status"], "已签收")
        self.assertEqual(receipt["签收人"], "李巡护")
        self.assertTrue(receipt["回执编号"])
        shift = self.svc.current_shift(SCENARIO_DISPATCH_NO)
        self.assertEqual(shift["接班回执编号"], receipt["回执编号"])
        # 已签收手续再次交付（即使换人）也幂等返回同一张回执，不产生新回执
        ok_repeat, _, data_repeat = self.svc.accept_receipt(SCENARIO_DOC_AM, {"签收人": "张巡护"})
        self.assertTrue(ok_repeat)
        self.assertTrue(data_repeat["idempotent"])
        self.assertEqual(data_repeat["receipt_id"], data["receipt"]["id"])

    def test_06_duplicate_procedure_yields_single_receipt(self):
        """设备河湾失联后重发同一张交班手续：只认一个回执。"""
        before = len(self.svc.list_receipts())
        ok, msg, data = self.svc.send_request({
            "手续编号": SCENARIO_DOC_AM,
            "交班人": SCENARIO_OLD["name"], "交班手机": "DEVICE-LUHUAWAN-07",
            "接班人": SCENARIO_PM["name"], "接班班次": "下午班",
            "已巡桩号": ["16", "17"], "待巡桩号": ["18", "19", "20", "21", "22"],
            "待巡河湾": ["芦花湾", "螺蛳湾", "月牙湾"],
        })
        self.assertTrue(ok)
        self.assertTrue(data["idempotent"])
        self.assertEqual(len(self.svc.list_receipts()), before)
        receipt = self.svc.find_receipt(SCENARIO_DOC_AM)
        self.assertEqual(receipt["重复送达次数"], 1)
        self.assertEqual(data["回执编号"], receipt["回执编号"])
        # 再次交付也不产生第二张回执
        ok2, _, data2 = self.svc.accept_receipt(SCENARIO_DOC_AM, {"签收人": "李巡护"})
        self.assertTrue(ok2)
        self.assertTrue(data2["idempotent"])
        self.assertEqual(len([r for r in self.svc.list_receipts() if r["手续编号"] == SCENARIO_DOC_AM]), 1)

    def test_07_only_actual_successor_can_register_next_segment(self):
        """权限闸门：旧班被拒；凭实际签收手续的下午班登记下一段成功。"""
        ok_old, msg_old, data_old = self.svc.register_segment({
            "手续编号": SCENARIO_DOC_AM, "operator": "张巡护",
            "河湾名称": "芦花湾", "time": "2026-12-01 10:10:00",
        })
        self.assertFalse(ok_old)
        self.assertIn("接班", msg_old)
        self.assertEqual(data_old["authorized_successor"], "李巡护")

        # 回执未签收的新手续不能登记（用一张待签收手续验证校验顺序）
        ok_pending, msg_pending, _ = self.svc.register_segment({
            "手续编号": "HJSX-PENDING-X", "operator": "李巡护", "河湾名称": "某湾",
        })
        self.assertFalse(ok_pending)
        self.assertIn("回执", msg_pending)

        ok_pm, msg_pm, data_pm = self.svc.register_segment({
            "手续编号": SCENARIO_DOC_AM, "operator": "李巡护",
            "河湾名称": "芦花湾", "巡护说明": "岸线正常", "time": "2026-12-01 10:20:00",
        })
        self.assertTrue(ok_pm, msg_pm)
        seg = data_pm["segment"]
        self.assertEqual(seg["登记人"], "李巡护")
        self.assertEqual(seg["手续编号"], SCENARIO_DOC_AM)

        # 重复登记同一段返回原记录，不新增
        ok_rep, _, data_rep = self.svc.register_segment({
            "手续编号": SCENARIO_DOC_AM, "operator": "李巡护", "河湾名称": "芦花湾",
        })
        self.assertTrue(ok_rep)
        self.assertTrue(data_rep["idempotent"])
        self.assertEqual(data_rep["segment"]["id"], seg["id"])
        self.assertEqual(len(self.svc.list_segments({"河湾名称": "芦花湾"})), 1)

        # 旧班对已登记段再次尝试仍被权限闸门拦截
        ok_again, msg_again, _ = self.svc.register_segment({
            "手续编号": SCENARIO_DOC_AM, "operator": "张巡护", "河湾名称": "芦花湾",
        })
        self.assertFalse(ok_again)

    def test_08_lookback_station_17_walker_survives_reassignment(self):
        """回到派发查现行班次；从这趟路线回看 17 桩是张巡护巡的。"""
        shift = self.svc.current_shift(SCENARIO_DISPATCH_NO)
        self.assertEqual(shift["当前班次"], "下午班")
        self.assertEqual(shift["现行接班人"], "李巡护")
        look = self.svc.route_lookback(SCENARIO_ROUTE_NO)
        self.assertIsNotNone(look)
        self.assertEqual(look["station_walkers"]["17"], ["张巡护"])
        self.assertEqual(look["station_walkers"]["18"], ["张巡护", "李巡护"])
        # 从原河段直接读出这笔签到（改班后仍可读）
        from_section = self.svc.list_checkins({"河段": "淠河湾段", "桩号": "17"})
        self.assertTrue(any(c["签到人"] == "张巡护" for c in from_section))
        self.assertIn("17号桩由 张巡护", look["message"])

    def test_09_evening_shift_new_procedure_switches_shift_again(self):
        """晚班另办新手续、新回执；派发班次再次切换为晚班；晚班可登记。"""
        ok, msg, data = self.svc.send_request({
            "手续编号": SCENARIO_DOC_NIGHT,
            "route_no": SCENARIO_ROUTE_NO, "dispatch_no": SCENARIO_DISPATCH_NO,
            "交班人": SCENARIO_PM["name"], "交班手机": SCENARIO_PM["phone"],
            "交班班次": "下午班",
            "接班人": SCENARIO_NIGHT["name"], "接班手机": SCENARIO_NIGHT["phone"],
            "接班班次": "晚班", "河长": "王河长",
            "已巡桩号": ["16", "17", "18"], "待巡桩号": ["19", "20", "21", "22"],
            "已巡河湾": ["石桥湾", "芦花湾"], "待巡河湾": ["螺蛳湾", "月牙湾"],
            "time": "2026-12-01 17:30:00",
        })
        self.assertTrue(ok, msg)
        self.assertNotEqual(data["receipt"]["id"], self.svc.find_receipt(SCENARIO_DOC_AM)["id"])
        ok, msg, _ = self.svc.reassign({
            "dispatch_no": SCENARIO_DISPATCH_NO,
            "新责任人": SCENARIO_NIGHT["name"], "新班次": "晚班",
            "接班手机": SCENARIO_NIGHT["phone"], "河长": "王河长",
            "原因": "下午班交班，晚班接续", "time": "2026-12-01 17:40:00",
        })
        self.assertTrue(ok, msg)
        ok, msg, data = self.svc.accept_receipt(SCENARIO_DOC_NIGHT, {
            "签收人": SCENARIO_NIGHT["name"], "桩号": "19", "time": "2026-12-01 18:00:00",
        })
        self.assertTrue(ok, msg)
        self.assertEqual(data["receipt"]["status"], "已签收")
        shift = self.svc.current_shift(SCENARIO_DISPATCH_NO)
        self.assertEqual(shift["当前班次"], "晚班")
        self.assertEqual(shift["现行接班人"], "周巡护")
        ok, msg, data = self.svc.register_segment({
            "手续编号": SCENARIO_DOC_NIGHT, "operator": "周巡护",
            "河湾名称": "螺蛳湾", "time": "2026-12-01 18:20:00",
        })
        self.assertTrue(ok, msg)
        self.assertEqual(data["segment"]["登记人"], "周巡护")
        # 两张手续、两个回执共存且各自唯一
        docs = [r["手续编号"] for r in self.svc.list_receipts()]
        self.assertIn(SCENARIO_DOC_AM, docs)
        self.assertIn(SCENARIO_DOC_NIGHT, docs)

    def test_10_generic_module_registry_and_actions(self):
        """通用资源路由注册了交接模块别名，通用动作链路可用。"""
        for key in ("handover_receipt", "handover", "patrol_handover"):
            self.assertIs(service_for(key) is not None, True)
        svc = service_for("handover_receipt")
        entry, missing = svc.create_entry({
            "手续编号": "GENERIC-DOC-1", "路线名称": "通用工作台路线",
            "交班人": "通用旧班", "接班人": "通用新班", "接班班次": "下午班",
            "待巡桩号": "19,20", "待巡河湾": "通用湾",
        })
        self.assertIsNotNone(entry)
        self.assertEqual(missing, [])
        self.assertEqual(entry["待巡桩号"], ["19", "20"])
        updated, msg = svc.run_action(entry["id"], "发出交班请求")
        self.assertIsNotNone(updated, msg)
        self.assertEqual(updated["status"], "待签收")
        msgs = self.svc.list_messages({"手续编号": "GENERIC-DOC-1"})
        self.assertGreaterEqual(len(msgs), 1)
        updated, msg = svc.run_action(entry["id"], "交付回执", values={"签收人": "通用新班"})
        self.assertIsNotNone(updated, msg)
        self.assertEqual(updated["status"], "已签收")

        # 派发单通用动作「临时改班」带 values
        disp = self.svc.find_dispatch(SCENARIO_DISPATCH_NO)
        dispatch_svc = service_for("dispatch")
        changed, msg = dispatch_svc.run_action(disp["id"], "临时改班", values={
            "指派人员": "赵巡护", "当前班次": "机动班", "河长": "王河长", "原因": "通用动作改派"})
        self.assertIsNotNone(changed, msg)
        self.assertEqual(changed["当前班次"], "机动班")

        # 界桩通用动作「签到」
        marker_svc = service_for("marker")
        marker = next(m for m in self.store.rows("marker") if m.get("桩号") == "20")
        checked, msg = marker_svc.run_action(marker["id"], "签到", values={"签到人": "测试签到员"})
        self.assertIsNotNone(checked, msg)
        rows = self.svc.list_checkins({"桩号": "20", "签到人": "测试签到员"})
        self.assertTrue(rows)


@unittest.skipUnless(HAS_TEST_CLIENT, "需要 httpx 才能使用 FastAPI TestClient")
class TestHandoverHttpApi(unittest.TestCase):
    """HTTP 层端到端：验证路由顺序、请求契约与统一 ActionResult。"""

    @classmethod
    def setUpClass(cls):
        cls.store, cls.db_file = fresh_store("http")
        from fastapi.testclient import TestClient
        from app.main import app

        cls.app = app
        cls.client_cm = TestClient(app)
        cls.client = cls.client_cm.__enter__()
        # lifespan 启动会幂等引导场景；再显式调一次 setup 兜底
        resp = cls.client.post("/api/handover/setup-scenario")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["ok"], body

    @classmethod
    def tearDownClass(cls):
        cls.client_cm.__exit__(None, None, None)
        cls.db_file.unlink(missing_ok=True)

    def test_http_full_script(self):
        c = self.client
        # 旧班手机发请求
        r = c.post("/api/handover/requests", json={
            "doc_id": "HTTP-DOC-1", "route_no": SCENARIO_ROUTE_NO,
            "dispatch_no": SCENARIO_DISPATCH_NO,
            "交班人": SCENARIO_OLD["name"], "交班手机": SCENARIO_OLD["phone"],
            "交班班次": SCENARIO_OLD["shift"],
            "接班人": SCENARIO_PM["name"], "接班手机": SCENARIO_PM["phone"],
            "接班班次": SCENARIO_PM["shift"],
            "已巡桩号": ["16", "17"], "待巡桩号": ["18", "19", "20", "21", "22"],
            "待巡河湾": ["芦花湾", "螺蛳湾"],
        })
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"], r.text)
        rid = r.json()["entry"]["id"]
        self.assertEqual(r.json()["entry"]["手续编号"], "HTTP-DOC-1")

        # 两边手机收件箱（验证专用路由没有被 /api/{module}/{entry_id} 抢匹配）
        for phone in (SCENARIO_OLD["phone"], SCENARIO_PM["phone"]):
            mr = c.get(f"/api/handover/messages", params={"phone": phone})
            self.assertEqual(mr.status_code, 200, mr.text)
            self.assertTrue(any(m["手续编号"] == "HTTP-DOC-1" for m in mr.json()["items"]))
        mr2 = c.get(f"/api/handover/messages/phone/{SCENARIO_PM['phone']}")
        self.assertEqual(mr2.status_code, 200)
        self.assertGreaterEqual(mr2.json()["total"], 1)

        # 改派
        r = c.post("/api/handover/reassign", json={
            "dispatch_no": SCENARIO_DISPATCH_NO, "新责任人": SCENARIO_PM["name"],
            "新班次": SCENARIO_PM["shift"], "河长": "王河长"})
        self.assertTrue(r.json()["ok"], r.text)
        sr = c.get(f"/api/handover/dispatch/{SCENARIO_DISPATCH_NO}/current-shift")
        self.assertEqual(sr.json()["当前班次"], "下午班")

        # 下午班到18桩签到
        r = c.post("/api/handover/checkins", json={
            "桩号": "18", "签到人": SCENARIO_PM["name"], "班次": "下午班",
            "手续编号": "HTTP-DOC-1", "签到类型": "到场签到"})
        self.assertTrue(r.json()["ok"], r.text)

        # 交付回执（用路径里的手续编号）
        r = c.post(f"/api/handover/receipts/HTTP-DOC-1/accept",
                   json={"签收人": SCENARIO_PM["name"], "桩号": "18"})
        self.assertTrue(r.json()["ok"], r.text)
        self.assertEqual(r.json()["entry"]["status"], "已签收")
        self.assertEqual(r.json()["entry"]["签收人"], "李巡护")

        # 重发同一手续 -> 同一回执（entry 即原回执记录）
        r = c.post("/api/handover/send", json={
            "手续编号": "HTTP-DOC-1", "交班人": SCENARIO_OLD["name"],
            "接班人": SCENARIO_PM["name"], "接班班次": "下午班"})
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["entry"]["idempotent"])
        self.assertEqual(body["entry"]["id"], rid)
        # 重发没有产生第二条回执
        self.assertEqual(c.get("/api/handover/receipts").json()["total"], 1)

        # 旧班越权登记失败；下午班成功
        r = c.post("/api/handover/segments/register", json={
            "手续编号": "HTTP-DOC-1", "operator": "张巡护", "河湾名称": "芦花湾"})
        self.assertFalse(r.json()["ok"])
        r = c.post("/api/handover/segments/register", json={
            "手续编号": "HTTP-DOC-1", "operator": "李巡护", "河湾名称": "芦花湾"})
        self.assertTrue(r.json()["ok"], r.text)

        # 回看 17 桩
        lr = c.get(f"/api/handover/route-lookback/{SCENARIO_ROUTE_NO}")
        self.assertEqual(lr.status_code, 200, lr.text)
        self.assertEqual(lr.json()["station_walkers"]["17"], ["张巡护"])

        # 回执详情与清单
        gr = c.get("/api/handover/receipts/HTTP-DOC-1")
        self.assertEqual(gr.json()["receipt"]["手续编号"], "HTTP-DOC-1")
        lst = c.get("/api/handover/receipts")
        self.assertGreaterEqual(lst.json()["total"], 1)

        # 通用模块接口同样可用
        gr2 = c.get("/api/handover_receipt", params={"size": 200})
        self.assertEqual(gr2.status_code, 200)
        self.assertTrue(any(i["手续编号"] == "HTTP-DOC-1" for i in gr2.json()["items"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
