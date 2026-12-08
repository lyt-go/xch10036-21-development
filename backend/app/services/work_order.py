"""施工单领域服务：可承接病害处置的候补维修方案载体。

施工单本身沿用通用登记/动作骨架；候补检索、接审出具等跨模块流程
统一放在 repair_intake 服务中，避免状态流转散落到路由层。
"""
from __future__ import annotations

from app.services.base import BaseModuleService


class WorkOrderService(BaseModuleService):
    MODULE = "work_order"
    ENTITY = "施工单"
    OPERATION_TERM = "登记施工单"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "施工单编号", "桥梁名称", "构件位置", "维修工序",
        "材料批号", "批号状态", "关联病害编号", "施工单位", "备注说明",
    ]
    REQUIRED_FIELDS = ["施工单编号", "桥梁名称", "构件位置", "维修工序"]
    STATUS_ORDER = ["候补可用", "已选用", "已批准", "施工中", "已完工", "已停用"]
    ACTION_RULES = {
        "标记选用": "已选用",
        "批准施工": "已批准",
        "开始施工": "施工中",
        "施工完成": "已完工",
        "停用施工单": "已停用",
    }
    NEGATIVE_ACTIONS = []
