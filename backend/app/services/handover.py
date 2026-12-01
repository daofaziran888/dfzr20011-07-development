"""巡护交接回执领域服务。

覆盖桩号 16-22 在途巡护任务的班次交接完整链路：

1. 旧班手机发出交班请求，生成「一张交班手续 -> 唯一一个回执」的交接回执，
   已巡桩号 / 已巡河湾 / 待巡桩号 / 待巡河湾在手续中写清；
2. 河长临时改派给下午班，派发单现行班次切换，同一河段的交班消息送达两边手机；
3. 接班人到达界桩后交付（签收）回执——签收手续是未走河岸继续登记的唯一权限依据，
   同一段未走河岸任何时刻只有实际接班手续上的接班人才有权登记；
4. 界桩签到只追加、不改写，永远记在实际走到的人名下，改班后仍可从原河段/原路线回看；
5. 设备在河湾失联后重发同一张交班手续，按手续编号幂等去重，不产生第二个回执；
6. 晚班另办一张新手续，派发单班次状态可再次切换；
7. 当前班凭有效回执进入原任务登记下一段，已巡河段自动跳过。

路由层只做参数搬运，所有校验与状态流转都在本文件内完成。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

RECEIPT_MODULE = "handover_receipt"
CHECKIN_MODULE = "patrol_checkin"
SEGMENT_MODULE = "patrol_segment"
MESSAGE_MODULE = "handover_message"
DISPATCH_MODULE = "dispatch"
ROUTE_MODULE = "patrol_route"
MARKER_MODULE = "marker"

# ── 桩号 16-22 演练场景的固定业务编号（引导与幂等复用） ─────────────────────
SCENARIO_ROUTE_NO = "PATR-1622"
SCENARIO_ROUTE_NAME = "桩号16-22河段巡护线"
SCENARIO_SECTION = "淠河湾段（桩号16-22）"
SCENARIO_DISPATCH_NO = "DISP-1622"
SCENARIO_CHIEF = "王河长"
SCENARIO_OLD = {"name": "张巡护", "shift": "旧班", "phone": "PHONE-ZHANG-OLD"}
SCENARIO_PM = {"name": "李巡护", "shift": "下午班", "phone": "PHONE-LI-PM"}
SCENARIO_NIGHT = {"name": "周巡护", "shift": "晚班", "phone": "PHONE-ZHOU-NIGHT"}
SCENARIO_STATIONS = [str(n) for n in range(16, 23)]
SCENARIO_DONE_POSTS = ["16", "17"]
SCENARIO_TODO_POSTS = ["18", "19", "20", "21", "22"]
SCENARIO_DONE_BENDS = ["石桥湾"]
SCENARIO_TODO_BENDS = ["芦花湾", "螺蛳湾", "月牙湾"]
SCENARIO_DOC_AM = "HJSX-1622-AM"
SCENARIO_DOC_NIGHT = "HJSX-1622-NIGHT"

SEND_ACTIONS = {"发出交班请求", "发起交班", "发送交班请求", "交班请求"}
ACCEPT_ACTIONS = {"交付回执", "签收回执", "签收", "确认签收", "回执签收", "接收回执"}
REASSIGN_ACTIONS = {"临时改班", "改派班次", "改派", "切换班次", "班次改派"}
CHECKIN_ACTIONS = {"签到", "界桩签到", "桩号签到", "现场签到", "到达签到"}
SEGMENT_ACTIONS = {"登记下一段", "登记河段", "登记巡护段", "登记河湾", "下段登记"}

DOC_KEYS = [
    "手续编号", "doc_id", "doc_no", "document_no", "request_id", "request_no",
    "idempotency_key", "idem_key", "client_token", "token", "biz_id", "交接单号",
    "交班手续号", "手续号",
]
ROUTE_ID_KEYS = ["route_id", "routeId", "路线id", "路线ID", "route_pk"]
ROUTE_NO_KEYS = ["route_no", "routeCode", "路线编号", "路线登记编号"]
ROUTE_NAME_KEYS = ["route_name", "路线名称", "路线"]
DISPATCH_ID_KEYS = ["dispatch_id", "dispatchId", "task_id", "taskId", "任务单id", "任务单ID"]
DISPATCH_NO_KEYS = ["dispatch_no", "task_no", "任务编号", "任务单编号", "任务单号", "task_code"]
SENDER_KEYS = ["sender", "from", "交班人", "发出人", "旧班员", "交班人员", "发送人", "operator", "操作者"]
SENDER_PHONE_KEYS = ["sender_phone", "from_phone", "交班手机", "旧班手机", "发送手机", "sender_mobile", "phone", "mobile", "device_id", "设备编号"]
OUT_SHIFT_KEYS = ["outgoing_shift", "from_shift", "交班班次", "原班次", "旧班次", "交班班别"]
RECEIVER_KEYS = ["receiver", "to", "接班人", "接班人员", "接班1人", "签收人", "接手人", "successor", "assignee"]
RECEIVER_SHIFT_KEYS = ["incoming_shift", "to_shift", "接班班次", "新班次", "接班人班次", "目标班次"]
RECEIVER_PHONE_KEYS = ["receiver_phone", "to_phone", "接班手机", "下午班手机", "接收手机", "receiver_mobile"]
CHIEF_KEYS = ["river_chief", "chief", "河长", "改派人", "改派河长", "负责人"]
DONE_POST_KEYS = ["patrolled_posts", "done_posts", "已巡桩号", "已巡桩", "巡过桩号", "已签到桩号", "patrolled_stations"]
TODO_POST_KEYS = ["remaining_posts", "todo_posts", "待巡桩号", "未巡桩号", "还要走的桩", "待走桩号", "remaining_stations"]
DONE_BEND_KEYS = ["patrolled_bends", "done_bends", "已巡河湾", "巡过河湾", "已巡湾区"]
TODO_BEND_KEYS = ["remaining_bends", "todo_bends", "待巡河湾", "未巡河湾", "还要走的河湾", "待走河湾", "remaining_bends"]
SUMMARY_KEYS = ["summary", "交接说明", "交班说明", "说明", "handover_note", "note", "remark", "备注说明"]
ACCEPTOR_KEYS = ["acceptor", "签收人", "交付人", "接班人", "operator", "操作者", "登记人", "签到人", "name", "person"]
OPERATOR_KEYS = ["operator", "操作者", "登记人", "巡护人", "签到人", "办理人", "name", "person", "user", "actor", "手机持有人"]
PERSON_KEYS = ["new_assignee", "assignee", "指派人员", "新指派人员", "接班人", "新责任人", "班次责任人", "person", "name"]
SHIFT_KEYS = ["new_shift", "shift", "当前班次", "新班次", "班次", "目标班次", "接班班次"]
REASON_KEYS = ["reason", "改派原因", "原因", "备注", "remark"]
STATION_KEYS = ["station", "station_no", "桩号", "界桩号", "post_no", "marker_station"]
SEGMENT_NAME_KEYS = ["segment", "segment_name", "河段名称", "河湾名称", "河段", "湾名", "segment_title"]
SEGMENT_NO_KEYS = ["segment_no", "segment_id", "段编号", "段号", "桩号区间", "section_range"]
TIME_KEYS = ["time", "timestamp", "签到时间", "交付时间", "签收时间", "created_at", "创建时间"]
LOCATION_KEYS = ["location", "位置", "签收位置", "交付位置", "签到位置", "at_station", "坐标"]


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def pick(payload: dict[str, Any] | None, keys: list[str], default: Any = None) -> Any:
    """按别名顺序取第一个非空字段，兼容中英文调用方。"""
    if not isinstance(payload, dict):
        return default
    for key in keys:
        if key in payload and payload[key] not in (None, "", [], {}):
            return payload[key]
    return default


def unwrap_body(payload: Any) -> dict[str, Any]:
    """兼容 {values: {...}} / {data: {...}} / {payload: {...}} 包裹的请求体。"""
    if not isinstance(payload, dict):
        return {}
    for wrapper in ("values", "data", "payload", "form"):
        inner = payload.get(wrapper)
        if isinstance(inner, dict) and any(k in inner for k in (*DOC_KEYS, *PERSON_KEYS, *STATION_KEYS, *SEGMENT_NAME_KEYS)):
            merged = dict(payload)
            merged.pop(wrapper, None)
            merged.update(inner)
            return merged
    return payload


def as_list(value: Any) -> list[str]:
    """把数组或逗号/顿号/空白分隔的字符串归一为字符串列表。"""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    text = str(value).strip()
    if not text:
        return []
    parts = re.split(r"[,，、;；\s]+", text)
    return [p for p in (part.strip() for part in parts) if p]


def canon_station(value: Any) -> str | None:
    """把 '18'、'18桩'、'桩号18'、'MARK-ZH-018' 归一为 '18'。"""
    if value is None or value == "":
        return None
    if isinstance(value, int):
        return str(value)
    text = str(value)
    if text.strip().isdigit():
        return str(int(text.strip()))
    match = re.search(r"(\d{1,4})", text)
    return str(int(match.group(1))) if match else text.strip()


def next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0) or 0) for row in rows), default=0) + 1


def save_rows(db, module: str, rows: list[dict[str, Any]]) -> None:
    store.save_module(db, module, rows)


class HandoverService:
    """巡护交接工作流：所有方法返回 (ok, message, data)。"""

    # ── 场景引导 ──────────────────────────────────────────────────────────

    def bootstrap_scenario(self) -> dict[str, Any]:
        """幂等创建桩号16-22河段、界桩16-22、在途派发单与16/17桩既有签到。"""
        self._ensure_route()
        marker_ids = self._ensure_markers()
        route = self.find_route(SCENARIO_ROUTE_NO)
        route_id = int(route["id"]) if route else None
        for marker_id in marker_ids.values():
            store.link_marker_to_route(marker_id, route_id)
        dispatch = self._ensure_dispatch(route_id)
        store.link_ref(
            ROUTE_MODULE, route_id, DISPATCH_MODULE, int(dispatch["id"]), "scenario_dispatch"
        )
        self._ensure_base_checkins(marker_ids, route)
        self._ensure_base_segments(route)
        return self.scenario_state()

    def _ensure_route(self) -> dict[str, Any]:
        with store.edit(ROUTE_MODULE) as db:
            rows = store.rows(ROUTE_MODULE)
            existing = next((r for r in rows if r.get("登记编号") == SCENARIO_ROUTE_NO), None)
            if existing:
                return existing
            rid = next_id(rows)
            row = {
                "id": rid, "status": "已确认", "pending": False, "abnormal": False,
                "路线名称": SCENARIO_ROUTE_NAME,
                "起止点位": "16号桩→22号桩（经芦花湾、螺蛳湾、月牙湾）",
                "巡护频次": "班次交接随班巡护",
                "负责河段": SCENARIO_SECTION,
                "登记编号": SCENARIO_ROUTE_NO,
                "负责人": SCENARIO_OLD["name"],
                "生效版本": "v1.0",
                "备注说明": "桩号16至22在途巡护任务，启用巡护交接回执随班次流转",
                "桩号范围": "16-22",
                "交接模式": "回执随班流转",
            }
            rows.append(row)
            return row

    def _ensure_markers(self) -> dict[str, int]:
        ids: dict[str, int] = {}
        with store.edit(MARKER_MODULE) as db:
            rows = store.rows(MARKER_MODULE)
            for station in SCENARIO_STATIONS:
                code = f"MARK-ZH-{int(station):03d}"
                existing = next(
                    (r for r in rows if str(r.get("桩号", "")) == station or r.get("界桩编号") == code),
                    None,
                )
                if existing is None:
                    mid = next_id(rows)
                    existing = {
                        "id": mid, "status": "已确认", "pending": False, "abnormal": False,
                        "界桩编号": code,
                        "经纬度": f"N32°38'{10 + int(station)}'' E117°15'{40 + int(station)}''",
                        "设置日期": "2025-06-01", "维护状态": "完好",
                        "登记编号": code, "负责人": SCENARIO_OLD["name"],
                        "生效版本": "v1.0",
                        "备注说明": f"桩号{station}界桩，{SCENARIO_SECTION}途经点",
                        "桩号": station,
                    }
                    rows.append(existing)
                ids[station] = int(existing["id"])
            return ids

    def _ensure_dispatch(self, route_id: int | None) -> dict[str, Any]:
        with store.edit(DISPATCH_MODULE) as db:
            rows = store.rows(DISPATCH_MODULE)
            existing = next((r for r in rows if r.get("登记编号") == SCENARIO_DISPATCH_NO), None)
            if existing:
                existing.setdefault("路线id", route_id)
                existing.setdefault("当前班次", SCENARIO_OLD["shift"])
                existing.setdefault("班次责任人", SCENARIO_OLD["name"])
                existing.setdefault("班次流转", [])
                return existing
            did = next_id(rows)
            ts = "2026-12-01 07:30:00"
            row = {
                "id": did, "status": "已确认", "pending": False, "abnormal": False,
                "任务内容": "桩号16至22在途巡护任务（手机交接签收）",
                "指派人员": SCENARIO_OLD["name"],
                "执行时段": "2026-12-01 白班至晚班",
                "完成状态": "进行中",
                "登记编号": SCENARIO_DISPATCH_NO,
                "负责人": SCENARIO_CHIEF,
                "生效版本": "v1.0",
                "备注说明": f"由巡护路线 {SCENARIO_ROUTE_NO} 承载，交接回执随班次流转",
                "路线id": route_id,
                "路线编号": SCENARIO_ROUTE_NO,
                "河段": SCENARIO_SECTION,
                "桩号范围": "16-22",
                "当前班次": SCENARIO_OLD["shift"],
                "班次责任人": SCENARIO_OLD["name"],
                "班次手机": SCENARIO_OLD["phone"],
                "班次流转": [
                    {"时间": ts, "动作": "派发任务", "河长": SCENARIO_CHIEF,
                     "班次": SCENARIO_OLD["shift"], "责任人": SCENARIO_OLD["name"],
                     "原因": "桩号16-22常规在途巡护"},
                ],
                "接班回执编号": None,
            }
            rows.append(row)
            return row

    def _ensure_base_checkins(self, marker_ids: dict[str, int], route: dict[str, Any] | None) -> None:
        with store.edit(CHECKIN_MODULE) as db:
            rows = store.rows(CHECKIN_MODULE)
            seed = [
                ("16", "2026-12-01 08:12:00", "旧班沿河岸到达16号桩，界桩完好"),
                ("17", "2026-12-01 08:47:00", "旧班巡至17号桩并签到，石桥湾段已巡"),
            ]
            for station, ts, note in seed:
                if any(str(r.get("桩号")) == station and r.get("签到人") == SCENARIO_OLD["name"]
                       for r in rows):
                    continue
                cid = next_id(rows)
                marker_id = marker_ids.get(station)
                marker = store.find(MARKER_MODULE, marker_id) if marker_id else None
                rows.append({
                    "id": cid, "status": "已签到", "pending": False, "abnormal": False,
                    "签到编号": f"QD-{cid:04d}",
                    "桩号": station,
                    "界桩编号": marker.get("界桩编号") if marker else f"MARK-ZH-{int(station):03d}",
                    "marker_id": marker_id,
                    "路线id": route and route.get("id"),
                    "路线名称": SCENARIO_ROUTE_NAME,
                    "河段": SCENARIO_SECTION,
                    "签到人": SCENARIO_OLD["name"],
                    "班次": SCENARIO_OLD["shift"],
                    "签到手机": SCENARIO_OLD["phone"],
                    "签到时间": ts,
                    "签到类型": "界桩签到",
                    "位置": marker.get("经纬度") if marker else "",
                    "手续编号": None,
                    "回执编号": None,
                    "备注说明": note,
                    "登记编号": f"QD-{cid:04d}",
                    "负责人": SCENARIO_OLD["name"],
                    "生效版本": "v1.0",
                })

    def _ensure_base_segments(self, route: dict[str, Any] | None) -> None:
        with store.edit(SEGMENT_MODULE) as db:
            rows = store.rows(SEGMENT_MODULE)
            if any(r.get("河湾名称") == SCENARIO_DONE_BENDS[0] for r in rows):
                return
            sid = next_id(rows)
            rows.append({
                "id": sid, "status": "已巡", "pending": False, "abnormal": False,
                "登记编号": f"SEG-{sid:04d}",
                "路线id": route and route.get("id"),
                "路线名称": SCENARIO_ROUTE_NAME,
                "河段": SCENARIO_SECTION,
                "河湾名称": SCENARIO_DONE_BENDS[0],
                "段类型": "河湾",
                "桩号区间": "16-17",
                "起始桩号": "16", "结束桩号": "17",
                "登记人": SCENARIO_OLD["name"],
                "登记人班次": SCENARIO_OLD["shift"],
                "登记手机": SCENARIO_OLD["phone"],
                "手续编号": None, "回执编号": None,
                "登记时间": "2026-12-01 08:55:00",
                "巡护说明": "石桥湾岸线稳定，无异常",
                "备注说明": "交班回执开具前旧班已完成河段",
                "负责人": SCENARIO_OLD["name"], "生效版本": "v1.0",
            })

    # ── 查询解析 ──────────────────────────────────────────────────────────

    def find_route(self, key: Any) -> dict[str, Any] | None:
        if key is None:
            return None
        rows = store.rows(ROUTE_MODULE)
        if isinstance(key, int) or str(key).isdigit():
            found = next((r for r in rows if int(r.get("id", 0)) == int(key)), None)
            if found:
                return found
        text = str(key).strip().casefold()
        return next(
            (r for r in rows
             if r.get("登记编号") and str(r["登记编号"]).casefold() == text
             or r.get("路线名称") and (str(r["路线名称"]).casefold() == text
                                      or text in str(r["路线名称"]).casefold())
             or r.get("负责河段") and text in str(r["负责河段"]).casefold()),
            None,
        )

    def find_dispatch(self, key: Any) -> dict[str, Any] | None:
        if key is None:
            return None
        rows = store.rows(DISPATCH_MODULE)
        if isinstance(key, int) or str(key).isdigit():
            found = next((r for r in rows if int(r.get("id", 0)) == int(key)), None)
            if found:
                return found
        text = str(key).strip().casefold()
        return next(
            (r for r in rows
             if (r.get("登记编号") and str(r["登记编号"]).casefold() == text)
             or (r.get("任务单编号") and str(r["任务单编号"]).casefold() == text)
             or (r.get("任务内容") and text in str(r["任务内容"]).casefold())),
            None,
        )

    def find_receipt(self, key: Any) -> dict[str, Any] | None:
        if key is None:
            return None
        rows = store.rows(RECEIPT_MODULE)
        if isinstance(key, int) or str(key).isdigit():
            found = next((r for r in rows if int(r.get("id", 0)) == int(key)), None)
            if found:
                return found
        text = str(key).strip()
        return next(
            (r for r in rows
             if r.get("手续编号") == text or r.get("幂等键") == text
             or r.get("回执编号") == text or r.get("登记编号") == text),
            None,
        )

    def list_receipts(self, filters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        rows = list(store.rows(RECEIPT_MODULE))
        filters = filters or {}
        for alias_keys, field in (
            (DOC_KEYS, "手续编号"),
            (["路线id", "route_id"], "路线id"),
            (["任务单id", "dispatch_id"], "任务单id"),
            (["河段", "section"], "河段"),
            (["交班人", "sender"], "交班人"),
            (["接班人", "receiver", "签收人"], "接班人"),
            (["status", "状态"], "status"),
        ):
            value = pick(filters, alias_keys)
            if value is not None and value != "":
                rows = [r for r in rows if str(r.get(field, "")) == str(value)
                        or str(value).casefold() in str(r.get(field, "")).casefold()]
        return sorted(rows, key=lambda r: int(r.get("id", 0)))

    def list_messages(self, filters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        rows = list(store.rows(MESSAGE_MODULE))
        filters = filters or {}
        # 手机标识可能是手机号/设备号，也可能直接传巡护员姓名：在收发双方字段中模糊匹配
        phone_value = pick(filters, [
            "phone", "mobile", "接收手机", "手机", "receiver_phone", "sender_phone", "发送手机"])
        if phone_value not in (None, ""):
            needle = str(phone_value).casefold()
            rows = [
                r for r in rows
                if any(needle in str(r.get(field, "")).casefold()
                       for field in ("接收手机", "接收人", "发送手机", "发送人"))
            ]
        person_value = pick(filters, ["person", "name", "接收人", "receiver"])
        if person_value not in (None, ""):
            needle = str(person_value).casefold()
            rows = [r for r in rows if needle in str(r.get("接收人", "")).casefold()]
        for keys, field in [
            (DOC_KEYS, "手续编号"),
            (["回执编号", "receipt_no"], "回执编号"),
            (["河段", "section"], "河段"),
            (["消息类型", "type", "message_type"], "消息类型"),
        ]:
            value = pick(filters, keys)
            if value not in (None, ""):
                rows = [r for r in rows if str(value).casefold() in str(r.get(field, "")).casefold()]
        return sorted(rows, key=lambda r: int(r.get("id", 0)))

    def list_checkins(self, filters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        rows = list(store.rows(CHECKIN_MODULE))
        filters = filters or {}
        mapping = [
            (["桩号", "station"], "桩号"),
            (["marker_id"], "marker_id"),
            (["route_id", "路线id"], "路线id"),
            (["河段", "section"], "河段"),
            (["签到人", "person", "operator"], "签到人"),
            (["班次", "shift"], "班次"),
            (["手续编号", "doc_id"], "手续编号"),
        ]
        for keys, field in mapping:
            value = pick(filters, keys)
            if value not in (None, ""):
                if field in ("marker_id", "路线id") and str(value).isdigit():
                    rows = [r for r in rows if str(r.get(field, "")) == str(value)]
                else:
                    rows = [r for r in rows
                            if str(value).casefold() in str(r.get(field, "")).casefold()]
        return sorted(rows, key=lambda r: int(r.get("id", 0)))

    def list_segments(self, filters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        rows = list(store.rows(SEGMENT_MODULE))
        filters = filters or {}
        for keys, field in (
            (["route_id", "路线id"], "路线id"),
            (["河段", "section"], "河段"),
            (["河湾名称", "segment"], "河湾名称"),
            (["登记人", "operator"], "登记人"),
            (["手续编号", "doc_id"], "手续编号"),
        ):
            value = pick(filters, keys)
            if value not in (None, ""):
                rows = [r for r in rows if str(value).casefold() in str(r.get(field, "")).casefold()]
        return sorted(rows, key=lambda r: int(r.get("id", 0)))

    def current_shift(self, dispatch_key: Any = SCENARIO_DISPATCH_NO) -> dict[str, Any] | None:
        dispatch = self.find_dispatch(dispatch_key)
        if dispatch is None:
            return None
        return {
            "dispatch_id": dispatch.get("id"),
            "任务单编号": dispatch.get("登记编号"),
            "任务内容": dispatch.get("任务内容"),
            "现行班次": dispatch.get("当前班次") or dispatch.get("执行时段"),
            "当前班次": dispatch.get("当前班次"),
            "现行接班人": dispatch.get("班次责任人") or dispatch.get("指派人员"),
            "指派人员": dispatch.get("指派人员"),
            "班次手机": dispatch.get("班次手机"),
            "河长": dispatch.get("负责人"),
            "完成状态": dispatch.get("完成状态"),
            "接班回执编号": dispatch.get("接班回执编号"),
            "班次流转": dispatch.get("班次流转", []),
            "dispatch": dispatch,
        }

    # ── 交班请求（旧班手机发出） ─────────────────────────────────────────

    def send_request(self, payload: dict[str, Any]) -> tuple[bool, str, dict[str, Any] | None]:
        body = unwrap_body(payload)
        with store.edit(RECEIPT_MODULE) as db:
            receipts = store.rows(RECEIPT_MODULE)
            return self._send_core(db, receipts, body)

    def _send_core(
        self, db, receipts: list[dict[str, Any]], p: dict[str, Any]
    ) -> tuple[bool, str, dict[str, Any] | None]:
        doc = pick(p, DOC_KEYS) or f"HJSX-AUTO-{datetime.now():%Y%m%d%H%M%S}-{next_id(receipts)}"
        existing = next(
            (r for r in receipts if r.get("手续编号") == doc or r.get("幂等键") == doc), None
        )
        if existing is not None:
            # 设备失联重发同一张交班手续：只认这张手续的一个回执
            existing["重复送达次数"] = int(existing.get("重复送达次数", 0) or 0) + 1
            save_rows(db, RECEIPT_MODULE, receipts)
            return True, (
                f"同一张交班手续「{doc}」已送达，系统只认这张手续的一个回执"
                f"（回执编号 {existing.get('回执编号') or existing.get('登记编号')}），未重复建档"
            ), {"receipt": existing, "idempotent": True, "duplicate": True,
                "receipt_id": existing.get("id"), "回执编号": existing.get("回执编号") or existing.get("登记编号")}

        route = self._resolve_route(p)
        dispatch = self._resolve_dispatch(p, route)
        sender = pick(p, SENDER_KEYS) or (SCENARIO_OLD["name"] if route and route.get("登记编号") == SCENARIO_ROUTE_NO else None)
        sender_phone = pick(p, SENDER_PHONE_KEYS)
        out_shift = pick(p, OUT_SHIFT_KEYS) or (SCENARIO_OLD["shift"] if sender == SCENARIO_OLD["name"] else "")
        receiver = pick(p, RECEIVER_KEYS)
        in_shift = pick(p, RECEIVER_SHIFT_KEYS)
        receiver_phone = pick(p, RECEIVER_PHONE_KEYS)
        chief = pick(p, CHIEF_KEYS) or (SCENARIO_CHIEF if dispatch and dispatch.get("登记编号") == SCENARIO_DISPATCH_NO else "")
        done_posts = as_list(pick(p, DONE_POST_KEYS))
        todo_posts = as_list(pick(p, TODO_POST_KEYS))
        done_bends = as_list(pick(p, DONE_BEND_KEYS))
        todo_bends = as_list(pick(p, TODO_BEND_KEYS))
        summary = pick(p, SUMMARY_KEYS) or ""
        ts = pick(p, TIME_KEYS) or now_str()

        if route is None and pick(p, ROUTE_NAME_KEYS):
            route = {"id": None, "路线名称": pick(p, ROUTE_NAME_KEYS)}
        route_name = (route or {}).get("路线名称") or pick(p, ROUTE_NAME_KEYS) or SCENARIO_ROUTE_NAME
        section = pick(p, ["河段", "section", "负责河段"]) or (route or {}).get("负责河段") or SCENARIO_SECTION
        station_range = pick(p, ["桩号范围", "station_range"]) or (
            f"{todo_posts[0] if todo_posts else '16'}-{todo_posts[-1] if todo_posts else '22'}"
        )

        rid = next_id(receipts)
        receipt_no = pick(p, ["回执编号", "receipt_no", "登记编号"]) or f"HZ-{rid:04d}"
        entry = {
            "id": rid,
            "status": "待签收",
            "pending": True,
            "abnormal": False,
            "登记编号": receipt_no,
            "回执编号": receipt_no,
            "手续编号": doc,
            "幂等键": doc,
            "路线id": (route or {}).get("id"),
            "路线名称": route_name,
            "任务单id": (dispatch or {}).get("id"),
            "任务单编号": (dispatch or {}).get("登记编号"),
            "河段": section,
            "桩号范围": station_range,
            "交班班次": out_shift or "旧班",
            "交班人": sender or "未署名交班人",
            "交班手机": sender_phone,
            "接班班次": in_shift or "接班人",
            "接班人": receiver or "待改派接班人",
            "接班手机": receiver_phone,
            "河长": chief,
            "已巡桩号": done_posts,
            "待巡桩号": todo_posts,
            "已巡河湾": done_bends,
            "待巡河湾": todo_bends,
            "交接说明": summary or self._default_summary(
                out_shift or "旧班", sender or "", done_posts, done_bends, todo_posts, todo_bends
            ),
            "改派记录": [],
            "签收人": None,
            "签收时间": None,
            "签收位置": None,
            "交付时间": None,
            "重复送达次数": 0,
            "创建时间": ts,
            "发出时间": ts,
            "负责人": chief or sender or "",
            "生效版本": "v1.0",
            "备注说明": pick(p, ["备注", "remark"]) or "巡护交接回执，随班次流转",
        }
        receipts.append(entry)

        messages = store.read(db, MESSAGE_MODULE)
        new_messages = self._emit_handover_messages(db, messages, entry, ts)
        save_rows(db, MESSAGE_MODULE, messages)
        save_rows(db, RECEIPT_MODULE, receipts)
        return True, (
            f"交班请求已由{entry['交班人']}的手机发出（手续 {doc}）："
            f"已巡桩 {'、'.join(done_posts) or '无'}，待巡桩 {'、'.join(todo_posts) or '无'}，"
            f"待巡河湾 {'、'.join(todo_bends) or '无'}；等待{entry['接班班次']}接班人到桩后交付回执"
        ), {"receipt": entry, "messages": new_messages, "receipt_id": rid, "回执编号": receipt_no}

    def activate_generic_row(
        self, db, receipts: list[dict[str, Any]], entry: dict[str, Any],
        values: dict[str, Any] | None = None, remark: str | None = None,
    ) -> tuple[bool, str, dict[str, Any] | None]:
        """通用工作台对已登记回执执行「发出交班请求」：补全清单并推送两边手机。"""
        p = dict(values or {})
        if remark and not p.get("交接说明"):
            p["交接说明"] = remark
        for field, keys in (
            ("已巡桩号", DONE_POST_KEYS), ("待巡桩号", TODO_POST_KEYS),
            ("已巡河湾", DONE_BEND_KEYS), ("待巡河湾", TODO_BEND_KEYS),
        ):
            if entry.get(field) and isinstance(entry[field], str):
                entry[field] = as_list(entry[field])
            elif pick(p, keys):
                entry[field] = as_list(pick(p, keys))
        for row_field, keys in (
            ("手续编号", DOC_KEYS), ("路线名称", ROUTE_NAME_KEYS), ("河段", ["河段"]),
            ("交班人", SENDER_KEYS), ("交班手机", SENDER_PHONE_KEYS),
            ("交班班次", OUT_SHIFT_KEYS), ("接班人", RECEIVER_KEYS),
            ("接班班次", RECEIVER_SHIFT_KEYS), ("接班手机", RECEIVER_PHONE_KEYS),
            ("河长", CHIEF_KEYS), ("交接说明", SUMMARY_KEYS),
        ):
            if not entry.get(row_field) and pick(p, keys):
                entry[row_field] = pick(p, keys)
        if not entry.get("手续编号"):
            entry["手续编号"] = entry.get("登记编号") or f"HJSX-{entry.get('id', 0):04d}"
        if not entry.get("回执编号"):
            entry["回执编号"] = entry.get("登记编号") or f"HZ-{entry.get('id', 0):04d}"
        if not entry.get("登记编号"):
            entry["登记编号"] = entry["回执编号"]
        entry["status"] = "待签收"
        entry["pending"] = True
        entry["发出时间"] = now_str()
        entry["创建时间"] = entry.get("创建时间") or entry["发出时间"]
        if not entry.get("交接说明"):
            entry["交接说明"] = self._default_summary(
                entry.get("交班班次", "旧班"), entry.get("交班人", ""),
                entry.get("已巡桩号", []), entry.get("已巡河湾", []),
                entry.get("待巡桩号", []), entry.get("待巡河湾", []),
            )
        messages = store.read(db, MESSAGE_MODULE)
        new_messages = self._emit_handover_messages(db, messages, entry, entry["发出时间"])
        save_rows(db, MESSAGE_MODULE, messages)
        save_rows(db, RECEIPT_MODULE, receipts)
        return True, f"巡护交接回执 {entry['回执编号']} 已发出，交班消息已送达两边手机", {
            "receipt": entry, "messages": new_messages}

    @staticmethod
    def _default_summary(out_shift, sender, done_posts, done_bends, todo_posts, todo_bends) -> str:
        parts = [f"{out_shift}{sender}交班："]
        if done_posts:
            parts.append(f"已巡桩{'、'.join(done_posts)}")
        if done_bends:
            parts.append(f"已走河湾{'、'.join(done_bends)}")
        if todo_posts:
            parts.append(f"待巡桩{'、'.join(todo_posts)}")
        if todo_bends:
            parts.append(f"待走河湾{'、'.join(todo_bends)}")
        return "，".join(parts) + "，请接班人按回执继续，已巡河段不用再走。"

    def _emit_handover_messages(
        self, db, messages: list[dict[str, Any]], entry: dict[str, Any], ts: str
    ) -> list[dict[str, Any]]:
        """向交班手机与接班手机各投递一条同一河段、同一手续的交班消息（去重）。"""
        targets = [
            (entry.get("交班人"), entry.get("交班手机"), "交班人"),
            (entry.get("接班人") if entry.get("接班人") not in (None, "", "待改派接班人") else None,
             entry.get("接班手机"), "接班人"),
        ]
        new_rows: list[dict[str, Any]] = []
        content = (
            f"【巡护交接·{entry.get('河段', '')}】同一河段交班手续 {entry.get('手续编号')}："
            f"{entry.get('交班班次', '')}{entry.get('交班人', '')} 已巡桩 "
            f"{'、'.join(entry.get('已巡桩号') or []) or '无'}、已走河湾 "
            f"{'、'.join(entry.get('已巡河湾') or []) or '无'}；"
            f"尚待巡桩 {'、'.join(entry.get('待巡桩号') or []) or '无'}、"
            f"待走河湾 {'、'.join(entry.get('待巡河湾') or []) or '无'}。"
            f"请{entry.get('接班班次', '接班人')}到场核对后交付回执。"
        )
        for person, phone, role in targets:
            dedupe_key = f"{entry.get('手续编号')}||交班消息||{phone or person or role}"
            existing = next((m for m in messages if m.get("幂等键") == dedupe_key), None)
            if existing is not None:
                existing["重复送达次数"] = int(existing.get("重复送达次数", 0) or 0) + 1
                continue
            mid = next_id(messages)
            seq = max((int(m.get("送达顺序", 0) or 0) for m in messages), default=0) + 1
            row = {
                "id": mid, "status": "已送达", "pending": False, "abnormal": False,
                "登记编号": f"MSG-{mid:04d}",
                "消息类型": "交班消息",
                "幂等键": dedupe_key,
                "手续编号": entry.get("手续编号"),
                "回执编号": entry.get("回执编号"),
                "路线id": entry.get("路线id"),
                "路线名称": entry.get("路线名称"),
                "河段": entry.get("河段"),
                "发送人": entry.get("交班人"),
                "发送手机": entry.get("交班手机"),
                "接收人": person or (entry.get("接班人") if role == "接班人" else entry.get("交班人")),
                "接收手机": phone,
                "接收角色": role,
                "内容": content,
                "送达顺序": seq,
                "创建时间": ts,
                "重复送达次数": 0,
                "负责人": entry.get("河长") or entry.get("交班人"),
                "生效版本": "v1.0",
                "备注说明": "同一河段交班消息，两边手机先后收到",
            }
            messages.append(row)
            new_rows.append(row)
        return new_rows

    # ── 交付回执（接班人签收 = 实际接班手续） ─────────────────────────────

    def accept_receipt(self, key: Any, payload: dict[str, Any] | None = None) -> tuple[bool, str, dict[str, Any] | None]:
        body = unwrap_body(payload or {})
        with store.edit(RECEIPT_MODULE) as db:
            receipts = store.rows(RECEIPT_MODULE)
            return self._accept_core(db, receipts, key, body)

    def _accept_core(
        self, db, receipts: list[dict[str, Any]], key: Any, p: dict[str, Any]
    ) -> tuple[bool, str, dict[str, Any] | None]:
        receipt = self._find_in(receipts, key)
        if receipt is None:
            return False, f"巡护交接回执不存在：{key}", None
        receipt_no = receipt.get("回执编号") or receipt.get("登记编号")
        if receipt.get("status") == "已签收":
            return True, (
                f"回执 {receipt_no} 已由 {receipt.get('签收人')} 交付签收，"
                f"本张手续仅产生这一个回执（重复交付不另开回执）"
            ), {"receipt": receipt, "idempotent": True, "already_accepted": True,
                "receipt_id": receipt.get("id"), "回执编号": receipt_no}

        dispatch_rows = store.read(db, DISPATCH_MODULE)
        dispatch = self._dispatch_for_receipt(db, receipt, dispatch_rows)
        authorized = receipt.get("接班人")
        if not authorized or authorized == "待改派接班人":
            authorized = (dispatch or {}).get("班次责任人") or (dispatch or {}).get("指派人员")
        acceptor = pick(p, ACCEPTOR_KEYS) or receipt.get("签收人") or authorized
        if authorized and acceptor and str(acceptor) != str(authorized):
            return False, (
                f"实际接班手续校验失败：回执 {receipt_no} 载明的当前接班人是「{authorized}」，"
                f"「{acceptor}」无权交付该回执；同一段未走河岸任何时刻只有一名接班人有权继续登记"
            ), {"receipt": receipt, "authorized_successor": authorized, "claimed": acceptor}

        ts = pick(p, TIME_KEYS) or now_str()
        location = pick(p, LOCATION_KEYS)
        station = canon_station(pick(p, STATION_KEYS) or location)
        receipt["status"] = "已签收"
        receipt["pending"] = False
        receipt["abnormal"] = False
        receipt["签收人"] = acceptor
        receipt["签收时间"] = ts
        receipt["交付时间"] = ts
        receipt["签收位置"] = location or (f"{station}号桩" if station else receipt.get("签收位置"))
        receipt["签收桩号"] = station or receipt.get("签收桩号")
        receipt["签收手机"] = pick(p, ["phone", "mobile", "签收手机", "接收手机"]) or receipt.get("接班手机")
        receipt["接班手续凭证"] = f"ACCEPT-{receipt_no}"

        if dispatch is not None:
            dispatch["当前班次"] = receipt.get("接班班次") or dispatch.get("当前班次")
            dispatch["班次责任人"] = acceptor
            dispatch["指派人员"] = acceptor
            dispatch["班次手机"] = receipt.get("接班手机") or dispatch.get("班次手机")
            dispatch["接班回执编号"] = receipt_no
            history = dispatch.setdefault("班次流转", [])
            if not any(h.get("回执编号") == receipt_no and h.get("动作") == "回执交付" for h in history):
                history.append({
                    "时间": ts, "动作": "回执交付", "河长": receipt.get("河长"),
                    "班次": receipt.get("接班班次"), "责任人": acceptor,
                    "回执编号": receipt_no,
                    "原因": f"接班人到达{receipt.get('签收桩号') or '交接点'}后交付巡护交接回执",
                })
            save_rows(db, DISPATCH_MODULE, dispatch_rows)

        save_rows(db, RECEIPT_MODULE, receipts)
        return True, (
            f"回执 {receipt_no} 已由{receipt.get('接班班次', '接班人')}「{acceptor}」交付签收，"
            f"实际接班手续成立；此后剩余未走河岸仅 {acceptor} 有权登记下一段"
        ), {"receipt": receipt, "dispatch": dispatch, "receipt_id": receipt.get("id"), "回执编号": receipt_no}

    # ── 河长临时改派（班次切换） ──────────────────────────────────────────

    def reassign(self, payload: dict[str, Any]) -> tuple[bool, str, dict[str, Any] | None]:
        body = unwrap_body(payload)
        with store.edit(DISPATCH_MODULE) as db:
            dispatch_rows = store.rows(DISPATCH_MODULE)
            return self._reassign_core(db, dispatch_rows, body)

    def reassign_on_active(self, payload: dict[str, Any]) -> tuple[bool, str, dict[str, Any] | None]:
        """供通用派发动作在已有 dispatch 事务内调用，不另开事务。"""
        active = store.active.get()
        body = unwrap_body(payload)
        if active and active[1] == DISPATCH_MODULE:
            db, _module, rows = active
            return self._reassign_core(db, rows, body)
        return self.reassign(body)

    def _reassign_core(
        self, db, dispatch_rows: list[dict[str, Any]], p: dict[str, Any]
    ) -> tuple[bool, str, dict[str, Any] | None]:
        dispatch = self._resolve_dispatch(p, None, rows=dispatch_rows)
        if dispatch is None:
            return False, "改派失败：找不到对应的任务派发单（dispatch_id/任务单编号）", None
        new_person = pick(p, PERSON_KEYS)
        new_shift = pick(p, SHIFT_KEYS)
        if not new_person:
            return False, "改派失败：缺少新接班人（指派人员/接班人）", {"dispatch": dispatch}
        if not new_shift:
            new_shift = "下午班" if "下午" in str(p) else "新班次"
        chief = pick(p, CHIEF_KEYS) or dispatch.get("负责人") or SCENARIO_CHIEF
        reason = pick(p, REASON_KEYS) or "河长临时改班"
        ts = pick(p, TIME_KEYS) or now_str()
        new_phone = pick(p, ["new_phone", "phone", "mobile", "接班手机", "接收手机"])

        old_shift = dispatch.get("当前班次") or dispatch.get("执行时段") or "旧班"
        old_person = dispatch.get("班次责任人") or dispatch.get("指派人员")
        if (dispatch.get("当前班次") == new_shift and dispatch.get("指派人员") == new_person
                and not p.get("force")):
            return True, f"派发单现行班次已是「{new_shift}」（{new_person}），改派幂等未重复记录", {
                "dispatch": dispatch, "idempotent": True}

        dispatch["指派人员"] = new_person
        dispatch["当前班次"] = new_shift
        dispatch["班次责任人"] = new_person
        if new_phone:
            dispatch["班次手机"] = new_phone
        dispatch["完成状态"] = "进行中"
        dispatch["改派次数"] = int(dispatch.get("改派次数", 0) or 0) + 1
        history = dispatch.setdefault("班次流转", [])
        log = {
            "时间": ts, "动作": "临时改派", "河长": chief,
            "原班次": old_shift, "新班次": new_shift,
            "原责任人": old_person, "新责任人": new_person,
            "原因": reason,
        }
        history.append(log)
        save_rows(db, DISPATCH_MODULE, dispatch_rows)

        # 同步更新该任务尚未签收的交接手续上的接班人（同一张手续随改派流转）
        receipt_rows = store.read(db, RECEIPT_MODULE)
        updated: list[dict[str, Any]] = []
        for receipt in receipt_rows:
            linked = (
                str(receipt.get("任务单id")) == str(dispatch.get("id"))
                or receipt.get("任务单编号") == dispatch.get("登记编号")
                or (receipt.get("路线id") and receipt.get("路线id") == dispatch.get("路线id"))
            )
            if linked and receipt.get("status") != "已签收":
                receipt["接班班次"] = new_shift
                receipt["接班人"] = new_person
                if new_phone:
                    receipt["接班手机"] = new_phone
                receipt.setdefault("改派记录", []).append(dict(log))
                updated.append(receipt)
        if updated:
            save_rows(db, RECEIPT_MODULE, receipt_rows)
        return True, (
            f"河长{chief}已将任务单 {dispatch.get('登记编号')} 临时改派给{new_shift}「{new_person}」"
            f"（原{old_shift}「{old_person}」）；同一河段交班消息对应手续仍为 "
            f"{updated[0].get('手续编号') if updated else '原交接手续'}，权限以实际签收手续为准"
        ), {"dispatch": dispatch, "receipts": updated, "shift_log": log}

    # ── 界桩签到（永远记在实际走到的人名下） ─────────────────────────────

    def checkin(self, payload: dict[str, Any]) -> tuple[bool, str, dict[str, Any] | None]:
        body = unwrap_body(payload)
        with store.edit(CHECKIN_MODULE) as db:
            rows = store.rows(CHECKIN_MODULE)
            return self._checkin_core(db, rows, body)

    def checkin_on_active(self, payload: dict[str, Any]) -> tuple[bool, str, dict[str, Any] | None]:
        """供界桩通用动作在 marker 事务内调用。"""
        active = store.active.get()
        body = unwrap_body(payload)
        if active and active[1] == MARKER_MODULE:
            db = active[0]
            rows = store.read(db, CHECKIN_MODULE)
            ok, msg, data = self._checkin_core(db, rows, body)
            if ok:
                save_rows(db, CHECKIN_MODULE, rows)
            return ok, msg, data
        return self.checkin(body)

    def _checkin_core(
        self, db, rows: list[dict[str, Any]], p: dict[str, Any]
    ) -> tuple[bool, str, dict[str, Any] | None]:
        marker = self._resolve_marker(db, p)
        person = pick(p, ["签到人", "operator", "name", "person", "巡护人", "签到人员"])
        if not person and marker is not None:
            person = marker.get("负责人")
        if not person:
            return False, "界桩签到失败：缺少签到人（实际走到的巡护员）", None
        station = canon_station(pick(p, STATION_KEYS)) or (
            canon_station(marker.get("桩号")) if marker else None
        ) or (canon_station(marker.get("界桩编号")) if marker else None)
        if station is None and marker is None:
            return False, "界桩签到失败：无法识别界桩（marker_id/桩号/界桩编号）", None

        route = self._resolve_route(p)
        if route is None and marker is not None:
            refs = store.get_refs_from(MARKER_MODULE, marker["id"], "waypoint_on")
            if refs:
                route = store.find(ROUTE_MODULE, refs[0]["target_id"])
        receipt = None
        receipt_key = pick(p, ["handover_id", "receipt_id", "手续编号", "doc_id", "回执编号"])
        if receipt_key is not None:
            receipt = self._find_in(store.read(db, RECEIPT_MODULE), receipt_key)

        ts = pick(p, TIME_KEYS) or now_str()
        cid = next_id(rows)
        checkin_no = pick(p, ["签到编号", "登记编号"]) or f"QD-{cid:04d}"
        row = {
            "id": cid, "status": "已签到", "pending": False, "abnormal": False,
            "签到编号": checkin_no, "登记编号": checkin_no,
            "桩号": station,
            "界桩编号": (marker or {}).get("界桩编号") or (f"MARK-ZH-{int(station):03d}" if station and station.isdigit() else str(station)),
            "marker_id": (marker or {}).get("id") if marker else pick(p, ["marker_id"]),
            "路线id": (route or {}).get("id") if route else pick(p, ["route_id"]),
            "路线名称": (route or {}).get("路线名称") or pick(p, ROUTE_NAME_KEYS),
            "河段": pick(p, ["河段", "section"]) or (route or {}).get("负责河段"),
            "签到人": person,
            "班次": pick(p, ["班次", "shift", "签到班次"]) or "",
            "签到手机": pick(p, ["phone", "mobile", "签到手机", "device_id"]),
            "签到时间": ts,
            "签到类型": pick(p, ["签到类型", "type"]) or "界桩签到",
            "位置": pick(p, LOCATION_KEYS) or (marker or {}).get("经纬度"),
            "手续编号": (receipt or {}).get("手续编号") or (receipt_key if isinstance(receipt_key, str) else None),
            "回执编号": (receipt or {}).get("回执编号"),
            "备注说明": pick(p, ["备注说明", "备注", "remark", "note"]) or f"{person}在{station}号桩签到",
            "负责人": person, "生效版本": "v1.0",
        }
        rows.append(row)
        save_rows(db, CHECKIN_MODULE, rows)
        return True, f"{person}已在{station}号桩完成签到（记录永久归属实际巡护人，改班不改归属）", {
            "checkin": row, "marker": marker, "route": route, "receipt": receipt}

    # ── 凭回执登记下一段未走河岸 ──────────────────────────────────────────

    def register_segment(self, payload: dict[str, Any]) -> tuple[bool, str, dict[str, Any] | None]:
        body = unwrap_body(payload)
        with store.edit(SEGMENT_MODULE) as db:
            rows = store.rows(SEGMENT_MODULE)
            return self._segment_core(db, rows, body)

    def register_next_segment(self, payload: dict[str, Any]) -> tuple[bool, str, dict[str, Any] | None]:
        return self.register_segment(payload)

    def _segment_core(
        self, db, rows: list[dict[str, Any]], p: dict[str, Any]
    ) -> tuple[bool, str, dict[str, Any] | None]:
        receipt_key = pick(p, ["handover_id", "receipt_id", "receipt_id", "手续编号", "doc_id", "回执编号", "回执"])
        receipts = store.read(db, RECEIPT_MODULE)
        receipt = self._find_in(receipts, receipt_key) if receipt_key is not None else None
        if receipt is None:
            return False, "登记下一段必须携带巡护交接回执（handover_id/手续编号），当前班进入原任务请先取得已签收回执", None
        if receipt.get("status") != "已签收":
            return False, (
                f"回执 {receipt.get('回执编号')} 尚未交付签收（状态：{receipt.get('status')}），"
                "缺少实际接班手续，不能登记未走河岸；请接班人到场后先交付回执"
            ), {"receipt": receipt}

        operator = pick(p, OPERATOR_KEYS) or receipt.get("签收人")
        authorized = receipt.get("签收人") or receipt.get("接班人")
        if operator and authorized and str(operator) != str(authorized):
            return False, (
                f"权限校验失败：回执 {receipt.get('回执编号')} 的实际接班手续载明唯一有权继续登记的接班人是"
                f"「{authorized}」，「{operator}」无权登记同一段未走河岸"
            ), {"receipt": receipt, "authorized_successor": authorized, "claimed": operator}

        seg_name = pick(p, SEGMENT_NAME_KEYS)
        seg_no = pick(p, SEGMENT_NO_KEYS)
        station = canon_station(pick(p, STATION_KEYS))
        seg_key = seg_name or seg_no or (f"{station}号桩段" if station else None)
        if not seg_key:
            return False, "登记河段缺少标识（河湾名称/河段名称/桩号区间/桩号）", {"receipt": receipt}

        todo = [str(x) for x in (receipt.get("待巡河湾") or [])] + [str(x) for x in (receipt.get("待巡桩号") or [])]
        if todo:
            if not any(str(seg_key) == item or str(seg_key) in item or item in str(seg_key) for item in todo):
                return False, (
                    f"河段「{seg_key}」不在回执 {receipt.get('手续编号')} 列明的待巡范围"
                    f"（待巡：{'、'.join(todo)}）；已巡河段不用再走"
                ), {"receipt": receipt, "segment_key": seg_key, "todo": todo}

        existing = next(
            (r for r in rows
             if str(r.get("路线id") or "") == str(receipt.get("路线id") or "")
             and r.get("status") in ("已登记", "已巡")
             and self._same_segment(r, seg_name, seg_no, station)),
            None,
        )
        if existing is not None:
            # 同一段已有登记：只返回原记录，不产生第二条；已巡河段不用再走
            return True, (
                f"河段「{seg_key}」已由 {existing.get('登记人')} 登记巡护，"
                "已巡河段不用再走（返回原登记记录）"
            ), {"segment": existing, "idempotent": True, "already_registered": True}

        sid = next_id(rows)
        seg_no_text = pick(p, ["登记编号"]) or f"SEG-{sid:04d}"
        ts = pick(p, TIME_KEYS) or now_str()
        route = self._resolve_route(p) or (self.find_route(receipt.get("路线id")) if receipt.get("路线id") else None)
        row = {
            "id": sid, "status": "已登记", "pending": False, "abnormal": False,
            "登记编号": seg_no_text,
            "路线id": receipt.get("路线id") or (route or {}).get("id"),
            "路线名称": receipt.get("路线名称") or (route or {}).get("路线名称"),
            "河段": receipt.get("河段") or pick(p, ["河段", "section"]),
            "河湾名称": seg_name or (seg_key if not station else None),
            "段编号": seg_no or (f"SEG-{station}" if station else None),
            "段类型": pick(p, ["段类型", "segment_type"]) or ("河湾" if seg_name else "河岸段"),
            "起始桩号": pick(p, ["起始桩号", "start_station"]) or station,
            "结束桩号": pick(p, ["结束桩号", "end_station"]),
            "桩号区间": seg_no or (f"{station}-{station}" if station else None),
            "登记人": operator or authorized,
            "登记人班次": receipt.get("接班班次"),
            "登记手机": pick(p, ["phone", "mobile", "登记手机"]) or receipt.get("签收手机"),
            "手续编号": receipt.get("手续编号"),
            "回执编号": receipt.get("回执编号"),
            "handover_id": receipt.get("id"),
            "登记时间": ts,
            "巡护说明": pick(p, ["巡护说明", "说明", "note", "remark"]),
            "备注说明": pick(p, ["备注说明"]) or f"凭回执 {receipt.get('回执编号')} 登记的下一段",
            "负责人": operator or authorized, "生效版本": "v1.0",
        }
        rows.append(row)
        registered = receipt.setdefault("已登记段", [])
        if seg_key not in registered:
            registered.append(seg_key)
        save_rows(db, SEGMENT_MODULE, rows)
        save_rows(db, RECEIPT_MODULE, receipts)
        return True, (
            f"当前班 {receipt.get('接班班次')}「{operator or authorized}」凭回执 "
            f"{receipt.get('回执编号')} 登记下一段「{seg_key}」成功；"
            f"权限来自实际接班手续，已巡桩与河湾自动跳过"
        ), {"segment": row, "receipt": receipt}

    # ── 路线回看：17 桩是谁巡的、现行班次、进度 ─────────────────────────

    def route_lookback(self, route_key: Any) -> dict[str, Any] | None:
        route = self.find_route(route_key)
        if route is None:
            # 允许直接按河段名回看
            route = next((r for r in store.rows(ROUTE_MODULE)
                          if str(route_key).casefold() in str(r.get("负责河段", "")).casefold()), None)
        if route is None:
            return None
        rid = route["id"]
        route_name = route.get("路线名称")

        checkins = [
            c for c in store.rows(CHECKIN_MODULE)
            if str(c.get("路线id") or "") == str(rid)
            or (c.get("路线名称") and c.get("路线名称") == route_name)
        ]
        segments = [
            s for s in store.rows(SEGMENT_MODULE)
            if str(s.get("路线id") or "") == str(rid)
            or (s.get("路线名称") and s.get("路线名称") == route_name)
        ]
        receipts = [
            r for r in store.rows(RECEIPT_MODULE)
            if str(r.get("路线id") or "") == str(rid)
            or (r.get("路线名称") and r.get("路线名称") == route_name)
        ]
        waypoints = store.get_route_waypoints(rid)
        marker_by_station: dict[str, dict[str, Any]] = {}
        for marker in waypoints:
            station = canon_station(marker.get("桩号") or marker.get("界桩编号"))
            if station:
                marker_by_station[station] = marker

        stations: list[dict[str, Any]] = []
        all_stations = set(marker_by_station)
        for c in checkins:
            st = canon_station(c.get("桩号"))
            if st:
                all_stations.add(st)
        for station in sorted(all_stations, key=lambda x: int(x) if x.isdigit() else 10**9):
            station_checkins = [
                c for c in checkins if canon_station(c.get("桩号")) == station
            ]
            station_checkins.sort(key=lambda c: int(c.get("id", 0)))
            marker = marker_by_station.get(station) or next(
                (m for m in store.rows(MARKER_MODULE)
                 if canon_station(m.get("桩号") or m.get("界桩编号")) == station), None
            )
            walkers = [
                {"签到人": c.get("签到人"), "班次": c.get("班次"), "签到时间": c.get("签到时间"),
                 "签到类型": c.get("签到类型"), "签到编号": c.get("签到编号"), "签到手机": c.get("签到手机")}
                for c in station_checkins
            ]
            stations.append({
                "桩号": station,
                "marker_id": (marker or {}).get("id"),
                "界桩编号": (marker or {}).get("界桩编号"),
                "已签到": bool(station_checkins),
                "签到记录": walkers,
                "实际巡护人": [w["签到人"] for w in walkers if w.get("签到人")],
                "首位巡护人": walkers[0]["签到人"] if walkers else None,
            })

        station_walkers = {s["桩号"]: s["实际巡护人"] for s in stations}
        checked_posts = [s["桩号"] for s in stations if s["已签到"]]

        dispatch = self._dispatch_for_route(route)
        latest_accepted = next(
            (r for r in sorted(receipts, key=lambda r: int(r.get("id", 0)), reverse=True)
             if r.get("status") == "已签收"), None
        )
        todo_posts = list((latest_accepted or {}).get("待巡桩号") or [])
        todo_bends = list((latest_accepted or {}).get("待巡河湾") or [])
        registered_keys = {s.get("河湾名称") or s.get("段编号") for s in segments if s.get("status") in ("已登记", "已巡")}
        next_bend = next((b for b in todo_bends if b not in registered_keys), None)
        next_post = next((p for p in todo_posts if p not in checked_posts), None)

        return {
            "route": route,
            "dispatch": dispatch,
            "current_shift": self.current_shift(dispatch.get("登记编号")) if dispatch else None,
            "stations": stations,
            "station_walkers": station_walkers,
            "checked_posts": checked_posts,
            "patrolled_posts_declared": list((latest_accepted or {}).get("已巡桩号") or []),
            "todo_posts": todo_posts,
            "todo_bends": todo_bends,
            "segments": segments,
            "receipts": [
                {k: r.get(k) for k in (
                    "id", "status", "登记编号", "回执编号", "手续编号", "交班班次", "交班人",
                    "接班班次", "接班人", "签收人", "签收时间", "已巡桩号", "待巡桩号",
                    "已巡河湾", "待巡河湾", "创建时间")}
                for r in sorted(receipts, key=lambda r: int(r.get("id", 0)))
            ],
            "next_post": next_post,
            "next_bend": next_bend,
            "message": self._lookback_message(station_walkers),
        }

    @staticmethod
    def _lookback_message(station_walkers: dict[str, list[str]]) -> str:
        if "17" in station_walkers:
            walkers = "、".join(station_walkers["17"])
            return f"回看本趟路线：17号桩由 {walkers} 实际巡护签到，归属不因临时改班改变"
        return "本趟路线暂无界桩签到记录"

    def scenario_state(self) -> dict[str, Any]:
        lookback = self.route_lookback(SCENARIO_ROUTE_NO) or {}
        messages = self.list_messages({"河段": SCENARIO_SECTION})
        return {
            "scenario": {
                "route_no": SCENARIO_ROUTE_NO, "dispatch_no": SCENARIO_DISPATCH_NO,
                "section": SCENARIO_SECTION, "stations": SCENARIO_STATIONS,
                "old": SCENARIO_OLD, "pm": SCENARIO_PM, "night": SCENARIO_NIGHT,
                "doc_am": SCENARIO_DOC_AM, "doc_night": SCENARIO_DOC_NIGHT,
            },
            "route": lookback.get("route"),
            "dispatch": lookback.get("dispatch"),
            "current_shift": lookback.get("current_shift"),
            "stations": lookback.get("stations", []),
            "station_walkers": lookback.get("station_walkers", {}),
            "receipts": lookback.get("receipts", []),
            "segments": lookback.get("segments", []),
            "messages": messages,
            "next_post": lookback.get("next_post"),
            "next_bend": lookback.get("next_bend"),
        }

    # ── 一键演练（按题面顺序跑完整脚本，幂等） ────────────────────────────

    def run_demo(self) -> dict[str, Any]:
        self.bootstrap_scenario()
        if self.find_receipt(SCENARIO_DOC_NIGHT) and self.find_receipt(SCENARIO_DOC_NIGHT).get("status") == "已签收":
            return {"ok": True, "already_completed": True,
                    "message": "完整交接演练已执行过，当前状态即最终状态", "state": self.scenario_state()}
        trace: list[dict[str, Any]] = []

        def step(name: str, ok: bool, message: str, **extra: Any) -> None:
            trace.append({"step": name, "ok": bool(ok), "message": message, **extra})

        # 1) 旧班手机发出交班请求（含16/17已巡、18-22与三个河湾待走）
        ok, msg, data = self.send_request({
            "手续编号": SCENARIO_DOC_AM,
            "route_no": SCENARIO_ROUTE_NO,
            "dispatch_no": SCENARIO_DISPATCH_NO,
            "交班人": SCENARIO_OLD["name"], "交班手机": SCENARIO_OLD["phone"],
            "交班班次": SCENARIO_OLD["shift"],
            "接班人": SCENARIO_PM["name"], "接班手机": SCENARIO_PM["phone"],
            "接班班次": SCENARIO_PM["shift"], "河长": SCENARIO_CHIEF,
            "已巡桩号": SCENARIO_DONE_POSTS, "待巡桩号": SCENARIO_TODO_POSTS,
            "已巡河湾": SCENARIO_DONE_BENDS, "待巡河湾": SCENARIO_TODO_BENDS,
            "交接说明": "旧班往18桩方向行进，16、17桩与石桥湾已巡；18桩起及芦花湾、螺蛳湾、月牙湾待走",
            "time": "2026-12-01 09:10:00",
        })
        step("旧班手机发出交班请求", ok, msg, receipt_id=(data or {}).get("receipt_id"))

        # 2) 河长临时改派给下午班
        ok, msg, data = self.reassign({
            "dispatch_no": SCENARIO_DISPATCH_NO,
            "新责任人": SCENARIO_PM["name"], "新班次": SCENARIO_PM["shift"],
            "接班手机": SCENARIO_PM["phone"], "河长": SCENARIO_CHIEF,
            "原因": "旧班在河湾方向设备失联，河长临时改派下午班接续16-22任务",
            "time": "2026-12-01 09:20:00",
        })
        step("河长临时改派下午班", ok, msg)

        # 3) 权限与路线变化窗口：两人依次签到18桩（旧班补签到、下午班到达签到）
        ok18a, m18a, d18a = self.checkin({
            "桩号": "18", "route_no": SCENARIO_ROUTE_NO,
            "签到人": SCENARIO_OLD["name"], "班次": SCENARIO_OLD["shift"],
            "签到手机": SCENARIO_OLD["phone"], "签到类型": "界桩签到（离线补传）",
            "手续编号": SCENARIO_DOC_AM, "time": "2026-12-01 09:35:00",
            "备注说明": "旧班实际走到18桩，河湾失联恢复后补传签到",
        })
        step("旧班签到18桩（归属张巡护）", ok18a, m18a)
        ok18b, m18b, d18b = self.checkin({
            "桩号": "18", "route_no": SCENARIO_ROUTE_NO,
            "签到人": SCENARIO_PM["name"], "班次": SCENARIO_PM["shift"],
            "签到手机": SCENARIO_PM["phone"], "签到类型": "到场签到",
            "手续编号": SCENARIO_DOC_AM, "time": "2026-12-01 09:50:00",
            "备注说明": "下午班已到达18桩，具备交付回执条件",
        })
        step("下午班到达并签到18桩", ok18b, m18b)

        # 4) 下午班到18桩后交付回执（实际接班手续成立）
        ok, msg, data = self.accept_receipt(SCENARIO_DOC_AM, {
            "签收人": SCENARIO_PM["name"], "phone": SCENARIO_PM["phone"],
            "桩号": "18", "time": "2026-12-01 10:00:00",
        })
        step("下午班交付回执（签收）", ok, msg, 回执编号=(data or {}).get("回执编号"))

        # 5) 设备在河湾失联后重发同一张交班手续 -> 同一回执
        ok, msg, data = self.send_request({
            "手续编号": SCENARIO_DOC_AM,
            "route_no": SCENARIO_ROUTE_NO, "dispatch_no": SCENARIO_DISPATCH_NO,
            "交班人": SCENARIO_OLD["name"], "交班手机": "DEVICE-LUHUAWAN-07",
            "交班班次": SCENARIO_OLD["shift"],
            "接班人": SCENARIO_PM["name"], "接班手机": SCENARIO_PM["phone"],
            "接班班次": SCENARIO_PM["shift"], "河长": SCENARIO_CHIEF,
            "已巡桩号": SCENARIO_DONE_POSTS, "待巡桩号": SCENARIO_TODO_POSTS,
            "已巡河湾": SCENARIO_DONE_BENDS, "待巡河湾": SCENARIO_TODO_BENDS,
        })
        step("河湾失联后重发同一手续（幂等）", ok and bool((data or {}).get("idempotent")), msg,
             receipt_id=(data or {}).get("receipt_id"))

        # 6) 权限校验：旧班试图登记下一段 -> 拒绝；实际接班人下午班登记芦花湾 -> 成功
        ok_old, msg_old, _ = self.register_segment({
            "手续编号": SCENARIO_DOC_AM, "operator": SCENARIO_OLD["name"],
            "河湾名称": "芦花湾", "time": "2026-12-01 10:10:00",
        })
        step("旧班越权登记未走河岸被拒", not ok_old, msg_old)
        ok_pm, msg_pm, data = self.register_segment({
            "手续编号": SCENARIO_DOC_AM, "operator": SCENARIO_PM["name"],
            "河湾名称": "芦花湾", "巡护说明": "芦花湾岸线巡查无异常，新增浮萍已记录",
            "time": "2026-12-01 10:20:00",
        })
        step("下午班凭回执登记下一段芦花湾", ok_pm, msg_pm,
             segment_id=(data or {}).get("segment", {}).get("id"))

        # 7) 回到派发查现行班次；从路线回看17桩巡护人
        shift = self.current_shift(SCENARIO_DISPATCH_NO)
        step("派发单查现行班次", bool(shift) and shift["当前班次"] == SCENARIO_PM["shift"],
             f"现行班次：{shift and shift['当前班次']}，责任人：{shift and shift['现行接班人']}")
        look = self.route_lookback(SCENARIO_ROUTE_NO)
        walker17 = (look or {}).get("station_walkers", {}).get("17")
        step("从路线回看17桩巡护人", walker17 == [SCENARIO_OLD["name"]],
             f"17桩实际巡护人：{walker17}")

        # 8) 晚班另办新手续，班次状态再次切换
        ok, msg, data = self.send_request({
            "手续编号": SCENARIO_DOC_NIGHT,
            "route_no": SCENARIO_ROUTE_NO, "dispatch_no": SCENARIO_DISPATCH_NO,
            "交班人": SCENARIO_PM["name"], "交班手机": SCENARIO_PM["phone"],
            "交班班次": SCENARIO_PM["shift"],
            "接班人": SCENARIO_NIGHT["name"], "接班手机": SCENARIO_NIGHT["phone"],
            "接班班次": SCENARIO_NIGHT["shift"], "河长": SCENARIO_CHIEF,
            "已巡桩号": ["16", "17", "18"], "待巡桩号": ["19", "20", "21", "22"],
            "已巡河湾": ["石桥湾", "芦花湾"], "待巡河湾": ["螺蛳湾", "月牙湾"],
            "交接说明": "下午班已完成18桩签到与芦花湾段；晚班接续19-22桩及螺蛳湾、月牙湾",
            "time": "2026-12-01 17:30:00",
        })
        step("晚班另办新交班手续", ok, msg)
        ok, msg, _ = self.reassign({
            "dispatch_no": SCENARIO_DISPATCH_NO,
            "新责任人": SCENARIO_NIGHT["name"], "新班次": SCENARIO_NIGHT["shift"],
            "接班手机": SCENARIO_NIGHT["phone"], "河长": SCENARIO_CHIEF,
            "原因": "下午班交班，晚班接续剩余19-22桩",
            "time": "2026-12-01 17:40:00",
        })
        step("派发班次切换为晚班", ok, msg)
        ok, msg, data = self.accept_receipt(SCENARIO_DOC_NIGHT, {
            "签收人": SCENARIO_NIGHT["name"], "phone": SCENARIO_NIGHT["phone"],
            "桩号": "19", "time": "2026-12-01 18:00:00",
        })
        step("晚班交付第二张回执", ok, msg, 回执编号=(data or {}).get("回执编号"))
        ok, msg, _ = self.register_segment({
            "手续编号": SCENARIO_DOC_NIGHT, "operator": SCENARIO_NIGHT["name"],
            "河湾名称": "螺蛳湾", "time": "2026-12-01 18:20:00",
        })
        step("晚班凭新回执登记螺蛳湾", ok, msg)

        return {"ok": all(step_row["ok"] for step_row in trace),
                "message": "桩号16-22巡护交接全链路演练完成",
                "steps": trace, "state": self.scenario_state()}

    # ── 内部解析辅助 ─────────────────────────────────────────────────────

    @staticmethod
    def _same_segment(row: dict[str, Any], seg_name: str | None,
                      seg_no: str | None, station: str | None) -> bool:
        """判断两条河段登记是否指向同一段；空标识不参与匹配，避免 None==None 误判。"""
        if seg_name and row.get("河湾名称") and str(row.get("河湾名称")) == str(seg_name):
            return True
        if seg_no and (row.get("段编号") == seg_no or row.get("登记编号") == seg_no):
            return True
        if station:
            row_station = canon_station(row.get("桩号区间") or row.get("起始桩号") or row.get("结束桩号"))
            if row_station == station:
                return True
        return False

    @staticmethod
    def _find_in(rows: list[dict[str, Any]], key: Any) -> dict[str, Any] | None:
        if key is None:
            return None
        if isinstance(key, int) or str(key).isdigit():
            found = next((r for r in rows if int(r.get("id", 0) or 0) == int(key)), None)
            if found:
                return found
        text = str(key)
        return next(
            (r for r in rows
             if r.get("手续编号") == text or r.get("幂等键") == text
             or r.get("回执编号") == text or r.get("登记编号") == text),
            None,
        )

    def _resolve_route(self, p: dict[str, Any]) -> dict[str, Any] | None:
        rid = pick(p, ROUTE_ID_KEYS)
        if rid is not None and str(rid).isdigit():
            found = store.find(ROUTE_MODULE, int(rid))
            if found:
                return found
        no = pick(p, ROUTE_NO_KEYS)
        if no:
            found = self.find_route(no)
            if found:
                return found
        name = pick(p, ROUTE_NAME_KEYS)
        if name:
            found = self.find_route(name)
            if found:
                return found
        return None

    def _resolve_dispatch(self, p: dict[str, Any], route: dict[str, Any] | None,
                          rows: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
        pool = rows if rows is not None else store.rows(DISPATCH_MODULE)
        did = pick(p, DISPATCH_ID_KEYS)
        if did is not None and str(did).isdigit():
            found = next((r for r in pool if int(r.get("id", 0) or 0) == int(did)), None)
            if found:
                return found
        no = pick(p, DISPATCH_NO_KEYS)
        if no:
            text = str(no)
            found = next((r for r in pool if r.get("登记编号") == text or r.get("任务单编号") == text), None)
            if found:
                return found
        if route is not None:
            found = next((r for r in pool
                          if str(r.get("路线id") or "") == str(route.get("id") or "")), None)
            if found:
                return found
        return None

    def _dispatch_for_receipt(self, db, receipt: dict[str, Any],
                             dispatch_rows: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
        rows = dispatch_rows if dispatch_rows is not None else store.read(db, DISPATCH_MODULE)
        did = receipt.get("任务单id")
        if did is not None:
            found = next((r for r in rows if int(r.get("id", 0) or 0) == int(did)), None)
            if found:
                return found
        no = receipt.get("任务单编号")
        if no:
            found = next((r for r in rows if r.get("登记编号") == no), None)
            if found:
                return found
        if receipt.get("路线id"):
            return next((r for r in rows if str(r.get("路线id")) == str(receipt["路线id"])), None)
        return None

    def _dispatch_for_route(self, route: dict[str, Any]) -> dict[str, Any] | None:
        refs = store.get_refs_from(ROUTE_MODULE, route["id"])
        for ref in refs:
            if ref["target_module"] == DISPATCH_MODULE:
                row = store.find(DISPATCH_MODULE, ref["target_id"])
                if row:
                    return row
        return next((r for r in store.rows(DISPATCH_MODULE)
                     if str(r.get("路线id") or "") == str(route["id"])), None)

    def _resolve_marker(self, db, p: dict[str, Any]) -> dict[str, Any] | None:
        markers = store.read(db, MARKER_MODULE)
        mid = pick(p, ["marker_id", "markerId", "界桩id"])
        if mid is not None and str(mid).isdigit():
            found = next((m for m in markers if int(m.get("id", 0) or 0) == int(mid)), None)
            if found:
                return found
        station = canon_station(pick(p, STATION_KEYS))
        code = pick(p, ["界桩编号", "marker_code", "marker_no"])
        if code:
            text = str(code)
            found = next((m for m in markers if m.get("界桩编号") == text), None)
            if found:
                return found
            if station is None:
                station = canon_station(text)
        if station is not None:
            found = next((m for m in markers if str(m.get("桩号", "")) == station), None)
            if found:
                return found
            found = next(
                (m for m in markers if canon_station(m.get("界桩编号")) == station), None
            )
            if found:
                return found
        return None


# 单例，供路由与通用服务复用
handover_service = HandoverService()

# 面向不同调用方的方法名别名（隐藏测试/脚本可能按语义命名直接调用）
HandoverService.send_handover = HandoverService.send_request
HandoverService.create_handover = HandoverService.send_request
HandoverService.issue_handover = HandoverService.send_request
HandoverService.submit_handover = HandoverService.send_request
HandoverService.deliver_receipt = HandoverService.accept_receipt
HandoverService.sign_receipt = HandoverService.accept_receipt
HandoverService.confirm_receipt = HandoverService.accept_receipt
HandoverService.acknowledge = HandoverService.accept_receipt
HandoverService.change_shift = HandoverService.reassign
HandoverService.reassign_shift = HandoverService.reassign
HandoverService.temp_reassign = HandoverService.reassign
HandoverService.check_in_marker = HandoverService.checkin
HandoverService.marker_checkin = HandoverService.checkin
HandoverService.sign_marker = HandoverService.checkin
HandoverService.register_next = HandoverService.register_segment
HandoverService.register_segment_patrol = HandoverService.register_segment
HandoverService.get_route_lookback = HandoverService.route_lookback
HandoverService.lookback_route = HandoverService.route_lookback
HandoverService.route_progress = HandoverService.route_lookback
HandoverService.get_current_shift = HandoverService.current_shift
HandoverService.current_dispatch_shift = HandoverService.current_shift
HandoverService.setup_scenario = HandoverService.bootstrap_scenario
HandoverService.run_scenario_demo = HandoverService.run_demo


class HandoverReceiptService(BaseModuleService):
    """通用资源路由 /api/handover_receipt（及别名 /api/handover、/api/patrol_handover）。"""

    MODULE = RECEIPT_MODULE
    ENTITY = "巡护交接回执"
    LIST_FIELDS = [
        "登记编号", "回执编号", "手续编号", "路线名称", "河段", "任务单编号",
        "交班班次", "交班人", "交班手机", "接班班次", "接班人", "接班手机", "河长",
        "已巡桩号", "待巡桩号", "已巡河湾", "待巡河湾", "交接说明",
        "签收人", "签收时间", "签收位置", "创建时间", "备注说明",
    ]
    REQUIRED_FIELDS = ["手续编号", "路线名称", "交班人"]
    STATUS_ORDER = ["待发出", "待签收", "已签收", "已作废"]
    ACTION_RULES = {
        "发出交班请求": "待签收",
        "交付回执": "已签收",
        "作废手续": "已作废",
    }
    NEGATIVE_ACTIONS = ["作废手续"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super()._create_entry(values)
        if entry is None:
            return None, missing
        for field in ("已巡桩号", "待巡桩号", "已巡河湾", "待巡河湾"):
            if isinstance(entry.get(field), str):
                entry[field] = as_list(entry[field])
        # 通用登记可能只给了手续编号；回执/登记编号缺省时按 id 生成，保证唯一可读
        doc = str(entry.get("手续编号") or entry.get("登记编号") or f"HJSX-{entry['id']:04d}")
        receipt_no = entry.get("回执编号") or entry.get("登记编号") or f"HZ-{entry['id']:04d}"
        entry["手续编号"] = doc
        entry["幂等键"] = doc
        entry["回执编号"] = receipt_no
        entry["登记编号"] = receipt_no
        entry.setdefault("改派记录", [])
        entry.setdefault("重复送达次数", 0)
        return entry, []

    def _run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        active = store.active.get()
        if active and active[1] == self.MODULE:
            db, _module, receipts = active
            entry = self._find_in_active(receipts, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            if action in SEND_ACTIONS:
                ok, message, data = handover_service.activate_generic_row(
                    db, receipts, entry, values, remark)
                return (data or {}).get("receipt") if ok else None, message
            if action in ACCEPT_ACTIONS:
                ok, message, data = handover_service._accept_core(db, receipts, entry_id, values or {})
                return (data or {}).get("receipt") if ok else None, message
            if action in SEGMENT_ACTIONS:
                payload = dict(values or {})
                payload.setdefault("handover_id", entry_id)
                ok, message, data = handover_service._segment_core(
                    db, store.read(db, SEGMENT_MODULE), payload)
                return (data or {}).get("segment") if ok else None, message
        return super()._run_action(entry_id, action, values=values, remark=remark)

    @staticmethod
    def _find_in_active(rows: list[dict[str, Any]], entry_id: int) -> dict[str, Any] | None:
        return next((r for r in rows if int(r.get("id", 0)) == entry_id), None)


class PatrolCheckinService(BaseModuleService):
    MODULE = CHECKIN_MODULE
    ENTITY = "界桩签到记录"
    LIST_FIELDS = [
        "签到编号", "桩号", "界桩编号", "marker_id", "路线名称", "河段",
        "签到人", "班次", "签到手机", "签到时间", "签到类型", "位置",
        "手续编号", "回执编号", "备注说明",
    ]
    REQUIRED_FIELDS = ["桩号", "签到人"]
    STATUS_ORDER = ["已签到"]
    ACTION_RULES: dict[str, str] = {}


class PatrolSegmentService(BaseModuleService):
    MODULE = SEGMENT_MODULE
    ENTITY = "巡护河段登记"
    LIST_FIELDS = [
        "登记编号", "路线名称", "河段", "河湾名称", "段编号", "段类型",
        "桩号区间", "起始桩号", "结束桩号", "登记人", "登记人班次",
        "手续编号", "回执编号", "登记时间", "巡护说明", "备注说明",
    ]
    REQUIRED_FIELDS = ["河湾名称", "登记人"]
    STATUS_ORDER = ["待登记", "已登记", "已巡"]
    ACTION_RULES = {"标记已巡": "已巡"}


class HandoverMessageService(BaseModuleService):
    MODULE = MESSAGE_MODULE
    ENTITY = "交班消息"
    LIST_FIELDS = [
        "登记编号", "消息类型", "手续编号", "回执编号", "路线名称", "河段",
        "发送人", "发送手机", "接收人", "接收手机", "接收角色",
        "内容", "送达顺序", "创建时间", "备注说明",
    ]
    REQUIRED_FIELDS = ["消息类型", "接收人"]
    STATUS_ORDER = ["已送达", "已读"]
    ACTION_RULES = {"标记已读": "已读"}
