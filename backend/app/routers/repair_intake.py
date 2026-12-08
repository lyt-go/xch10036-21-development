"""维修接审流程专用路由：候补检索、出具接审单、领取与材料/施工闭环。

通用资源路由只覆盖标准 CRUD 模块；维修接审单的动作都带 request_id 幂等键，
且包含跨模块校验，因此独立成路由，业务判断全部在 RepairIntakeService 内。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.services.repair_intake import repair_intake_service

router = APIRouter(prefix="/api/repair-intake", tags=["维修接审"])


class IntakeCreatePayload(BaseModel):
    defect_id: int
    order_id: int
    foreman: str = ""
    request_id: str = Field(min_length=1)


class ClaimPayload(BaseModel):
    reviewer: str = ""
    request_id: str = Field(min_length=1)


class AcceptancePayload(BaseModel):
    batch_no: str = Field(min_length=1)
    request_id: str = Field(min_length=1)


class EvidencePayload(BaseModel):
    process: str = Field(min_length=1)
    new_batch: str = Field(min_length=1)
    submitter: str = ""
    request_id: str = Field(min_length=1)


class ReverifyPayload(BaseModel):
    reviewer: str = ""
    request_id: str = Field(min_length=1)


class PreparationPayload(BaseModel):
    foreman: str = ""
    request_id: str = Field(min_length=1)


class SiteCheckPayload(BaseModel):
    scope: str = Field(min_length=1)
    request_id: str = Field(min_length=1)


class MaterialIssuePayload(BaseModel):
    process: str = Field(min_length=1)
    batch_no: str = Field(min_length=1)
    request_id: str = Field(min_length=1)


class ReplacePayload(BaseModel):
    new_order_id: int
    request_id: str = Field(min_length=1)


@router.get("/candidates/{defect_id}")
def candidates(defect_id: int) -> dict[str, Any]:
    """按同桥同构件检索可承接该病害的候补施工单（含被排除项及原因）。"""
    return repair_intake_service.candidate_orders(defect_id)


@router.post("")
def create_intake(payload: IntakeCreatePayload) -> dict[str, Any]:
    """工长确认所选候补方案，出具维修接审单并落入维修待审清单。"""
    return repair_intake_service.create_intake(
        payload.defect_id, payload.order_id, payload.foreman, payload.request_id)


@router.get("/pending")
def pending_list() -> dict[str, Any]:
    """维修待审清单：待接审（未领取）的接审单。"""
    items = repair_intake_service.pending_review()
    return {"items": items, "total": len(items)}


@router.get("/list")
def intake_list(status: str | None = None) -> dict[str, Any]:
    """接审单全量/按状态清单。"""
    items = repair_intake_service.list_intakes(status)
    return {"items": items, "total": len(items)}


@router.get("/{intake_id}")
def intake_detail(intake_id: int) -> dict[str, Any]:
    entry = repair_intake_service.get_intake(intake_id)
    if entry is None:
        return {"ok": False, "message": f"接审单 {intake_id} 不存在", "entry": None}
    return {"ok": True, "entry": entry}


@router.post("/{intake_id}/claim")
def claim(intake_id: int, payload: ClaimPayload) -> dict[str, Any]:
    """复核员从待审清单领取接审。"""
    return repair_intake_service.claim_intake(intake_id, payload.reviewer, payload.request_id)


@router.post("/{intake_id}/material-acceptance")
def material_acceptance(intake_id: int, payload: AcceptancePayload) -> dict[str, Any]:
    """原复核员提交材料验收；批号失效时驳回并保留原接审来由。"""
    return repair_intake_service.submit_material_acceptance(
        intake_id, payload.batch_no, payload.request_id)


@router.post("/{intake_id}/supplement-evidence")
def supplement_evidence(intake_id: int, payload: EvidencePayload) -> dict[str, Any]:
    """送检人补传相同工序的新材料证据。"""
    return repair_intake_service.supplement_evidence(
        intake_id, payload.process, payload.new_batch, payload.submitter, payload.request_id)


@router.post("/{intake_id}/reverify")
def reverify(intake_id: int, payload: ReverifyPayload) -> dict[str, Any]:
    """后来补核：确认新材料批号资格。"""
    return repair_intake_service.reverify_material(intake_id, payload.reviewer, payload.request_id)


@router.post("/{intake_id}/next-reviewer")
def next_reviewer(intake_id: int, payload: ReverifyPayload) -> dict[str, Any]:
    """确认本次受理的下一位复核责任。"""
    return repair_intake_service.assign_next_reviewer(
        intake_id, payload.reviewer, payload.request_id)


@router.post("/{intake_id}/preparation")
def preparation(intake_id: int, payload: PreparationPayload) -> dict[str, Any]:
    """工长从原条目发起施工准备（材料资格待核也可领，实际材料不取用）。"""
    return repair_intake_service.start_preparation(
        intake_id, payload.foreman, payload.request_id)


@router.post("/{intake_id}/site-check")
def site_check(intake_id: int, payload: SiteCheckPayload) -> dict[str, Any]:
    """材料资格待核时领取合规的原范围现场校核。"""
    return repair_intake_service.request_site_check(intake_id, payload.scope, payload.request_id)


@router.post("/{intake_id}/approve")
def approve(intake_id: int, payload: ReverifyPayload) -> dict[str, Any]:
    """实际批准：材料资格确定后才能通过。"""
    return repair_intake_service.approve_intake(intake_id, payload.reviewer, payload.request_id)


@router.post("/{intake_id}/issue-material")
def issue_material(intake_id: int, payload: MaterialIssuePayload) -> dict[str, Any]:
    """领取实际施工材料：有效工序与合格材料批号双确定后才发放。"""
    return repair_intake_service.issue_construction_material(
        intake_id, payload.process, payload.batch_no, payload.request_id)


@router.post("/{intake_id}/replace-order")
def replace_order(intake_id: int, payload: ReplacePayload) -> dict[str, Any]:
    """尝试用未点选的候补（如 R-3）替换已选施工单（如 R-2），应被拒绝。"""
    return repair_intake_service.replace_order(
        intake_id, payload.new_order_id, payload.request_id)


@router.get("/{intake_id}/construction-status")
def construction_status(intake_id: int) -> dict[str, Any]:
    """病害页直接检查这次施工能否继续，并回显各阶段事件。"""
    return repair_intake_service.construction_status(intake_id)
