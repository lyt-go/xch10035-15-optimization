/** 修剪复查批次与光照复测作业的类型与请求封装。 */
import { request } from './client'

// ---------- 类型（与后端 app/services 输出对齐） ----------

export type CutPoint = {
  cut_code: string
  pruning_id: number | null
  tree_code: string
  location: string
  declared_code: string
  site_tag: string
  ledger_code: string
  healing: string
  initial_checker: string
  note: string
  latest_review: {
    state: string
    batch_no: string
    continue_reason: string | null
    passed: number | boolean
    conclusion: string
    checker: string
    receipt_no: string
    superseded: number | boolean
    usable: number | boolean
    acceptance_used: string | null
    checked_at: string
  } | null
}

export type CheckRecord = {
  id: number
  batch_no: string
  cut_code: string
  round: number
  seq: number
  passed: boolean
  conclusion: string
  failure_reason: string | null
  checker: string
  checked_at: string
  receipt_no: string
  kind: string
  superseded: boolean
  superseded_by: string | null
  usable: boolean
  acceptance_used: string | null
  extra?: string
}

export type Correction = {
  correction_no: string
  batch_no: string
  cut_code: string
  kind: string
  title: string
  detail: string
  arrived_by: string
  arrived_at: string
  payload?: Record<string, unknown>
}

export type ReviewItem = {
  id: number
  batch_no: string
  cut_code: string
  seq: number
  state: string
  current_check_id: number | null
  failure_reason: string | null
  continue_reason: string | null
  created_at: string
  updated_at: string
  cut: CutPoint
  check_history: CheckRecord[]
  corrections: Correction[]
  current_check: CheckRecord | null
}

export type ReceiptItem = {
  cut_code: string
  label: string
  location?: string | null
  passed: boolean
  result: string
  conclusion: string
  failure_reason?: string | null
  checker: string
  checked_at: string
  check_seq: number
}

export type Receipt = {
  receipt_no: string
  batch_no: string
  version: number
  kind: string
  issued_at: string
  issuer: string
  summary: Record<string, number>
  snapshot: {
    receipt_no: string
    batch_no: string
    version: number
    kind: string
    tree_code: string
    issued_at: string
    issuer: string
    summary: Record<string, number>
    items: ReceiptItem[]
    based_on_receipts?: string[]
    note?: string
  }
}

export type SurveyReading = {
  cut_code: string
  light_intensity: string
  shade?: string
  note?: string
  measured_by?: string
  measured_at?: string
}

export type ScopeEntry = {
  cut_code: string
  label: string
  location?: string | null
  tree_code?: string
  receipt_no: string
  check_id: number
  check_seq: number
  conclusion: string
  checker: string
  state: '有效' | '已退回' | '已实测'
  measured: boolean
  reading: SurveyReading | null
  return_reason: string | null
  returned_at: string | null
  returned_by: string | null
}

export type ScopeChange = { at: string; action: string; [key: string]: unknown }

export type SurveyOrder = {
  order_no: string
  batch_no: string
  receipt_no: string
  tree_code: string
  canopy_scope: string
  status: string
  team: string | null
  leader: string | null
  claimed_at: string | null
  booker: string | null
  planned_date: string
  remark: string
  created_at: string
  updated_at: string
  scope: ScopeEntry[]
  scope_changes: ScopeChange[]
  readings: SurveyReading[]
  feedback_at: string | null
  effective_scope: ScopeEntry[]
  returned_scope: ScopeEntry[]
  measured_scope: ScopeEntry[]
  remaining_codes: string[]
  can_continue: boolean
  needs_reclaim: boolean
}

export type SurveyFeedback = {
  id: number
  order_no: string
  batch_no: string
  receipt_no: string
  measured_cuts: string[]
  payload: {
    message?: string
    reported_to?: string
    measured_by?: string
    measured_at?: string
    readings?: SurveyReading[]
  }
  created_at: string
}

export type BatchSummary = {
  batch_no: string
  tree_code: string
  maintainer: string
  status: string
  remark: string
  created_at: string
  updated_at: string
  state_counts: Record<string, number>
  latest_receipt: { receipt_no: string; version: number; kind: string } | null
  receipt_count: number
}

export type BatchDetail = BatchSummary & {
  items: ReviewItem[]
  receipts: Receipt[]
  corrections: Correction[]
  survey_orders: SurveyOrder[]
  survey_feedback: SurveyFeedback[]
  open_items: { cut_code: string; state: string; continue_reason: string | null }[]
}

export type ItemResult = { cut_code: string; ok: boolean; message: string; receipt_no?: string; next_state?: string }

