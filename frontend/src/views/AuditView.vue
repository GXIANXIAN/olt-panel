<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  ArrowRight,
  Close,
  Document,
  Download,
  InfoFilled,
  Refresh,
  Search,
  User,
  WarningFilled,
} from '@element-plus/icons-vue'

import PageHeader from '@/components/PageHeader.vue'
import StatusPill from '@/components/StatusPill.vue'
import { ApiError, apiRequest, errorText } from '@/api/http'
import { formatDateTime } from '@/lib/format'
import type { Tone } from '@/lib/status'
import { useAuthStore } from '@/stores/auth'

type TimePresetKey = 'all' | '24h' | '7d' | '30d'

interface AuditItem {
  id: number
  ts: string
  user_id: number | null
  username: string | null
  client_ip: string | null
  action: string
  target: string | null
  params_sanitized: string | null
  result: string
}

interface AuditListResponse {
  items: AuditItem[]
  total: number
  page: number
  page_size: number
  actions: string[]
}

interface AppliedFilters {
  action: string
  username: string
  result: string
  q: string
  startIso: string
  endIso: string
  page: number
}

interface TimePreset {
  key: TimePresetKey
  label: string
  ms: number | null
}

interface SelectOption {
  value: string
  label: string
}

interface ResultMeta {
  label: string
  tone: Tone
}

const PAGE_SIZE = 20
const DAY_MS = 86_400_000

const EMPTY_APPLIED: AppliedFilters = {
  action: '',
  username: '',
  result: '',
  q: '',
  startIso: '',
  endIso: '',
  page: 1,
}

const TIME_PRESETS: TimePreset[] = [
  { key: 'all', label: '不限时间', ms: null },
  { key: '24h', label: '最近 24 小时', ms: DAY_MS },
  { key: '7d', label: '最近 7 天', ms: 7 * DAY_MS },
  { key: '30d', label: '最近 30 天', ms: 30 * DAY_MS },
]

const ACTION_LABELS: Record<string, string> = {
  login: '登录',
  logout: '退出登录',
  'device.update': '修改轮询设置',
  'user.create': '新增用户',
  'user.update': '修改用户',
  'user.reset_password': '重置密码',
  'user.change_password': '修改密码',
  'alert.ack': '确认告警',
  'alert.ignore': '忽略告警',
  'alert.resolve': '恢复告警',
  'alert.rule.update': '修改告警规则',
  'alert.rule.toggle': '启停告警规则',
  'alert.rule.override': '覆盖规则阈值',
  'alert.rule.override_delete': '删除规则覆盖',
  'report.generate': '生成报表',
  'report.download': '下载报表',
  'backup.create': '创建备份',
  'audit.export': '导出审计日志',
}

const RESULT_META: Record<string, ResultMeta> = {
  ok: { label: '操作成功', tone: 'ok' },
  success: { label: '登录成功', tone: 'ok' },
  failed: { label: '操作失败', tone: 'bad' },
  failure: { label: '登录失败', tone: 'bad' },
  denied: { label: '权限拒绝', tone: 'warn' },
  locked: { label: '登录锁定', tone: 'warn' },
  disabled: { label: '账号停用', tone: 'muted' },
}

const RESULT_OPTIONS: SelectOption[] = [
  { value: '', label: '全部结果' },
  { value: 'ok', label: '成功 (ok)' },
  { value: 'failed', label: '失败 (failed)' },
  { value: 'denied', label: '拒绝 (denied)' },
  { value: 'success', label: '登录成功 (success)' },
  { value: 'failure', label: '登录失败 (failure)' },
  { value: 'locked', label: '登录锁定 (locked)' },
  { value: 'disabled', label: '账号停用 (disabled)' },
]

const auth = useAuthStore()
const router = useRouter()

const items = ref<AuditItem[]>([])
const total = ref(0)
const actions = ref<string[]>([])
const loading = ref(true)
const refreshing = ref(false)
const error = ref('')
const exporting = ref(false)
const exportError = ref('')
const formError = ref('')
const timePreset = ref<TimePresetKey | 'custom'>('all')

const draft = reactive({
  action: '',
  username: '',
  result: '',
  q: '',
  start: null as Date | null,
  end: null as Date | null,
})

const applied = reactive<AppliedFilters>({ ...EMPTY_APPLIED })

const detailOpen = ref(false)
const detailItem = ref<AuditItem | null>(null)

let loadToken = 0

const subtitle =
  '查看登录、配置变更、告警处置与导出等关键操作记录，按条件筛选并导出 CSV。'

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))

const actionOptions = computed<SelectOption[]>(() => {
  const codes = [...actions.value]
  for (const code of [applied.action, draft.action]) {
    if (code && !codes.includes(code)) codes.push(code)
  }
  return codes.map((code) => ({ value: code, label: actionOptionLabel(code) }))
})

const resultOptions = computed<SelectOption[]>(() => {
  const list = [...RESULT_OPTIONS]
  for (const code of [applied.result, draft.result]) {
    if (code && !list.some((option) => option.value === code)) {
      list.push({ value: code, label: code })
    }
  }
  return list
})

const appliedChips = computed<string[]>(() => {
  const chips: string[] = []
  if (applied.action) {
    const label = actionLabel(applied.action)
    chips.push(label ? `动作 · ${label} (${applied.action})` : `动作 · ${applied.action}`)
  }
  if (applied.username) chips.push(`用户 · ${truncateText(applied.username, 20)}`)
  if (applied.result) {
    const meta = RESULT_META[applied.result]
    chips.push(meta ? `结果 · ${meta.label} (${applied.result})` : `结果 · ${applied.result}`)
  }
  if (applied.q) chips.push(`关键字 · ${truncateText(applied.q, 26)}`)
  if (applied.startIso || applied.endIso) {
    const from = applied.startIso ? formatDateTime(applied.startIso) : '不限'
    const to = applied.endIso ? formatDateTime(applied.endIso) : '不限'
    chips.push(`时间 · ${from} → ${to}`)
  }
  return chips
})

