<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import type { Component } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  Bell,
  Check,
  CircleCheck,
  Clock,
  Close,
  Coin,
  Connection,
  Document,
  Download,
  Refresh,
  Sunny,
  TrendCharts,
  WarningFilled,
} from '@element-plus/icons-vue'

import PageHeader from '@/components/PageHeader.vue'
import StatusPill from '@/components/StatusPill.vue'
import { ApiError, apiRequest, errorText } from '@/api/http'
import { formatDateTime } from '@/lib/format'
import type { Tone } from '@/lib/status'
import { useAuthStore } from '@/stores/auth'

type ReportType = 'online' | 'optical' | 'offline' | 'alerts' | 'daily'
type PreviewTone = 'aqua' | 'amber' | 'coral' | 'ink' | 'daily'
type RangePresetKey = '24h' | '7d' | '30d'

interface ReportExport {
  id: number
  report_type: string
  report_name: string
  period_from: string
  period_to: string
  file_name: string
  file_size: number
  row_count: number | null
  created_by: string
  created_at: string
}

interface BackupRecord {
  id: number
  file_name: string
  file_size: number
  kind: string
  status: string
  error: string | null
  created_at: string
}

interface ReportCardMeta {
  value: ReportType
  label: string
  description: string
  meta: string
  icon: Component
  tone: PreviewTone
}

interface RangePreset {
  key: RangePresetKey
  label: string
  ms: number
}

const DAY_MS = 24 * 3_600_000
const MAX_RANGE_MS = 366 * DAY_MS

const REPORT_CARDS: ReportCardMeta[] = [
  {
    value: 'online',
    label: 'ONU 在线率',
    description: '按 PON 端口汇总 ONU 在线、离线数量与在线率。',
    meta: '端口在线率',
    icon: TrendCharts,
    tone: 'aqua',
  },
  {
    value: 'optical',
    label: 'ONU 光功率',
    description: 'ONU 收光、OLT 收光与发射光功率明细，便于排查弱光。',
    meta: '光功率明细',
    icon: Sunny,
    tone: 'amber',
  },
  {
    value: 'offline',
    label: '离线 ONU 清单',
    description: '列出离线 ONU、位置与最近状态变化时间，便于现场处理。',
    meta: '离线清单',
    icon: Connection,
    tone: 'coral',
  },
  {
    value: 'alerts',
    label: '告警汇总',
    description: '统计时间范围内产生的告警、级别与处理状态。',
    meta: '告警事件',
    icon: Bell,
    tone: 'ink',
  },
]

const DAILY_CARD: ReportCardMeta = {
  value: 'daily',
  label: '每日综合日报',
  description:
    '将概览、ONU 在线率、光功率、离线清单与告警合并为一个 5 工作表的工作簿，适合每日归档。',
  meta: '5 个工作表',
  icon: Document,
  tone: 'daily',
}
const dailyCard = DAILY_CARD

const REPORT_TYPE_LABELS: Record<string, string> = {
  online: 'ONU 在线率报表',
  optical: 'ONU 光功率报表',
  offline: '离线 ONU 清单',
  alerts: '告警汇总',
  daily: '每日综合日报',
}

const REPORT_KIND_CLASS: Record<string, string> = {
  online: 'aqua',
  optical: 'amber',
  offline: 'coral',
  alerts: 'ink',
  daily: 'daily',
}

const RANGE_PRESETS: RangePreset[] = [
  { key: '24h', label: '最近 24 小时', ms: DAY_MS },
  { key: '7d', label: '最近 7 天', ms: 7 * DAY_MS },
  { key: '30d', label: '最近 30 天', ms: 30 * DAY_MS },
]

function minuteFloor(date = new Date()): Date {
  const next = new Date(date)
  next.setSeconds(0, 0)
  return next
}

function rangeFor(ms: number): [Date, Date] {
  const end = minuteFloor()
  const start = new Date(end.getTime() - ms)
  return [start, end]
}

const auth = useAuthStore()
const router = useRouter()
const isAdmin = computed(() => auth.user?.role === 'admin')
const subtitle = computed(() =>
  isAdmin.value
    ? '生成并下载 ONU 在线率、光功率、离线清单与告警汇总，同时管理本地面板备份。'
    : '选择报表类型与统计范围，生成并下载 Excel 报表；历史导出集中在本页。',
)

const selectedType = ref<ReportType>('daily')
const initialRange = rangeFor(DAY_MS)
const rangeStart = ref<Date | null>(initialRange[0])
const rangeEnd = ref<Date | null>(initialRange[1])
const activePreset = ref<RangePresetKey | 'custom'>('24h')
const slotText = ref('')
const portText = ref('')

const reports = ref<ReportExport[]>([])
const reportsLoading = ref(true)
const reportsRefreshing = ref(false)
const reportsError = ref('')
const generating = ref(false)
const generateError = ref('')
const lastGenerated = ref<ReportExport | null>(null)
const downloadingId = ref<number | null>(null)
const downloadError = ref('')
const failedDownload = ref<ReportExport | null>(null)

const backups = ref<BackupRecord[]>([])
const backupsLoading = ref(isAdmin.value)
const backupsRefreshing = ref(false)
const backupsError = ref('')
const backupBusy = ref(false)
const backupNotice = ref('')
const backupActionError = ref('')

let reportsToken = 0
let backupsToken = 0

const headerBusy = computed(
  () =>
    reportsLoading.value ||
    reportsRefreshing.value ||
    backupsLoading.value ||
    backupsRefreshing.value ||
    generating.value ||
    backupBusy.value,
)

const latestBackup = computed<BackupRecord | null>(() => backups.value[0] ?? null)
const okBackupCount = computed(() => backups.value.filter((item) => item.status === 'ok').length)

const scopeHint = computed(() =>
  selectedType.value === 'alerts'
    ? '告警汇总仅按时间范围统计；槽位与端口不参与筛选，可留空。'
    : '槽位与端口范围 0–255，可留空表示全部。',
)

function selectType(value: ReportType) {
  selectedType.value = value
  generateError.value = ''
}

function applyPreset(key: RangePresetKey) {
  const preset = RANGE_PRESETS.find((item) => item.key === key)
  if (!preset) return
  const next = rangeFor(preset.ms)
  rangeStart.value = next[0]
  rangeEnd.value = next[1]
  activePreset.value = key
  generateError.value = ''
}

function onRangeEdited() {
  activePreset.value = 'custom'
  generateError.value = ''
}

function reportName(report: ReportExport): string {
  return report.report_name || REPORT_TYPE_LABELS[report.report_type] || report.report_type
}

function reportKindClass(type: string): string {
  return REPORT_KIND_CLASS[type] ?? 'ink'
}

function creatorName(report: ReportExport): string {
  if (report.created_by === 'system') return '系统调度'
  return report.created_by || '—'
}

function formatRows(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  return value.toLocaleString('zh-CN')
}

