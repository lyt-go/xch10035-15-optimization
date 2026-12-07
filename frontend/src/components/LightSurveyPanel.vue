<template>
  <section class="survey-panel" data-testid="light-survey-panel">
    <header class="panel-head">
      <div>
        <h3>光照复测作业列表</h3>
        <p class="panel-desc">
          凭修剪复查批次回执预约的树冠实地复测；联合范围中的剪口被退回后，已有班组可在原作业单缩小范围继续测剩余地点，无需重新领工。
        </p>
      </div>
      <button class="btn" data-testid="refresh-survey-jobs" type="button" :disabled="loading" @click="reload">
        {{ loading ? '刷新中…' : '刷新作业列表' }}
      </button>
    </header>

    <p v-if="error" class="error-text" role="alert">{{ error }}</p>
    <p v-if="notice" :class="notice.kind === 'ok' ? 'ok-text' : 'error-text'" role="status">{{ notice.text }}</p>

    <div v-if="loading && !orders.length" class="empty-box muted">正在读取光照复测作业…</div>
    <div v-else-if="!orders.length" class="empty-box">
      暂无光照复测作业单。可在「修剪复查批次」详情中选择批次回执，预约该片树冠的实地复测。
    </div>

    <article
      v-for="order in orders"
      :key="order.order_no"
      class="order-card"
      :data-testid="`survey-order-${order.order_no}`"
      :data-status="order.status"
    >
      <div class="order-head">
        <strong class="order-no">{{ order.order_no }}</strong>
        <span class="badge" :class="statusClass(order.status)">{{ order.status }}</span>
        <span class="muted small">{{ order.tree_code }}｜回执 {{ order.receipt_no }}｜批次 {{ order.batch_no }}</span>
        <span v-if="order.team" class="team-line">
          班组：{{ order.team }}<template v-if="order.leader"> / {{ order.leader }}</template>
          <span class="muted">（{{ order.claimed_at }} 领工）</span>
        </span>
      </div>

      <p class="can-line">
        还可以测的地点：<b data-testid="remaining-codes">{{ order.remaining_codes.join('、') || '无' }}</b>
        <span v-if="order.can_continue" class="ok-text">· 原班组可缩小范围继续测，无需重新领工</span>
        <span v-else-if="order.needs_reclaim && order.status !== '待领工'" class="error-text">· 范围已空，需要重新领工</span>
        <span v-else-if="order.status === '待领工'" class="muted">· 等待班组领工</span>
      </p>

      <div class="table-scroll">
        <table class="data-table scope-table">
          <thead>
            <tr><th>剪口地点</th><th>预约时的回执结论</th><th>范围状态</th><th>退回原因 / 实测读数</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr
              v-for="s in order.scope"
              :key="s.cut_code"
              :data-testid="`scope-${order.order_no}-${s.cut_code}`"
              :data-scope-state="s.state"
            >
              <td>
                <b>{{ s.label }}</b>
                <div class="muted small">{{ s.location }}</div>
              </td>
              <td class="small">
                {{ s.conclusion }}
                <div class="muted">{{ s.checker }} · {{ s.receipt_no }}</div>
              </td>
              <td><span class="badge" :class="scopeClass(s.state)">{{ s.state }}</span></td>
              <td class="small">
                <div v-if="s.state === '已退回'" class="error-text">
                  退回：{{ s.return_reason }}
                  <div class="muted">{{ s.returned_by }} · {{ s.returned_at }}</div>
                </div>
                <div v-else-if="s.reading">
                  实测：{{ s.reading.light_intensity }}<span v-if="s.reading.shade">；{{ s.reading.shade }}</span>
                  <div class="muted">{{ s.reading.measured_by }} · {{ s.reading.measured_at }}</div>
                </div>
                <div v-else class="muted">待实测</div>
              </td>
              <td class="row-actions">
                <button
                  v-if="s.state === '有效' && order.status === '已领工'"
                  class="link danger"
                  type="button"
                  :data-testid="`return-cut-${order.order_no}-${s.cut_code}`"
                  @click="startReturn(order.order_no, s.cut_code)"
                >
                  退回该剪口
                </button>
                <span v-else-if="s.state === '有效' && order.status === '待领工'" class="muted small">领工后可退回</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="order.status === '待领工'" class="action-row claim-row">
        <input
          v-model="claimTeam[order.order_no]"
          class="grow"
          :placeholder="`领工班组名称（如：树冠光照复测一班）`"
          :data-testid="`claim-team-${order.order_no}`"
        />
        <input v-model="claimLeader[order.order_no]" placeholder="班组负责人（可选）" style="max-width: 180px" />
        <button class="btn primary" type="button" :data-testid="`claim-${order.order_no}`" @click="onClaim(order)">
          班组领工
        </button>
      </div>

      <div v-if="returningCut[order.order_no]" class="action-row return-row" :data-testid="`return-form-${order.order_no}`">
        <span>将 <b>剪口{{ returningCut[order.order_no] }}</b> 退回联合范围：</span>
        <input
          v-model="returnReason[keyOf(order.order_no, returningCut[order.order_no]!)]"
          class="grow"
          placeholder="退回原因（如：C 剪口愈合不良更正到达）"
          :data-testid="`return-reason-${order.order_no}-${returningCut[order.order_no]}`"
        />
        <button class="btn" type="button" @click="onReturn(order, returningCut[order.order_no]!)">确认退回并收缩范围</button>
        <button class="btn ghost" type="button" @click="cancelReturn(order.order_no)">取消</button>
      </div>

      <div
        v-if="(order.status === '已领工' || order.status === '测量中') && order.effective_scope.length"
        class="measure-box"
      >
        <h4>回填实际测到的范围（回给修剪班）</h4>
        <div class="measure-grid">
          <label v-for="s in order.effective_scope" :key="s.cut_code" class="measure-item">
            <span>{{ s.label }} · 光照强度</span>
            <input
              v-model="measureIntensity[keyOf(order.order_no, s.cut_code)]"
              :placeholder="`如 62000lux(正午)`"
              :data-testid="`measure-intensity-${order.order_no}-${s.cut_code}`"
            />
            <input
              v-model="measureShade[keyOf(order.order_no, s.cut_code)]"
              placeholder="遮阴程度/备注（可选）"
              :data-testid="`measure-shade-${order.order_no}-${s.cut_code}`"
            />
          </label>
        </div>
        <div class="action-row">
          <input v-model="measureBy[order.order_no]" placeholder="实测人" style="max-width: 160px" />
          <button class="btn primary" type="button" :data-testid="`measure-${order.order_no}`" @click="onMeasure(order)">
            提交实测范围
          </button>
        </div>
      </div>

      <details v-if="order.scope_changes.length" class="changes">
        <summary>作业动态与范围变更（{{ order.scope_changes.length }} 条）</summary>
        <ul>
          <li v-for="(change, idx) in order.scope_changes" :key="idx" class="small">
            {{ change.at }}｜{{ typeof change.message === 'string' ? change.message : change.action }}
          </li>
        </ul>
      </details>
    </article>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref, watch } from 'vue'