const draftDirty = computed(() => {
  return (
    draft.action !== applied.action ||
    draft.username.trim() !== applied.username ||
    draft.result !== applied.result ||
    draft.q.trim() !== applied.q ||
    draftIso(draft.start) !== applied.startIso ||
    draftIso(draft.end) !== applied.endIso
  )
})

function actionLabel(code: string): string {
  return ACTION_LABELS[code] ?? ''
}

function actionOptionLabel(code: string): string {
  const label = actionLabel(code)
  return label ? `${label} · ${code}` : code
}

function resultMeta(code: string): ResultMeta {
  return RESULT_META[code] ?? { label: code, tone: 'muted' }
}

function isFailureResult(result: string): boolean {
  return result === 'failed' || result === 'failure'
}

function truncateText(text: string, max: number): string {
  if (text.length <= max) return text
  return `${text.slice(0, max)}…`
}

function draftIso(value: Date | null): string {
  if (!value) return ''
  const time = new Date(value).getTime()
  return Number.isFinite(time) ? new Date(time).toISOString() : ''
}

function timeParts(value: string | null | undefined): { date: string; time: string } {
  const full = formatDateTime(value)
  if (full === '—') return { date: '—', time: '' }
  const space = full.indexOf(' ')
  if (space < 0) return { date: full, time: '' }
  return { date: full.slice(0, space), time: full.slice(space + 1) }
}

function prettyParams(raw: string | null): string {
  if (!raw) return ''
  try {
    return JSON.stringify(JSON.parse(raw), null, 2)
  } catch {
    return raw
  }
}

function buildQuery(filters: AppliedFilters, paged: boolean): string {
  const params = new URLSearchParams()
  if (filters.action) params.set('action', filters.action)
  if (filters.username) params.set('username', filters.username)
  if (filters.result) params.set('result', filters.result)
  if (filters.q) params.set('q', filters.q)
  if (filters.startIso) params.set('start', filters.startIso)
  if (filters.endIso) params.set('end', filters.endIso)
  if (paged) {
    params.set('page', String(filters.page))
    params.set('page_size', String(PAGE_SIZE))
  }
  return params.toString()
}

async function redirectIfUnauthorized(err: unknown): Promise<boolean> {
  if (err instanceof ApiError && err.status === 401) {
    auth.clear()
    await router.replace({ name: 'login' })
    return true
  }
  return false
}

async function load(silent = false): Promise<void> {
  const token = ++loadToken
  if (silent) refreshing.value = true
  else loading.value = true
  try {
    const data = await apiRequest<AuditListResponse>(`/audit?${buildQuery(applied, true)}`)
    if (token !== loadToken) return

    const list = Array.isArray(data.items) ? data.items : []
    if (list.length === 0 && applied.page > 1) {
      if (data.total > 0) {
        applied.page = 1
        void load(false)
        return
      }
      applied.page = 1
    }

    items.value = list
    total.value = typeof data.total === 'number' ? data.total : 0
    actions.value = Array.isArray(data.actions) ? data.actions : []
    if (typeof data.page === 'number' && data.page >= 1) applied.page = data.page
    error.value = ''
  } catch (err) {
    if (token !== loadToken) return
    if (await redirectIfUnauthorized(err)) return
    error.value = errorText(err)
  } finally {
    if (token === loadToken) {
      loading.value = false
      refreshing.value = false
    }
  }
}

function refresh(): void {
  if (loading.value || refreshing.value) return
  void load(true)
}

function applyFilters(): void {
  formError.value = ''
  exportError.value = ''
  const startMs = draft.start ? draft.start.getTime() : null
  const endMs = draft.end ? draft.end.getTime() : null
  if (startMs !== null && !Number.isFinite(startMs)) {
    formError.value = '开始时间格式无效，请重新选择'
    return
  }
  if (endMs !== null && !Number.isFinite(endMs)) {
    formError.value = '结束时间格式无效，请重新选择'
    return
  }
  if (startMs !== null && endMs !== null && endMs <= startMs) {
    formError.value = '结束时间必须晚于开始时间'
    return
  }

  applied.action = draft.action || ''
  applied.username = draft.username.trim()
  applied.result = draft.result || ''
  applied.q = draft.q.trim()
  draft.username = applied.username
  draft.q = applied.q
  applied.startIso = startMs !== null ? new Date(startMs).toISOString() : ''
  applied.endIso = endMs !== null ? new Date(endMs).toISOString() : ''
  applied.page = 1
  void load(false)
}

function resetFilters(): void {
  formError.value = ''
  exportError.value = ''
  draft.action = ''
  draft.username = ''
  draft.result = ''
  draft.q = ''
  draft.start = null
  draft.end = null
  timePreset.value = 'all'
  Object.assign(applied, EMPTY_APPLIED)
  void load(false)
}

function applyTimePreset(key: TimePresetKey): void {
  const preset = TIME_PRESETS.find((item) => item.key === key)
  if (!preset) return
  if (preset.ms === null) {
    draft.start = null
    draft.end = null
    timePreset.value = 'all'
    return
  }
  const end = new Date()
  end.setSeconds(0, 0)
  draft.start = new Date(end.getTime() - preset.ms)
  draft.end = end
  timePreset.value = key
  formError.value = ''
}

function onTimeEdited(): void {
  timePreset.value = draft.start === null && draft.end === null ? 'all' : 'custom'
  formError.value = ''
}

function changePage(nextPage: number): void {
  if (nextPage === applied.page || loading.value) return
  applied.page = nextPage
  void load(false)
}

function openDetail(item: AuditItem): void {
  detailItem.value = item
  detailOpen.value = true
}

function closeDetail(): void {
  detailOpen.value = false
}

function onDetailClosed(): void {
  detailItem.value = null
}

function clearExportError(): void {
  exportError.value = ''
}

