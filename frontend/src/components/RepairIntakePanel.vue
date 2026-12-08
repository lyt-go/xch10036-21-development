<template>
  <section class="intake-panel" data-testid="repair-intake-panel">
    <header class="intake-head">
      <div>
        <h3>维修接审办理</h3>
        <p class="page-desc">
          病害 {{ defect.病害编号 }}（{{ defect.对应桥梁 }} · {{ defect.发现位置 }}）：
          按同桥同构件检索候补施工单，确认后出具维修接审单进入待审清单。
        </p>
      </div>
      <button class="btn ghost" type="button" data-testid="intake-refresh" @click="reloadAll">
        刷新
      </button>
    </header>

    <p v-if="message" class="intake-message" :class="messageKind" data-testid="intake-message">
      {{ message }}
    </p>

    <!-- 候补施工单检索 -->
    <div class="intake-block">
      <div class="block-title">
        <h4>候补维修方案（同桥同构件）</h4>
        <button class="btn" type="button" data-testid="search-candidates" :disabled="loading"
                @click="loadCandidates">
          按同桥同构件检索候补
        </button>
      </div>
      <p v-if="candidateResult?.reason" class="hint error">{{ candidateResult.reason }}</p>
      <div v-if="candidateResult" class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>施工单编号</th><th>构件位置</th><th>维修工序</th>
              <th>材料批号</th><th>批号状态</th><th>施工单位</th><th>办理</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="order in candidateResult.candidates" :key="order.id"
                :data-testid="`candidate-${order.id}`">
              <td>{{ order.施工单编号 }}</td>
              <td>{{ order.构件位置 }}</td>
              <td>{{ order.维修工序 }}</td>
              <td>{{ order.材料批号 }}</td>
              <td>
                <span :class="['batch-tag', order.批号状态 === '有效' ? 'ok' : 'bad']">
                  {{ order.批号状态 }}
                </span>
              </td>
              <td>{{ order.施工单位 }}</td>
              <td>
                <button class="link" type="button"
                        :data-testid="`issue-intake-${order.id}`"
                        :disabled="busy"
                        @click="issue(order)">
                  确认 {{ order.施工单编号 }} 并出具接审单
                </button>
              </td>
            </tr>
            <tr v-if="!candidateResult.candidates.length">
              <td colspan="7" class="empty-state">没有可承接该病害的候补施工单</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="candidateResult?.excluded.length" class="excluded">
        <h5>不参与本次受理的施工单</h5>
        <ul>
          <li v-for="order in candidateResult.excluded" :key="order.id"
              :data-testid="`excluded-${order.id}`">
            <strong>{{ order.施工单编号 }}</strong>（{{ order.桥梁名称 }} · {{ order.构件位置 }}）
            <span class="excluded-reason">{{ order.排除原因 }}</span>
          </li>
        </ul>
      </div>
    </div>

    <!-- 维修待审清单 -->
    <div class="intake-block">
      <div class="block-title">
        <h4>维修待审清单</h4>
        <span class="hint">复核员从这里领取接审</span>
      </div>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>接审单编号</th><th>锁定施工单</th><th>维修工序</th>
              <th>工长</th><th>状态</th><th>材料资格</th><th>领取</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in pendingList" :key="row.id" :data-testid="`pending-${row.id}`">
              <td>{{ row.接审单编号 }}</td>
              <td>{{ row.施工单编号 }}</td>
              <td>{{ row.维修工序 }}</td>
              <td>{{ row.工长 }}</td>
              <td>{{ row.status }}</td>
              <td>{{ row.材料资格 }}</td>
              <td>
                <button class="link" type="button"
                        :data-testid="`claim-${row.id}`" :disabled="busy"
                        @click="claim(row)">领取接审</button>
              </td>
            </tr>
            <tr v-if="!pendingList.length">
              <td colspan="7" class="empty-state">待审清单暂无未领取的接审单</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 本病害的接审单办理 -->
    <div class="intake-block" v-if="defectIntakes.length">
      <div class="block-title"><h4>本病害接审单办理</h4></div>
      <div v-for="row in defectIntakes" :key="row.id" class="intake-card"
           :data-testid="`intake-card-${row.id}`">
        <div class="card-head">
          <div>
            <strong>{{ row.接审单编号 }}</strong>
            <span class="status-chip" :data-status="row.status">{{ row.status }}</span>
            <span class="status-chip material" :data-material="row.材料资格">
              材料：{{ row.材料资格 }}
            </span>
          </div>
          <div class="hint">
            锁定 {{ row.施工单编号 }} / {{ row.维修工序 }} ·
            工长 {{ row.工长 }} · 复核员 {{ row.复核员 || '未领取' }}
            <template v-if="row.下一位复核责任"> · 下一复核 {{ row.下一位复核责任 }}</template>
          </div>
        </div>

        <div class="card-grid">
          <label>
            <span>复核员</span>
            <input v-model="reviewerNames[row.id]" placeholder="复核员姓名"
                   :data-testid="`reviewer-${row.id}`" />
          </label>
          <label>
            <span>工长</span>
            <input v-model="foremanNames[row.id]" :placeholder="row.工长"
                   :data-testid="`foreman-${row.id}`" />
          </label>
          <label>
            <span>材料批号</span>
            <input v-model="batchNos[row.id]" placeholder="验收/发料批号"
                   :data-testid="`batch-${row.id}`" />
          </label>
          <label>
            <span>新证据批号</span>
            <input v-model="newBatchNos[row.id]" placeholder="补传的新批号"
                   :data-testid="`new-batch-${row.id}`" />
          </label>
          <label>
            <span>送检人</span>
            <input v-model="submitters[row.id]" placeholder="送检人"
                   :data-testid="`submitter-${row.id}`" />
          </label>
          <label>
            <span>现场校核范围</span>
            <input v-model="scopes[row.id]" :placeholder="row.构件位置"
                   :data-testid="`scope-${row.id}`" />
          </label>
        </div>

        <div class="card-actions">
          <button class="btn" type="button" :disabled="busy"
                  :data-testid="`acceptance-${row.id}`"
                  @click="acceptance(row)">提交材料验收</button>
          <button class="btn" type="button" :disabled="busy"
                  :data-testid="`supplement-${row.id}`"
                  @click="supplement(row)">补传同工序新证据</button>
          <button class="btn" type="button" :disabled="busy"
                  :data-testid="`reverify-${row.id}`"
                  @click="reverify(row)">补核确认</button>
          <button class="btn" type="button" :disabled="busy"
                  :data-testid="`next-reviewer-${row.id}`"
                  @click="nextReviewer(row)">确认下一位复核责任</button>
          <button class="btn" type="button" :disabled="busy"
                  :data-testid="`preparation-${row.id}`"
                  @click="preparation(row)">领取准备工序</button>
          <button class="btn" type="button" :disabled="busy"
                  :data-testid="`site-check-${row.id}`"
                  @click="siteCheck(row)">领取原范围现场校核</button>
          <button class="btn primary" type="button" :disabled="busy"
                  :data-testid="`approve-${row.id}`"
                  @click="approve(row)">实际批准</button>
          <button class="btn primary" type="button" :disabled="busy"
                  :data-testid="`issue-material-${row.id}`"
                  @click="issueMaterial(row)">领取实际施工材料</button>
          <button class="btn ghost" type="button" :disabled="busy"
                  :data-testid="`replace-r3-${row.id}`"
                  @click="replaceWithR3(row)">尝试改为 R-3（应被拒绝）</button>
          <button class="btn ghost" type="button" :disabled="busy"
                  :data-testid="`check-${row.id}`"
                  @click="checkConstruction(row)">检查施工能否继续</button>
        </div>

        <ul class="flag-list">
          <li>准备工序已领：{{ row.准备工序已领 ? '是（实际材料未取用）' : '否' }}</li>
          <li>现场校核已领：{{ row.现场校核已领 ? '是' : '否' }}</li>
          <li>实际施工材料：{{ row.施工材料已发 ? `已发（${row.材料发放批号}）` : '未发放' }}</li>
          <li>当前材料批号：{{ row.当前材料批号 || '—' }}</li>
        </ul>

        <div v-if="constructionChecks[row.id]" class="construction-check"
             :data-testid="`construction-check-${row.id}`">
          <strong :class="constructionChecks[row.id].can_continue ? 'ok' : 'bad'">
            施工{{ constructionChecks[row.id].can_continue ? '可以继续' : '暂不能继续' }}
          </strong>
          <ul v-if="constructionChecks[row.id].blockers?.length">
            <li v-for="blocker in constructionChecks[row.id].blockers" :key="blocker">{{ blocker }}</li>
          </ul>
          <span class="hint">施工单未被后台替换：
            {{ constructionChecks[row.id].施工单未被替换 ? '是' : '否' }}</span>
        </div>

        <details class="event-timeline" :data-testid="`timeline-${row.id}`">
          <summary>事件时间线（原接审 / 施工准备 / 实际批准 / 后来补核 / 施工实施）</summary>
          <ol>
            <li v-for="(event, index) in row.事件" :key="index"
                :class="['event-item', `phase-${phaseClass(event.阶段)}`]">
              <span class="event-phase">{{ event.阶段 }}</span>
              <span class="event-action">{{ event.动作 }}</span>
              <span class="event-time">{{ event.时间 }}</span>
              <code class="event-request">{{ event.request_id }}</code>
              <span class="event-detail">
                {{ Object.entries(event.明细).map(([k, v]) => `${k}=${v}`).join('，') }}
              </span>
            </li>
          </ol>
        </details>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'

