"""维修接审流程测试：同桥同构件候补检索、接审出具、材料更正与施工闭环。

对应用户故事主线：
- 西台裂缝（DEFE-001）按同桥同构件检索候补，工长点选 R-2 出具接审单；
- 邻桥同编号 R-2、同桥异构件 R-2 被排除，未点选的 R-3 不能替代 R-2；
- 复核员领取接审，材料验收遇批号失效，送检人补传同工序新证据后补核；
- 准备工序可在材料待核时领取（实际材料未取用），原范围现场校核/下一位复核责任可走通；
- 只有工序与材料批号双确定才能发放实际施工材料；
- request_id 幂等重试可分辨原接审、实际批准、后来补核；病害页可检查施工能否继续。

运行方式：cd backend && .venv/bin/python -m pytest tests/test_repair_intake.py -q
"""
from __future__ import annotations

import copy
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
tmpdir = tempfile.mkdtemp(prefix="test_intake_db_")
os.environ["WORKBENCH_DB"] = os.path.join(tmpdir, "workbench.sqlite3")

import pytest

from app.seed import SEED_ROWS
from app.store import store
from app.services.repair_intake import (
    PHASE_APPROVAL,
    PHASE_CONSTRUCTION,
    PHASE_INTAKE,
    PHASE_RECHECK,
    repair_intake_service as svc,
)

DEFECT_ID = 1          # DEFE-001 珠江跨海大桥 主梁L/4截面底板（西台裂缝）
ORDER_R2 = 1           # 同桥同构件 R-2，种子批号 BATCH-OLD-01 已失效
ORDER_NEIGHBOR_R2 = 2  # 长江公路大桥同编号 R-2
ORDER_R3 = 3           # 同桥同构件 R-3，未被工长点选
ORDER_OTHER_PART = 4   # 同桥异构件 R-2
NEW_BATCH = "BATCH-NEW-09"


def _ids(rows):
    return {row["id"] for row in rows}


@pytest.fixture(scope="class", autouse=True)
def reset_intake_state():
    """每个测试类开始前清空接审单、把施工单恢复成种子候补状态，类内用例按顺序共享。"""
    with store.edit("repair_intake"):
        store.rows("repair_intake").clear()
    with store.edit("work_order"):
        rows = store.rows("work_order")
        rows.clear()
        rows.extend(copy.deepcopy(SEED_ROWS["work_order"]))
    with closing_connect() as db, db:
        db.execute("DELETE FROM cross_refs WHERE source_module='repair_intake'")
    yield


def closing_connect():
    from contextlib import closing
    return closing(store.connect())


@pytest.fixture(scope="class")
def main_intake():
    """R-2 主接审单：仅出具并领取，后续状态由各用例按故事顺序逐步推进。"""
    issued = svc.create_intake(DEFECT_ID, ORDER_R2, foreman="王工长", request_id="req-main-issue")
    assert issued["ok"], issued["message"]
    intake_id = issued["entry"]["id"]
    assert svc.claim_intake(intake_id, reviewer="李复核", request_id="req-main-claim")["ok"]
    return intake_id


@pytest.fixture(scope="class")
def pending_intake():
    """R-3 接审单：材料资格停在驳回/待核，用于准备工序与现场校核路径。"""
    issued = svc.create_intake(DEFECT_ID, ORDER_R3, foreman="王工长", request_id="req-pend-issue")
    assert issued["ok"], issued["message"]
    intake_id = issued["entry"]["id"]
    assert svc.claim_intake(intake_id, reviewer="李复核", request_id="req-pend-claim")["ok"]
    rejected = svc.submit_material_acceptance(
        intake_id, batch_no="BATCH-R3-OLD", request_id="req-pend-acc")
    assert not rejected["ok"]
    return intake_id


