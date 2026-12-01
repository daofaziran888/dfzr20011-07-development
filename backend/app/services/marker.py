"""界桩标识领域服务：界桩可作为巡护路线的途经点，支持手机端界桩签到。

「签到 / 界桩签到」动作转入巡护交接领域服务，生成永久归属实际巡护人的签到记录；
签到不改写界桩本身状态，也不改变历史归属。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.services.handover import CHECKIN_ACTIONS, handover_service


class MarkerService(BaseModuleService):
    MODULE = "marker"
    ENTITY = "界桩"
    OPERATION_TERM = "登记界桩"
    ACTION_HOLD = None
    LIST_FIELDS = ["界桩编号", "经纬度", "设置日期", "维护状态", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["界桩编号", "经纬度", "设置日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记界桩": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def add_to_route(self, marker_id: int, route_id: int) -> bool:
        """将界桩添加为巡护路线的途经点。"""
        marker = store.find(self.MODULE, marker_id)
        route = store.find("patrol_route", route_id)
        if marker is None or route is None:
            return False
        store.link_marker_to_route(marker_id, route_id)
        return True

    def _run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action in CHECKIN_ACTIONS:
            payload = dict(values or {})
            payload.setdefault("marker_id", entry_id)
            marker = store.find(self.MODULE, entry_id)
            if marker is not None:
                payload.setdefault("签到人", marker.get("负责人"))
                payload.setdefault("桩号", marker.get("桩号") or marker.get("界桩编号"))
            if remark and not payload.get("备注说明"):
                payload["备注说明"] = remark
            ok, message, data = handover_service.checkin_on_active(payload)
            if not ok:
                return None, message
            # 动作结果返回签到记录，便于通用动作接口回显
            return (data or {}).get("checkin") or marker, message
        return super()._run_action(entry_id, action, values=values, remark=remark)