import {
  claimSurvey,
  listSurveys,
  measureSurvey,
  returnSurveyCut,
  type SurveyOrder,
} from '@/api/review'

const props = defineProps<{ batchNo?: string }>()
const emit = defineEmits<{ changed: [] }>()

const orders = ref<SurveyOrder[]>([])
const loading = ref(false)
const error = ref('')
const notice = ref<{ kind: 'ok' | 'err'; text: string } | null>(null)

const claimTeam = reactive<Record<string, string>>({})
const claimLeader = reactive<Record<string, string>>({})
const returningCut = reactive<Record<string, string | null>>({})
const returnReason = reactive<Record<string, string>>({})
const measureIntensity = reactive<Record<string, string>>({})
const measureShade = reactive<Record<string, string>>({})
const measureBy = reactive<Record<string, string>>({})

function keyOf(orderNo: string, cutCode: string): string {
  return `${orderNo}::${cutCode}`
}

function statusClass(status: string): string {
  if (status === '已完成') return 'badge-green'
  if (status === '已领工' || status === '测量中') return 'badge-blue'
  if (status === '待领工') return 'badge-amber'
  return 'badge-gray'
}

function scopeClass(state: string): string {
  if (state === '已实测') return 'badge-green'
  if (state === '已退回') return 'badge-red'
  return 'badge-blue'
}

async function reload() {
  loading.value = true
  error.value = ''
  try {
    const result = await listSurveys({ batch_no: props.batchNo })
    orders.value = result.items
    for (const order of result.items) {
      if (!claimTeam[order.order_no]) claimTeam[order.order_no] = '树冠光照复测一班'
      if (!measureBy[order.order_no]) measureBy[order.order_no] = '冯测光'
    }
  } catch (exc) {
    error.value = exc instanceof Error ? exc.message : '作业列表读取失败'
  } finally {
    loading.value = false
  }
}

function flash(kind: 'ok' | 'err', text: string) {
  notice.value = { kind, text }
}

function startReturn(orderNo: string, cutCode: string) {
  returningCut[orderNo] = cutCode
  returnReason[keyOf(orderNo, cutCode)] = returnReason[keyOf(orderNo, cutCode)] || '该剪口复查结论被更正退回，需在原批次续办'
}

function cancelReturn(orderNo: string) {
  returningCut[orderNo] = null
}