import {
  approveIntake,
  claimIntake,
  createIntake,
  fetchCandidates,
  fetchConstructionStatus,
  fetchIntakes,
  fetchPendingIntakes,
  issueConstructionMaterial,
  newRequestId,
  assignNextReviewer,
  replaceOrder,
  requestSiteCheck,
  reverifyMaterial,
  startPreparation,
  submitMaterialAcceptance,
  supplementEvidence,
  type CandidateOrder,
  type CandidateResult,
  type ConstructionStatus,
  type IntakeRow,
} from '@/api/repair-intake'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ defect: EntryRow }>()

const loading = ref(false)
const busy = ref(false)
const message = ref('')
const messageKind = ref<'ok' | 'error'>('ok')
const candidateResult = ref<CandidateResult | null>(null)
const pendingList = ref<IntakeRow[]>([])
const allIntakes = ref<IntakeRow[]>([])
const constructionChecks = reactive<Record<number, ConstructionStatus>>({})

const reviewerNames = reactive<Record<number, string>>({})
const foremanNames = reactive<Record<number, string>>({})
const batchNos = reactive<Record<number, string>>({})
const newBatchNos = reactive<Record<number, string>>({})
const submitters = reactive<Record<number, string>>({})
const scopes = reactive<Record<number, string>>({})