async function exportCsv(): Promise<void> {
  if (exporting.value) return
  exportError.value = ''
  exporting.value = true
  try {
    const query = buildQuery(applied, false)
    await downloadBlob(`/audit/export.csv${query ? `?${query}` : ''}`, 'audit-export.csv')
    ElMessage.success('审计日志 CSV 已导出')
    void load(true)
  } catch (err) {
    if (await redirectIfUnauthorized(err)) return
    exportError.value = `导出 CSV 失败：${errorText(err)}`
    ElMessage.error(exportError.value)
  } finally {
    exporting.value = false
  }
}

async function readDownloadError(response: Response): Promise<ApiError> {
  let message = `下载失败（HTTP ${response.status}）`
  let code = 'download_failed'
  try {
    const text = await response.text()
    if (text) {
      const data = JSON.parse(text) as { code?: string; message?: string; detail?: string }
      if (typeof data.message === 'string' && data.message) message = data.message
      else if (typeof data.detail === 'string' && data.detail) message = data.detail
      if (typeof data.code === 'string' && data.code) code = data.code
    }
  } catch {
    // Non-JSON error body: keep the HTTP status fallback.
  }
  return new ApiError(response.status, code, message)
}

function filenameFromDisposition(header: string | null): string {
  if (!header) return ''
  const utf8 = /filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;]+)/i.exec(header)
  if (utf8?.[1]) {
    try {
      return decodeURIComponent(utf8[1].trim().replace(/^"|"$/g, ''))
    } catch {
      // Fall through to the quoted filename below.
    }
  }
  const quoted = /filename\s*=\s*"([^"]+)"/i.exec(header)
  if (quoted?.[1]) return quoted[1]
  const plain = /filename\s*=\s*([^;]+)/i.exec(header)
  return plain?.[1]?.trim() ?? ''
}

function triggerDownload(blob: Blob, fileName: string): void {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = fileName || 'audit-export.csv'
  anchor.rel = 'noopener'
  anchor.style.display = 'none'
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1500)
}

async function downloadBlob(path: string, fallbackName: string): Promise<void> {
  let response: Response
  try {
    response = await fetch(`/api/v1${path}`, {
      credentials: 'same-origin',
      headers: { Accept: '*/*' },
    })
  } catch {
    throw new ApiError(0, 'network_error', '无法连接监控服务，请检查网络后重试')
  }
  if (!response.ok) throw await readDownloadError(response)
  const blob = await response.blob()
  if (!blob.size) throw new ApiError(0, 'empty_file', '导出内容为空，请稍后重试')
  const name = filenameFromDisposition(response.headers.get('Content-Disposition')) || fallbackName
  triggerDownload(blob, name)
}

onMounted(() => void load(false))
</script>

