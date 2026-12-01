"""巡护路线领域服务：核心业务 - 路线发布时自动生成任务单，串联界桩途经点。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class PatrolRouteService(BaseModuleService):
    MODULE = "patrol_route"
    ENTITY = "路线"
    OPERATION_TERM = "发布路线"
    ACTION_HOLD = None
    LIST_FIELDS = ["路线名称", "起止点位", "巡护频次", "负责河段", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["路线名称", "起止点位", "巡护频次"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"发布路线": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry, message = super()._run_action(entry_id, action, values=values, remark=remark)
        if entry and action == "发布路线":
            # 跨模块数据流：发布路线时自动生成任务派发单
            dispatch = store.auto_generate_dispatch(entry_id)
            if dispatch:
                message += "，已自动生成任务派发单"
        return entry, message

    def get_route_detail(self, route_id: int) -> dict[str, Any] | None:
        """获取路线详情，含关联的水样、物种、界桩途经点与巡护交接回执进度。"""
        route = store.find(self.MODULE, route_id)
        if route is None:
            return None
        detail = {
            "route": route,
            "samples": store.get_route_samples(route_id),
            "species": store.get_route_species(route_id),
            "waypoints": store.get_route_waypoints(route_id),
        }
        try:
            from app.services.handover import handover_service

            lookback = handover_service.route_lookback(route_id)
            if lookback is not None:
                detail["handover"] = {
                    "current_shift": lookback.get("current_shift"),
                    "stations": lookback.get("stations"),
                    "station_walkers": lookback.get("station_walkers"),
                    "checked_posts": lookback.get("checked_posts"),
                    "receipts": lookback.get("receipts"),
                    "segments": lookback.get("segments"),
                    "next_post": lookback.get("next_post"),
                    "next_bend": lookback.get("next_bend"),
                    "message": lookback.get("message"),
                }
        except Exception:  # 交接链路异常不应影响既有路线详情契约
            pass
        return detail