const defectIntakes = ref<IntakeRow[]>([])

function notify(text: string, ok = true) {
  message.value = text
  messageKind.value = ok ? 'ok' : 'error'
}

async function run<T>(fn: () => Promise<T>, after?: () => Promise<void> | void): Promise<T | undefined> {
  busy.value = true
  try {
    const result = await fn()
    if (after) await after()
    await reloadAll()
    return result
  } catch (error) {
    notify(error instanceof Error ? error.message : '操作失败', false)
    return undefined
  } finally {
    busy.value = false
  }
}

async function loadCandidates() {
  loading.value = true
  try {
    candidateResult.value = await fetchCandidates(Number(props.defect.id))
  } catch (error) {
    notify(error instanceof Error ? error.message : '候补检索失败', false)
  } finally {
    loading.value = false
  }
}

async function issue(order: CandidateOrder) {
  const foreman = String(props.defect.记录人 || '值班工长')
  const result = await run(() =>
    createIntake(Number(props.defect.id), order.id, foreman, newRequestId('issue')))
  if (result) {
    notify(result.message, result.ok)
    if (!result.ok) return
  }
}

async function claim(row: IntakeRow) {
  const reviewer = reviewerNames[row.id] || '值班复核员'
  const result = await run(() => claimIntake(row.id, reviewer, newRequestId('claim')))
  if (result) notify(result.message, result.ok)
}