<template>
  <div class="page audit-page">
    <PageHeader
      title="审计日志"
      :subtitle="subtitle"
      :refreshing="refreshing || loading || exporting"
      @refresh="refresh"
    />

    <div v-if="error && items.length" class="inline-alert" role="alert">
      <WarningFilled aria-hidden="true" />
      <span class="inline-alert__text"
        >刷新审计日志失败：{{ error }}。以下保留最近一次成功加载的数据。</span
      >
      <span class="inline-alert__actions">
        <button class="text-link" type="button" @click="refresh">重试</button>
      </span>
    </div>

    <section class="filter-panel panel" aria-labelledby="filter-title">
      <div class="filter-head">
        <div>
          <p class="kicker">AUDIT TRAIL</p>
          <h2 id="filter-title">筛选日志</h2>
          <p>按动作、用户、结果、关键字与时间范围定位操作记录；条件在点击「查询」后生效。</p>
        </div>
      </div>

      <form class="filter-form" novalidate @submit.prevent="applyFilters">
        <div class="filter-grid">
          <label class="field">
            <span class="field__label">动作</span>
            <el-select
              v-model="draft.action"
              placeholder="全部动作"
              clearable
              filterable
              popper-class="audit-action-popper"
              :value-on-clear="''"
              aria-label="按动作筛选"
            >
              <el-option
                v-for="option in actionOptions"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
          </label>

          <label class="field">
            <span class="field__label">用户</span>
            <el-input
              v-model="draft.username"
              placeholder="用户名，包含匹配"
              clearable
              maxlength="64"
              :prefix-icon="User"
              aria-label="按用户名筛选"
            />
          </label>

          <label class="field">
            <span class="field__label">结果</span>
            <el-select
              v-model="draft.result"
              placeholder="全部结果"
              clearable
              :value-on-clear="''"
              aria-label="按结果筛选"
            >
              <el-option
                v-for="option in resultOptions"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
          </label>

          <label class="field">
            <span class="field__label">关键字</span>
            <el-input
              v-model="draft.q"
              placeholder="对象、动作、参数或 IP"
              clearable
              maxlength="100"
              :prefix-icon="Search"
              aria-label="按关键字筛选"
            />
          </label>

          <div class="field field--time">
            <div class="field__head">
              <span class="field__label">时间范围</span>
              <div class="preset-tabs" role="group" aria-label="快捷时间范围">
                <button
                  v-for="preset in TIME_PRESETS"
                  :key="preset.key"
                  type="button"
                  class="preset-tab"
                  :class="{ 'is-active': timePreset === preset.key }"
                  :aria-pressed="timePreset === preset.key"
                  @click="applyTimePreset(preset.key)"
                >
                  {{ preset.label }}
                </button>
              </div>
            </div>
            <div class="time-fields">
              <div class="date-wrap">
                <el-date-picker
                  v-model="draft.start"
                  class="date-input"
                  type="datetime"
                  format="YYYY-MM-DD HH:mm"
                  placeholder="开始时间"
                  clearable
                  aria-label="开始时间"
                  @change="onTimeEdited"
                />
              </div>
              <span class="time-sep" aria-hidden="true">至</span>
              <div class="date-wrap">
                <el-date-picker
                  v-model="draft.end"
                  class="date-input"
                  type="datetime"
                  format="YYYY-MM-DD HH:mm"
                  placeholder="结束时间"
                  clearable
                  aria-label="结束时间"
                  @change="onTimeEdited"
                />
              </div>
            </div>
          </div>
        </div>

        <div v-if="formError" class="notice notice--bad" role="alert">
          <WarningFilled aria-hidden="true" />
          <span>{{ formError }}</span>
        </div>

        <div class="filter-foot">
          <div class="filter-foot__actions">
            <button class="btn btn--primary filter-submit" type="submit" :disabled="loading">
              <Refresh v-if="loading" class="spin" aria-hidden="true" />
              <Search v-else aria-hidden="true" />
              <span>{{ loading ? '正在查询…' : '查询' }}</span>
            </button>
            <button
              class="btn btn--line filter-reset"
              type="button"
              :disabled="loading"
              @click="resetFilters"
            >
              重置筛选
            </button>
            <span v-if="draftDirty" class="dirty-hint">
              <i aria-hidden="true"></i>筛选条件已修改，点击「查询」后生效
            </span>
          </div>
          <p class="filter-foot__hint">
            <InfoFilled aria-hidden="true" />
            <span>
              导出 CSV 使用已应用的筛选条件，并会写入一条 <code>audit.export</code> 审计记录。
            </span>
          </p>
        </div>
      </form>
    </section>

    <section class="logs-section" aria-labelledby="logs-title">
      <div class="logs-head">
        <div>
          <p class="kicker">EVENT LOG</p>
          <h2 id="logs-title">操作记录</h2>
          <p class="logs-head__sub">
            共 <strong>{{ loading && !items.length ? '—' : total }}</strong> 条记录 · 按时间倒序 ·
            时间按 Asia/Shanghai（UTC+8）显示
          </p>
        </div>
        <div class="logs-head__actions">
          <button
            class="btn btn--line btn--compact"
            type="button"
            :disabled="loading || refreshing"
            @click="refresh"
          >
            <Refresh :class="{ spin: refreshing }" aria-hidden="true" />
            <span>刷新</span>
          </button>
          <button
            class="btn btn--primary btn--compact export-btn"
            type="button"
            :disabled="exporting || loading"
            :aria-busy="exporting"
            @click="exportCsv"
          >
            <Refresh v-if="exporting" class="spin" aria-hidden="true" />
            <Download v-else aria-hidden="true" />
            <span>{{ exporting ? '正在导出…' : '导出 CSV' }}</span>
          </button>
        </div>
      </div>

      <div v-if="exportError" class="inline-alert inline-alert--bad" role="alert">
        <WarningFilled aria-hidden="true" />
        <span class="inline-alert__text">{{ exportError }}</span>
        <span class="inline-alert__actions">
          <button class="text-link" type="button" :disabled="exporting" @click="exportCsv">
            重试
          </button>
          <button
            class="icon-btn"
            type="button"
            aria-label="关闭导出错误提示"
            @click="clearExportError"
          >
            <Close aria-hidden="true" />
          </button>
        </span>
      </div>

      <div v-if="appliedChips.length" class="applied-bar">
        <span class="applied-bar__label">已应用筛选</span>
        <span
          v-for="(chip, index) in appliedChips"
          :key="`${chip}-${index}`"
          class="filter-chip"
          :title="chip"
        >
          {{ chip }}
        </span>
        <button class="text-link link-btn applied-bar__clear" type="button" @click="resetFilters">
          清空
        </button>
      </div>

      <div
        class="panel logs-panel"
        :class="{ 'is-loading': (loading || refreshing) && items.length > 0 }"
      >
        <div
          v-if="(loading || refreshing) && !items.length"
          class="table-skeleton"
          aria-busy="true"
          aria-label="正在读取审计日志"
        >
          <div v-for="n in 6" :key="n" class="skeleton-row">
            <span class="skeleton" style="width: 92px"></span>
            <span class="skeleton" style="width: 104px"></span>
            <span class="skeleton" style="width: 62px"></span>
            <span class="skeleton skeleton--grow"></span>
            <span class="skeleton" style="width: 58px"></span>
          </div>
        </div>

        <div v-else-if="!items.length" class="empty-state">
          <div class="empty-state__mark" aria-hidden="true"><Document /></div>
          <strong>{{
            error
              ? '暂时读不到审计日志'
              : appliedChips.length
                ? '没有符合条件的审计记录'
                : '还没有审计记录'
          }}</strong>
          <p v-if="error">{{ error }}</p>
          <p v-else-if="appliedChips.length">
            试试放宽时间范围，或清空部分筛选条件后重新查询。
          </p>
          <p v-else>登录、配置变更、告警处置与导出等关键操作会自动记录在这里。</p>
          <div class="empty-state__actions">
            <button
              v-if="appliedChips.length"
              class="btn btn--primary"
              type="button"
              @click="resetFilters"
            >
              清空筛选
            </button>
            <button class="btn btn--line" type="button" @click="load(false)">
              <Refresh aria-hidden="true" />
              {{ error ? '重新读取' : '刷新列表' }}
            </button>
          </div>
        </div>

        <template v-else>
          <div class="table-scroll">
            <table class="audit-table">
              <thead>
                <tr>
                  <th scope="col">时间</th>
                  <th scope="col">用户</th>
                  <th scope="col">来源 IP</th>
                  <th scope="col">动作</th>
                  <th scope="col">对象</th>
                  <th scope="col">结果</th>
                  <th scope="col">脱敏参数</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="item in items"
                  :key="item.id"
                  :class="{ 'is-failure': isFailureResult(item.result) }"
                >
                  <td class="time-cell">
                    <span class="time-date">{{ timeParts(item.ts).date }}</span>
                    <span class="time-time mono">{{ timeParts(item.ts).time }}</span>
                  </td>
                  <td>
                    <div class="user-cell">
                      <strong>{{ item.username || '—' }}</strong>
                      <small v-if="item.user_id !== null" class="mono">ID {{ item.user_id }}</small>
                    </div>
                  </td>
                  <td class="mono ip-cell">{{ item.client_ip || '—' }}</td>
                  <td>
                    <div class="action-cell">
                      <code class="action-code">{{ item.action }}</code>
                      <span v-if="actionLabel(item.action)" class="action-desc">
                        {{ actionLabel(item.action) }}
                      </span>
                    </div>
                  </td>
                  <td>
                    <span class="target-text" :title="item.target || undefined">
                      {{ item.target || '—' }}
                    </span>
                  </td>
                  <td>
                    <StatusPill
                      :tone="resultMeta(item.result).tone"
                      :label="item.result"
                      :title="resultMeta(item.result).label"
                    />
                  </td>
                  <td class="params-cell">
                    <div class="params-wrap">
                      <code
                        v-if="item.params_sanitized"
                        class="params-preview"
                        :title="item.params_sanitized"
                        >{{ item.params_sanitized }}</code
                      >
                      <span v-else class="muted">—</span>
                      <button
                        class="params-more"
                        type="button"
                        :aria-label="`查看审计记录 ${item.id} 的完整内容`"
                        @click="openDetail(item)"
                      >
                        详情
                      </button>
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <ul class="audit-cards">
            <li
              v-for="item in items"
              :key="item.id"
              class="audit-card"
              :class="{ 'is-failure': isFailureResult(item.result) }"
            >
              <div class="audit-card__head">
                <div class="audit-card__time">
                  <span class="time-date">{{ timeParts(item.ts).date }}</span>
                  <span class="time-time mono">{{ timeParts(item.ts).time }}</span>
                </div>
                <StatusPill
                  :tone="resultMeta(item.result).tone"
                  :label="item.result"
                  :title="resultMeta(item.result).label"
                />
              </div>

              <div class="audit-card__action">
                <code class="action-code">{{ item.action }}</code>
                <span v-if="actionLabel(item.action)" class="action-desc">
                  {{ actionLabel(item.action) }}
                </span>
              </div>

              <dl class="audit-card__facts">
                <div>
                  <dt>用户</dt>
                  <dd>
                    {{ item.username || '—' }}
                    <span v-if="item.user_id !== null" class="mono muted">
                      #{{ item.user_id }}
                    </span>
                  </dd>
                </div>
                <div>
                  <dt>来源 IP</dt>
                  <dd class="mono">{{ item.client_ip || '—' }}</dd>
                </div>
                <div class="fact--wide">
                  <dt>对象</dt>
                  <dd class="target-text">{{ item.target || '—' }}</dd>
                </div>
                <div class="fact--wide">
                  <dt>脱敏参数</dt>
                  <dd>
                    <code
                      v-if="item.params_sanitized"
                      class="params-preview"
                      :title="item.params_sanitized"
                      >{{ item.params_sanitized }}</code
                    >
                    <span v-else class="muted">—</span>
                  </dd>
                </div>
              </dl>

              <div class="audit-card__foot">
                <span class="log-id mono">LOG #{{ item.id }}</span>
                <button class="card-detail-btn" type="button" @click="openDetail(item)">
                  查看完整记录
                  <ArrowRight aria-hidden="true" />
                </button>
              </div>
            </li>
          </ul>

          <div class="pagination-row">
            <span class="pagination-note">
              每页 {{ PAGE_SIZE }} 条 · 共 {{ total }} 条 · 第 {{ applied.page }} /
              {{ totalPages }} 页
            </span>
            <el-pagination
              layout="prev, pager, next"
              :total="total"
              :page-size="PAGE_SIZE"
              :current-page="applied.page"
              :pager-count="5"
              :hide-on-single-page="true"
              @current-change="changePage"
            />
          </div>
        </template>
      </div>
    </section>

    <el-dialog
      v-model="detailOpen"
      :title="detailItem ? `审计记录 #${detailItem.id}` : '审计记录'"
      width="min(660px, calc(100vw - 28px))"
      append-to-body
      @closed="onDetailClosed"
    >
      <div v-if="detailItem" class="detail">
        <dl class="detail-grid">
          <div>
            <dt>时间</dt>
            <dd class="mono">{{ formatDateTime(detailItem.ts) }}</dd>
          </div>
          <div>
            <dt>结果</dt>
            <dd>
              <StatusPill
                :tone="resultMeta(detailItem.result).tone"
                :label="detailItem.result"
                :title="resultMeta(detailItem.result).label"
              />
              <span class="detail-result-label">{{ resultMeta(detailItem.result).label }}</span>
            </dd>
          </div>
          <div>
            <dt>用户</dt>
            <dd>
              {{ detailItem.username || '—' }}
              <span v-if="detailItem.user_id !== null" class="muted">
                · ID {{ detailItem.user_id }}
              </span>
            </dd>
          </div>
          <div>
            <dt>来源 IP</dt>
            <dd class="mono">{{ detailItem.client_ip || '—' }}</dd>
          </div>
          <div class="detail-grid__wide">
            <dt>动作</dt>
            <dd>
              <code class="mono detail-code">{{ detailItem.action }}</code>
              <span v-if="actionLabel(detailItem.action)" class="detail-action-label">
                {{ actionLabel(detailItem.action) }}
              </span>
            </dd>
          </div>
          <div class="detail-grid__wide">
            <dt>对象</dt>
            <dd class="detail-wrap">{{ detailItem.target || '—' }}</dd>
          </div>
        </dl>

        <div class="detail-params">
          <div class="detail-params__head">
            <span>脱敏参数</span>
            <span>由服务端脱敏后记录，仅作审计查看</span>
          </div>
          <pre v-if="detailItem.params_sanitized" class="detail-params__body">{{ prettyParams(detailItem.params_sanitized) }}</pre>
          <p v-else class="detail-params__empty">此操作没有记录参数。</p>
        </div>
      </div>
      <template #footer>
        <div class="dialog-footer">
          <button class="btn btn--line" type="button" @click="closeDetail">关闭</button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.audit-page :deep(.page-head__tools .fresh) {
  display: none;
}

