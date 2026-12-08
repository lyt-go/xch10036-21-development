<template>
  <section class="page">
    <header class="page-head">
      <div>
        <h2>维修接审</h2>
        <p class="page-desc">
          工长在病害记录页确认候补施工单后出具接审单；复核员在此领取接审、处理材料验收与补核，
          并按「原接审 / 实际批准 / 后来补核」分阶段追溯每次请求。
        </p>
      </div>
      <button class="btn" type="button" data-testid="intake-reload" @click="reload">刷新清单</button>
    </header>

    <p v-if="errorMessage" class="error-text">{{ errorMessage }}</p>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">接审单总数</span>
        <strong class="stat-value">{{ intakes.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待领取（维修待审清单）</span>
        <strong class="stat-value">{{ pending.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">材料资格待核</span>
        <strong class="stat-value">{{ materialPendingCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">施工中</span>
        <strong class="stat-value">{{ constructingCount }}</strong>
      </article>
    </div>

    <h3>维修待审清单</h3>
    <div class="table-scroll">
      <table class="data-table" data-testid="pending-table">
        <thead>
          <tr>
            <th>接审单编号</th><th>病害</th><th>桥梁/构件</th><th>锁定施工单</th>
            <th>工序</th><th>工长</th><th>材料资格</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in pending" :key="row.id" :data-testid="`pending-row-${row.id}`">
            <td>{{ row.接审单编号 }}</td>
            <td>{{ row.病害编号 }}</td>
            <td>{{ row.桥梁名称 }} · {{ row.构件位置 }}</td>
            <td>{{ row.施工单编号 }}</td>
            <td>{{ row.维修工序 }}</td>
            <td>{{ row.工长 }}</td>
            <td>{{ row.材料资格 }}</td>
            <td>
              <button class="link" type="button" :data-testid="`claim-btn-${row.id}`"
                      @click="claim(row)">领取接审</button>
            </td>
          </tr>
          <tr v-if="!pending.length">
            <td colspan="8" class="empty-state">待审清单暂无未领取接审单</td>
          </tr>
        </tbody>
      </table>
    </div>

    <h3 class="section-title">全部接审单</h3>
    <div v-for="row in intakes" :key="row.id" class="intake-card"
         :data-testid="`intake-row-${row.id}`">
      <div class="card-head">
        <div>
          <strong>{{ row.接审单编号 }}</strong>
          <span class="chip">{{ row.status }}</span>
          <span class="chip material" :data-material="row.材料资格">{{ row.材料资格 }}</span>
        </div>
        <div class="hint">
          {{ row.病害编号 }} · {{ row.桥梁名称 }} · {{ row.构件位置 }} ·
          锁定 {{ row.施工单编号 }} / {{ row.维修工序 }}
        </div>
      </div>
      <div class="card-meta">
        <span>工长：{{ row.工长 || '—' }}</span>
        <span>复核员：{{ row.复核员 || '未领取' }}</span>
        <span>当前批号：{{ row.当前材料批号 || '—' }}</span>
        <span>新证据批号：{{ row.最新证据批号 || '—' }}</span>
        <span>下一位复核：{{ row.下一位复核责任 || '—' }}</span>
        <span>准备工序：{{ row.准备工序已领 ? '已领（材料未取用）' : '未领' }}</span>
        <span>现场校核：{{ row.现场校核已领 ? '已领' : '未领' }}</span>
        <span>施工材料：{{ row.施工材料已发 ? `已发 ${row.材料发放批号}` : '未发' }}</span>
      </div>

      <div class="card-actions">
        <button class="btn" type="button" :data-testid="`check-btn-${row.id}`"
                @click="check(row)">检查施工能否继续</button>
      </div>
      <div v-if="checks[row.id]" class="check-box" :data-testid="`check-box-${row.id}`">
        <strong :class="checks[row.id].can_continue ? 'ok' : 'bad'">
          {{ checks[row.id].can_continue ? '施工可以继续' : '施工暂不能继续' }}
        </strong>
        <ul v-if="checks[row.id].blockers?.length">
          <li v-for="item in checks[row.id].blockers" :key="item">{{ item }}</li>
        </ul>
        <p class="hint">
          工序：{{ checks[row.id].锁定维修工序 }} ｜ 材料资格：{{ checks[row.id].材料资格 }} ｜
          施工单未被替换：{{ checks[row.id].施工单未被替换 ? '是' : '否' }}
        </p>
      </div>

      <details>
        <summary>分阶段事件（{{ row.事件.length }}）</summary>
        <ol class="timeline">
          <li v-for="(event, index) in row.事件" :key="index" class="event">
            <span class="phase">{{ event.阶段 }}</span>
            <span class="action">{{ event.动作 }}</span>
            <span class="time">{{ event.时间 }}</span>
            <code>{{ event.request_id }}</code>
            <span class="detail">
              {{ Object.entries(event.明细).map(([k, v]) => `${k}=${v}`).join('，') }}
            </span>
          </li>
        </ol>
      </details>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  claimIntake,
  fetchConstructionStatus,
  fetchIntakes,
  fetchPendingIntakes,
  newRequestId,
  type ConstructionStatus,
  type IntakeRow,
} from '@/api/repair-intake'

const intakes = ref<IntakeRow[]>([])
const pending = ref<IntakeRow[]>([])
const errorMessage = ref('')
const checks = reactive<Record<number, ConstructionStatus>>({})

const materialPendingCount = computed(
  () => intakes.value.filter((row) => row.材料资格 !== '已确定').length,
)
const constructingCount = computed(
  () => intakes.value.filter((row) => row.status === '施工中').length,
)

async function reload() {
  errorMessage.value = ''
  try {
    const [all, pendingRows] = await Promise.all([fetchIntakes(), fetchPendingIntakes()])
    intakes.value = all
    pending.value = pendingRows
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '接审清单读取失败'
  }
}

async function claim(row: IntakeRow) {
  const reviewer = window.prompt('领取复核员姓名', '值班复核员')
  if (!reviewer) return
  const result = await claimIntake(row.id, reviewer, newRequestId('claim'))
  if (!result.ok) {
    window.alert(result.message)
    return
  }
  await reload()
}

async function check(row: IntakeRow) {
  try {
    checks[row.id] = await fetchConstructionStatus(row.id)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '施工检查失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.section-title { margin: 22px 0 10px; }
.intake-card {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
  margin-bottom: 12px;
}
.card-head { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px; }
.chip {
  display: inline-block;
  margin-left: 8px;
  padding: 2px 10px;
  border-radius: 999px;
  background: #e6ede7;
  font-size: 12px;
}
.chip.material { background: #fff4e5; color: #b54708; }
.hint { color: var(--muted); font-size: 12px; }
.card-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  margin: 10px 0;
  font-size: 13px;
  color: #344054;
}
.card-actions { display: flex; gap: 8px; }
.check-box {
  margin-top: 10px;
  padding: 10px 12px;
  border-radius: 8px;
  background: #f8fafc;
  font-size: 13px;
}
.check-box .ok { color: #027a48; }
.check-box .bad { color: #b42318; }
.check-box ul { margin: 6px 0; padding-left: 18px; }
.timeline { margin: 8px 0 0; padding-left: 20px; }
.event {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: baseline;
  font-size: 12px;
  padding: 4px 0;
  border-bottom: 1px dashed #e2e8f0;
}
.phase {
  font-weight: 700;
  padding: 1px 8px;
  border-radius: 4px;
  background: #e6ede7;
}
.time { color: var(--muted); }
.detail { color: #475467; }
code { font-size: 11px; color: var(--muted); }
</style>