async function acceptance(row: IntakeRow) {
  const batchNo = batchNos[row.id]
  if (!batchNo) {
    notify('请先填写要验收的材料批号', false)
    return
  }
  const result = await run(() =>
    submitMaterialAcceptance(row.id, batchNo, newRequestId('acceptance')))
  if (result) notify(result.message, result.ok)
}

async function supplement(row: IntakeRow) {
  const newBatch = newBatchNos[row.id]
  if (!newBatch) {
    notify('请先填写补传的新材料批号', false)
    return
  }
  const result = await run(() =>
    supplementEvidence(row.id, row.维修工序, newBatch,
      submitters[row.id] || '送检人', newRequestId('evidence')))
  if (result) notify(result.message, result.ok)
}

async function reverify(row: IntakeRow) {
  const result = await run(() =>
    reverifyMaterial(row.id, reviewerNames[row.id] || '补核复核员', newRequestId('reverify')))
  if (result) notify(result.message, result.ok)
}

async function nextReviewer(row: IntakeRow) {
  const reviewer = reviewerNames[row.id]
  if (!reviewer) {
    notify('请先填写下一位复核责任人', false)
    return
  }
  const result = await run(() =>
    assignNextReviewer(row.id, reviewer, newRequestId('next-reviewer')))
  if (result) notify(result.message, result.ok)
}

async function preparation(row: IntakeRow) {
  const foreman = foremanNames[row.id] || row.工长
  const result = await run(() => startPreparation(row.id, foreman, newRequestId('prep')))
  if (result) notify(result.message, result.ok)
}

async function siteCheck(row: IntakeRow) {
  const scope = scopes[row.id] || row.构件位置
  const result = await run(() => requestSiteCheck(row.id, scope, newRequestId('site-check')))
  if (result) notify(result.message, result.ok)
}

async function approve(row: IntakeRow) {
  const result = await run(() =>
    approveIntake(row.id, reviewerNames[row.id] || row.复核员, newRequestId('approve')))
  if (result) notify(result.message, result.ok)
}

async function issueMaterial(row: IntakeRow) {
  const batchNo = batchNos[row.id] || row.当前材料批号
  const result = await run(() =>
    issueConstructionMaterial(row.id, row.维修工序, batchNo, newRequestId('material')))
  if (result) notify(result.message, result.ok)
}

async function replaceWithR3(row: IntakeRow) {
  const r3 = candidateResult.value?.candidates.find((item) => item.施工单编号 === 'R-3')
  if (!r3) {
    notify('候补里没有可尝试的 R-3（可能已被选用）', false)
    return
  }
  const result = await run(() => replaceOrder(row.id, r3.id, newRequestId('replace')))
  if (result) notify(result.message, result.ok)
}

async function checkConstruction(row: IntakeRow) {
  try {
    constructionChecks[row.id] = await fetchConstructionStatus(row.id)
  } catch (error) {
    notify(error instanceof Error ? error.message : '施工检查失败', false)
  }
}