.kicker {
  margin: 0 0 5px;
  color: var(--aqua);
  font-family: var(--font-display);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.12em;
}

.inline-alert {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  margin-bottom: 14px;
  padding: 10px 13px;
  color: #8c4d0d;
  background: var(--amber-soft);
  border: 1px solid rgba(184, 116, 16, 0.22);
  border-radius: 3px;
  font-size: 12.5px;
  line-height: 1.55;
}

.inline-alert--bad {
  color: #8e3c2e;
  background: var(--coral-soft);
  border-color: rgba(216, 90, 70, 0.2);
}

.inline-alert > svg {
  width: 15px;
  height: 15px;
  flex: 0 0 auto;
  margin-top: 2px;
}

.inline-alert__text {
  min-width: 0;
  overflow-wrap: anywhere;
}

.inline-alert__actions {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: 0 0 auto;
  margin-left: auto;
}

.inline-alert .text-link {
  padding: 0;
  color: var(--amber-deep);
  background: transparent;
  border: 0;
  cursor: pointer;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

.inline-alert .text-link:disabled {
  opacity: 0.5;
  cursor: default;
}

.inline-alert--bad .text-link {
  color: #8e3c2e;
}

.icon-btn {
  display: inline-grid;
  place-items: center;
  width: 24px;
  height: 24px;
  flex: 0 0 auto;
  padding: 0;
  color: currentColor;
  background: transparent;
  border: 0;
  border-radius: 3px;
  cursor: pointer;
}

.icon-btn:hover {
  background: rgba(11, 36, 43, 0.07);
}

.icon-btn svg {
  width: 13px;
  height: 13px;
}

.link-btn {
  padding: 0;
  background: transparent;
  border: 0;
  cursor: pointer;
  white-space: nowrap;
}

.link-btn:disabled {
  opacity: 0.5;
  cursor: default;
}

/* Filter panel */
.filter-panel {
  position: relative;
  margin-bottom: 20px;
  padding: 18px 20px 16px;
  overflow: hidden;
}

.filter-panel::before {
  content: '';
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 2px;
  background: linear-gradient(90deg, var(--ink-2), var(--aqua) 42%, rgba(36, 142, 133, 0));
}

.filter-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 5px 12px;
  margin-bottom: 13px;
}

