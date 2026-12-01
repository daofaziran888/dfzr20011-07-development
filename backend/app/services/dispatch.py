"""任务派发领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

「临时改班 / 改派班次」动作转入巡护交接领域服务，切换派发单的现行班次与接班人，
并同步未签收的交接回执；其余动作沿用基类状态流转。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.handover import REASSIGN_ACTIONS, handover_service


class DispatchService(BaseModuleService):
    MODULE = "dispatch"
    ENTITY = "任务单"
    OPERATION_TERM = "派发任务"
    ACTION_HOLD = None
    LIST_FIELDS = ["任务内容", "指派人员", "执行时段", "完成状态", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["任务内容", "指派人员", "执行时段"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "派发任务": "已确认", "提交确认": "待确认", "撤回记录": "已撤回",
        "临时改班": "已确认", "改派班次": "已确认", "切换班次": "已确认",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action in REASSIGN_ACTIONS:
            payload = dict(values or {})
            payload.setdefault("dispatch_id", entry_id)
            if remark and not payload.get("原因"):
                payload["原因"] = remark
            ok, message, data = handover_service.reassign_on_active(payload)
            if not ok:
                return None, message
            dispatch = (data or {}).get("dispatch")
            return dispatch or self.get_entry(entry_id), message
        return super()._run_action(entry_id, action, values=values, remark=remark)