async function reloadAll() {
  try {
    const [pending, intakes] = await Promise.all([fetchPendingIntakes(), fetchIntakes()])
    pendingList.value = pending
    allIntakes.value = intakes
    defectIntakes.value = intakes.filter((row) => row.病害编号 === props.defect.病害编号)
  } catch (error) {
    notify(error instanceof Error ? error.message : '接审清单读取失败', false)
  }
}

function phaseClass(phase: string): string {
  const map: Record<string, string> = {
    原接审: 'intake',
    施工准备: 'prep',
    实际批准: 'approval',
    后来补核: 'recheck',
    施工实施: 'construction',
  }
  return map[phase] || 'other'
}

onMounted(async () => {
  await Promise.all([loadCandidates(), reloadAll()])
})
</script>

<style scoped>
.intake-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
  margin: 18px 0;
}
.intake-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: flex-start;
}
.intake-head h3 { margin: 0 0 4px; }
.intake-block { margin-top: 18px; }
.block-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 8px;
}
.block-title h4, .block-title h5 { margin: 0; }
.intake-message {
  padding: 8px 12px;
  border-radius: 6px;
  font-size: 13px;
  margin: 10px 0 0;
}
.intake-message.ok { background: #ecfdf3; color: #027a48; }
.intake-message.error { background: #fef3f2; color: #b42318; }
.hint { color: var(--muted); font-size: 12px; }
.hint.error { color: #b42318; }
.batch-tag { padding: 2px 8px; border-radius: 999px; font-size: 12px; }
.batch-tag.ok { background: #ecfdf3; color: #027a48; }
.batch-tag.bad { background: #fef3f2; color: #b42318; }
.excluded { margin-top: 10px; background: #f8fafc; border-radius: 8px; padding: 10px 14px; }
.excluded ul { margin: 6px 0 0; padding-left: 18px; }
.excluded li { font-size: 13px; margin-bottom: 4px; }
.excluded-reason { color: #b42318; margin-left: 6px; }
.intake-card {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px;
  margin-top: 12px;
  background: #fcfdfc;
}
.card-head { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px; }
.status-chip {
  display: inline-block;
  margin-left: 8px;
  padding: 2px 10px;
  border-radius: 999px;
  background: #e6ede7;
  font-size: 12px;
}
.status-chip.material { background: #fff4e5; color: #b54708; }
.card-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 10px;
  margin: 12px 0;
}
.card-grid label span { display: block; font-size: 12px; color: var(--muted); margin-bottom: 4px; }
.card-grid input {
  width: 100%;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 7px 9px;
  font: inherit;
}
.card-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.flag-list {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  list-style: none;
  padding: 0;
  margin: 12px 0 0;
  font-size: 13px;
  color: var(--muted);
}
.construction-check {
  margin-top: 10px;
  padding: 10px 12px;
  border-radius: 8px;
  background: #f8fafc;
  font-size: 13px;
}
.construction-check .ok { color: #027a48; }
.construction-check .bad { color: #b42318; }
.construction-check ul { margin: 6px 0; padding-left: 18px; }
.event-timeline { margin-top: 12px; }
.event-timeline summary { cursor: pointer; font-size: 13px; color: var(--brand); }
.event-timeline ol { margin: 8px 0 0; padding-left: 20px; }
.event-item {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: baseline;
  font-size: 12px;
  padding: 4px 0;
  border-bottom: 1px dashed #e2e8f0;
}
.event-phase {
  font-weight: 700;
  padding: 1px 8px;
  border-radius: 4px;
  background: #e6ede7;
}
.event-item.phase-approval .event-phase { background: #eff8ff; color: #175cd3; }
.event-item.phase-recheck .event-phase { background: #fff4e5; color: #b54708; }
.event-item.phase-prep .event-phase { background: #f4f3ff; color: #5925dc; }
.event-item.phase-construction .event-phase { background: #ecfdf3; color: #027a48; }
.event-request { font-size: 11px; color: var(--muted); }
.event-detail { color: #475467; }
.event-time { color: var(--muted); }
</style>
