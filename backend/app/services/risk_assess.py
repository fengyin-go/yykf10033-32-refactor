"""风险评估领域服务：复核通过后自动触发审批流程创建。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class RiskAssessService(BaseModuleService):
    MODULE = "risk_assess"
    ENTITY = "评估单"
    OPERATION_TERM = "复核评估"
    LIST_FIELDS = ["关联申请", "信用评分", "收入负债比", "抵押物估值", "评估结论", "评估人员", "评估日期", "备注说明"]
    REQUIRED_FIELDS = ["关联申请", "信用评分", "收入负债比"]
    STATUS_ORDER = ["草稿", "待复核", "已复核", "已退回"]
    ACTION_RULES = {"复核评估": "已复核", "退回重评": "草稿", "上报审批": "已复核"}
    NEGATIVE_ACTIONS = []

    def run_action(
        self,
        entry_id: int,
        action: str,
        request_id: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        # 未经确认的上报任务（草稿/待复核）不能直接冒充「已复核」去派发审批，
        # 否则风评里的原任务就成了审批待办。必须先完成复核。
        if action not in self.ACTION_RULES:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        result = super().run_action(entry_id, action, request_id)
        entry, msg = result
        if entry is not None and action in ("复核评估", "上报审批") and entry.get("status") == "已复核":
            from app.services.data_flow import run_flow_for_action
            run_flow_for_action(self.MODULE, entry_id, entry.get("status", ""),
                                request_id=request_id)
        return result
