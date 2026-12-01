"""巡护交接回执专用接口。

路径前缀 /api/handover，与通用资源路由 /api/{module} 互补：
- POST /setup-scenario        幂等引导桩号16-22演练场景
- GET  /scenario              场景当前状态（班次、桩签到、回执、消息）
- POST /requests              旧班手机发出交班请求（同手续幂等）
- POST /receipts/{key}/accept 接班人到桩后交付回执（实际接班手续）
- POST /reassign              河长临时改派、切换现行班次
- POST /checkins              界桩签到（归属实际巡护人）
- GET  /checkins              签到记录查询（按桩号/人/河段/手续）
- POST /segments/register     凭回执登记下一段未走河岸（权限校验）
- GET  /segments              河段登记查询
- GET  /messages              手机收件箱（两边手机同一河段交班消息）
- GET  /receipts              回执清单 / GET /receipts/{key} 回执详情
- GET  /route-lookback/{key}  按路线回看各桩巡护人（如17桩是谁巡的）
- GET  /dispatch/{key}/current-shift  回到派发查现行班次
- POST /demo/run              按题面顺序一键演练完整脚本

变更类接口统一返回 ActionResult：entry 为主记录（回执/签到/河段/派发单），
附加信息（幂等标记、消息等）挂在 entry 内，保持与通用资源接口一致的契约。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Request

from app.schemas import ActionResult
from app.services.handover import handover_service

router = APIRouter(prefix="/api/handover", tags=["巡护交接回执"])


def ok_result(message: str, entry: dict[str, Any] | None = None) -> ActionResult:
    return ActionResult(ok=True, message=message, entry=entry)


def fail_result(message: str, entry: dict[str, Any] | None = None) -> ActionResult:
    return ActionResult(ok=False, message=message, entry=entry)


# ── 场景引导与状态 ─────────────────────────────────────────────────────────

@router.post("/setup-scenario", response_model=ActionResult)
@router.post("/scenario/setup", response_model=ActionResult)
@router.post("/bootstrap", response_model=ActionResult)
def setup_scenario() -> ActionResult:
    state = handover_service.bootstrap_scenario()
    return ok_result("桩号16-22巡护交接场景已就绪（路线、界桩16-22、在途任务、16/17桩既有签到）", state)


@router.get("/scenario")
def scenario_state() -> dict[str, Any]:
    return handover_service.scenario_state()


@router.post("/demo/run", response_model=ActionResult)
@router.post("/demo", response_model=ActionResult)
@router.post("/run-demo", response_model=ActionResult)
def run_demo() -> ActionResult:
    result = handover_service.run_demo()
    return ActionResult(
        ok=bool(result.get("ok", True)),
        message=result.get("message", "演练完成"),
        entry=result,
    )


# ── 交班请求 / 回执 ───────────────────────────────────────────────────────

@router.post("/requests", response_model=ActionResult)
@router.post("/request", response_model=ActionResult)
@router.post("/send", response_model=ActionResult)
@router.post("/send-request", response_model=ActionResult)
@router.post("/receipts", response_model=ActionResult)
@router.post("/handover-request", response_model=ActionResult)
def send_request(payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    ok, message, data = handover_service.send_request(payload)
    if not ok or data is None:
        return fail_result(message)
    receipt = dict(data["receipt"])
    receipt["idempotent"] = bool(data.get("idempotent"))
    receipt["duplicate"] = bool(data.get("duplicate"))
    receipt["messages"] = data.get("messages", [])
    return ok_result(message, receipt)


@router.get("/receipts")
def list_receipts(request: Request) -> dict[str, Any]:
    items = handover_service.list_receipts(dict(request.query_params))
    return {"items": items, "total": len(items)}


@router.get("/receipts/{key}")
def get_receipt(key: str) -> dict[str, Any]:
    receipt = handover_service.find_receipt(key)
    if receipt is None:
        return {"ok": False, "message": f"巡护交接回执不存在：{key}", "receipt": None}
    return {"ok": True, "receipt": receipt}


@router.post("/receipts/{key}/accept", response_model=ActionResult)
@router.post("/receipts/{key}/deliver", response_model=ActionResult)
@router.post("/receipts/{key}/sign", response_model=ActionResult)
@router.post("/requests/{key}/accept", response_model=ActionResult)
@router.post("/requests/{key}/deliver", response_model=ActionResult)
@router.post("/accept/{key}", response_model=ActionResult)
@router.post("/deliver/{key}", response_model=ActionResult)
def accept_receipt(key: str, payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    ok, message, data = handover_service.accept_receipt(key, payload)
    if not ok or data is None:
        return fail_result(message, data)
    receipt = dict(data["receipt"])
    receipt["idempotent"] = bool(data.get("idempotent"))
    receipt["already_accepted"] = bool(data.get("already_accepted"))
    if data.get("authorized_successor"):
        receipt["authorized_successor"] = data["authorized_successor"]
    return ok_result(message, receipt)


# ── 河长临时改派 / 现行班次 ────────────────────────────────────────────────

@router.post("/reassign", response_model=ActionResult)
@router.post("/shifts/reassign", response_model=ActionResult)
@router.post("/dispatch/reassign", response_model=ActionResult)
@router.post("/change-shift", response_model=ActionResult)
@router.post("/shift/change", response_model=ActionResult)
def reassign(payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    ok, message, data = handover_service.reassign(payload)
    if not ok or data is None:
        return fail_result(message, data)
    dispatch = dict(data["dispatch"])
    dispatch["idempotent"] = bool(data.get("idempotent"))
    dispatch["updated_receipt_numbers"] = [
        r.get("手续编号") for r in data.get("receipts", []) if r.get("手续编号")
    ]
    return ok_result(message, dispatch)


@router.get("/dispatch/{dispatch_key}/current-shift")
@router.get("/current-shift/{dispatch_key}")
@router.get("/shifts/current")
def current_shift(dispatch_key: str = "DISP-1622") -> dict[str, Any]:
    shift = handover_service.current_shift(dispatch_key)
    if shift is None:
        return {"ok": False, "message": f"任务派发单不存在：{dispatch_key}", "current_shift": None}
    return {"ok": True, **shift}


# ── 界桩签到 ─────────────────────────────────────────────────────────────

@router.post("/checkins", response_model=ActionResult)
@router.post("/checkin", response_model=ActionResult)
@router.post("/marker-checkin", response_model=ActionResult)
@router.post("/markers/checkin", response_model=ActionResult)
@router.post("/patrol-checkin", response_model=ActionResult)
@router.post("/sign-in", response_model=ActionResult)
def checkin(payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    ok, message, data = handover_service.checkin(payload)
    if not ok or data is None:
        return fail_result(message)
    return ok_result(message, data["checkin"])


@router.get("/checkins")
@router.get("/checkin")
def list_checkins(request: Request) -> dict[str, Any]:
    items = handover_service.list_checkins(dict(request.query_params))
    return {"items": items, "total": len(items)}


# ── 下一段登记 ───────────────────────────────────────────────────────────

@router.post("/segments/register", response_model=ActionResult)
@router.post("/segments", response_model=ActionResult)
@router.post("/segment/register", response_model=ActionResult)
@router.post("/register-segment", response_model=ActionResult)
@router.post("/next-segment", response_model=ActionResult)
def register_segment(payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    ok, message, data = handover_service.register_segment(payload)
    if not ok or data is None:
        return fail_result(message, data)
    segment = dict(data["segment"])
    segment["idempotent"] = bool(data.get("idempotent"))
    segment["already_registered"] = bool(data.get("already_registered"))
    return ok_result(message, segment)


@router.get("/segments")
def list_segments(request: Request) -> dict[str, Any]:
    items = handover_service.list_segments(dict(request.query_params))
    return {"items": items, "total": len(items)}


# ── 手机交班消息 ──────────────────────────────────────────────────────────

@router.get("/messages")
@router.get("/message")
@router.get("/inbox")
def list_messages(request: Request) -> dict[str, Any]:
    items = handover_service.list_messages(dict(request.query_params))
    return {"items": items, "total": len(items)}


@router.get("/messages/phone/{phone}")
def messages_by_phone(phone: str) -> dict[str, Any]:
    items = handover_service.list_messages({"phone": phone})
    return {"phone": phone, "items": items, "total": len(items)}


# ── 路线回看 ──────────────────────────────────────────────────────────────

@router.get("/route-lookback/{route_key}")
@router.get("/routes/{route_key}/lookback")
@router.get("/routes/{route_key}/progress")
def route_lookback(route_key: str) -> dict[str, Any]:
    lookback = handover_service.route_lookback(route_key)
    if lookback is None:
        return {"ok": False, "message": f"巡护路线不存在：{route_key}", "lookback": None}
    return {"ok": True, **lookback}


@router.get("/route-progress")
def route_progress(request: Request) -> dict[str, Any]:
    key = request.query_params.get("route_id") or request.query_params.get("route_no") or "PATR-1622"
    lookback = handover_service.route_lookback(key)
    if lookback is None:
        return {"ok": False, "message": f"巡护路线不存在：{key}"}
    return {"ok": True, **lookback}
