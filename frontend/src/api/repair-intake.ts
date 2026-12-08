/** 维修接审流程接口：候补检索、出具接审单、领取、材料更正与施工闭环。 */
import { request } from './client'

export type CandidateOrder = {
  id: number
  施工单编号: string
  桥梁名称: string
  构件位置: string
  维修工序: string
  材料批号: string
  批号状态: string
  施工单位: string
  status: string
  排除原因?: string
}

export type CandidateResult = {
  defect: { id: number; 病害编号: string; 对应桥梁: string; 发现位置: string; 病害类型: string; status: string } | null
  bridge: string
  component: string
  candidates: CandidateOrder[]
  excluded: CandidateOrder[]
  reason: string
}

export type IntakeEvent = {
  阶段: string
  动作: string
  request_id: string
  时间: string
  明细: Record<string, string>
}

export type IntakeRow = {
  id: number
  接审单编号: string
  status: string
  pending: boolean
  abnormal: boolean
  病害编号: string
  桥梁名称: string
  构件位置: string
  施工单编号: string
  维修工序: string
  工长: string
  复核员: string
  材料资格: string
  当前材料批号: string
  最新证据批号: string
  证据状态: string
  准备工序已领: boolean
  现场校核已领: boolean
  施工材料已发: boolean
  材料发放批号: string
  下一位复核责任: string
  请求记录: string[]
  事件: IntakeEvent[]
}

export type IntakeActionResult = {
  ok: boolean
  message: string
  entry: IntakeRow | null
  request_id?: string
  idempotent?: boolean
}

export type ConstructionStatus = {
  ok: boolean
  message?: string
  can_continue: boolean
  接审单编号?: string
  status?: string
  锁定施工单编号?: string
  锁定维修工序?: string
  材料资格?: string
  当前材料批号?: string
  准备工序已领?: boolean
  现场校核已领?: boolean
  施工材料已发?: boolean
  下一位复核责任?: string
  blockers: string[]
  施工单未被替换?: boolean
  phases: Record<string, string[]>
}

async function postJson<T>(path: string, body: Record<string, unknown>): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  if (!response.ok) throw new Error(`接口返回 ${response.status}，操作未生效`)
  return (await response.json()) as T
}

/** 生成幂等键：审核响应中断后重试，后端据此识别为同一请求。 */
export function newRequestId(prefix: string): string {
  const random = Math.random().toString(36).slice(2, 8)
  return `${prefix}-${Date.now().toString(36)}-${random}`
}

export async function fetchCandidates(defectId: number): Promise<CandidateResult> {
  const response = await request(`/api/repair-intake/candidates/${defectId}`)
  if (!response.ok) throw new Error('候补施工单检索失败')
  return await response.json()
}

export function createIntake(
  defectId: number,
  orderId: number,
  foreman: string,
  requestId: string,
): Promise<IntakeActionResult> {
  return postJson('/api/repair-intake', {
    defect_id: defectId,
    order_id: orderId,
    foreman,
    request_id: requestId,
  })
}

export async function fetchPendingIntakes(): Promise<IntakeRow[]> {
  const response = await request('/api/repair-intake/pending')
  if (!response.ok) throw new Error('维修待审清单读取失败')
  const result = (await response.json()) as { items: IntakeRow[]; total: number }
  return result.items
}

export async function fetchIntakes(status?: string): Promise<IntakeRow[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : ''
  const response = await request(`/api/repair-intake/list${query}`)
  if (!response.ok) throw new Error('接审单清单读取失败')
  const result = (await response.json()) as { items: IntakeRow[]; total: number }
  return result.items
}

export function claimIntake(
  intakeId: number,
  reviewer: string,
  requestId: string,
): Promise<IntakeActionResult> {
  return postJson(`/api/repair-intake/${intakeId}/claim`, { reviewer, request_id: requestId })
}

export function submitMaterialAcceptance(
  intakeId: number,
  batchNo: string,
  requestId: string,
): Promise<IntakeActionResult> {
  return postJson(`/api/repair-intake/${intakeId}/material-acceptance`, {
    batch_no: batchNo,
    request_id: requestId,
  })
}

export function supplementEvidence(
  intakeId: number,
  process: string,
  newBatch: string,
  submitter: string,
  requestId: string,
): Promise<IntakeActionResult> {
  return postJson(`/api/repair-intake/${intakeId}/supplement-evidence`, {
    process,
    new_batch: newBatch,
    submitter,
    request_id: requestId,
  })
}

export function reverifyMaterial(
  intakeId: number,
  reviewer: string,
  requestId: string,
): Promise<IntakeActionResult> {
  return postJson(`/api/repair-intake/${intakeId}/reverify`, {
    reviewer,
    request_id: requestId,
  })
}

export function assignNextReviewer(
  intakeId: number,
  reviewer: string,
  requestId: string,
): Promise<IntakeActionResult> {
  return postJson(`/api/repair-intake/${intakeId}/next-reviewer`, {
    reviewer,
    request_id: requestId,
  })
}

export function startPreparation(
  intakeId: number,
  foreman: string,
  requestId: string,
): Promise<IntakeActionResult> {
  return postJson(`/api/repair-intake/${intakeId}/preparation`, {
    foreman,
    request_id: requestId,
  })
}

export function requestSiteCheck(
  intakeId: number,
  scope: string,
  requestId: string,
): Promise<IntakeActionResult> {
  return postJson(`/api/repair-intake/${intakeId}/site-check`, {
    scope,
    request_id: requestId,
  })
}

export function approveIntake(
  intakeId: number,
  reviewer: string,
  requestId: string,
): Promise<IntakeActionResult> {
  return postJson(`/api/repair-intake/${intakeId}/approve`, {
    reviewer,
    request_id: requestId,
  })
}

export function issueConstructionMaterial(
  intakeId: number,
  process: string,
  batchNo: string,
  requestId: string,
): Promise<IntakeActionResult> {
  return postJson(`/api/repair-intake/${intakeId}/issue-material`, {
    process,
    batch_no: batchNo,
    request_id: requestId,
  })
}

export function replaceOrder(
  intakeId: number,
  newOrderId: number,
  requestId: string,
): Promise<IntakeActionResult> {
  return postJson(`/api/repair-intake/${intakeId}/replace-order`, {
    new_order_id: newOrderId,
    request_id: requestId,
  })
}

export async function fetchConstructionStatus(intakeId: number): Promise<ConstructionStatus> {
  const response = await request(`/api/repair-intake/${intakeId}/construction-status`)
  if (!response.ok) throw new Error('施工状态检查失败')
  return await response.json()
}
