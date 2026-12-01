"""污染事件领域服务：上报事件时自动创建整改督办单。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class PollutionService(BaseModuleService):
    MODULE = "pollution"
    ENTITY = "事件记录"
    OPERATION_TERM = "上报事件"
    ACTION_HOLD = None
    LIST_FIELDS = ["事件描述", "发现位置", "污染类型", "紧急程度", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["事件描述", "发现位置", "污染类型"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"上报事件": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry, message = super()._run_action(entry_id, action, values=values, remark=remark)
        if entry and action == "上报事件":
            # 跨模块数据流：上报污染事件时自动生成整改督办单
            rectify = store.create_rectify_from_pollution(entry_id)
            if rectify:
                message += "，已自动生成整改督办单"
        return entry, message

    def get_rectifications(self, pollution_id: int) -> list[dict[str, Any]]:
        """获取此污染事件关联的整改督办单。"""
        return store.get_pollution_rectifications(pollution_id)