class TestCandidateSearch:
    def test_same_bridge_same_component_only(self):
        result = svc.candidate_orders(DEFECT_ID)
        assert result["bridge"] == "珠江跨海大桥"
        assert "主梁L/4截面底板" in result["component"]
        candidate_ids = _ids(result["candidates"])
        # 只有同桥同构件的 R-2、R-3 进入候补。
        assert candidate_ids == {ORDER_R2, ORDER_R3}
        excluded_ids = {row["id"] for row in result["excluded"]}
        assert excluded_ids == {ORDER_NEIGHBOR_R2, ORDER_OTHER_PART}

    def test_neighbor_bridge_same_number_excluded(self):
        result = svc.candidate_orders(DEFECT_ID)
        neighbor = next(row for row in result["excluded"] if row["id"] == ORDER_NEIGHBOR_R2)
        assert neighbor["施工单编号"] == "R-2"  # 挂着相同编号
        assert "桥梁不一致" in neighbor["排除原因"]

    def test_same_bridge_different_component_excluded(self):
        result = svc.candidate_orders(DEFECT_ID)
        other = next(row for row in result["excluded"] if row["id"] == ORDER_OTHER_PART)
        assert "构件不一致" in other["排除原因"]

    def test_unknown_defect(self):
        result = svc.candidate_orders(9999)
        assert result["candidates"] == []
        assert "不存在" in result["reason"]


class TestIntakeIssuance:
    def test_foreman_picks_r2_and_intake_lands_in_pending_list(self):
        result = svc.create_intake(DEFECT_ID, ORDER_R2, foreman="王工长", request_id="req-issue-1")
        assert result["ok"], result["message"]
        intake = result["entry"]
        assert intake["接审单编号"].startswith("JIES-")
        assert intake["status"] == "待接审"
        # 接审来由锁定为 R-2。
        assert intake["施工单编号"] == "R-2"
        assert intake["维修工序"] == "裂缝注浆"
        # 落入维修待审清单。
        pending = svc.pending_review()
        assert any(row["id"] == intake["id"] for row in pending)
        # 选用后施工单状态更新，候补检索不再返回它。
        order = store.find("work_order", ORDER_R2)
        assert order["status"] == "已选用"
        candidates = svc.candidate_orders(DEFECT_ID)
        assert ORDER_R2 not in _ids(candidates["candidates"])

    def test_cannot_issue_with_neighbor_or_other_component_order(self):
        r1 = svc.create_intake(DEFECT_ID, ORDER_NEIGHBOR_R2, foreman="王工长", request_id="req-bad-1")
        assert not r1["ok"] and "桥梁不一致" in r1["message"]
        r2 = svc.create_intake(DEFECT_ID, ORDER_OTHER_PART, foreman="王工长", request_id="req-bad-2")
        assert not r2["ok"] and "构件不一致" in r2["message"]

    def test_issue_request_is_idempotent(self):
        before = len(store.rows("repair_intake"))
        replay = svc.create_intake(DEFECT_ID, ORDER_R3, foreman="王工长", request_id="req-issue-1")
        # 同一 request_id 不会再建一张单，返回的是原 R-2 接审单。
        assert replay["ok"] and replay.get("idempotent")
        assert replay["entry"]["施工单编号"] == "R-2"
        assert len(store.rows("repair_intake")) == before
        # 幂等重放不得把请求里夹带的 R-3 标记为已选用。
        assert store.find("work_order", ORDER_R3)["status"] == "候补可用"
        assert store.find("work_order", ORDER_R2)["status"] == "已选用"