function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`
}

function backupTone(record: BackupRecord): Tone {
  if (record.status === 'ok') return 'ok'
  if (record.status === 'failed') return 'bad'
  return 'warn'
}

function backupStatusLabel(record: BackupRecord): string {
  if (record.status === 'ok') return '成功'
  if (record.status === 'failed') return '失败'
  return record.status || '未知'
}

function backupKindLabel(kind: string): string {
  if (kind === 'manual') return '手动备份'
  if (kind === 'scheduled') return '定时备份'
  return kind || '备份'
}

async function redirectIfUnauthorized(err: unknown): Promise<boolean> {
  if (err instanceof ApiError && err.status === 401) {
    auth.clear()
    await router.replace({ name: 'login' })
    return true
  }
  return false
}

async function loadReports(silent = false): Promise<void> {
  const token = ++reportsToken
  if (silent) reportsRefreshing.value = true
  else reportsLoading.value = true
  try {
    const data = await apiRequest<ReportExport[]>('/reports')
    if (token !== reportsToken) return
    reports.value = Array.isArray(data) ? data : []
    reportsError.value = ''
  } catch (err) {
    if (token !== reportsToken) return
    if (await redirectIfUnauthorized(err)) return
    reportsError.value = errorText(err)
  } finally {
    if (token === reportsToken) {
      reportsLoading.value = false
      reportsRefreshing.value = false
    }
  }
}

async function loadBackups(silent = false): Promise<void> {
  if (!isAdmin.value) return
  const token = ++backupsToken
  if (silent) backupsRefreshing.value = true
  else backupsLoading.value = true
  try {
    const data = await apiRequest<BackupRecord[]>('/backups')
    if (token !== backupsToken) return
    backups.value = Array.isArray(data) ? data : []
    backupsError.value = ''
  } catch (err) {
    if (token !== backupsToken) return
    if (await redirectIfUnauthorized(err)) return
    backupsError.value = errorText(err)
  } finally {
    if (token === backupsToken) {
      backupsLoading.value = false
      backupsRefreshing.value = false
    }
  }
}

async function refreshAll(): Promise<void> {
  if (headerBusy.value) return
  const tasks: Array<Promise<void>> = [loadReports(true)]
  if (isAdmin.value) tasks.push(loadBackups(true))
  await Promise.all(tasks)
}

function validateRange(): string {
  const start = rangeStart.value
  const end = rangeEnd.value
  if (!start || !end) return '请选择完整的开始时间与结束时间'
  const startMs = new Date(start).getTime()
  const endMs = new Date(end).getTime()
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs)) {
    return '时间格式无效，请重新选择开始与结束时间'
  }
  if (endMs <= startMs) return '结束时间必须晚于开始时间'
  if (endMs - startMs > MAX_RANGE_MS) return '报表周期不能超过 366 天'
  return ''
}

function parseOptionalNumber(raw: string, label: string): { value: number | null; error: string } {
  const text = raw.trim()
  if (!text) return { value: null, error: '' }
  if (!/^\d{1,3}$/.test(text) || Number(text) > 255) {
    return { value: null, error: `${label}需为 0–255 的整数，或留空表示全部` }
  }
  return { value: Number(text), error: '' }
}

async function generateReport(): Promise<void> {
  if (generating.value) return
  generateError.value = ''
  const rangeProblem = validateRange()
  if (rangeProblem) {
    generateError.value = rangeProblem
    return
  }

  const start = rangeStart.value
  const end = rangeEnd.value
  if (!start || !end) return

  const payload: Record<string, unknown> = {
    report_type: selectedType.value,
    start: new Date(start).toISOString(),
    end: new Date(end).toISOString(),
  }

  if (selectedType.value !== 'alerts') {
    const slot = parseOptionalNumber(slotText.value, '板卡槽位')
    if (slot.error) {
      generateError.value = slot.error
      return
    }
    const port = parseOptionalNumber(portText.value, '端口')
    if (port.error) {
      generateError.value = port.error
      return
    }
    if (slot.value !== null) payload.board_slot = slot.value
    if (port.value !== null) payload.port_no = port.value
  }

  generating.value = true
  lastGenerated.value = null
  try {
    const created = await apiRequest<ReportExport>('/reports/generate', {
      method: 'POST',
      body: payload,
    })
    reports.value = [created, ...reports.value.filter((item) => item.id !== created.id)]
    lastGenerated.value = created
    reportsError.value = ''
    downloadError.value = ''
    failedDownload.value = null
    ElMessage.success(`报表已生成：${created.file_name}`)
    void loadReports(true)
  } catch (err) {
    if (await redirectIfUnauthorized(err)) return
    generateError.value = errorText(err)
    ElMessage.error(`生成报表失败：${generateError.value}`)
  } finally {
    generating.value = false
  }
}

function generateFirstReport(): void {
  void generateReport()
}

function dismissGenerated(): void {
  lastGenerated.value = null
}

async function downloadReport(report: ReportExport): Promise<void> {
  if (downloadingId.value !== null) return
  downloadingId.value = report.id
  downloadError.value = ''
  failedDownload.value = null
  try {
    await downloadBlob(`/reports/${report.id}/download`, report.file_name)
    downloadError.value = ''
    failedDownload.value = null
  } catch (err) {
    if (await redirectIfUnauthorized(err)) return
    downloadError.value = `下载「${report.file_name}」失败：${errorText(err)}`
    failedDownload.value = report
    ElMessage.error(downloadError.value)
  } finally {
    downloadingId.value = null
  }
}

function downloadLastGenerated(): void {
  if (lastGenerated.value) void downloadReport(lastGenerated.value)
}

function retryDownload(): void {
  if (failedDownload.value) void downloadReport(failedDownload.value)
}

function clearDownloadError(): void {
  downloadError.value = ''
  failedDownload.value = null
}

async function createBackup(): Promise<void> {
  if (backupBusy.value || !isAdmin.value) return
  backupBusy.value = true
  backupNotice.value = ''
  backupActionError.value = ''
  try {
    const created = await apiRequest<BackupRecord>('/backups', { method: 'POST' })
    backups.value = [created, ...backups.value.filter((item) => item.id !== created.id)]
    backupNotice.value = `备份完成：${created.file_name}（${formatBytes(created.file_size)}）`
    ElMessage.success('本地备份已完成')
    await loadBackups(true)
  } catch (err) {
    if (await redirectIfUnauthorized(err)) return
    backupActionError.value = `备份失败：${errorText(err)}`
    ElMessage.error(backupActionError.value)
    void loadBackups(true)
  } finally {
    backupBusy.value = false
  }
}

function clearBackupActionError(): void {
  backupActionError.value = ''
}

function dismissBackupNotice(): void {
  backupNotice.value = ''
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
  anchor.download = fileName || 'report.xlsx'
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
  if (!blob.size) throw new ApiError(0, 'empty_file', '下载内容为空，请稍后重试')
  const name = filenameFromDisposition(response.headers.get('Content-Disposition')) || fallbackName
  triggerDownload(blob, name)
}

onMounted(() => {
  void loadReports(false)
  if (isAdmin.value) void loadBackups(false)
})
</script>

<template>
  <div class="page reports-page">
    <PageHeader
      title="报表与备份"
      :subtitle="subtitle"
      :refreshing="headerBusy"
      @refresh="refreshAll"
    />

    <section class="studio panel" aria-labelledby="studio-title">
      <div class="studio__head">
        <div class="studio__copy">
          <p class="kicker">REPORT WORKBENCH</p>
          <h2 id="studio-title">生成新报表</h2>
          <p class="studio__lead">
            先选择报表类型，再设定统计周期与端口范围；生成后可直接下载，也会出现在下方历史导出中。
          </p>
        </div>
        <span class="studio__hint"><Clock aria-hidden="true" />时间按 Asia/Shanghai 选择</span>
      </div>

      <div class="type-choices" role="radiogroup" aria-label="报表类型">
        <div class="type-grid">
          <button
            v-for="card in REPORT_CARDS"
            :key="card.value"
            type="button"
            class="type-card"
            :class="[`type-card--${card.tone}`, { 'is-active': selectedType === card.value }]"
            role="radio"
            :aria-checked="selectedType === card.value"
            @click="selectType(card.value)"
          >
            <span class="type-card__top">
              <span class="type-card__icon"><component :is="card.icon" aria-hidden="true" /></span>
              <span class="type-card__check" aria-hidden="true">
                <Check v-if="selectedType === card.value" />
              </span>
            </span>
            <span class="type-card__name">{{ card.label }}</span>
            <span class="type-card__desc">{{ card.description }}</span>
            <span class="type-card__meta">{{ card.meta }}</span>
          </button>
        </div>

        <button
          type="button"
          class="daily-card"
          :class="{ 'is-active': selectedType === dailyCard.value }"
          role="radio"
          :aria-checked="selectedType === dailyCard.value"
          @click="selectType(dailyCard.value)"
        >
          <span class="daily-card__icon"><Document aria-hidden="true" /></span>
          <span class="daily-card__body">
            <span class="daily-card__kicker">DAILY DIGEST · 05</span>
            <strong>{{ dailyCard.label }}</strong>
            <span class="daily-card__desc">{{ dailyCard.description }}</span>
          </span>
          <span class="daily-card__side">
            <span class="daily-card__badge">{{ dailyCard.meta }}</span>
            <span class="daily-card__check" aria-hidden="true">
              <Check v-if="selectedType === dailyCard.value" />
            </span>
          </span>
        </button>
      </div>

      <form class="filter-zone" novalidate @submit.prevent="generateReport">
        <div class="filter-zone__head">
          <div>
            <h3>统计周期与范围</h3>
            <p>默认最近 24 小时；时间以 Asia/Shanghai 选择，提交时转换为 UTC ISO；单次最长 366 天。</p>
          </div>
          <div class="preset-tabs" role="group" aria-label="快捷时间范围">
            <button
              v-for="preset in RANGE_PRESETS"
              :key="preset.key"
              type="button"
              class="preset-tab"
              :class="{ 'is-active': activePreset === preset.key }"
              :aria-pressed="activePreset === preset.key"
              @click="applyPreset(preset.key)"
            >
              {{ preset.label }}
            </button>
          </div>
        </div>

        <div class="range-row">
          <div class="date-wrap">
            <span class="field-label">开始时间</span>
            <el-date-picker
              v-model="rangeStart"
              class="date-input"
              type="datetime"
              format="YYYY-MM-DD HH:mm"
              placeholder="选择开始时间"
              :clearable="false"
              aria-label="报表开始时间"
              @change="onRangeEdited"
            />
          </div>
          <span class="time-sep" aria-hidden="true">至</span>
          <div class="date-wrap">
            <span class="field-label">结束时间</span>
            <el-date-picker
              v-model="rangeEnd"
              class="date-input"
              type="datetime"
              format="YYYY-MM-DD HH:mm"
              placeholder="选择结束时间"
              :clearable="false"
              aria-label="报表结束时间"
              @change="onRangeEdited"
            />
          </div>
        </div>

        <div class="scope-row">
          <label class="field--num">
            <span class="field-label">板卡槽位</span>
            <el-input
              v-model="slotText"
              inputmode="numeric"
              maxlength="3"
              placeholder="全部"
              autocomplete="off"
              aria-label="板卡槽位，0 到 255，留空表示全部"
            />
          </label>
          <label class="field--num">
            <span class="field-label">端口</span>
            <el-input
              v-model="portText"
              inputmode="numeric"
              maxlength="3"
              placeholder="全部"
              autocomplete="off"
              aria-label="端口，0 到 255，留空表示全部"
            />
          </label>
          <p class="scope-hint">{{ scopeHint }}</p>
          <button
            class="btn btn--primary generate-btn"
            type="submit"
            :disabled="generating"
            :aria-busy="generating"
          >
            <Refresh v-if="generating" class="spin" aria-hidden="true" />
            <Document v-else aria-hidden="true" />
            <span>{{ generating ? '正在生成…' : '生成报表' }}</span>
          </button>
        </div>

        <div v-if="generateError" class="notice notice--bad" role="alert">
          <WarningFilled aria-hidden="true" />
          <span>{{ generateError }}</span>
        </div>

        <div v-if="lastGenerated" class="generated" role="status">
          <CircleCheck class="generated__icon" aria-hidden="true" />
          <div class="generated__copy">
            <strong>「{{ reportName(lastGenerated) }}」已生成</strong>
            <span class="generated__meta">
              {{ lastGenerated.file_name }} · {{ formatBytes(lastGenerated.file_size) }} ·
              {{ formatRows(lastGenerated.row_count) }} 行
            </span>
          </div>
          <div class="generated__actions">
            <button
              class="btn btn--primary btn--compact"
              type="button"
              :disabled="downloadingId !== null"
              @click="downloadLastGenerated"
            >
              <Download aria-hidden="true" />
              <span>{{ downloadingId === lastGenerated.id ? '下载中…' : '下载 Excel' }}</span>
            </button>
            <button
              class="icon-btn"
              type="button"
              aria-label="关闭生成成功提示"
              title="关闭"
              @click="dismissGenerated"
            >
              <Close aria-hidden="true" />
            </button>
          </div>
        </div>
      </form>
    </section>

    <div v-if="reportsError && reports.length" class="inline-alert" role="alert">
      <WarningFilled aria-hidden="true" />
      <span class="inline-alert__text"
        >刷新历史导出失败：{{ reportsError }}。以下保留最近一次成功加载的数据。</span
      >
      <span class="inline-alert__actions">
        <button class="text-link" type="button" @click="loadReports(true)">重试</button>
      </span>
    </div>

    <section class="history-section" aria-labelledby="history-title">
      <div class="history-head">
        <div>
          <p class="kicker">EXPORT LEDGER</p>
          <h2 id="history-title">历史导出</h2>
          <p class="history-head__sub">
            <template v-if="reports.length"
              >显示最近 {{ reports.length }} 份报表 · 最新在前 · </template
            >时间按 Asia/Shanghai（UTC+8）显示
          </p>
        </div>
        <button
          class="btn btn--line btn--compact"
          type="button"
          :disabled="reportsRefreshing || reportsLoading"
          @click="loadReports(true)"
        >
          <Refresh :class="{ spin: reportsRefreshing }" aria-hidden="true" />
          <span>刷新列表</span>
        </button>
      </div>

      <div v-if="downloadError" class="inline-alert" role="alert">
        <WarningFilled aria-hidden="true" />
        <span class="inline-alert__text">{{ downloadError }}</span>
        <span class="inline-alert__actions">
          <button v-if="failedDownload" class="text-link" type="button" @click="retryDownload">
            重试
          </button>
          <button
            class="icon-btn"
            type="button"
            aria-label="关闭下载错误提示"
            @click="clearDownloadError"
          >
            <Close aria-hidden="true" />
          </button>
        </span>
      </div>

      <div
        class="panel history-panel"
        :class="{ 'is-loading': (reportsLoading || reportsRefreshing) && reports.length > 0 }"
      >
        <div
          v-if="(reportsLoading || reportsRefreshing) && !reports.length"
          class="table-skeleton"
          aria-busy="true"
          aria-label="正在读取历史导出"
        >
          <div v-for="n in 4" :key="n" class="skeleton-row">
            <span class="skeleton" style="width: 142px"></span>
            <span class="skeleton" style="width: 108px"></span>
            <span class="skeleton skeleton--grow"></span>
            <span class="skeleton" style="width: 66px"></span>
          </div>
        </div>

        <div v-else-if="!reports.length" class="empty-state">
          <div class="empty-state__mark" aria-hidden="true"><Document /></div>
          <strong>{{ reportsError ? '暂时读不到历史导出' : '还没有导出记录' }}</strong>
          <p v-if="reportsError">{{ reportsError }}</p>
          <p v-else>
            选择上方的报表类型与时间范围，点击“生成报表”后，生成的 Excel 会出现在这里。
          </p>
          <div class="empty-state__actions">
            <button class="btn btn--primary" type="button" @click="generateFirstReport">
              <Document aria-hidden="true" />
              生成第一份报表
            </button>
            <button class="btn btn--line" type="button" @click="loadReports(false)">
              <Refresh aria-hidden="true" />
              重新读取
            </button>
          </div>
        </div>

        <template v-else>
          <div class="table-scroll">
            <table class="report-table">
              <thead>
                <tr>
                  <th scope="col">时间范围</th>
                  <th scope="col">类型</th>
                  <th scope="col">文件名</th>
                  <th scope="col">大小</th>
                  <th scope="col">行数</th>
                  <th scope="col">生成人</th>
                  <th scope="col">生成时间</th>
                  <th scope="col" class="download-head">下载</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="report in reports"
                  :key="report.id"
                  :class="{ 'is-new': report.id === lastGenerated?.id }"
                >
                  <td>
                    <div class="period">
                      <span class="mono">{{ formatDateTime(report.period_from) }}</span>
                      <span class="period__to mono">
                        <i aria-hidden="true">→</i>{{ formatDateTime(report.period_to) }}
                      </span>
                    </div>
                  </td>
                  <td>
                    <div class="kind-cell">
                      <span
                        class="kind-badge"
                        :class="`kind-badge--${reportKindClass(report.report_type)}`"
                      >
                        {{ reportName(report) }}
                      </span>
                      <span v-if="report.id === lastGenerated?.id" class="new-tag">新生成</span>
                    </div>
                  </td>
                  <td>
                    <span class="file-cell" :title="report.file_name">
                      <Document aria-hidden="true" />
                      <span class="file-name mono">{{ report.file_name }}</span>
                    </span>
                  </td>
                  <td class="nowrap" :title="`${report.file_size} 字节`">
                    {{ formatBytes(report.file_size) }}
                  </td>
                  <td class="nowrap mono">{{ formatRows(report.row_count) }}</td>
                  <td class="nowrap">{{ creatorName(report) }}</td>
                  <td class="nowrap mono created-cell">{{ formatDateTime(report.created_at) }}</td>
                  <td class="download-cell">
                    <button
                      class="row-download"
                      type="button"
                      :disabled="downloadingId !== null"
                      :aria-label="`下载 ${report.file_name}`"
                      @click="downloadReport(report)"
                    >
                      <Refresh
                        v-if="downloadingId === report.id"
                        class="spin"
                        aria-hidden="true"
                      />
                      <Download v-else aria-hidden="true" />
                      <span>{{ downloadingId === report.id ? '下载中' : '下载' }}</span>
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <ul class="report-cards">
            <li
              v-for="report in reports"
              :key="report.id"
              class="report-card"
              :class="{ 'is-new': report.id === lastGenerated?.id }"
            >
              <div class="report-card__top">
                <span
                  class="kind-badge"
                  :class="`kind-badge--${reportKindClass(report.report_type)}`"
                >
                  {{ reportName(report) }}
                </span>
                <span class="report-card__created">
                  <Clock aria-hidden="true" />
                  {{ formatDateTime(report.created_at) }}
                </span>
              </div>
              <div class="report-card__file">
                <Document aria-hidden="true" />
                <span class="mono">{{ report.file_name }}</span>
              </div>
              <dl class="report-card__facts">
                <div class="fact fact--wide">
                  <dt>时间范围</dt>
                  <dd>
                    {{ formatDateTime(report.period_from) }} → {{ formatDateTime(report.period_to) }}
                  </dd>
                </div>
                <div class="fact">
                  <dt>大小</dt>
                  <dd>{{ formatBytes(report.file_size) }}</dd>
                </div>
                <div class="fact">
                  <dt>行数</dt>
                  <dd>{{ formatRows(report.row_count) }} 行</dd>
                </div>
                <div class="fact">
                  <dt>生成人</dt>
                  <dd>{{ creatorName(report) }}</dd>
                </div>
                <div class="fact">
                  <dt>生成时间</dt>
                  <dd>{{ formatDateTime(report.created_at) }}</dd>
                </div>
              </dl>
              <button
                class="btn btn--line report-card__download"
                type="button"
                :disabled="downloadingId !== null"
                @click="downloadReport(report)"
              >
                <Refresh
                  v-if="downloadingId === report.id"
                  class="spin"
                  aria-hidden="true"
                />
                <Download v-else aria-hidden="true" />
                <span>{{ downloadingId === report.id ? '正在准备下载…' : '下载 Excel' }}</span>
              </button>
            </li>
          </ul>
        </template>
      </div>
    </section>

    <section v-if="isAdmin" class="backup-panel panel" aria-labelledby="backup-title">
      <div class="backup-intro">
        <p class="kicker">LOCAL SNAPSHOT</p>
        <h2 id="backup-title">本地备份</h2>
        <p class="backup-intro__desc">
          对面板 SQLite 数据库做在线一致性快照，保存在本机 data/backups；不触碰 OLT，仅管理员可操作。
        </p>

        <dl class="backup-facts">
          <div class="backup-fact backup-fact--wide">
            <dt>最近备份</dt>
            <dd>{{ latestBackup ? formatDateTime(latestBackup.created_at) : '暂无备份记录' }}</dd>
          </div>
          <div class="backup-fact">
            <dt>最近状态</dt>
            <dd>
              <StatusPill
                v-if="latestBackup"
                :tone="backupTone(latestBackup)"
                :label="backupStatusLabel(latestBackup)"
              />
              <span v-else class="muted">—</span>
            </dd>
          </div>
          <div class="backup-fact">
            <dt>可用快照</dt>
            <dd>
              <strong>{{ okBackupCount }}</strong> 份
              <span class="muted">/ {{ backups.length }} 条记录</span>
            </dd>
          </div>
        </dl>

        <button
          class="btn btn--primary backup-button"
          type="button"
          :disabled="backupBusy"
          :aria-busy="backupBusy"
          @click="createBackup"
        >
          <Refresh v-if="backupBusy" class="spin" aria-hidden="true" />
          <Coin v-else aria-hidden="true" />
          <span>{{ backupBusy ? '正在备份…' : '立即备份' }}</span>
        </button>
        <p class="backup-intro__note">
          备份可能需要数秒；完成后列表会自动刷新。历史快照按后台保留策略清理。
        </p>
      </div>

      <div class="backup-list-wrap">
        <div class="backup-list-head">
          <h3>最近备份</h3>
          <span>{{ backups.length ? `显示最近 ${backups.length} 条` : '尚无记录' }}</span>
        </div>

        <div
          v-if="backupsError && backups.length"
          class="inline-alert inline-alert--sm"
          role="alert"
        >
          <WarningFilled aria-hidden="true" />
          <span class="inline-alert__text"
            >刷新备份列表失败：{{ backupsError }}。以下保留最近一次成功加载的数据。</span
          >
          <span class="inline-alert__actions">
            <button class="text-link" type="button" @click="loadBackups(true)">重试</button>
          </span>
        </div>

        <div
          v-if="backupActionError"
          class="inline-alert inline-alert--bad inline-alert--sm"
          role="alert"
        >
          <WarningFilled aria-hidden="true" />
          <span class="inline-alert__text">{{ backupActionError }}</span>
          <span class="inline-alert__actions">
            <button
              class="icon-btn"
              type="button"
              aria-label="关闭备份错误提示"
              @click="clearBackupActionError"
            >
              <Close aria-hidden="true" />
            </button>
          </span>
        </div>

        <div v-if="backupNotice" class="notice notice--ok notice--compact" role="status">
          <CircleCheck aria-hidden="true" />
          <span>{{ backupNotice }}</span>
          <button
            class="icon-btn notice__close"
            type="button"
            aria-label="关闭备份成功提示"
            @click="dismissBackupNotice"
          >
            <Close aria-hidden="true" />
          </button>
        </div>

        <div
          v-if="(backupsLoading || backupsRefreshing) && !backups.length"
          class="backup-skeleton"
          aria-busy="true"
          aria-label="正在读取备份列表"
        >
          <div v-for="n in 3" :key="n" class="backup-skeleton__row">
            <span class="skeleton" style="width: 30px; height: 30px; border-radius: 50%"></span>
            <span class="backup-skeleton__body">
              <span class="skeleton" style="width: 62%"></span>
              <span class="skeleton" style="width: 38%"></span>
            </span>
            <span class="skeleton" style="width: 48px"></span>
          </div>
        </div>

        <div
          v-else-if="!backups.length && backupsError"
          class="backup-empty backup-empty--error"
          role="alert"
        >
          <strong>暂时读不到备份列表</strong>
          <p>{{ backupsError }}</p>
          <button class="btn btn--line btn--compact" type="button" @click="loadBackups(false)">
            <Refresh aria-hidden="true" />
            重试
          </button>
        </div>

        <div v-else-if="!backups.length" class="backup-empty">
          <strong>还没有备份记录</strong>
          <p>点击左侧「立即备份」创建第一份本地快照；后台定时任务也可能生成备份。</p>
        </div>

        <ul v-else class="backup-list">
          <li
            v-for="record in backups"
            :key="record.id"
            class="backup-item"
            :class="{ 'is-failed': record.status !== 'ok' }"
          >
            <span class="backup-item__icon" aria-hidden="true"><Coin /></span>
            <div class="backup-item__main">
              <strong class="mono">{{ record.file_name }}</strong>
              <div class="backup-item__meta">
                <span>{{ backupKindLabel(record.kind) }}</span>
                <span>{{ formatBytes(record.file_size) }}</span>
                <span>{{ formatDateTime(record.created_at) }}</span>
              </div>
              <p v-if="record.error" class="backup-item__error">{{ record.error }}</p>
            </div>
            <StatusPill
              class="backup-item__status"
              :tone="backupTone(record)"
              :label="backupStatusLabel(record)"
            />
          </li>
        </ul>
      </div>
    </section>
  </div>
</template>

<style scoped>
.reports-page :deep(.page-head__tools .fresh) {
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

.inline-alert--sm {
  margin-bottom: 10px;
  padding: 8px 10px;
  font-size: 11.5px;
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

/* Studio */
.studio {
  position: relative;
  margin-bottom: 22px;
  overflow: hidden;
}

.studio::before {
  content: '';
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 3px;
  background: linear-gradient(90deg, var(--aqua), var(--amber) 55%, rgba(240, 163, 46, 0));
}

.studio__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 18px;
  padding: 22px 24px 16px;
}

.studio__copy {
  min-width: 0;
}

.studio__head h2 {
  margin: 0 0 5px;
  font-family: var(--font-display);
  font-size: 22px;
  font-weight: 700;
  letter-spacing: 0.01em;
}

.studio__lead {
  max-width: 46em;
  margin: 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
}

.studio__hint {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex: 0 0 auto;
  padding: 5px 9px;
  color: var(--muted);
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 999px;
  font-size: 10.5px;
  white-space: nowrap;
}

.studio__hint svg {
  width: 12px;
  height: 12px;
}

.type-choices {
  display: flex;
  flex-direction: column;
  gap: 13px;
  padding: 0 24px 22px;
}

.type-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.type-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  min-width: 0;
  min-height: 166px;
  padding: 14px 14px 13px;
  color: var(--text);
  text-align: left;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 5px;
  cursor: pointer;
  font-family: inherit;
  transition:
    border-color 0.18s ease,
    background 0.18s ease,
    box-shadow 0.18s ease,
    transform 0.18s ease;
}

.type-card:hover {
  border-color: var(--line-strong);
  box-shadow: 0 6px 16px rgba(11, 36, 43, 0.06);
  transform: translateY(-1px);
}

.type-card.is-active {
  border-color: var(--aqua);
  background: linear-gradient(180deg, #f8fcfa, #edf7f4);
  box-shadow:
    0 0 0 1px var(--aqua) inset,
    0 8px 18px rgba(36, 142, 133, 0.08);
}

.type-card__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  margin-bottom: 12px;
}

.type-card__icon {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 5px;
}

.type-card__icon svg {
  width: 18px;
  height: 18px;
}

.type-card--aqua .type-card__icon {
  color: #146f66;
  background: var(--aqua-soft);
}

.type-card--amber .type-card__icon {
  color: var(--amber-deep);
  background: var(--amber-soft);
}

.type-card--coral .type-card__icon {
  color: #a43a2a;
  background: var(--coral-soft);
}

.type-card--ink .type-card__icon {
  color: var(--ink-2);
  background: #e7efec;
}

.type-card__check,
.daily-card__check {
  display: grid;
  place-items: center;
  width: 19px;
  height: 19px;
  color: transparent;
  background: transparent;
  border: 1px solid var(--line-strong);
  border-radius: 50%;
  transition:
    background 0.18s ease,
    border-color 0.18s ease,
    color 0.18s ease;
}

.type-card__check svg,
.daily-card__check svg {
  width: 11px;
  height: 11px;
}

.type-card.is-active .type-card__check {
  color: #ffffff;
  background: var(--aqua);
  border-color: var(--aqua);
}

.type-card__name {
  display: block;
  margin-bottom: 5px;
  font-family: var(--font-display);
  font-size: 16px;
  font-weight: 700;
  letter-spacing: 0.01em;
  line-height: 1.25;
}

.type-card__desc {
  display: block;
  flex: 1;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.65;
}

.type-card__meta {
  display: block;
  width: 100%;
  margin-top: 11px;
  padding-top: 9px;
  color: var(--muted-2);
  border-top: 1px dashed rgba(204, 216, 209, 0.8);
  font-family: var(--font-display);
  font-size: 10px;
  letter-spacing: 0.05em;
}

.daily-card {
  position: relative;
  display: flex;
  align-items: center;
  gap: 14px;
  width: 100%;
  padding: 15px 16px;
  overflow: hidden;
  color: #eef5ef;
  text-align: left;
  background:
    radial-gradient(circle at 100% 0%, rgba(122, 223, 209, 0.16), transparent 40%),
    radial-gradient(circle at 0% 100%, rgba(240, 163, 46, 0.13), transparent 38%),
    var(--ink);
  border: 1px solid transparent;
  border-radius: 5px;
  cursor: pointer;
  font-family: inherit;
  transition:
    box-shadow 0.18s ease,
    transform 0.18s ease;
}

.daily-card:hover {
  box-shadow: 0 0 0 1px rgba(122, 223, 209, 0.45);
  transform: translateY(-1px);
}

.daily-card.is-active {
  box-shadow:
    0 0 0 2px var(--amber),
    0 10px 22px rgba(11, 36, 43, 0.16);
}

.daily-card__icon {
  display: grid;
  place-items: center;
  width: 42px;
  height: 42px;
  flex: 0 0 auto;
  color: var(--amber);
  background: rgba(240, 163, 46, 0.15);
  border: 1px solid rgba(240, 163, 46, 0.22);
  border-radius: 6px;
}

.daily-card__icon svg {
  width: 21px;
  height: 21px;
}

.daily-card__body {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.daily-card__kicker {
  color: rgba(238, 245, 239, 0.46);
  font-family: var(--font-display);
  font-size: 9px;
  font-weight: 500;
  letter-spacing: 0.16em;
}

.daily-card__body strong {
  color: #f6faf5;
  font-family: var(--font-display);
  font-size: 18px;
  font-weight: 700;
  line-height: 1.25;
  letter-spacing: 0.01em;
}

.daily-card__desc {
  color: rgba(238, 245, 239, 0.64);
  font-size: 11.5px;
  line-height: 1.6;
}

.daily-card__side {
  display: flex;
  align-items: center;
  gap: 10px;
  flex: 0 0 auto;
}

.daily-card__badge {
  padding: 3px 8px;
  color: var(--aqua-bright);
  background: rgba(122, 223, 209, 0.09);
  border: 1px solid rgba(122, 223, 209, 0.24);
  border-radius: 2px;
  font-size: 10px;
  white-space: nowrap;
}

.daily-card__check {
  border-color: rgba(238, 245, 239, 0.34);
}

.daily-card.is-active .daily-card__check {
  color: var(--ink);
  background: var(--amber);
  border-color: var(--amber);
}

/* Filter zone */
.filter-zone {
  padding: 18px 24px 20px;
  background: #f4f8f4;
  border-top: 1px solid var(--line);
}

.filter-zone__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  margin-bottom: 13px;
}

.filter-zone__head h3 {
  margin: 0 0 3px;
  font-family: var(--font-display);
  font-size: 15px;
  font-weight: 700;
}

.filter-zone__head p {
  margin: 0;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.6;
}

.preset-tabs {
  display: inline-flex;
  align-items: center;
  gap: 1px;
  padding: 2px;
  background: #e9f0ea;
  border: 1px solid var(--line);
  border-radius: 3px;
}

.preset-tab {
  height: 30px;
  padding: 0 11px;
  color: var(--muted);
  background: transparent;
  border: 0;
  border-radius: 2px;
  font-family: inherit;
  font-size: 11.5px;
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

.range-row {
  display: flex;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 13px;
}

.date-wrap {
  display: flex;
  flex: 1 1 220px;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.field-label {
  display: block;
  color: var(--text);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.02em;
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
  padding-bottom: 11px;
  color: var(--muted-2);
  font-size: 12px;
}

.scope-row {
  display: flex;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: 9px 10px;
}

.field--num {
  display: flex;
  flex: 0 0 116px;
  flex-direction: column;
  gap: 5px;
  width: 116px;
  min-width: 0;
}

.field--num :deep(.el-input__wrapper) {
  min-height: 40px;
  background: var(--surface);
}

.scope-hint {
  flex: 1 1 190px;
  align-self: flex-end;
  margin: 0 0 10px;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.55;
}

.generate-btn {
  height: 40px;
  min-width: 132px;
  margin-left: auto;
  padding: 0 18px;
}

.btn--compact {
  height: 32px;
  padding: 0 10px;
  font-size: 12px;
}

.btn--compact svg {
  width: 13px;
  height: 13px;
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

.notice--ok {
  color: #146f66;
  background: var(--aqua-soft);
  border: 1px solid rgba(36, 142, 133, 0.2);
}

.notice--compact {
  margin-top: 0;
  margin-bottom: 10px;
  padding: 7px 9px;
  font-size: 11.5px;
}

.notice__close {
  margin-left: auto;
  flex: 0 0 auto;
  color: currentColor;
}

.generated {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 13px;
  padding: 10px 12px;
  background: linear-gradient(90deg, rgba(217, 238, 234, 0.9), rgba(217, 238, 234, 0.32));
  border: 1px solid rgba(36, 142, 133, 0.22);
  border-radius: 4px;
}

.generated__icon {
  width: 18px;
  height: 18px;
  flex: 0 0 auto;
  color: var(--aqua);
}

.generated__copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.generated__copy strong {
  color: var(--text);
  font-size: 12.5px;
  font-weight: 600;
}

.generated__meta {
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 10px;
  overflow-wrap: anywhere;
}

.generated__actions {
  display: flex;
  align-items: center;
  gap: 5px;
  margin-left: auto;
}

/* History */
.history-section {
  margin-bottom: 22px;
}

.history-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 14px;
  margin-bottom: 12px;
}

.history-head h2 {
  margin: 0 0 3px;
  font-family: var(--font-display);
  font-size: 20px;
  font-weight: 700;
  letter-spacing: 0.005em;
}

.history-head__sub {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
}

.history-panel {
  position: relative;
  overflow: hidden;
}

.history-panel.is-loading::before {
  content: '';
  position: absolute;
  z-index: 3;
  top: 0;
  left: 0;
  width: 35%;
  height: 2px;
  background: var(--amber);
  animation: report-progress 1s ease-in-out infinite;
}

@keyframes report-progress {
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

.report-table {
  width: 100%;
  min-width: 1000px;
  border-collapse: collapse;
  text-align: left;
  font-size: 12px;
}

.report-table th {
  padding: 11px 12px;
  color: var(--muted);
  background: var(--surface-2);
  border-bottom: 1px solid var(--line);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.025em;
  white-space: nowrap;
}

.report-table th:first-child {
  padding-left: 20px;
}

.report-table th:last-child {
  padding-right: 16px;
}

.report-table td {
  padding: 12px;
  border-bottom: 1px solid #e3eae5;
  vertical-align: middle;
}

.report-table tbody tr:last-child td {
  border-bottom: 0;
}

.report-table tbody tr:hover td {
  background: #f6f9f5;
}

.report-table tbody tr.is-new td {
  background: #fdf8ee;
}

.report-table tbody tr.is-new td:first-child {
  box-shadow: inset 2px 0 0 var(--amber);
}

.report-table tbody tr.is-new:hover td {
  background: #fbf3e3;
}

.period {
  display: flex;
  flex-direction: column;
  gap: 2px;
  color: var(--text);
  font-size: 10.5px;
  white-space: nowrap;
}

.period__to {
  color: var(--muted);
}

.period__to i {
  margin-right: 4px;
  color: var(--muted-2);
  font-style: normal;
}

.kind-cell {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
}

.kind-badge {
  display: inline-flex;
  align-items: center;
  max-width: 100%;
  padding: 2px 8px;
  border: 1px solid transparent;
  border-radius: 2px;
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1.5;
  white-space: nowrap;
  letter-spacing: 0.01em;
}

.kind-badge--aqua {
  color: #146f66;
  background: var(--aqua-soft);
  border-color: rgba(36, 142, 133, 0.18);
}

.kind-badge--amber {
  color: #8b5a0c;
  background: var(--amber-soft);
  border-color: rgba(184, 116, 16, 0.2);
}

.kind-badge--coral {
  color: #a43a2a;
  background: var(--coral-soft);
  border-color: rgba(216, 90, 70, 0.2);
}

.kind-badge--ink {
  color: var(--ink-2);
  background: #e7efec;
  border-color: var(--line);
}

.kind-badge--daily {
  color: #f3c678;
  background: var(--ink);
  border-color: var(--ink);
}

.new-tag {
  color: var(--amber-deep);
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.file-cell {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 248px;
  min-width: 0;
  color: var(--text);
}

.file-cell > svg {
  width: 13px;
  height: 13px;
  flex: 0 0 auto;
  color: var(--muted-2);
}

.file-name {
  overflow: hidden;
  font-size: 10.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.nowrap {
  white-space: nowrap;
}

.created-cell {
  color: var(--muted);
  font-size: 10px;
}

.download-head {
  padding-right: 16px !important;
  text-align: right;
}

.download-cell {
  padding-right: 16px !important;
  text-align: right;
}

.row-download {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 29px;
  padding: 0 9px;
  color: var(--aqua);
  background: transparent;
  border: 1px solid rgba(36, 142, 133, 0.32);
  border-radius: 3px;
  font-family: inherit;
  font-size: 11.5px;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
}

.row-download:hover:not(:disabled) {
  background: var(--aqua-soft);
  border-color: var(--aqua);
}

.row-download:disabled {
  opacity: 0.5;
  cursor: default;
}

.row-download svg {
  width: 12px;
  height: 12px;
}

/* Mobile report cards */
.report-cards {
  display: none;
  flex-direction: column;
  gap: 10px;
  margin: 0;
  padding: 12px;
  list-style: none;
}

.report-card {
  min-width: 0;
  padding: 12px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 5px;
}

.report-card.is-new {
  background: #fdf9f1;
  border-color: rgba(240, 163, 46, 0.55);
  box-shadow: inset 2px 0 0 var(--amber);
}

.report-card__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 5px 8px;
}

.report-card__created {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 9.5px;
  white-space: nowrap;
}

.report-card__created svg {
  width: 10px;
  height: 10px;
}

.report-card__file {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-top: 9px;
  color: var(--text);
  font-size: 10.5px;
  overflow-wrap: anywhere;
}

.report-card__file > svg {
  width: 13px;
  height: 13px;
  flex: 0 0 auto;
  margin-top: 2px;
  color: var(--muted-2);
}

.report-card__file .mono {
  min-width: 0;
  overflow-wrap: anywhere;
}

.report-card__facts {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px 12px;
  margin: 11px 0;
  padding: 10px 0;
  border-top: 1px dashed #dbe5df;
  border-bottom: 1px dashed #dbe5df;
}

.fact {
  min-width: 0;
}

.fact--wide {
  grid-column: 1 / -1;
}

.fact dt {
  margin-bottom: 2px;
  color: var(--muted);
  font-size: 9.5px;
}

.fact dd {
  margin: 0;
  color: var(--text);
  font-size: 11px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.report-card__download {
  width: 100%;
  height: 36px;
}

/* Empty / skeleton */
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

/* Backup */
.backup-panel {
  display: grid;
  grid-template-columns: minmax(250px, 0.72fr) minmax(0, 1.5fr);
  overflow: hidden;
}

.backup-intro {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 22px 22px 20px;
  background:
    radial-gradient(circle at 0% 0%, rgba(122, 223, 209, 0.12), transparent 46%),
    #f4f8f5;
  border-right: 1px solid var(--line);
}

.backup-intro h2 {
  margin: 0 0 6px;
  font-family: var(--font-display);
  font-size: 21px;
  font-weight: 700;
}

.backup-intro__desc {
  margin: 0;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.7;
}

.backup-facts {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px 14px;
  margin: 15px 0 16px;
  padding: 12px 13px;
  background: rgba(251, 252, 249, 0.72);
  border: 1px solid var(--line);
  border-radius: 4px;
}

.backup-fact {
  min-width: 0;
}

.backup-fact--wide {
  grid-column: 1 / -1;
}

.backup-fact dt {
  margin-bottom: 3px;
  color: var(--muted);
  font-size: 9.5px;
  letter-spacing: 0.02em;
}

.backup-fact dd {
  margin: 0;
  color: var(--text);
  font-size: 11px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.backup-fact:first-child dd {
  font-family: var(--font-mono);
  font-size: 10px;
}

.backup-fact dd strong {
  font-family: var(--font-display);
  font-size: 15px;
  font-weight: 700;
}

.backup-button {
  width: 100%;
  height: 40px;
}

.backup-intro__note {
  margin: 10px 0 0;
  color: var(--muted-2);
  font-size: 10px;
  line-height: 1.65;
}

.backup-list-wrap {
  min-width: 0;
  padding: 20px 20px 18px;
}

.backup-list-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
}

.backup-list-head h3 {
  margin: 0;
  font-family: var(--font-display);
  font-size: 15px;
  font-weight: 700;
}

.backup-list-head > span {
  color: var(--muted);
  font-size: 10px;
}

.backup-list {
  max-height: 338px;
  margin: 0;
  padding: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  list-style: none;
  scrollbar-width: thin;
}

.backup-item {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding: 10px 3px;
  border-bottom: 1px solid #e3eae5;
}

.backup-item:last-child {
  border-bottom: 0;
}

.backup-item__icon {
  display: grid;
  place-items: center;
  width: 29px;
  height: 29px;
  flex: 0 0 auto;
  color: var(--muted);
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 50%;
}

.backup-item__icon svg {
  width: 14px;
  height: 14px;
}

.backup-item.is-failed .backup-item__icon {
  color: #a43a2a;
  background: var(--coral-soft);
  border-color: rgba(216, 90, 70, 0.2);
}

.backup-item__main {
  flex: 1;
  min-width: 0;
}

.backup-item__main > strong {
  display: block;
  color: var(--text);
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.backup-item__meta {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 10px;
  margin-top: 3px;
  color: var(--muted);
  font-size: 10px;
  line-height: 1.5;
}

.backup-item__error {
  margin: 5px 0 0;
  color: #a43a2a;
  font-size: 10.5px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.backup-item__status {
  flex: 0 0 auto;
  margin-top: 2px;
}

.backup-skeleton {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.backup-skeleton__row {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 11px 0;
  border-bottom: 1px solid #e8eee9;
}

.backup-skeleton__row:last-child {
  border-bottom: 0;
}

.backup-skeleton__body {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 7px;
  min-width: 0;
}

.backup-skeleton__body .skeleton {
  height: 8px;
}

.backup-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 26px 16px;
  text-align: center;
  background: var(--surface-2);
  border: 1px dashed var(--line);
  border-radius: 4px;
}

.backup-empty strong {
  color: var(--text);
  font-size: 12.5px;
  font-weight: 600;
}

.backup-empty p {
  max-width: 28em;
  margin: 5px 0 12px;
  color: var(--muted);
  font-size: 11px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.backup-empty--error {
  background: #fdf8f5;
  border-color: rgba(216, 90, 70, 0.3);
}

.backup-empty--error strong {
  color: #8e3c2e;
}

@media (max-width: 1120px) {
  .type-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .type-card {
    min-height: 146px;
  }
}

@media (max-width: 900px) {
  .backup-panel {
    grid-template-columns: 1fr;
  }

  .backup-intro {
    border-right: 0;
    border-bottom: 1px solid var(--line);
  }
}

@media (max-width: 760px) {
  .table-scroll {
    display: none;
  }

  .report-cards {
    display: flex;
  }
}

@media (max-width: 620px) {
  .studio__head {
    flex-direction: column;
    gap: 10px;
    padding: 18px 14px 14px;
  }

  .studio__hint {
    align-self: flex-start;
  }

  .type-choices {
    padding: 0 14px 16px;
  }

  .type-grid {
    gap: 9px;
  }

  .type-card {
    min-height: 0;
    padding: 12px 11px 11px;
  }

  .type-card__top {
    margin-bottom: 9px;
  }

  .type-card__name {
    font-size: 14.5px;
  }

  .type-card__desc {
    font-size: 11px;
    line-height: 1.55;
  }

  .type-card__meta {
    margin-top: 9px;
    padding-top: 7px;
    font-size: 9px;
  }

  .daily-card {
    flex-wrap: wrap;
    gap: 10px;
    padding: 13px 12px;
  }

  .daily-card__icon {
    width: 36px;
    height: 36px;
  }

  .daily-card__body strong {
    font-size: 16px;
  }

  .daily-card__side {
    flex: 1 0 100%;
    justify-content: space-between;
    padding-top: 9px;
    border-top: 1px dashed rgba(238, 245, 239, 0.14);
  }

  .filter-zone {
    padding: 15px 14px 16px;
  }

  .filter-zone__head {
    flex-direction: column;
    gap: 9px;
  }

  .preset-tabs {
    display: flex;
    align-self: stretch;
  }

  .preset-tab {
    flex: 1;
    min-width: 0;
    padding: 0 5px;
  }

  .range-row {
    align-items: stretch;
  }

  .date-wrap {
    flex: 1 1 100%;
  }

  .time-sep {
    display: none;
  }

  .field--num {
    flex: 1 1 calc(50% - 5px);
    width: auto;
  }

  .scope-hint {
    flex: 1 1 100%;
    margin-bottom: 0;
  }

  .generate-btn {
    flex: 1 1 100%;
    margin-left: 0;
  }

  .generated {
    align-items: flex-start;
    padding: 10px;
  }

  .generated__actions {
    flex: 1 1 100%;
    margin-left: 0;
  }

  .generated__actions .btn {
    flex: 1;
  }

  .history-head {
    align-items: flex-start;
    flex-direction: column;
    gap: 8px;
  }

  .history-head .btn {
    width: 100%;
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

  .backup-intro {
    padding: 18px 14px 16px;
  }

  .backup-list-wrap {
    padding: 16px 14px 14px;
  }

  .backup-item {
    flex-wrap: wrap;
  }

  .backup-item__status {
    margin-left: 38px;
  }

  .table-skeleton {
    padding: 6px 14px;
  }

  .backup-skeleton {
    padding: 0 2px;
  }
}
</style>