async function onClaim(order: SurveyOrder) {
  notice.value = null
  try {
    const result = await claimSurvey(order.order_no, {
      team: claimTeam[order.order_no]?.trim() || '树冠光照复测一班',
      leader: claimLeader[order.order_no]?.trim() || undefined,
    })
    flash('ok', result.message)
    await reload()
    emit('changed')
  } catch (exc) {
    flash('err', exc instanceof Error ? exc.message : '领工失败')
  }
}

async function onReturn(order: SurveyOrder, cutCode: string) {
  const reason = returnReason[keyOf(order.order_no, cutCode)]?.trim()
  if (!reason) {
    flash('err', '请填写退回原因')
    return
  }
  notice.value = null
  try {
    const result = await returnSurveyCut(order.order_no, { cut_code: cutCode, reason })
    flash('ok', result.message)
    returningCut[order.order_no] = null
    await reload()
    emit('changed')
  } catch (exc) {
    flash('err', exc instanceof Error ? exc.message : '退回失败')
  }
}

async function onMeasure(order: SurveyOrder) {
  const readings = order.effective_scope
    .map((s) => ({
      cut_code: s.cut_code,
      light_intensity: measureIntensity[keyOf(order.order_no, s.cut_code)]?.trim() ?? '',
      shade: measureShade[keyOf(order.order_no, s.cut_code)]?.trim() || undefined,
    }))
    .filter((r) => r.light_intensity)
  if (!readings.length) {
    flash('err', '请至少填写一个地点的光照强度读数')
    return
  }
  notice.value = null
  try {
    const result = await measureSurvey(order.order_no, {
      measured_by: measureBy[order.order_no]?.trim() || '光照复测班组',
      readings,
    })
    if (result.ok === false) {
      flash('err', result.message || '实测回填被拒绝')
      return
    }
    flash('ok', result.message)
    await reload()
    emit('changed')
  } catch (exc) {
    flash('err', exc instanceof Error ? exc.message : '实测回填失败')
  }
}

watch(() => props.batchNo, () => {
  void reload()
})

defineExpose({ reload })

onMounted(reload)
</script>

<style scoped>
.survey-panel {
  margin-top: 28px;
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 18px;
}
.panel-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  flex-wrap: wrap;
}
.panel-head h3 { margin: 0 0 4px; font-size: 18px; color: #173c32; }
.panel-desc { margin: 0; font-size: 13px; color: var(--muted); max-width: 760px; line-height: 1.6; }
.empty-box { padding: 22px; text-align: center; color: var(--muted); font-size: 13px; border: 1px dashed var(--border); border-radius: 10px; margin-top: 14px; }
.order-card { border: 1px solid var(--border); border-radius: 10px; padding: 14px; margin-top: 14px; background: #fbfdfb; }
.order-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; font-size: 13px; }
.order-no { font-family: 'IBM Plex Mono', monospace; font-size: 15px; color: #173c32; }
.team-line { width: 100%; color: #344e40; }
.can-line { margin: 10px 0; font-size: 13px; }
.small { font-size: 12px; line-height: 1.5; }
.muted { color: var(--muted); }
.ok-text { color: #1e7a46; font-weight: 600; }
.error-text { color: #b42318; }
.badge { display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 12px; font-weight: 600; white-space: nowrap; }
.badge-green { background: #e3f4e8; color: #1e7a46; }
.badge-blue { background: #e4eefc; color: #1f5fa8; }
.badge-amber { background: #fdf0dc; color: #9a5b12; }
.badge-red { background: #fde8e6; color: #b42318; }
.badge-gray { background: #eef1f0; color: #50665e; }
.scope-table { margin-top: 8px; }
.link.danger { color: #b42318; }
.action-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 12px; font-size: 13px; }
.action-row input { border: 1px solid #9eafa4; border-radius: 6px; padding: 8px; font: inherit; }
.action-row .grow { flex: 1; min-width: 220px; }
.claim-row { background: #f1f6f2; padding: 10px; border-radius: 8px; }
.return-row { background: #fdf1f0; padding: 10px; border-radius: 8px; }
.measure-box { margin-top: 12px; background: #f4f8f5; border: 1px solid #d5e2d9; border-radius: 8px; padding: 12px; }
.measure-box h4 { margin: 0 0 10px; font-size: 14px; color: #173c32; }
.measure-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; }
.measure-item { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.measure-item input { border: 1px solid #9eafa4; border-radius: 6px; padding: 8px; font: inherit; }
.changes { margin-top: 12px; font-size: 12px; }
.changes summary { cursor: pointer; color: #344e40; font-weight: 600; }
.changes ul { margin: 8px 0 0; padding-left: 18px; display: grid; gap: 4px; color: #50665e; }
</style>