.filter-head h2 {
  margin: 0 0 4px;
  font-family: var(--font-display);
  font-size: 20px;
  font-weight: 700;
  letter-spacing: 0.005em;
}

.filter-head p {
  margin: 0;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.6;
}

.filter-head .link-btn {
  flex: 0 0 auto;
  color: var(--aqua);
  font-size: 11.5px;
  font-weight: 600;
}

.filter-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(0, 0.9fr) minmax(0, 0.9fr) minmax(0, 1.2fr);
  gap: 12px 13px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.field--time {
  grid-column: 1 / -1;
}

.field__label {
  color: var(--text);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.02em;
}

.field__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 7px 10px;
}

.field :deep(.el-select) {
  width: 100%;
}

.field :deep(.el-input__wrapper),
.field :deep(.el-select__wrapper) {
  min-height: 40px;
  background: var(--surface-2);
  box-shadow: 0 0 0 1px transparent inset;
}

.field :deep(.el-input__wrapper.is-focus),
.field :deep(.el-select__wrapper.is-focused) {
  background: var(--surface);
  box-shadow: 0 0 0 1px var(--aqua) inset;
}

.field :deep(.el-input__wrapper:hover),
.field :deep(.el-select__wrapper:hover) {
  box-shadow: 0 0 0 1px var(--line-strong) inset;
}

.field :deep(.el-input__wrapper.is-focus:hover),
.field :deep(.el-select__wrapper.is-focused:hover) {
  box-shadow: 0 0 0 1px var(--aqua) inset;
}

.preset-tabs {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 1px;
  padding: 2px;
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 3px;
}

.preset-tab {
  height: 28px;
  padding: 0 9px;
  color: var(--muted);
  background: transparent;
  border: 0;
  border-radius: 2px;
  font-family: inherit;
  font-size: 10.5px;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
}

.preset-tab:hover {
  color: var(--text);
}

.preset-tab.is-active {
  color: var(--ink);
  background: var(--amber);
}

.time-fields {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
}

.date-wrap {
  flex: 1 1 220px;
  min-width: 0;
}

.date-wrap :deep(.date-input.el-date-editor) {
  width: 100%;
  min-height: 40px;
}

.date-wrap :deep(.el-input__wrapper) {
  min-height: 40px;
  background: var(--surface);
}

.time-sep {
  color: var(--muted-2);
  font-size: 12px;
}

.notice {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-top: 12px;
  padding: 9px 11px;
  border-radius: 3px;
  font-size: 12px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.notice > svg {
  width: 14px;
  height: 14px;
  flex: 0 0 auto;
  margin-top: 2px;
}

.notice--bad {
  color: #8e3c2e;
  background: var(--coral-soft);
  border: 1px solid rgba(216, 90, 70, 0.2);
}

.filter-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 14px;
  margin-top: 13px;
  padding-top: 12px;
  border-top: 1px solid var(--line);
}

.filter-foot__actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
}

.filter-submit {
  height: 38px;
  min-width: 98px;
  padding: 0 15px;
}

.filter-reset {
  height: 38px;
}

.dirty-hint {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--amber-deep);
  font-size: 10.5px;
  line-height: 1.5;
}

.dirty-hint i {
  width: 6px;
  height: 6px;
  flex: 0 0 auto;
  background: var(--amber);
  border-radius: 50%;
}

.filter-foot__hint {
  display: flex;
  align-items: flex-start;
  gap: 5px;
  max-width: 47em;
  margin: 0;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.55;
}

.filter-foot__hint > svg {
  width: 12px;
  height: 12px;
  flex: 0 0 auto;
  margin-top: 2px;
  color: var(--muted-2);
}

.filter-foot__hint code {
  padding: 0 3px;
  color: var(--ink-2);
  background: var(--surface-2);
  border-radius: 2px;
  font-family: var(--font-mono);
  font-size: 9.5px;
}

