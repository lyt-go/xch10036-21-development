"""维修接审单领域服务：候补施工单检索、接审出具与复核/施工闭环。

流程角色与不变量：
- 工长在病害办理页按「同桥同构件」检索候补施工单，确认后出具维修接审单，
  接审来由（病害、桥梁、构件、施工单编号、工序）在出具时锁定，后续不可改。
- 复核员从维修待审清单领取接审；邻桥同编号施工单、同桥异构件施工单不参与检索；
  未被工长点选的候补（如 R-3）不能替代已选施工单（如 R-2）。
- 材料验收可被驳回（批号失效），送检人补传同工序新证据后走补核；
  原接审、实际批准、后来补核分别以不同阶段事件留痕，重试按 request_id 幂等可分辨。
- 材料资格待核时工长可领准备工序、原范围现场校核，或确认下一位复核责任；
  只有工序有效且材料批号合格确定后，才能领取实际施工材料。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

MODULE = "repair_intake"
WORK_ORDER_MODULE = "work_order"
DEFECT_MODULE = "defect_record"

# 流程阶段：重试/回溯时可据此分辨原接审、实际批准、后来补核等不同环节。
PHASE_INTAKE = "原接审"
PHASE_PREPARATION = "施工准备"
PHASE_APPROVAL = "实际批准"
PHASE_RECHECK = "后来补核"
PHASE_CONSTRUCTION = "施工实施"

INTAKE_STATUSES = ["待接审", "接审中", "待材料验收", "待补核", "已批准", "施工中", "已完工"]


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _next_intake_no(rows: list[dict[str, Any]]) -> str:
    max_seq = 0
    for row in rows:
        no = str(row.get("接审单编号", ""))
        if no.startswith("JIES-"):
            try:
                max_seq = max(max_seq, int(no.split("-", 1)[1]))
            except ValueError:
                continue
    return f"JIES-{max_seq + 1:03d}"


def _component_overlap(defect_position: str, order_position: str) -> bool:
    """构件位置是否一致：取至少 4 个字的公共片段，避免「主梁」这类泛称误匹配。"""
    defect_position = defect_position or ""
    order_position = order_position or ""
    if not defect_position or not order_position:
        return False
    if defect_position in order_position or order_position in defect_position:
        return True
    window = min(4, len(defect_position), len(order_position))
    for i in range(len(defect_position) - window + 1):
        if defect_position[i:i + window] in order_position:
            return True
    return False


class RepairIntakeService:
    """维修接审单流程服务；写操作全部在 store.edit 事务内完成并带 request_id 幂等。"""

    MODULE = MODULE
    ENTITY = "维修接审单"
    STATUS_ORDER = INTAKE_STATUSES

    # ---------- 查询 ----------

    def candidate_orders(self, defect_id: int) -> dict[str, Any]:
        """按同桥同构件检索可承接该病害处置的候补施工单。"""
        defect = store.find(DEFECT_MODULE, defect_id)
        if defect is None:
            return {"defect": None, "bridge": "", "component": "", "candidates": [],
                    "excluded": [], "reason": f"病害记录 {defect_id} 不存在"}
        bridge = str(defect.get("对应桥梁", ""))
        component = str(defect.get("发现位置", ""))
        candidates, excluded = [], []
        for order in store.rows(WORK_ORDER_MODULE):
            reason = self._exclude_reason(order, bridge, component)
            if reason:
                excluded.append({**self._order_brief(order), "排除原因": reason})
            else:
                candidates.append(self._order_brief(order))
        return {
            "defect": {"id": defect["id"], "病害编号": defect.get("病害编号"),
                       "对应桥梁": bridge, "发现位置": component,
                       "病害类型": defect.get("病害类型"), "status": defect.get("status")},
            "bridge": bridge,
            "component": component,
            "candidates": candidates,
            "excluded": excluded,
            "reason": "",
        }

    @staticmethod
    def _exclude_reason(order: dict[str, Any], bridge: str, component: str) -> str:
        if order.get("status") in ("已选用", "施工中", "已完工", "已停用"):
            return "施工单已被选用或停用，不再是候补"
        if str(order.get("桥梁名称", "")) != bridge:
            return "桥梁不一致：邻桥施工单不参与本病害受理"
        if not _component_overlap(component, str(order.get("构件位置", ""))):
            return "构件不一致：非同构件施工单不能承接该病害"
        return ""

    @staticmethod
    def _order_brief(order: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": order["id"],
            "施工单编号": order.get("施工单编号"),
            "桥梁名称": order.get("桥梁名称"),
            "构件位置": order.get("构件位置"),
            "维修工序": order.get("维修工序"),
            "材料批号": order.get("材料批号"),
            "批号状态": order.get("批号状态"),
            "施工单位": order.get("施工单位"),
            "status": order.get("status"),
        }

    def list_intakes(self, status: str | None = None) -> list[dict[str, Any]]:
        """维修待审/全量清单。"""
        rows = store.rows(MODULE)
        if status:
            rows = [row for row in rows if row.get("status") == status]
        return rows

    def pending_review(self) -> list[dict[str, Any]]:
        """维修待审清单：待接审（未领取）的接审单。"""
        return [row for row in store.rows(MODULE) if row.get("status") == "待接审"]

    def get_intake(self, intake_id: int) -> dict[str, Any] | None:
        return store.find(MODULE, intake_id)

    # ---------- 出具接审单 ----------

    def create_intake(self, defect_id: int, order_id: int, foreman: str,
                      request_id: str) -> dict[str, Any]:
        with store.edit(MODULE):
            result = self._create_intake(defect_id, order_id, foreman, request_id)
        if result.get("ok") and not result.get("idempotent"):
            # 仅在真正新建接审单时标记施工单；幂等重放不得改动任何施工单状态。
            with store.edit(WORK_ORDER_MODULE):
                order = store.find(WORK_ORDER_MODULE, order_id)
                if order is not None and order.get("status") == "候补可用":
                    order["status"] = "已选用"
        return result

    def _create_intake(self, defect_id: int, order_id: int, foreman: str,
                       request_id: str) -> dict[str, Any]:
        duplicate = self._find_request(request_id)
        if duplicate is not None:
            return self._replay(duplicate, "相同 request_id 的出具请求已处理，返回原接审单")
        defect = store.find(DEFECT_MODULE, defect_id)
        if defect is None:
            return self._fail(f"病害记录 {defect_id} 不存在")
        order = store.find(WORK_ORDER_MODULE, order_id)
        if order is None:
            return self._fail(f"施工单 {order_id} 不存在")
        reason = self._exclude_reason(order, str(defect.get("对应桥梁", "")),
                                      str(defect.get("发现位置", "")))
        if reason:
            return self._fail(f"该施工单不能承接此病害：{reason}")
        rows = store.rows(MODULE)
        locked = next((row for row in rows
                       if row.get("施工单id") == order_id and row.get("status") != "已完工"),
                      None)
        if locked is not None:
            return self._fail(
                f"施工单 {order.get('施工单编号')} 已由接审单 {locked.get('接审单编号')} 选用，不能重复出具")
        entry = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            "接审单编号": _next_intake_no(rows),
            "status": "待接审",
            "pending": True,
            "abnormal": False,
            "病害id": defect_id,
            "病害编号": defect.get("病害编号"),
            "桥梁名称": defect.get("对应桥梁"),
            "构件位置": defect.get("发现位置"),
            "施工单id": order_id,
            "施工单编号": order.get("施工单编号"),
            "维修工序": order.get("维修工序"),
            "工长": foreman or defect.get("记录人") or "",
            "复核员": "",
            # 材料资格随验收/补核推进，独立于接审状态。
            "材料资格": "待验收",
            "当前材料批号": order.get("材料批号"),
            "最新证据批号": "",
            "证据状态": "",
            "准备工序已领": False,
            "现场校核已领": False,
            "施工材料已发": False,
            "材料发放批号": "",
            "下一位复核责任": "",
            "请求记录": [request_id],
            "事件": [self._event(PHASE_INTAKE, "出具维修接审单", request_id, {
                "施工单编号": order.get("施工单编号"),
                "维修工序": order.get("维修工序"),
                "初始材料批号": order.get("材料批号"),
                "工长": foreman or defect.get("记录人") or "",
            })],
        }
        rows.append(entry)
        store.add_cross_ref(MODULE, entry["id"], DEFECT_MODULE, defect_id, "intake_to_defect")
        store.add_cross_ref(MODULE, entry["id"], WORK_ORDER_MODULE, order_id, "intake_to_order")
        return {"ok": True, "message": f"接审单 {entry['接审单编号']} 已进入维修待审清单",
                "entry": entry, "request_id": request_id}

    # ---------- 领取接审 ----------

    def claim_intake(self, intake_id: int, reviewer: str, request_id: str) -> dict[str, Any]:
        with store.edit(MODULE):
            entry, message = self._locate(intake_id)
            if entry is None:
                return self._fail(message)
            duplicate = self._duplicate(entry, request_id)
            if duplicate is not None:
                return self._replay(duplicate, "相同 request_id 的领取请求已处理")
            if entry["status"] != "待接审":
                return self._fail(f"接审单当前状态为{entry['status']}，不在待审清单，不能重复领取")
            entry["status"] = "接审中"
            entry["复核员"] = reviewer
            self._append(entry, PHASE_INTAKE, "复核员领取接审", request_id, {"复核员": reviewer})
            return self._ok(entry, f"复核员 {reviewer} 已领取接审单 {entry['接审单编号']}", request_id)

    # ---------- 材料验收（原复核员提交，批号可能失效） ----------

    def submit_material_acceptance(self, intake_id: int, batch_no: str,
                                   request_id: str) -> dict[str, Any]:
        with store.edit(MODULE):
            entry, message = self._locate(intake_id)
            if entry is None:
                return self._fail(message)
            duplicate = self._duplicate(entry, request_id)
            if duplicate is not None:
                return self._replay(duplicate, "相同 request_id 的材料验收请求已处理")
            if entry["status"] not in ("接审中", "待材料验收", "待补核"):
                return self._fail(f"接审单当前状态为{entry['status']}，不能提交材料验收")
            entry["status"] = "待材料验收"
            entry["当前材料批号"] = batch_no
            entry["材料资格"] = "验收中"
            entry["证据状态"] = "待判定"
            self._append(entry, PHASE_APPROVAL, "提交材料验收", request_id, {"材料批号": batch_no})
            order = store.find(WORK_ORDER_MODULE, entry["施工单id"])
            order_valid = order is not None and order.get("批号状态") == "有效" \
                and str(order.get("材料批号", "")) == batch_no
            if order_valid:
                entry["材料资格"] = "已确定"
                entry["证据状态"] = "验收通过"
                entry["abnormal"] = False
                self._append(entry, PHASE_APPROVAL, "材料验收通过", request_id,
                             {"合格批号": batch_no})
                return self._ok(entry, f"材料批号 {batch_no} 验收通过，材料资格确定", request_id)
            # 批号失效：驳回并留痕，接审来由不变。
            entry["材料资格"] = "已驳回"
            entry["证据状态"] = "批号失效"
            entry["pending"] = True
            entry["abnormal"] = True
            self._append(entry, PHASE_APPROVAL, "材料验收驳回（批号失效）", request_id,
                         {"失效批号": batch_no})
            return {"ok": False,
                    "message": f"材料批号 {batch_no} 已失效，验收驳回，请补传同工序新证据",
                    "entry": entry, "request_id": request_id}

    # ---------- 送检人补传同工序新证据 ----------

    def supplement_evidence(self, intake_id: int, process: str, new_batch: str,
                            submitter: str, request_id: str) -> dict[str, Any]:
        with store.edit(MODULE):
            entry, message = self._locate(intake_id)
            if entry is None:
                return self._fail(message)
            duplicate = self._duplicate(entry, request_id)
            if duplicate is not None:
                return self._replay(duplicate, "相同 request_id 的补传请求已处理")
            if process != entry.get("维修工序"):
                return self._fail(
                    f"证据工序「{process}」与接审单工序「{entry.get('维修工序')}」不一致，"
                    "只能补传相同工序的新证据")
            if not new_batch:
                return self._fail("缺少新材料批号，无法补传证据")
            entry["status"] = "待补核"
            entry["最新证据批号"] = new_batch
            entry["证据状态"] = "待补核"
            entry["材料资格"] = "待补核"
            self._append(entry, PHASE_RECHECK, "补传同工序新材料证据", request_id, {
                "维修工序": process, "新证据批号": new_batch, "送检人": submitter})
            return self._ok(entry, f"新证据（批号 {new_batch}）已补传，等待补核", request_id)

    # ---------- 后来补核：确认新材料资格 ----------

    def reverify_material(self, intake_id: int, reviewer: str,
                          request_id: str) -> dict[str, Any]:
        with store.edit(MODULE):
            entry, message = self._locate(intake_id)
            if entry is None:
                return self._fail(message)
            duplicate = self._duplicate(entry, request_id)
            if duplicate is not None:
                return self._replay(duplicate, "相同 request_id 的补核请求已处理")
            if entry.get("证据状态") != "待补核" or not entry.get("最新证据批号"):
                return self._fail("没有待补核的新证据，不能执行补核确认")
            new_batch = entry["最新证据批号"]
            entry["材料资格"] = "已确定"
            entry["证据状态"] = "补核通过"
            entry["当前材料批号"] = new_batch
            entry["abnormal"] = False
            entry["下一位复核责任"] = reviewer
            self._append(entry, PHASE_RECHECK, "补核确认新材料资格", request_id,
                         {"复核员": reviewer, "合格批号": new_batch})
        # 跨模块更新放在独立事务：repair_intake 事务内读到的施工单是快照副本，
        # 直接改不会落库，必须另开 work_order 写事务。
        with store.edit(WORK_ORDER_MODULE):
            order = store.find(WORK_ORDER_MODULE, entry["施工单id"])
            if order is not None:
                order["材料批号"] = new_batch
                order["批号状态"] = "有效"
        return self._ok(store.find(MODULE, intake_id),
                        f"补核通过，材料批号 {new_batch} 资格确定", request_id)

    # ---------- 下一位复核责任 ----------

    def assign_next_reviewer(self, intake_id: int, reviewer: str,
                             request_id: str) -> dict[str, Any]:
        with store.edit(MODULE):
            entry, message = self._locate(intake_id)
            if entry is None:
                return self._fail(message)
            duplicate = self._duplicate(entry, request_id)
            if duplicate is not None:
                return self._replay(duplicate, "相同 request_id 的复核责任指派已处理")
            entry["下一位复核责任"] = reviewer
            self._append(entry, PHASE_RECHECK, "确认本次受理的下一位复核责任", request_id,
                         {"下一位复核员": reviewer})
            return self._ok(entry, f"下一位复核责任已确认：{reviewer}", request_id)

    # ---------- 工长：施工准备工序 ----------

    def start_preparation(self, intake_id: int, foreman: str,
                          request_id: str) -> dict[str, Any]:
        with store.edit(MODULE):
            entry, message = self._locate(intake_id)
            if entry is None:
                return self._fail(message)
            duplicate = self._duplicate(entry, request_id)
            if duplicate is not None:
                return self._replay(duplicate, "相同 request_id 的准备工序请求已处理")
            if foreman and entry.get("工长") and foreman != entry.get("工长"):
                return self._fail("只有该病害的工长能从原条目发起施工准备")
            if entry["准备工序已领"]:
                return self._fail("西台准备工序已领取，不能重复领料")
            entry["准备工序已领"] = True
            if entry["status"] in ("待接审", "接审中", "待材料验收", "待补核"):
                entry["status"] = "待材料验收" if entry["材料资格"] != "待补核" else "待补核"
            self._append(entry, PHASE_PREPARATION, "领取西台准备工序", request_id,
                         {"材料资格": entry["材料资格"], "实际材料取用": "否"})
            return self._ok(entry, "准备工序已领取（实际材料尚未取用，不依赖材料资格）", request_id)

    # ---------- 工长：原范围现场校核（材料资格待核时的合规路径） ----------

    def request_site_check(self, intake_id: int, scope: str,
                           request_id: str) -> dict[str, Any]:
        with store.edit(MODULE):
            entry, message = self._locate(intake_id)
            if entry is None:
                return self._fail(message)
            duplicate = self._duplicate(entry, request_id)
            if duplicate is not None:
                return self._replay(duplicate, "相同 request_id 的现场校核请求已处理")
            if entry["材料资格"] not in ("待验收", "验收中", "已驳回", "待补核"):
                return self._fail(f"材料资格为{entry['材料资格']}，无需再申请现场校核")
            original_scope = str(entry.get("构件位置", ""))
            if not scope or (scope not in original_scope and original_scope not in scope):
                return self._fail("现场校核范围必须与本次受理的原范围一致")
            entry["现场校核已领"] = True
            self._append(entry, PHASE_PREPARATION, "领取原范围现场校核", request_id,
                         {"校核范围": scope or original_scope})
            return self._ok(entry, "合规的原范围现场校核已发放", request_id)

    # ---------- 实际批准 ----------

    def approve_intake(self, intake_id: int, reviewer: str,
                       request_id: str) -> dict[str, Any]:
        with store.edit(MODULE):
            entry, message = self._locate(intake_id)
            if entry is None:
                return self._fail(message)
            duplicate = self._duplicate(entry, request_id)
            if duplicate is not None:
                return self._replay(duplicate, "相同 request_id 的批准请求已处理")
            if entry["材料资格"] != "已确定":
                return self._fail(
                    f"材料资格为{entry['材料资格']}，未确定前不能实际批准接审单")
            entry["status"] = "已批准"
            entry["pending"] = False
            if reviewer:
                entry["复核员"] = reviewer
            self._append(entry, PHASE_APPROVAL, "实际批准接审", request_id,
                         {"复核员": reviewer or entry.get("复核员"),
                          "材料批号": entry.get("当前材料批号")})
            order_id = entry["施工单id"]
        with store.edit(WORK_ORDER_MODULE):
            order = store.find(WORK_ORDER_MODULE, order_id)
            if order is not None:
                order["status"] = "已批准"
        return self._ok(store.find(MODULE, intake_id),
                        f"接审单 {store.find(MODULE, intake_id)['接审单编号']} 已实际批准",
                        request_id)

    # ---------- 施工材料发放：工序有效 + 材料批号合格双确定 ----------

    def issue_construction_material(self, intake_id: int, process: str,
                                    batch_no: str, request_id: str) -> dict[str, Any]:
        with store.edit(MODULE):
            entry, message = self._locate(intake_id)
            if entry is None:
                return self._fail(message)
            duplicate = self._duplicate(entry, request_id)
            if duplicate is not None:
                return self._replay(duplicate, "相同 request_id 的发料请求已处理")
            if entry.get("施工材料已发"):
                return self._fail("实际施工材料已发放，不能重复领取")
            if entry["材料资格"] != "已确定":
                return self._fail("材料批号资格尚未确定，不能领取实际施工材料")
            if process != entry.get("维修工序"):
                return self._fail(
                    f"工序「{process}」不是接审单锁定的有效工序「{entry.get('维修工序')}」")
            if batch_no != entry.get("当前材料批号"):
                return self._fail(
                    f"材料批号 {batch_no} 与已确定的合格批号 {entry.get('当前材料批号')} 不一致")
            entry["施工材料已发"] = True
            entry["材料发放批号"] = batch_no
            entry["status"] = "施工中"
            self._append(entry, PHASE_CONSTRUCTION, "发放实际施工材料", request_id,
                         {"维修工序": process, "材料批号": batch_no})
            order_id = entry["施工单id"]
        with store.edit(WORK_ORDER_MODULE):
            order = store.find(WORK_ORDER_MODULE, order_id)
            if order is not None:
                order["status"] = "施工中"
        return self._ok(store.find(MODULE, intake_id),
                        f"实际施工材料已发放（{process} / {batch_no}）", request_id)

    # ---------- R-3 替代 R-2：显式拒绝 ----------

    def replace_order(self, intake_id: int, new_order_id: int,
                      request_id: str) -> dict[str, Any]:
        with store.edit(MODULE):
            entry, message = self._locate(intake_id)
            if entry is None:
                return self._fail(message)
            duplicate = self._duplicate(entry, request_id)
            if duplicate is not None:
                return self._replay(duplicate, "相同 request_id 的换单请求已处理")
            target = store.find(WORK_ORDER_MODULE, new_order_id)
            if target is None:
                return self._fail(f"施工单 {new_order_id} 不存在")
            return self._fail(
                f"接审单已锁定施工单 {entry.get('施工单编号')}；"
                f"未被工长点选的候补 {target.get('施工单编号')} 不能替代，"
                "后台不得改写执行方案")

    # ---------- 病害页：直接检查这次施工能否继续 ----------

    def construction_status(self, intake_id: int) -> dict[str, Any]:
        entry = store.find(MODULE, intake_id)
        if entry is None:
            return {"ok": False, "message": f"接审单 {intake_id} 不存在", "can_continue": False}
        process_ready = bool(entry.get("维修工序"))
        material_ready = entry.get("材料资格") == "已确定"
        can_continue = process_ready and material_ready
        blockers = []
        if not process_ready:
            blockers.append("有效工序未确定")
        if not material_ready:
            blockers.append(f"材料批号资格未确定（当前：{entry.get('材料资格')}）")
        locked_order = store.find(WORK_ORDER_MODULE, entry["施工单id"])
        return {
            "ok": True,
            "can_continue": can_continue,
            "接审单编号": entry.get("接审单编号"),
            "status": entry.get("status"),
            "锁定施工单编号": entry.get("施工单编号"),
            "锁定维修工序": entry.get("维修工序"),
            "材料资格": entry.get("材料资格"),
            "当前材料批号": entry.get("当前材料批号"),
            "准备工序已领": entry.get("准备工序已领"),
            "现场校核已领": entry.get("现场校核已领"),
            "施工材料已发": entry.get("施工材料已发"),
            "下一位复核责任": entry.get("下一位复核责任"),
            "blockers": blockers,
            "施工单未被替换": locked_order is not None
            and locked_order.get("施工单编号") == entry.get("施工单编号"),
            "phases": self._phase_summary(entry),
        }

    # ---------- 内部工具 ----------

    def _locate(self, intake_id: int) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(MODULE, intake_id)
        if entry is None:
            return None, f"接审单 {intake_id} 不存在或已归档"
        return entry, ""

    def _find_request(self, request_id: str) -> dict[str, Any] | None:
        if not request_id:
            return None
        return next((row for row in store.rows(MODULE)
                     if request_id in row.get("请求记录", [])), None)

    @staticmethod
    def _duplicate(entry: dict[str, Any], request_id: str) -> dict[str, Any] | None:
        if request_id and request_id in entry.get("请求记录", []):
            return entry
        return None

    @staticmethod
    def _event(phase: str, action: str, request_id: str,
               detail: dict[str, Any]) -> dict[str, Any]:
        return {"阶段": phase, "动作": action, "request_id": request_id,
                "时间": _now(), "明细": detail}

    def _append(self, entry: dict[str, Any], phase: str, action: str,
                request_id: str, detail: dict[str, Any]) -> None:
        entry.setdefault("事件", []).append(self._event(phase, action, request_id, detail))
        if request_id and request_id not in entry.setdefault("请求记录", []):
            entry["请求记录"].append(request_id)

    @staticmethod
    def _phase_summary(entry: dict[str, Any]) -> dict[str, list[str]]:
        summary: dict[str, list[str]] = {}
        for event in entry.get("事件", []):
            summary.setdefault(event["阶段"], []).append(
                f"{event['时间']} {event['动作']}（{event['request_id']}）")
        return summary

    @staticmethod
    def _fail(message: str) -> dict[str, Any]:
        return {"ok": False, "message": message, "entry": None, "request_id": ""}

    def _ok(self, entry: dict[str, Any], message: str, request_id: str) -> dict[str, Any]:
        return {"ok": True, "message": message, "entry": entry, "request_id": request_id}

    def _replay(self, entry: dict[str, Any], message: str) -> dict[str, Any]:
        return {"ok": True, "message": message, "entry": entry, "idempotent": True}


repair_intake_service = RepairIntakeService()