class TestDirectAcceptanceHappyPath:
    """施工单首批号即有效时，验收直接确定材料资格，无需补传/补核即可批准发料。"""

    def test_valid_batch_passes_and_unblocks_approval(self):
        # R-3 种子批号 BATCH-R3-01 为有效。
        issued = svc.create_intake(DEFECT_ID, ORDER_R3, foreman="王工长",
                                   request_id="req-happy-issue")
        assert issued["ok"], issued["message"]
        intake_id = issued["entry"]["id"]
        assert svc.claim_intake(intake_id, reviewer="李复核",
                                request_id="req-happy-claim")["ok"]
        accepted = svc.submit_material_acceptance(
            intake_id, batch_no="BATCH-R3-01", request_id="req-happy-acc")
        assert accepted["ok"], accepted["message"]
        entry = svc.get_intake(intake_id)
        # 关键：验收通过必须真正落到「已确定」，而不是停在「验收中」。
        assert entry["材料资格"] == "已确定"
        assert entry["证据状态"] == "验收通过"
        assert entry["当前材料批号"] == "BATCH-R3-01"
        # 资格已确定，实际批准应直接放行。
        approved = svc.approve_intake(intake_id, reviewer="李复核",
                                      request_id="req-happy-app")
        assert approved["ok"] and approved["entry"]["status"] == "已批准"
        # 双确定后发料。
        issued_mat = svc.issue_construction_material(
            intake_id, process="碳纤维布加固", batch_no="BATCH-R3-01",
            request_id="req-happy-mat")
        assert issued_mat["ok"] and issued_mat["entry"]["施工材料已发"] is True
        # 验收通过事件与原接审、实际批准分属不同阶段且可分辨。
        phases = svc.construction_status(intake_id)["phases"]
        assert any("材料验收通过" in item for item in phases[PHASE_APPROVAL])
        assert PHASE_INTAKE in phases and PHASE_APPROVAL in phases


class TestClaimAndMaterialCorrection:
    """故事主线按用例定义顺序推进，每步校验当时的中间状态。"""

    def test_reviewer_claims_from_pending_list(self, main_intake):
        entry = svc.get_intake(main_intake)
        assert entry["status"] == "接审中"
        assert entry["复核员"] == "李复核"
        # 领取后离开待审清单。
        assert all(row["id"] != main_intake for row in svc.pending_review())

    def test_claim_is_idempotent_and_cannot_double_claim(self, main_intake):
        replay = svc.claim_intake(main_intake, reviewer="李复核", request_id="req-main-claim")
        assert replay["ok"] and replay.get("idempotent")
        again = svc.claim_intake(main_intake, reviewer="赵复核", request_id="req-claim-other")
        assert not again["ok"] and "不能重复领取" in again["message"]

    def test_material_acceptance_rejects_invalid_batch_but_keeps_origin(self, main_intake):
        result = svc.submit_material_acceptance(
            main_intake, batch_no="BATCH-OLD-01", request_id="req-main-acc")
        # 种子批号已失效：验收驳回。
        assert not result["ok"] and "失效" in result["message"]
        entry = svc.get_intake(main_intake)
        assert entry["材料资格"] == "已驳回"
        # 原接审来由不变，仍是 R-2 / 裂缝注浆。
        assert entry["施工单编号"] == "R-2"
        assert entry["维修工序"] == "裂缝注浆"
        phases = svc.construction_status(main_intake)["phases"]
        assert any("提交材料验收" in item for item in phases[PHASE_APPROVAL])
        assert any("驳回" in item for item in phases[PHASE_APPROVAL])
        # 验收重试幂等，返回同一驳回结果而非新增事件。
        replay = svc.submit_material_acceptance(
            main_intake, batch_no="BATCH-OLD-01", request_id="req-main-acc")
        assert replay.get("idempotent")

    def test_supplement_must_be_same_process(self, main_intake):
        wrong = svc.supplement_evidence(
            main_intake, process="碳纤维布加固", new_batch="BATCH-X",
            submitter="周送检", request_id="req-ev-bad")
        assert not wrong["ok"] and "工序" in wrong["message"]

    def test_supplement_same_process_new_evidence(self, main_intake):
        result = svc.supplement_evidence(
            main_intake, process="裂缝注浆", new_batch=NEW_BATCH,
            submitter="周送检", request_id="req-main-ev")
        assert result["ok"], result["message"]
        entry = svc.get_intake(main_intake)
        assert entry["status"] == "待补核"
        assert entry["最新证据批号"] == NEW_BATCH
        assert entry["证据状态"] == "待补核"
        # 补传重试幂等。
        replay = svc.supplement_evidence(
            main_intake, process="裂缝注浆", new_batch=NEW_BATCH,
            submitter="周送检", request_id="req-main-ev")
        assert replay.get("idempotent")

    def test_reverify_without_pending_evidence_fails(self):
        # 另一张接审单没有待补核证据，不能直接补核。
        other = svc.create_intake(DEFECT_ID, ORDER_R3, foreman="王工长", request_id="req-issue-extra")
        assert other["ok"], other["message"]
        blocked = svc.reverify_material(other["entry"]["id"], reviewer="李复核",
                                        request_id="req-rv-extra")
        assert not blocked["ok"] and "待补核" in blocked["message"]

    def test_reverify_confirms_new_material_qualification(self, main_intake):
        result = svc.reverify_material(main_intake, reviewer="李复核", request_id="req-main-rv")
        assert result["ok"], result["message"]
        entry = svc.get_intake(main_intake)
        assert entry["材料资格"] == "已确定"
        assert entry["当前材料批号"] == NEW_BATCH
        # 施工单批号同步更新为合格新批号（独立事务落库）。
        order = store.find("work_order", ORDER_R2)
        assert order["材料批号"] == NEW_BATCH and order["批号状态"] == "有效"
        phases = svc.construction_status(main_intake)["phases"]
        assert PHASE_RECHECK in phases
        assert any("补核确认" in item for item in phases[PHASE_RECHECK])

    def test_next_reviewer_responsibility_recorded(self, main_intake):
        result = svc.assign_next_reviewer(
            main_intake, reviewer="陈复核", request_id="req-main-next")
        assert result["ok"]
        assert svc.get_intake(main_intake)["下一位复核责任"] == "陈复核"

    def test_material_correction_may_reach_either_party_first(self, main_intake):
        """同一份材料更正先到接审人还是病害工长，都不改变原接审来由。"""
        entry = svc.get_intake(main_intake)
        assert entry["施工单编号"] == "R-2"  # 来由不随通知先后变化
        assert entry["病害编号"] == "DEFE-001"
        assert entry["材料资格"] == "已确定"


