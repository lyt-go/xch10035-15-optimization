<template>
  <section class="page review-page" data-testid="review-batch-page">
    <header class="page-head">
      <div>
        <h2>修剪复查批次</h2>
        <p class="page-desc">
          养护员一次选择多处剪口逐笔复查，批量确认后保存复查批次回执；单条失败或更正退回只在原批次续做，
          已用于光照验收的剪口（如 A）不能重新登记。回执可直接预约该片树冠的光照实地复测。
        </p>
      </div>
      <div class="page-actions">
        <RouterLink class="btn" to="/light_condition">去光照条件作业列表</RouterLink>
        <button class="btn primary" type="button" data-testid="toggle-create" @click="showCreate = !showCreate">
          {{ showCreate ? '收起建批表单' : '新建复查批次' }}
        </button>
      </div>
    </header>

    <div class="flow-hint" data-testid="flow-hint">
      <span>① 选 A/B/C 建批</span><i>→</i>
      <span>② 批量确认存回执 R1</span><i>→</i>
      <span>③ 凭回执预约 A+C 联合复测</span><i>→</i>
      <span>④ 班组领工</span><i>→</i>
      <span>⑤ C 更正退回</span><i>→</i>
      <span>⑥ 缩小范围测 A 并回传修剪班</span><i>→</i>
      <span>⑦ 原批次续做 B/C，A 原回执不动</span>
    </div>

    <p v-if="pageError" class="error-text" role="alert">{{ pageError }}</p>
    <p v-if="notice" :class="notice.kind === 'ok' ? 'ok-banner' : 'error-banner'" role="status">
      {{ notice.text }}
    </p>

    <!-- ================= 新建批次 ================= -->
    <section v-if="showCreate" class="card create-card" data-testid="create-batch-card">
      <h3>选择本次提交复查的剪口</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr><th>选择</th><th>剪口</th><th>树冠</th><th>位置</th><th>申报编号 / 标牌 / 台账</th><th>愈合状态</th><th>当前复查状态</th></tr>
          </thead>
          <tbody>
            <tr v-for="cut in cuts" :key="cut.cut_code" :data-testid="`cut-row-${cut.cut_code}`">
              <td>
                <input
                  type="checkbox"
                  class="cut-check"
                  :data-testid="`cut-select-${cut.cut_code}`"
                  v-model="selectedCuts[cut.cut_code]"
                />
              </td>
              <td><b class="cut-code">{{ cut.cut_code }}</b>（剪口{{ cut.cut_code }}）</td>
              <td>{{ cut.tree_code }}</td>
              <td class="small">{{ cut.location }}</td>
              <td class="small code-line">
                申报 {{ cut.declared_code }}<br />
                标牌 {{ cut.site_tag }}｜台账 {{ cut.ledger_code }}
                <span v-if="cut.declared_code !== cut.ledger_code" class="badge badge-red">编号不一致·错号风险</span>
              </td>
              <td>{{ cut.healing }}</td>
              <td class="small">
                <template v-if="cut.latest_review">
                  <span class="badge" :class="stateBadge(cut.latest_review.state)">{{ cut.latest_review.state }}</span>
                  <div class="muted">{{ cut.latest_review.batch_no }}｜{{ cut.latest_review.receipt_no || '未出回执' }}</div>
                  <div v-if="cut.latest_review.acceptance_used" class="error-text">已用于 {{ cut.latest_review.acceptance_used }} 验收</div>
                </template>
                <span v-else class="muted">尚未复查</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <form class="create-form" @submit.prevent="submitCreateBatch">
        <label class="form-field">
          <span>养护员（提交人）</span>
          <input v-model="maintainer" data-testid="create-maintainer" placeholder="如：林养护" />
        </label>
        <label class="form-field grow">
          <span>批次备注</span>
          <input v-model="remark" placeholder="如：A/B/C 三处剪口逐笔复查" />
        </label>
        <button class="btn primary" type="submit" data-testid="create-batch-submit" :disabled="busy">
          {{ busy ? '提交中…' : '提交复查批次' }}
        </button>
      </form>
    </section>

    <div class="review-layout">
      <!-- ================= 批次列表 ================= -->
      <aside class="card batch-list-card">
        <h3>复查批次（{{ batches.length }}）</h3>
        <p v-if="!batches.length" class="muted small">还没有批次，先在上方选择剪口建立。</p>
        <button
          v-for="b in batches"
          :key="b.batch_no"
          type="button"
          class="batch-item"
          :class="{ active: b.batch_no === selectedNo }"
          :data-testid="`batch-item-${b.batch_no}`"
          @click="openBatch(b.batch_no)"
        >
          <span class="batch-no">{{ b.batch_no }}</span>
          <span class="badge" :class="stateBadge(b.status)">{{ b.status }}</span>
          <span class="small muted">{{ b.tree_code }}｜回执 ×{{ b.receipt_count }}</span>
          <span class="small">
            <span class="ok-text">{{ b.state_counts['通过'] || 0 }} 通过</span>
            <span v-if="b.state_counts['失败']" class="error-text">｜{{ b.state_counts['失败'] }} 失败</span>
            <span v-if="b.state_counts['待续办']" class="error-text">｜{{ b.state_counts['待续办'] }} 待续办</span>
          </span>
        </button>
      </aside>

      <!-- ================= 批次详情 ================= -->
      <div v-if="detail" class="batch-detail" data-testid="batch-detail">
        <div class="card detail-head-card">
          <div>
            <h3>{{ detail.batch_no }}
              <span class="badge" :class="stateBadge(detail.status)">{{ detail.status }}</span>
            </h3>
            <p class="muted small">
              树冠 {{ detail.tree_code }}｜养护员 {{ detail.maintainer }}｜建立 {{ detail.created_at }}
              <template v-if="detail.remark">｜备注：{{ detail.remark }}</template>
            </p>
          </div>
          <div class="detail-actions">
            <button class="btn" type="button" data-testid="reload-detail" @click="reloadDetail">刷新批次</button>
          </div>
        </div>

        <!-- ---------- 批次回执 ---------- -->
        <section class="card" data-testid="receipt-section">
          <h3>复查批次回执（保存留档，追加不覆盖）</h3>
          <article
            v-for="receipt in detail.receipts"
            :key="receipt.receipt_no"
            class="receipt-card"
            :class="{ original: receipt.version === 1 }"
            :data-testid="`receipt-card-${receipt.version}`"
          >
            <div class="receipt-head">
              <strong class="receipt-no" data-testid="receipt-no">{{ receipt.receipt_no }}</strong>
              <span class="badge" :class="receipt.version === 1 ? 'badge-green' : 'badge-blue'">{{ receipt.kind }}</span>
              <span v-if="receipt.version === 1" class="badge badge-amber" data-testid="original-receipt">
                原回执：A 的完结凭证，后续更正/续做不得覆盖
              </span>
              <span class="muted small">{{ receipt.issued_at }}｜签发 {{ receipt.issuer }}</span>
            </div>
            <div class="table-scroll">
              <table class="data-table receipt-table">
                <thead>
                  <tr><th>剪口</th><th>核查结果</th><th>核查结论</th><th>失败原因</th><th>经办人</th><th>时间</th></tr>
                </thead>
                <tbody>
                  <tr v-for="item in receipt.snapshot.items" :key="`${receipt.receipt_no}-${item.cut_code}`">
                    <td><b>剪口{{ item.cut_code }}</b></td>
                    <td>
                      <span class="badge" :class="item.passed ? 'badge-green' : 'badge-red'">
                        {{ item.result }}
                      </span>
                    </td>
                    <td class="small">{{ item.conclusion }}</td>
                    <td class="small error-text">{{ item.failure_reason || '—' }}</td>
                    <td>{{ item.checker }}</td>
                    <td class="small muted">{{ item.checked_at }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p v-if="receipt.snapshot.note" class="receipt-note muted small">{{ receipt.snapshot.note }}</p>
          </article>
        </section>

        <!-- ---------- 逐笔结果与历史 ---------- -->
        <section class="card" data-testid="items-section">
          <h3>逐笔核查结果、失败原因与经办人回查</h3>
          <div class="table-scroll">
            <table class="data-table">
              <thead>
                <tr><th>剪口 / 位置</th><th>当前状态</th><th>当前结论</th><th>失败原因 / 续办原因</th><th>核查历史与更正</th></tr>
              </thead>
              <tbody>
                <tr v-for="item in detail.items" :key="item.cut_code" :data-testid="`item-row-${item.cut_code}`">
                  <td>
                    <b class="cut-code">剪口{{ item.cut_code }}</b>
                    <div class="small muted">{{ item.cut.location }}</div>
                    <div class="small">申报 {{ item.cut.declared_code }}｜标牌 {{ item.cut.site_tag }}</div>
                  </td>
                  <td>
                    <span class="badge" :class="stateBadge(item.state)" :data-testid="`item-state-${item.cut_code}`">{{ item.state }}</span>
                    <div v-if="item.current_check?.acceptance_used" class="small error-text">
                      已用于 {{ item.current_check.acceptance_used }}
                    </div>
                  </td>
                  <td class="small">
                    <template v-if="item.current_check">
                      {{ item.current_check.conclusion }}
                      <div class="muted">{{ item.current_check.checker }} · {{ item.current_check.receipt_no }} · {{ item.current_check.checked_at }}</div>
                      <div v-if="item.current_check.superseded" class="error-text">
                        该结论已被 {{ item.current_check.superseded_by }} 作废，不可用于光照验收
                      </div>
                    </template>
                    <span v-else class="muted">尚未核查</span>
                  </td>
                  <td class="small">
                    <div v-if="item.failure_reason" class="error-text">失败原因：{{ item.failure_reason }}</div>
                    <div v-if="item.continue_reason" class="continue-reason" :data-testid="`continue-reason-${item.cut_code}`">
                      续办原因：{{ item.continue_reason }}
                    </div>
                    <span v-if="!item.failure_reason && !item.continue_reason" class="muted">—</span>
                  </td>
                  <td class="history-cell">
                    <details class="history-details" :data-testid="`history-${item.cut_code}`">
                      <summary>核查历史 {{ item.check_history.length }} 条 / 更正 {{ item.corrections.length }} 条</summary>
                      <ul class="history-list">
                        <li v-for="check in item.check_history" :key="check.id" :class="{ superseded: check.superseded }">
                          <span class="badge" :class="check.passed ? 'badge-green' : 'badge-red'">{{ check.passed ? '通过' : '不通过' }}</span>
                          {{ check.kind }} · {{ check.receipt_no }} · 第{{ check.seq }}笔 ·
                          经办人 <b>{{ check.checker }}</b> · {{ check.checked_at }}
                          <div class="muted">{{ check.conclusion }}</div>
                          <div v-if="check.failure_reason" class="error-text">{{ check.failure_reason }}</div>
                          <div v-if="check.superseded" class="error-text">已被 {{ check.superseded_by }} 更正作废（旧结论可回查）</div>
                        </li>
                        <li v-for="corr in item.corrections" :key="corr.correction_no" class="correction-li">
                          📮 {{ corr.title || corr.kind }}（{{ corr.correction_no }}，{{ corr.arrived_by }}，{{ corr.arrived_at }}）
                          <div class="muted">{{ corr.detail }}</div>
                        </li>
                        <li v-if="!item.check_history.length && !item.corrections.length" class="muted">暂无记录</li>
                      </ul>
                    </details>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <!-- ---------- 首次批量确认 ---------- -->
        <section v-if="detail.status === '草稿'" class="card" data-testid="confirm-section">
          <h3>批量确认逐笔复查</h3>
          <p class="muted small">为每一处剪口填写独立核查结果；默认按剪口台账预填（B 编号不符会预填错号失败）。</p>
          <div class="table-scroll">
            <table class="data-table finding-table">
              <thead><tr><th>剪口</th><th>核查结果</th><th>结论</th><th>失败原因（不通过时）</th><th>经办人</th></tr></thead>
              <tbody>
                <tr v-for="item in detail.items" :key="`confirm-${item.cut_code}`">
                  <td><b>剪口{{ item.cut_code }}</b></td>
                  <td>
                    <label class="radio-line">
                      <input type="radio" :value="true" v-model="confirmForms[item.cut_code].passed" :data-testid="`confirm-pass-${item.cut_code}`" /> 通过
                    </label>
                    <label class="radio-line">
                      <input type="radio" :value="false" v-model="confirmForms[item.cut_code].passed" :data-testid="`confirm-fail-${item.cut_code}`" /> 失败
                    </label>
                  </td>
                  <td><input v-model="confirmForms[item.cut_code].conclusion" class="cell-input" :data-testid="`confirm-conclusion-${item.cut_code}`" /></td>
                  <td><input v-model="confirmForms[item.cut_code].failure_reason" class="cell-input" :placeholder="confirmForms[item.cut_code].passed ? '通过时留空' : '填写失败原因'" :data-testid="`confirm-reason-${item.cut_code}`" /></td>
                  <td><input v-model="confirmForms[item.cut_code].checker" class="cell-input narrow" :data-testid="`confirm-checker-${item.cut_code}`" /></td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="form-actions">
            <button class="btn primary" type="button" data-testid="confirm-batch-submit" :disabled="busy" @click="submitConfirm">
              批量确认并保存批次回执 R1
            </button>
            <button class="btn" type="button" data-testid="confirm-auto-submit" :disabled="busy" @click="submitAutoConfirm">
              按台账自动核查并确认
            </button>
          </div>
        </section>

        <!-- ---------- 原批次续做 ---------- -->
        <section v-if="unfinishedItems.length" class="card continue-card" data-testid="continue-section">
          <h3>原批次续做（只受理未完成项）</h3>
          <p class="muted small">
            仅列出失败 / 待续办剪口（如 B 错号更正后、C 愈合不良更正后）；A 已在 R1 完结并用于验收，
            不会进入续做提交，服务端也会拒绝任何对 A 的重复登记。
          </p>
          <div class="table-scroll">
            <table class="data-table finding-table">
              <thead><tr><th>剪口</th><th>续做结果</th><th>结论</th><th>失败原因</th><th>经办人</th></tr></thead>
              <tbody>
                <tr v-for="item in unfinishedItems" :key="`continue-${item.cut_code}`">
                  <td>
                    <b>剪口{{ item.cut_code }}</b>
                    <div class="muted small">{{ item.state }}</div>
                  </td>
                  <td>
                    <label class="radio-line"><input type="radio" :value="true" v-model="continueForms[item.cut_code].passed" /> 通过</label>
                    <label class="radio-line"><input type="radio" :value="false" v-model="continueForms[item.cut_code].passed" /> 不通过</label>
                  </td>
                  <td><input v-model="continueForms[item.cut_code].conclusion" class="cell-input" :data-testid="`continue-conclusion-${item.cut_code}`" /></td>
                  <td><input v-model="continueForms[item.cut_code].failure_reason" class="cell-input" placeholder="不通过时填写" /></td>
                  <td><input v-model="continueForms[item.cut_code].checker" class="cell-input narrow" /></td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="form-actions">
            <button class="btn primary" type="button" data-testid="continue-batch-submit" :disabled="busy" @click="submitContinue">
              续做提交到原批次（生成续办回执）
            </button>
          </div>
          <ul v-if="continueResults.length" class="result-list">
            <li v-for="r in continueResults" :key="r.cut_code" :class="r.ok ? 'ok-text' : 'error-text'">
              剪口{{ r.cut_code }}：{{ r.message }}
            </li>
          </ul>
        </section>

        <!-- ---------- 更正登记 ---------- -->
        <section class="card" data-testid="correction-section">
          <h3>登记更正抵达（愈合不良更正 / 错号更正）</h3>
          <form class="correction-form" data-testid="correction-form" @submit.prevent="submitCorrection">
            <label class="form-field narrow">
              <span>剪口</span>
              <select v-model="correctionForm.cut_code" data-testid="correction-cut">
                <option v-for="item in detail.items" :key="item.cut_code" :value="item.cut_code">剪口{{ item.cut_code }}</option>
              </select>
            </label>
            <label class="form-field narrow">
              <span>更正类型</span>
              <select v-model="correctionForm.kind" data-testid="correction-kind">
                <option value="healing_poor">愈合不良更正（作废旧结论并退回复测）</option>
                <option value="number_fix">错号更正（更正编号后续做）</option>
                <option value="other">其他更正</option>
              </select>
            </label>
            <label class="form-field">
              <span>更正标题</span>
              <input v-model="correctionForm.title" data-testid="correction-title" placeholder="如：剪口C愈合不良更正" />
            </label>
            <label class="form-field grow">
              <span>更正详情</span>
              <input v-model="correctionForm.detail" data-testid="correction-detail" placeholder="现场核验情况、更正内容" />
            </label>
            <label class="form-field narrow">
              <span>送达人</span>
              <input v-model="correctionForm.arrived_by" data-testid="correction-by" />
            </label>
            <label class="form-field narrow">
              <span>更正单号（可空）</span>
              <input v-model="correctionForm.correction_no" data-testid="correction-no" placeholder="自动生成" />
            </label>
            <label v-if="correctionForm.kind === 'number_fix'" class="form-field narrow">
              <span>更正后编号</span>
              <input v-model="correctionForm.corrected_code" data-testid="correction-code" placeholder="如 PRUN-2026-1108-B" />
            </label>
            <button class="btn primary" type="submit" data-testid="correction-submit" :disabled="busy">登记更正</button>
          </form>
        </section>

        <!-- ---------- 凭回执预约光照复测 ---------- -->
        <section class="card" data-testid="book-section">
          <h3>光照条件 · 凭批次回执预约树冠实地复测</h3>
          <form class="book-form" data-testid="book-survey-form" @submit.prevent="submitBook">
            <label class="form-field grow">
              <span>选择回执（默认 R1 原回执，含 A 与 C 的初始结果）</span>
              <select v-model="bookReceiptNo" data-testid="book-receipt">
                <option v-for="r in detail.receipts" :key="r.receipt_no" :value="r.receipt_no">
                  {{ r.receipt_no }}（{{ r.kind }}，{{ r.issued_at }}）
                </option>
              </select>
            </label>
            <label class="form-field narrow">
              <span>预约人</span>
              <input v-model="bookBooker" data-testid="book-booker" />
            </label>
            <button class="btn primary" type="submit" data-testid="book-survey-submit" :disabled="busy">
              预约联合复测（回执中当前有效的通过剪口）
            </button>
          </form>
          <p class="muted small">
            预约时服务端会逐笔校验回执结果当前仍有效：已被更正作废的剪口（如退回后的 C 旧结论）不能再纳入；
            同一回执的进行中作业单不可重复预约。
          </p>

          <LightSurveyPanel ref="surveyPanelRef" :batch-no="detail.batch_no" @changed="onSurveyChanged" />

          <div v-if="detail.survey_feedback.length" class="feedback-box" data-testid="survey-feedback">
            <h4>实际测到的范围 · 已回给修剪班</h4>
            <ul>
              <li v-for="fb in detail.survey_feedback" :key="fb.id" :data-testid="`feedback-${fb.order_no}`">
                <span class="muted small">{{ fb.created_at }}</span>｜作业单
                <b class="mono">{{ fb.order_no }}</b>｜实测地点：
                <b class="ok-text">{{ fb.measured_cuts.join('、') }}</b>
                <div class="small">{{ fb.payload.message }}</div>
              </li>
            </ul>
          </div>
        </section>
      </div>

      <aside v-else class="card placeholder-card">
        <p>选择左侧批次查看回执、逐笔结果、续办原因与光照复测作业。</p>
      </aside>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import LightSurveyPanel from '@/components/LightSurveyPanel.vue'
import {
  confirmBatch,
  continueBatch,
  createBatch,
  getBatch,
  listBatches,
  listCuts,
  registerCorrection,
  bookSurvey,
  type BatchDetail,
  type BatchSummary,
  type CutPoint,
  type ItemResult,
} from '@/api/review'

type FindingForm = { passed: boolean; conclusion: string; failure_reason: string; checker: string }

const cuts = ref<CutPoint[]>([])
const batches = ref<BatchSummary[]>([])
const detail = ref<BatchDetail | null>(null)
const selectedNo = ref('')
const busy = ref(false)
const pageError = ref('')
const notice = ref<{ kind: 'ok' | 'err'; text: string } | null>(null)

const showCreate = ref(true)
const selectedCuts = reactive<Record<string, boolean>>({})
const maintainer = ref('林养护')
const remark = ref('')

const confirmForms = reactive<Record<string, FindingForm>>({})
const continueForms = reactive<Record<string, FindingForm>>({})
const continueResults = ref<ItemResult[]>([])

const correctionForm = reactive({
  cut_code: 'C',
  kind: 'healing_poor' as 'healing_poor' | 'number_fix' | 'other',
  title: '',
  detail: '',
  arrived_by: '郑修剪',
  correction_no: '',
  corrected_code: '',
})

const bookReceiptNo = ref('')
const bookBooker = ref('林养护')
const surveyPanelRef = ref<InstanceType<typeof LightSurveyPanel> | null>(null)

const unfinishedItems = computed(() =>
  detail.value ? detail.value.items.filter((i) => i.state === '失败' || i.state === '待续办') : [],
)

function flash(kind: 'ok' | 'err', text: string) {
  notice.value = { kind, text }
}

function stateBadge(state: string): string {
  if (state === '通过' || state === '已确认' || state === '已办结' || state === '已完成') return 'badge-green'
  if (state === '失败' || state === '待续办') return 'badge-red'
  if (state === '续办中') return 'badge-amber'
  if (state === '草稿' || state === '待核查' || state === '待领工') return 'badge-gray'
  if (state === '已领工' || state === '测量中') return 'badge-blue'
  return 'badge-gray'
}

function defaultFinding(cut: CutPoint, positive = true): FindingForm {
  const mismatch = cut.declared_code && cut.ledger_code && cut.declared_code !== cut.ledger_code
  if (mismatch) {
    return {
      passed: false,
      conclusion: '剪口编号与修剪台账无法逐笔对应，判定错号',
      failure_reason: `错号：申报编号「${cut.declared_code}」与台账编号「${cut.ledger_code}」不一致（现场标牌「${cut.site_tag}」）`,
      checker: cut.initial_checker || '复查员',
    }
  }
  if (!positive || cut.healing === '愈合不良') {
    return {
      passed: false,
      conclusion: `逐笔核查不通过：${cut.healing}`,
      failure_reason: `剪口愈合状态为「${cut.healing}」，需更正后重新复查`,
      checker: cut.initial_checker || '复查员',
    }
  }
  return {
    passed: true,
    conclusion: `剪口${cut.cut_code}逐笔核查通过：${cut.healing}，编号对应一致`,
    failure_reason: '',
    checker: cut.initial_checker || '复查员',
  }
}

function initForms(batch: BatchDetail) {
  for (const item of batch.items) {
    confirmForms[item.cut_code] = defaultFinding(item.cut)
    const reopen = item.state === '待续办' || item.state === '失败'
    const base = defaultFinding(item.cut, false)
    continueForms[item.cut_code] = reopen
      ? {
          passed: item.cut.healing !== '愈合不良',
          conclusion: item.cut.healing === '愈合不良'
            ? '更正属实：剪口愈合不良，需二次处理并持续观察'
            : `剪口${item.cut_code}续做核查通过，编号/愈合已核对`,
          failure_reason: item.cut.healing === '愈合不良' ? '愈合不良更正核验属实' : '',
          checker: item.cut.initial_checker || '养护复查员',
        }
      : base
  }
  continueResults.value = []
  if (!bookReceiptNo.value && batch.receipts.length) {
    bookReceiptNo.value = batch.receipts[0].receipt_no
  }
  if (!batch.receipts.some((r) => r.receipt_no === bookReceiptNo.value) && batch.receipts.length) {
    bookReceiptNo.value = batch.receipts[0].receipt_no
  }
  if (!batch.items.some((i) => i.cut_code === correctionForm.cut_code) && batch.items.length) {
    correctionForm.cut_code = batch.items[0].cut_code
  }
}

async function loadCuts() {
  try {
    const result = await listCuts()
    cuts.value = result.items
    for (const cut of result.items) {
      if (selectedCuts[cut.cut_code] === undefined) {
        selectedCuts[cut.cut_code] = ['A', 'B', 'C'].includes(cut.cut_code)
      }
    }
  } catch (exc) {
    pageError.value = exc instanceof Error ? exc.message : '剪口台账读取失败'
  }
}

async function loadBatches(selectNo?: string) {
  try {
    const result = await listBatches()
    batches.value = result.items
    const target = selectNo || selectedNo.value || (result.items[0]?.batch_no ?? '')
    if (target && result.items.some((b) => b.batch_no === target)) {
      await openBatch(target)
    } else {
      detail.value = null
      selectedNo.value = ''
    }
  } catch (exc) {
    pageError.value = exc instanceof Error ? exc.message : '批次列表读取失败'
  }
}

async function openBatch(batchNo: string) {
  selectedNo.value = batchNo
  pageError.value = ''
  try {
    detail.value = await getBatch(batchNo)
    initForms(detail.value)
  } catch (exc) {
    pageError.value = exc instanceof Error ? exc.message : '批次详情读取失败'
    detail.value = null
  }
}

async function reloadDetail() {
  if (!selectedNo.value) return
  try {
    detail.value = await getBatch(selectedNo.value)
    initForms(detail.value)
    await loadBatches()
  } catch (exc) {
    pageError.value = exc instanceof Error ? exc.message : '批次刷新失败'
  }
}

async function submitCreateBatch() {
  const codes = cuts.value.map((c) => c.cut_code).filter((code) => selectedCuts[code])
  if (!codes.length) {
    flash('err', '请至少勾选一处剪口')
    return
  }
  busy.value = true
  pageError.value = ''
  try {
    const result = await createBatch({ cut_codes: codes, maintainer: maintainer.value, remark: remark.value })
    if (!result.ok || !result.batch) throw new Error(result.message)
    flash('ok', result.message)
    remark.value = ''
    await loadBatches(result.batch.batch_no)
  } catch (exc) {
    pageError.value = exc instanceof Error ? exc.message : '建批失败'
  } finally {
    busy.value = false
  }
}

async function submitConfirm() {
  if (!detail.value) return
  busy.value = true
  try {
    const items = detail.value.items.map((item) => {
      const form = confirmForms[item.cut_code]
      return {
        cut_code: item.cut_code,
        passed: form.passed,
        conclusion: form.conclusion,
        failure_reason: form.passed ? null : form.failure_reason,
        checker: form.checker,
      }
    })
    const result = await confirmBatch(detail.value.batch_no, { items })
    if (!result.ok) throw new Error(result.message)
    flash('ok', result.message)
    await reloadDetail()
  } catch (exc) {
    pageError.value = exc instanceof Error ? exc.message : '批量确认失败'
  } finally {
    busy.value = false
  }
}

async function submitAutoConfirm() {
  if (!detail.value) return
  busy.value = true
  try {
    const result = await confirmBatch(detail.value.batch_no, {})
    if (!result.ok) throw new Error(result.message)
    flash('ok', `${result.message}（按台账自动核查）`)
    await reloadDetail()
  } catch (exc) {
    pageError.value = exc instanceof Error ? exc.message : '自动确认失败'
  } finally {
    busy.value = false
  }
}

async function submitContinue() {
  if (!detail.value) return
  busy.value = true
  continueResults.value = []
  try {
    const items = unfinishedItems.value.map((item) => {
      const form = continueForms[item.cut_code]
      return {
        cut_code: item.cut_code,
        passed: form.passed,
        conclusion: form.conclusion,
        failure_reason: form.passed ? null : form.failure_reason,
        checker: form.checker,
      }
    })
    const result = await continueBatch(detail.value.batch_no, { checker: '养护复查员', items })
    continueResults.value = result.results ?? []
    if (!result.ok) {
      flash('err', result.message)
    } else {
      flash('ok', result.message)
    }
    await reloadDetail()
    void surveyPanelRef.value?.reload()
  } catch (exc) {
    pageError.value = exc instanceof Error ? exc.message : '续做提交失败'
  } finally {
    busy.value = false
  }
}

async function submitCorrection() {
  if (!detail.value) return
  if (!correctionForm.detail.trim() && correctionForm.kind !== 'other') {
    flash('err', '请填写更正详情')
    return
  }
  busy.value = true
  try {
    const result = await registerCorrection(detail.value.batch_no, {
      cut_code: correctionForm.cut_code,
      kind: correctionForm.kind,
      title: correctionForm.title,
      detail: correctionForm.detail,
      arrived_by: correctionForm.arrived_by,
      correction_no: correctionForm.correction_no || undefined,
      corrected_code: correctionForm.corrected_code || undefined,
    })
    if (!result.ok) throw new Error(result.message)
    const extra = result.old_conclusion
      ? `；旧结论经办人 ${result.old_conclusion.checker} 可按 ${result.old_conclusion.receipt_no} 回查`
      : ''
    const returned = result.survey_returns?.length
      ? `；复测单已退回，剩余 ${result.survey_returns.map((r) => r.remaining_codes.join('/')).join('、')}`
      : ''
    flash('ok', `${result.message}${extra}${returned}`)
    correctionForm.title = ''
    correctionForm.detail = ''
    correctionForm.correction_no = ''
    correctionForm.corrected_code = ''
    await reloadDetail()
    void surveyPanelRef.value?.reload()
  } catch (exc) {
    pageError.value = exc instanceof Error ? exc.message : '更正登记失败'
  } finally {
    busy.value = false
  }
}

async function submitBook() {
  if (!detail.value) return
  if (!bookReceiptNo.value) {
    flash('err', '请选择回执')
    return
  }
  busy.value = true
  try {
    const result = await bookSurvey({ receipt_no: bookReceiptNo.value, booker: bookBooker.value })
    if (!result.ok) throw new Error(result.message)
    flash('ok', result.message)
    await surveyPanelRef.value?.reload()
    await reloadDetail()
  } catch (exc) {
    pageError.value = exc instanceof Error ? exc.message : '预约复测失败'
  } finally {
    busy.value = false
  }
}

async function onSurveyChanged() {
  await reloadDetail()
}

onMounted(async () => {
  await loadCuts()
  await loadBatches()
})
</script>

<style scoped>
.review-page { --brand: #175849; }
.flow-hint {
  display: flex; flex-wrap: wrap; align-items: center; gap: 8px;
  background: #fff; border: 1px solid var(--border); border-radius: 10px;
  padding: 10px 14px; font-size: 12.5px; color: #344e40; margin-bottom: 14px;
}
.flow-hint span { background: #e6ede7; border-radius: 6px; padding: 4px 9px; white-space: nowrap; }
.flow-hint i { color: #708c70; font-style: normal; }
.card { background: #fff; border: 1px solid var(--border); border-radius: 12px; padding: 16px 18px; margin-bottom: 16px; }
.card h3 { margin: 0 0 10px; font-size: 17px; color: #173c32; }
.create-card h3 { margin-bottom: 12px; }
.cut-code { font-family: 'IBM Plex Mono', monospace; font-size: 15px; color: #175849; }
.code-line { line-height: 1.7; }
.create-form, .correction-form, .book-form { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; margin-top: 14px; }
.form-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.form-field.grow { flex: 1; min-width: 220px; }
.form-field.narrow { min-width: 150px; }
.form-field input, .form-field select, .cell-input {
  border: 1px solid #9eafa4; border-radius: 6px; padding: 8px; font: inherit; background: #fff;
}
.cell-input { width: 100%; min-width: 120px; }
.cell-input.narrow { min-width: 90px; }
.review-layout { display: grid; grid-template-columns: 280px minmax(0, 1fr); gap: 16px; align-items: start; }
.batch-list-card { position: sticky; top: 16px; max-height: calc(100vh - 32px); overflow-y: auto; }
.batch-item {
  display: flex; flex-direction: column; gap: 4px; width: 100%; text-align: left;
  border: 1px solid var(--border); background: #fbfdfb; border-radius: 10px;
  padding: 10px 12px; margin-bottom: 8px; cursor: pointer; font: inherit;
}
.batch-item:hover { border-color: #708c70; }
.batch-item.active { border-color: #175849; box-shadow: 0 0 0 2px rgb(23 88 73 / 12%); background: #f1f6f2; }
.batch-no { font-family: 'IBM Plex Mono', monospace; font-weight: 700; color: #173c32; font-size: 13.5px; }
.placeholder-card { color: var(--muted); font-size: 14px; padding: 28px; text-align: center; }
.detail-head-card { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
.detail-head-card h3 { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin: 0; }
.detail-head-card p { margin: 6px 0 0; }
.receipt-card { border: 1px solid var(--border); border-radius: 10px; padding: 12px; margin-top: 12px; background: #fbfdfb; }
.receipt-card.original { border: 2px solid #c99a3d; background: #fffdf6; }
.receipt-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 10px; }
.receipt-no { font-family: 'IBM Plex Mono', monospace; font-size: 14px; color: #173c32; }
.receipt-note { margin: 8px 0 0; }
.badge { display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 12px; font-weight: 600; white-space: nowrap; }
.badge-green { background: #e3f4e8; color: #1e7a46; }
.badge-blue { background: #e4eefc; color: #1f5fa8; }
.badge-amber { background: #fdf0dc; color: #9a5b12; }
.badge-red { background: #fde8e6; color: #b42318; }
.badge-gray { background: #eef1f0; color: #50665e; }
.small { font-size: 12px; line-height: 1.55; }
.muted { color: var(--muted); }
.ok-text { color: #1e7a46; }
.error-text { color: #b42318; }
.ok-banner, .error-banner { border-radius: 8px; padding: 10px 14px; font-size: 13px; margin: 0 0 12px; }
.ok-banner { background: #e3f4e8; color: #1e7a46; border: 1px solid #bfe3cc; }
.error-banner { background: #fde8e6; color: #b42318; border: 1px solid #f3c4bf; }
.radio-line { display: inline-flex; align-items: center; gap: 4px; margin-right: 10px; font-size: 13px; white-space: nowrap; }
.form-actions { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 12px; }
.continue-card { border-color: #e0c98f; background: #fffdf6; }
.continue-reason { margin-top: 4px; color: #9a5b12; }
.result-list { margin: 10px 0 0; padding-left: 18px; font-size: 13px; display: grid; gap: 4px; }
.history-details summary { cursor: pointer; color: #344e40; font-weight: 600; font-size: 12.5px; }
.history-list { list-style: none; margin: 8px 0 0; padding: 0; display: grid; gap: 8px; }
.history-list li { border-left: 3px solid #cfdbd5; padding: 6px 10px; background: #f7faf8; border-radius: 0 8px 8px 0; font-size: 12px; line-height: 1.6; }
.history-list li.superseded { border-left-color: #b42318; background: #fdf3f2; opacity: 0.92; }
.correction-li { border-left-color: #c99a3d !important; background: #fff8e8 !important; }
.feedback-box { margin-top: 16px; border: 1px solid #bfe3cc; background: #f1f8f3; border-radius: 10px; padding: 12px 14px; }
.feedback-box h4 { margin: 0 0 8px; font-size: 14px; color: #1e7a46; }
.feedback-box ul { margin: 0; padding-left: 18px; display: grid; gap: 6px; font-size: 13px; }
.mono { font-family: 'IBM Plex Mono', monospace; }
@media (max-width: 1100px) {
  .review-layout { grid-template-columns: 1fr; }
  .batch-list-card { position: static; max-height: none; }
}
</style>