/* Logs */
.logs-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 9px 14px;
  margin-bottom: 11px;
}

.logs-head h2 {
  margin: 0 0 3px;
  font-family: var(--font-display);
  font-size: 20px;
  font-weight: 700;
  letter-spacing: 0.005em;
}

.logs-head__sub {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
}

.logs-head__sub strong {
  color: var(--text);
  font-family: var(--font-display);
  font-size: 13.5px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.logs-head__actions {
  display: flex;
  align-items: center;
  gap: 7px;
}

.btn--compact {
  height: 34px;
  padding: 0 11px;
  font-size: 12px;
}

.btn--compact svg {
  width: 13px;
  height: 13px;
}

.export-btn {
  min-width: 104px;
}

.applied-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px 6px;
  margin-bottom: 10px;
  padding: 7px 9px;
  background: rgba(251, 252, 249, 0.72);
  border: 1px dashed var(--line);
  border-radius: 3px;
}

.applied-bar__label {
  margin-right: 2px;
  color: var(--muted);
  font-size: 9.5px;
  font-weight: 600;
  letter-spacing: 0.04em;
  white-space: nowrap;
}

.filter-chip {
  display: inline-block;
  max-width: 100%;
  padding: 2px 7px;
  overflow: hidden;
  color: var(--ink-2);
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 2px;
  font-size: 10.5px;
  line-height: 1.5;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.applied-bar__clear {
  margin-left: auto;
  color: var(--aqua);
  font-size: 11px;
  font-weight: 600;
}

.logs-panel {
  position: relative;
  overflow: hidden;
}

.logs-panel.is-loading::before {
  content: '';
  position: absolute;
  z-index: 3;
  top: 0;
  left: 0;
  width: 35%;
  height: 2px;
  background: var(--amber);
  animation: audit-progress 1s ease-in-out infinite;
}

@keyframes audit-progress {
  0% {
    transform: translateX(-100%);
  }
  100% {
    transform: translateX(400%);
  }
}

.table-scroll {
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}

.audit-table {
  width: 100%;
  min-width: 1080px;
  border-collapse: collapse;
  text-align: left;
  font-size: 12px;
}

.audit-table th {
  padding: 11px 12px;
  color: var(--muted);
  background: var(--surface-2);
  border-bottom: 1px solid var(--line);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.025em;
  white-space: nowrap;
}

.audit-table th:first-child {
  padding-left: 20px;
}

.audit-table th:last-child {
  padding-right: 16px;
}

.audit-table td {
  padding: 11px 12px;
  vertical-align: top;
  border-bottom: 1px solid #e3eae5;
}

.audit-table tbody tr:last-child td {
  border-bottom: 0;
}

.audit-table tbody tr:hover td {
  background: #f6f9f5;
}

.audit-table tbody tr.is-failure td:first-child {
  box-shadow: inset 2px 0 0 var(--coral);
}

.audit-table tbody tr.is-failure td {
  background: #fdf9f6;
}

.audit-table tbody tr.is-failure:hover td {
  background: #fbf3ee;
}

.time-cell {
  white-space: nowrap;
}

.time-date {
  display: block;
  color: var(--muted);
  font-size: 9.5px;
  line-height: 1.45;
}

.time-time {
  display: block;
  margin-top: 1px;
  color: var(--text);
  font-size: 10.5px;
  line-height: 1.45;
}

.user-cell {
  min-width: 0;
}

.user-cell strong {
  display: block;
  color: var(--text);
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.user-cell small {
  display: block;
  margin-top: 1px;
  color: var(--muted-2);
  font-size: 9px;
  line-height: 1.45;
}

.ip-cell {
  color: var(--muted);
  font-size: 10px;
  white-space: nowrap;
}

.action-cell {
  min-width: 0;
  max-width: 230px;
}

.action-code {
  display: block;
  color: var(--text);
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1.5;
  letter-spacing: 0.01em;
  overflow-wrap: anywhere;
}

.action-desc {
  display: block;
  margin-top: 2px;
  color: var(--muted);
  font-size: 10px;
  line-height: 1.45;
}

.target-text {
  display: -webkit-box;
  max-width: 230px;
  overflow: hidden;
  color: var(--text);
  font-size: 11px;
  line-height: 1.55;
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.params-cell {
  padding-right: 16px !important;
}

.params-wrap {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  max-width: 290px;
  min-width: 0;
}

.params-preview {
  display: -webkit-box;
  flex: 1;
  min-width: 0;
  overflow: hidden;
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 9.5px;
  line-height: 1.55;
  overflow-wrap: anywhere;
  word-break: break-word;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.params-more {
  flex: 0 0 auto;
  padding: 0;
  color: var(--aqua);
  background: transparent;
  border: 0;
  font-family: inherit;
  font-size: 10.5px;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
}

.params-more:hover {
  text-decoration: underline;
}

.muted {
  color: var(--muted);
}

.pagination-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding: 11px 16px 12px 20px;
  border-top: 1px solid var(--line);
}

.pagination-note {
  color: var(--muted);
  font-size: 10.5px;
}

.pagination-row :deep(.el-pagination) {
  padding: 0;
}

/* Skeleton / empty */
.table-skeleton {
  padding: 6px 20px;
}

.skeleton-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px 16px;
  min-height: 56px;
  padding: 13px 0;
  border-bottom: 1px solid #e8eee9;
}

.skeleton-row:last-child {
  border-bottom: 0;
}

.skeleton-row .skeleton {
  height: 10px;
}

.skeleton--grow {
  flex: 1 1 120px;
}

.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 48px 24px 52px;
  text-align: center;
}

.empty-state__mark {
  display: grid;
  place-items: center;
  width: 46px;
  height: 46px;
  margin-bottom: 14px;
  color: var(--muted);
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 50%;
}

.empty-state__mark svg {
  width: 19px;
  height: 19px;
}

.empty-state strong {
  color: var(--text);
  font-family: var(--font-display);
  font-size: 17px;
  font-weight: 600;
}

.empty-state p {
  max-width: 32em;
  margin: 6px 0 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.empty-state__actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 17px;
}

/* Mobile cards */
.audit-cards {
  display: none;
  flex-direction: column;
  gap: 10px;
  margin: 0;
  padding: 12px;
  list-style: none;
}

.audit-card {
  min-width: 0;
  padding: 12px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 5px;
}

.audit-card.is-failure {
  border-left: 2px solid var(--coral);
  background: #fdfaf8;
}

.audit-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.audit-card__time {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 3px 7px;
  min-width: 0;
}

.audit-card__time .time-date,
.audit-card__time .time-time {
  display: inline;
  margin: 0;
}

.audit-card__action {
  margin-top: 8px;
}

.audit-card__action .action-code {
  font-size: 11px;
}

.audit-card__facts {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px 12px;
  margin: 9px 0;
  padding: 9px 0;
  border-top: 1px dashed #dbe5df;
  border-bottom: 1px dashed #dbe5df;
}

.audit-card__facts > div {
  min-width: 0;
}

.audit-card__facts .fact--wide {
  grid-column: 1 / -1;
}

.audit-card__facts dt {
  margin-bottom: 2px;
  color: var(--muted);
  font-size: 9.5px;
}

.audit-card__facts dd {
  margin: 0;
  color: var(--text);
  font-size: 11px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.audit-card__facts .target-text {
  max-width: none;
  -webkit-line-clamp: 3;
}

.audit-card__facts .params-preview {
  display: -webkit-box;
  max-width: none;
  -webkit-line-clamp: 3;
}

.audit-card__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.log-id {
  color: var(--muted-2);
  font-size: 9px;
  letter-spacing: 0.03em;
}

.card-detail-btn {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 0;
  color: var(--aqua);
  background: transparent;
  border: 0;
  font-family: inherit;
  font-size: 11.5px;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
}

.card-detail-btn svg {
  width: 12px;
  height: 12px;
}

/* Detail dialog */
.detail {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.detail-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px 16px;
  margin: 0;
  padding: 12px 13px;
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 4px;
}

.detail-grid > div {
  min-width: 0;
}

.detail-grid__wide {
  grid-column: 1 / -1;
}

.detail-grid dt {
  margin-bottom: 3px;
  color: var(--muted);
  font-size: 9.5px;
  letter-spacing: 0.02em;
}

.detail-grid dd {
  margin: 0;
  color: var(--text);
  font-size: 11.5px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.detail-result-label {
  margin-left: 6px;
  color: var(--muted);
  font-size: 10px;
}

.detail-code {
  font-size: 11px;
  font-weight: 600;
}

.detail-action-label {
  margin-left: 6px;
  color: var(--muted);
  font-size: 11px;
}

.detail-wrap {
  overflow-wrap: anywhere;
  word-break: break-word;
}

.detail-params {
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: 4px;
}

.detail-params__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 3px 10px;
  padding: 8px 10px;
  color: var(--text);
  background: var(--surface-2);
  border-bottom: 1px solid var(--line);
  font-size: 11px;
  font-weight: 600;
}

.detail-params__head span:last-child {
  color: var(--muted);
  font-size: 9.5px;
  font-weight: 400;
}

.detail-params__body {
  max-height: 260px;
  margin: 0;
  padding: 10px 11px;
  overflow: auto;
  color: var(--ink-2);
  background: #f8faf8;
  font-family: var(--font-mono);
  font-size: 10.5px;
  line-height: 1.6;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.detail-params__empty {
  margin: 0;
  padding: 13px 11px;
  color: var(--muted);
  font-size: 11px;
}

.dialog-footer {
  display: flex;
  justify-content: flex-end;
}

:global(.audit-action-popper .el-select-dropdown__item) {
  height: auto;
  min-height: 34px;
  padding-top: 6px;
  padding-bottom: 6px;
  line-height: 1.45;
  white-space: normal;
  overflow-wrap: anywhere;
}

@media (max-width: 960px) {
  .filter-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 860px) {
  .table-scroll {
    display: none;
  }

  .audit-cards {
    display: flex;
  }
}

@media (max-width: 600px) {
  .filter-panel {
    padding: 15px 13px 14px;
  }

  .filter-head {
    flex-direction: column;
    gap: 5px;
    margin-bottom: 11px;
  }

  .filter-head .link-btn {
    align-self: flex-start;
  }

  .filter-grid {
    grid-template-columns: 1fr;
  }

  .preset-tabs {
    display: flex;
    width: 100%;
  }

  .preset-tab {
    flex: 1 1 auto;
    height: 29px;
    padding: 0 7px;
  }

  .time-fields {
    flex-direction: column;
    align-items: stretch;
  }

  .date-wrap {
    flex: 1 1 auto;
  }

  .time-sep {
    display: none;
  }

  .filter-foot {
    align-items: stretch;
    flex-direction: column;
  }

  .filter-foot__actions .btn {
    flex: 1;
  }

  .dirty-hint {
    flex: 1 0 100%;
  }

  .filter-foot__hint {
    max-width: none;
  }

  .logs-head {
    align-items: stretch;
    flex-direction: column;
  }

  .logs-head__actions {
    width: 100%;
  }

  .logs-head__actions .btn {
    flex: 1;
    height: 36px;
  }

  .applied-bar {
    padding: 7px 8px;
  }

  .empty-state {
    padding: 36px 16px 40px;
  }

  .empty-state__actions {
    width: 100%;
    flex-direction: column;
  }

  .empty-state__actions .btn {
    width: 100%;
  }

  .pagination-row {
    justify-content: center;
    padding: 12px 10px;
  }

  .pagination-note {
    width: 100%;
    text-align: center;
  }

  .table-skeleton {
    padding: 6px 14px;
  }

  .detail-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 380px) {
  .audit-card__facts {
    grid-template-columns: 1fr;
  }
}
</style>