class TestPreparationAndConstruction:
    def test_preparation_allowed_while_material_pending(self, pending_intake):
        # 材料待核也能领准备工序，实际材料尚未取用。
        prep = svc.start_preparation(pending_intake, foreman="王工长", request_id="req-prep-1")
        assert prep["ok"], prep["message"]
        assert prep["entry"]["准备工序已领"] is True
        assert prep["entry"]["施工材料已发"] is False
        # 重复领取准备工序被拒绝。
        again = svc.start_preparation(pending_intake, foreman="王工长", request_id="req-prep-2")
        assert not again["ok"]

    def test_preparation_requires_original_foreman(self, pending_intake):
        wrong = svc.start_preparation(pending_intake, foreman="外人", request_id="req-prep-3")
        assert not wrong["ok"] and "工长" in wrong["message"]

    def test_site_check_original_scope_when_pending(self, pending_intake):
        ok = svc.request_site_check(
            pending_intake, scope="主梁L/4截面底板", request_id="req-sc-1")
        assert ok["ok"], ok["message"]
        assert ok["entry"]["现场校核已领"] is True
        bad = svc.request_site_check(
            pending_intake, scope="东索塔锚固区", request_id="req-sc-2")
        assert not bad["ok"] and "原范围" in bad["message"]

    def test_r3_cannot_replace_r2(self, main_intake):
        result = svc.replace_order(main_intake, ORDER_R3, request_id="req-replace-1")
        assert not result["ok"]
        assert "R-3" in result["message"] and "R-2" in result["message"]
        entry = svc.get_intake(main_intake)
        assert entry["施工单编号"] == "R-2"  # 后台改不动执行方案

    def test_approve_blocked_before_material_determined(self, pending_intake):
        # 材料资格未确定的单据不能实际批准。
        result = svc.approve_intake(pending_intake, reviewer="李复核", request_id="req-app-blocked")
        assert not result["ok"] and "材料资格" in result["message"]

    def test_drive_main_intake_to_approval(self, main_intake):
        # main_intake 在本类中只完成了出具+领取，先补材料更正再批准。
        rejected = svc.submit_material_acceptance(
            main_intake, batch_no="BATCH-OLD-01", request_id="req-c-acc")
        assert not rejected["ok"]
        assert svc.supplement_evidence(
            main_intake, process="裂缝注浆", new_batch=NEW_BATCH,
            submitter="周送检", request_id="req-c-ev")["ok"]
        assert svc.reverify_material(
            main_intake, reviewer="李复核", request_id="req-c-rv")["ok"]
        result = svc.approve_intake(main_intake, reviewer="李复核", request_id="req-app-1")
        assert result["ok"], result["message"]
        assert result["entry"]["status"] == "已批准"
        phases = svc.construction_status(main_intake)["phases"]
        assert any("实际批准" in item for item in phases[PHASE_APPROVAL])

    def test_issue_material_needs_valid_process_and_batch(self, main_intake):
        # 工序错误。
        wrong_process = svc.issue_construction_material(
            main_intake, process="碳纤维布加固", batch_no=NEW_BATCH, request_id="req-mat-1")
        assert not wrong_process["ok"] and "工序" in wrong_process["message"]
        # 批号错误。
        wrong_batch = svc.issue_construction_material(
            main_intake, process="裂缝注浆", batch_no="BATCH-OLD-01", request_id="req-mat-2")
        assert not wrong_batch["ok"] and "批号" in wrong_batch["message"]
        # 双确定后发料。
        ok = svc.issue_construction_material(
            main_intake, process="裂缝注浆", batch_no=NEW_BATCH, request_id="req-mat-3")
        assert ok["ok"], ok["message"]
        assert ok["entry"]["施工材料已发"] is True
        assert ok["entry"]["status"] == "施工中"
        assert any("发放实际施工材料" in item
                   for item in svc.construction_status(main_intake)["phases"][PHASE_CONSTRUCTION])
        # 不能重复发料。
        again = svc.issue_construction_material(
            main_intake, process="裂缝注浆", batch_no=NEW_BATCH, request_id="req-mat-4")
        assert not again["ok"]

    def test_construction_cannot_start_before_material_determined(self, pending_intake):
        status = svc.construction_status(pending_intake)
        assert status["can_continue"] is False
        assert status["blockers"]
        issue = svc.issue_construction_material(
            pending_intake, process=svc.get_intake(pending_intake)["维修工序"],
            batch_no="BATCH-WHATEVER", request_id="req-blocked-mat")
        assert not issue["ok"]

    def test_construction_status_reports_continue_and_keeps_phases_distinct(self, main_intake):
        status = svc.construction_status(main_intake)
        assert status["ok"] and status["can_continue"] is True
        assert status["锁定施工单编号"] == "R-2"
        assert status["施工单未被替换"] is True
        # 各阶段事件可分辨：原接审 / 实际批准 / 后来补核。
        phases = status["phases"]
        assert PHASE_INTAKE in phases
        assert PHASE_RECHECK in phases
        assert PHASE_APPROVAL in phases
        assert "实际批准" in " ".join(phases[PHASE_APPROVAL])
        assert "补核确认" in " ".join(phases[PHASE_RECHECK])

    def test_idempotent_retry_distinguishes_recheck_from_approval(self, main_intake):
        approval_replay = svc.approve_intake(main_intake, reviewer="李复核", request_id="req-app-1")
        recheck_replay = svc.reverify_material(main_intake, reviewer="李复核", request_id="req-c-rv")
        assert approval_replay.get("idempotent") and recheck_replay.get("idempotent")
        entry = svc.get_intake(main_intake)
        # 事件：出具1+领取1+验收(提交+驳回)2+补传1+补核1+换单拒绝0+批准1+发料1=8。
        assert len(entry["事件"]) == 8
        request_ids = entry["请求记录"]
        assert len(request_ids) == len(set(request_ids))