export type BatchMutationResult = {
  ok: boolean
  message: string
  receipt_no?: string
  summary?: Record<string, number>
  results?: ItemResult[]
  batch?: BatchDetail
  correction_no?: string
  old_conclusion?: { checker: string; receipt_no: string; trace_hint: string } | null
  survey_returns?: { order_no: string; remaining_codes: string[]; can_continue: boolean; needs_reclaim: boolean; message: string }[]
  order?: SurveyOrder
  feedback?: SurveyFeedback['payload']
  errors?: { cut_code: string; message: string }[]
}

// ---------- 底层请求 ----------

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  const data = (await response.json().catch(() => ({}))) as Record<string, unknown>
  if (!response.ok) {
    const detail = typeof data.detail === 'string' ? data.detail : `接口返回 ${response.status}`
    throw new Error(detail)
  }
  return data as T
}

function getJson<T>(path: string): Promise<T> {
  return api<T>(path)
}

function postJson<T>(path: string, body?: unknown): Promise<T> {
  return api<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })
}

// ---------- 剪口台账 / 批次 ----------

export function listCuts(): Promise<{ items: CutPoint[] }> {
  return getJson('/api/pruning-review/cuts')
}

export function listBatches(): Promise<{ items: BatchSummary[] }> {
  return getJson('/api/pruning-review/batches')
}

export function getBatch(batchNo: string): Promise<BatchDetail> {
  return getJson(`/api/pruning-review/batches/${encodeURIComponent(batchNo)}`)
}

export type BatchCreateBody = { cut_codes: string[]; maintainer?: string; remark?: string }

export function createBatch(body: BatchCreateBody): Promise<BatchMutationResult> {
  return postJson('/api/pruning-review/batches', body)
}

export type ItemFindingInput = {
  cut_code: string
  passed: boolean
  conclusion?: string
  failure_reason?: string | null
  checker?: string | null
  corrected_code?: string | null
}

export function confirmBatch(
  batchNo: string,
  body: { checker?: string; checked_at?: string; items?: ItemFindingInput[] | null },
): Promise<BatchMutationResult> {
  return postJson(`/api/pruning-review/batches/${encodeURIComponent(batchNo)}/confirm`, body)
}

export function continueBatch(
  batchNo: string,
  body: { checker?: string; items: ItemFindingInput[] },
): Promise<BatchMutationResult> {
  return postJson(`/api/pruning-review/batches/${encodeURIComponent(batchNo)}/continue`, body)
}

export type CorrectionBody = {
  cut_code: string
  kind: 'healing_poor' | 'number_fix' | 'other'
  title?: string
  detail?: string
  arrived_by?: string
  correction_no?: string
  corrected_code?: string
}

export function registerCorrection(batchNo: string, body: CorrectionBody): Promise<BatchMutationResult> {
  return postJson(`/api/pruning-review/batches/${encodeURIComponent(batchNo)}/corrections`, body)
}

// ---------- 光照复测作业 ----------

export function listSurveys(params: { batch_no?: string } = {}): Promise<{ items: SurveyOrder[] }> {
  const query = new URLSearchParams()
  if (params.batch_no) query.set('batch_no', params.batch_no)
  const suffix = query.toString() ? `?${query.toString()}` : ''
  return getJson(`/api/light-surveys${suffix}`)
}

export function bookSurvey(body: {
  receipt_no: string
  booker?: string
  cut_codes?: string[]
  planned_date?: string
  remark?: string
}): Promise<BatchMutationResult & { order: SurveyOrder }> {
  return postJson('/api/light-surveys/book', body)
}

export function claimSurvey(orderNo: string, body: { team: string; leader?: string; claimed_by?: string }) {
  return postJson<BatchMutationResult & { order: SurveyOrder }>(
    `/api/light-surveys/${encodeURIComponent(orderNo)}/claim`,
    body,
  )
}

export function returnSurveyCut(orderNo: string, body: { cut_code: string; reason: string; returned_by?: string }) {
  return postJson<BatchMutationResult & { order: SurveyOrder; can_continue: boolean; needs_reclaim: boolean; remaining_codes: string[] }>(
    `/api/light-surveys/${encodeURIComponent(orderNo)}/return-cut`,
    body,
  )
}

export function measureSurvey(
  orderNo: string,
  body: { measured_by?: string; measured_at?: string; readings: SurveyReading[] },
) {
  return postJson<BatchMutationResult & { order: SurveyOrder; feedback: SurveyFeedback['payload'] }>(
    `/api/light-surveys/${encodeURIComponent(orderNo)}/measure`,
    body,
  )
}
