<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  ArrowDown,
  Bell,
  ChatDotRound,
  Lock,
  Refresh,
  Search,
  Setting,
  WarningFilled,
} from '@element-plus/icons-vue'

import PageHeader from '@/components/PageHeader.vue'
import StatusPill from '@/components/StatusPill.vue'
import { ApiError, apiRequest, errorText } from '@/api/http'
import type { FreshnessMeta } from '@/api/types'
import { useAutoRefresh } from '@/composables/useAutoRefresh'
import { formatDateTime, formatRelative, formatShortTime } from '@/lib/format'
import { roleLabel, type Tone } from '@/lib/status'
import { useAuthStore } from '@/stores/auth'
import AlertActionDialog from '@/views/AlertActionDialog.vue'
import AlertNotificationsPanel from '@/views/AlertNotificationsPanel.vue'
import AlertRulesPanel from '@/views/AlertRulesPanel.vue'

const PAGE_SIZE = 10

type AlertTab = 'alerts' | 'rules' | 'notifications'
type AlertStatusFilter = '' | 'open' | 'active' | 'acknowledged' | 'ignored' | 'history'
type AlertSeverityFilter = '' | 'critical' | 'warning' | 'info'
type PulseStatKey = 'open' | 'active' | 'acknowledged' | 'ignored' | 'resolved' | 'unread'

interface AlertCounts {
  active: number
  acknowledged: number
  ignored: number
  resolved: number
  open: number
}

interface AlertItem {
  id: number
  rule_type: string
  rule_name: string
  entity_key: string
  entity_label: string
  severity: string
  severity_label: string
  status: string
  status_label: string
  message: string
  details: Record<string, unknown> | null
  rule_params: Record<string, unknown> | null
  first_seen_at: string
  last_seen_at: string
  resolved_at: string | null
  resolved_by: string | null
  resolution: string | null
  acknowledged_at: string | null
  acknowledged_by: string | null
  ignored_at: string | null
  ignored_by: string | null
  ignore_reason: string | null
  created_at: string
  updated_at: string
}

interface AlertListResponse {
  items: AlertItem[]
  total: number
  page: number
  page_size: number
  counts: AlertCounts
}

interface AlertFilters {
  status: AlertStatusFilter
  ruleType: string
  severity: AlertSeverityFilter
  q: string
  page: number
}

interface ActionDialogState {
  open: boolean
  mode: 'ignore' | 'resolve'
  alert: AlertItem | null
  saving: boolean
  error: string
}

interface PulseStatDef {
  key: PulseStatKey
  label: string
  hint: string
  tone: 'amber' | 'coral' | 'aqua' | 'muted' | 'ok' | 'unread'
}

interface RuleCatalogItem {
  rule_type: string
  name: string
}

const DEFAULT_FILTERS: AlertFilters = {
  status: 'open',
  ruleType: '',
  severity: '',
  q: '',
  page: 1,
}

const STATUS_OPTIONS: Array<{ value: AlertStatusFilter; label: string }> = [
  { value: 'open', label: '待处理' },
  { value: 'active', label: '活动' },
  { value: 'acknowledged', label: '已确认' },
  { value: 'ignored', label: '已忽略' },
  { value: 'history', label: '历史' },
  { value: '', label: '全部状态' },
]

const STATUS_LABELS: Record<string, string> = {
  '': '全部状态',
  open: '待处理',
  active: '活动',
  acknowledged: '已确认',
  ignored: '已忽略',
  history: '历史',
}

const SEVERITY_OPTIONS: Array<{ value: Exclude<AlertSeverityFilter, ''>; label: string }> = [
  { value: 'critical', label: '严重' },
  { value: 'warning', label: '警告' },
  { value: 'info', label: '提示' },
]

const SEVERITY_LABELS: Record<string, string> = {
  critical: '严重',
  warning: '警告',
  info: '提示',
}

const RULE_FALLBACKS: RuleCatalogItem[] = [
  { rule_type: 'device_unreachable', name: '设备不可达' },
  { rule_type: 'data_stale', name: '数据过期 / 轮询卡住' },
  { rule_type: 'board_abnormal', name: '单板异常 / 离线' },
  { rule_type: 'pon_down', name: 'PON 口 Down' },
  { rule_type: 'onu_offline', name: 'ONU 掉线' },
  { rule_type: 'optical', name: 'ONU 光功率越限' },
  { rule_type: 'resource_high', name: 'CPU / 内存 / 温度过高' },
  { rule_type: 'onu_drop', name: '在线 ONU 数骤降' },
]

const PULSE_STATS: PulseStatDef[] = [
  { key: 'open', label: '待处理', hint: '活动 / 确认 / 忽略', tone: 'amber' },
  { key: 'active', label: '活动', hint: '等待确认', tone: 'coral' },
  { key: 'acknowledged', label: '已确认', hint: '处置进行中', tone: 'aqua' },
  { key: 'ignored', label: '已忽略', hint: '暂不处置', tone: 'muted' },
  { key: 'resolved', label: '已恢复', hint: '历史记录', tone: 'ok' },
  { key: 'unread', label: '未读通知', hint: '站内消息', tone: 'unread' },
]

const router = useRouter()
const auth = useAuthStore()

const activeTab = ref<AlertTab>('alerts')
const alerts = ref<AlertItem[]>([])
const total = ref(0)
const alertsLoading = ref(true)
const alertsRefreshing = ref(false)
const alertsLoaded = ref(false)
const listError = ref('')
const actionError = ref('')
const filters = reactive<AlertFilters>({ ...DEFAULT_FILTERS })
const searchInput = ref('')
const counts = ref<AlertCounts | null>(null)
const countsError = ref('')
const unreadCount = ref(0)
const ruleCatalog = ref<RuleCatalogItem[]>([])
const lastUpdatedAt = ref<string | null>(null)
const panelBusy = ref(false)
const ackingId = ref<number | null>(null)
const actionDialog = reactive<ActionDialogState>({
  open: false,
  mode: 'ignore',
  alert: null,
  saving: false,
  error: '',
})

const rulesPanelRef = ref<InstanceType<typeof AlertRulesPanel> | null>(null)
const notificationsPanelRef = ref<InstanceType<typeof AlertNotificationsPanel> | null>(null)

let searchTimer: number | undefined
let loadToken = 0
let countsSeq = 0
let countsAppliedSeq = 0
let unreadToken = 0

const isAdmin = computed(() => auth.user?.role === 'admin')
const canOperate = computed(() => isAdmin.value || auth.user?.role === 'operator')

const alertTabBadge = computed(() => (counts.value ? counts.value.open : '—'))
const alertsTabZero = computed(() => counts.value !== null && counts.value.open === 0)
const rulesTabBadge = computed(() => ruleCatalog.value.length || RULE_FALLBACKS.length)

const headerRefreshing = computed(() => {
  if (activeTab.value === 'alerts') return alertsLoading.value || alertsRefreshing.value
  return panelBusy.value
})

const headerMeta = computed<FreshnessMeta | null>(() => {
  const stamp = lastUpdatedAt.value
  if (!stamp) return null
  return {
    last_poll_at: stamp,
    last_success_at: stamp,
    data_stale: false,
    stale_after_seconds: 45,
    poll_interval_seconds: 15,
    device_status: 'ok',
    poll_duration_ms: null,
    last_error: null,
  }
})

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))

const ruleTypeOptions = computed(() => {
  const options = new Map<string, string>(RULE_FALLBACKS.map((item) => [item.rule_type, item.name]))
  for (const item of ruleCatalog.value) options.set(item.rule_type, item.name)
  for (const alert of alerts.value) {
    if (!options.has(alert.rule_type)) {
      options.set(alert.rule_type, alert.rule_name || alert.rule_type)
    }
  }
  return Array.from(options, ([value, label]) => ({ value, label }))
})

const hasNonDefaultFilters = computed(
  () =>
    filters.status !== DEFAULT_FILTERS.status ||
    filters.ruleType !== '' ||
    filters.severity !== '' ||
    filters.q !== '',
)

const filterChips = computed(() => {
  const chips: string[] = []
  if (filters.status) chips.push(`状态 · ${statusLabel(filters.status)}`)
  if (filters.ruleType) chips.push(`规则 · ${ruleLabel(filters.ruleType)}`)
  if (filters.severity) chips.push(`级别 · ${severityLabel(filters.severity)}`)
  if (filters.q) chips.push(`关键字 · ${filters.q}`)
  return chips
})

const emptyCopy = computed(() => {
  if (filters.ruleType || filters.severity || filters.q) {
    return {
      title: '没有符合条件的告警',
      description: '试试调整规则类型、级别或关键字，或清除筛选查看全部待处理告警。',
    }
  }
  if (filters.status === 'history') {
    return {
      title: '暂无历史告警',
      description: '已恢复或手动关闭的告警会归档在这里。',
    }
  }
  if (filters.status === 'open') {
    return {
      title: '当前没有待处理告警',
      description: '所有已启用规则运行平稳；新告警出现后会自动显示在这里。',
    }
  }
  if (filters.status === 'active') {
    return {
      title: '当前没有活动告警',
      description: '没有等待确认的告警；已确认或已忽略的告警可在对应筛选中查看。',
    }
  }
  if (filters.status === 'acknowledged') {
    return {
      title: '当前没有已确认告警',
      description: '已确认但尚未忽略或关闭的告警会显示在这里。',
    }
  }
  if (filters.status === 'ignored') {
    return {
      title: '当前没有已忽略告警',
      description: '被忽略的告警在触发条件恢复前会保留在这里。',
    }
  }
  return {
    title: '暂无告警记录',
    description: '当前筛选条件下没有告警。',
  }
})

const statusFilter = computed<AlertStatusFilter>({
  get: () => filters.status,
  set: (value) => changeStatusFilter(value),
})

const ruleTypeFilter = computed<string>({
  get: () => filters.ruleType,
  set: (value) => changeRuleTypeFilter(String(value ?? '')),
})

const severityFilter = computed<AlertSeverityFilter>({
  get: () => filters.severity,
  set: (value) => {
    const next: AlertSeverityFilter =
      value === 'critical' || value === 'warning' || value === 'info' ? value : ''
    changeSeverityFilter(next)
  },
})

function statusLabel(value: string): string {
  return STATUS_LABELS[value] ?? value
}

function severityLabel(value: string): string {
  return SEVERITY_LABELS[value] ?? value
}

function ruleLabel(value: string): string {
  return ruleTypeOptions.value.find((item) => item.value === value)?.label ?? value
}

function severityTone(severity: string): Tone {
  if (severity === 'critical') return 'bad'
  if (severity === 'warning') return 'warn'
  if (severity === 'info') return 'info'
  return 'muted'
}

function pulseCount(key: PulseStatKey): number | string {
  if (key === 'unread') return unreadCount.value
  return counts.value ? counts.value[key] : '—'
}

function isPulseActive(key: PulseStatKey): boolean {
  if (key === 'unread') return activeTab.value === 'notifications'
  const target: AlertStatusFilter = key === 'resolved' ? 'history' : key
  return activeTab.value === 'alerts' && filters.status === target
}

function isZeroStat(key: PulseStatKey): boolean {
  const value = pulseCount(key)
  return typeof value === 'number' && value === 0
}

function clearSearchTimer() {
  if (searchTimer !== undefined) {
    window.clearTimeout(searchTimer)
    searchTimer = undefined
  }
}

function takePendingSearch(): boolean {
  clearSearchTimer()
  const next = searchInput.value.trim()
  if (next !== filters.q) {
    filters.q = next
    filters.page = 1
    return true
  }
  return false
}

function buildQuery(): string {
  const params = new URLSearchParams()
  if (filters.status) params.set('status', filters.status)
  if (filters.ruleType) params.set('rule_type', filters.ruleType)
  if (filters.severity) params.set('severity', filters.severity)
  if (filters.q) params.set('q', filters.q)
  params.set('page', String(filters.page))
  params.set('page_size', String(PAGE_SIZE))
  return params.toString()
}

function receiveCounts(next: AlertCounts, seq: number) {
  if (seq < countsAppliedSeq) return
  countsAppliedSeq = seq
  counts.value = next
  countsError.value = ''
}

async function redirectIfUnauthorized(err: unknown): Promise<boolean> {
  if (err instanceof ApiError && err.status === 401) {
    auth.clear()
    await router.replace({ name: 'login' })
    return true
  }
  return false
}

async function loadCounts() {
  const seq = ++countsSeq
  try {
    const data = await apiRequest<AlertCounts>('/alerts/counts')
    receiveCounts(data, seq)
    lastUpdatedAt.value = new Date().toISOString()
  } catch (err) {
    if (await redirectIfUnauthorized(err)) return
    if (seq >= countsAppliedSeq) countsError.value = errorText(err)
  }
}

async function refreshUnread() {
  const token = ++unreadToken
  try {
    const data = await apiRequest<{ unread: number }>('/notifications?limit=1')
    if (token !== unreadToken) return
    unreadCount.value = Math.max(0, data.unread)
  } catch (err) {
    if (await redirectIfUnauthorized(err)) return
  }
}

function setUnread(value: number) {
  unreadToken += 1
  unreadCount.value = Math.max(0, value)
}

async function loadRuleCatalog() {
  try {
    const data = await apiRequest<RuleCatalogItem[]>('/alerts/rules')
    ruleCatalog.value = data.map((item) => ({ rule_type: item.rule_type, name: item.name }))
  } catch (err) {
    if (await redirectIfUnauthorized(err)) return
  }
}

async function loadAlerts(silent = false) {
  const token = ++loadToken
  const countsRequestSeq = ++countsSeq

  if (silent) {
    alertsRefreshing.value = true
  } else {
    alertsLoading.value = true
    alertsLoaded.value = false
    alerts.value = []
  }

  try {
    const data = await apiRequest<AlertListResponse>(`/alerts?${buildQuery()}`)
    if (token !== loadToken) return

    alerts.value = data.items
    total.value = data.total
    alertsLoaded.value = true
    listError.value = ''
    receiveCounts(data.counts, countsRequestSeq)
    lastUpdatedAt.value = new Date().toISOString()

    if (data.items.length === 0 && filters.page > 1) {
      const lastPage = Math.max(1, Math.ceil(data.total / PAGE_SIZE))
      if (lastPage !== filters.page) {
        filters.page = lastPage
        void loadAlerts(true)
      }
    }
  } catch (err) {
    if (token !== loadToken) return
    if (await redirectIfUnauthorized(err)) return
    listError.value = errorText(err)
  } finally {
    if (token === loadToken) {
      alertsLoading.value = false
      alertsRefreshing.value = false
    }
  }
}

async function refreshCurrent() {
  if (activeTab.value === 'alerts') {
    const tasks: Promise<void>[] = [loadCounts(), refreshUnread()]
    if (!actionDialog.open) tasks.push(loadAlerts(true))
    await Promise.all(tasks)
    return
  }

  if (activeTab.value === 'rules') {
    const panel = rulesPanelRef.value
    if (!panel) return
    if (panel.hasOpenDialog()) {
      ElMessage.info('请先完成或关闭当前规则编辑弹窗，再刷新规则')
      return
    }
    await panel.refresh(false)
    void loadCounts()
    void refreshUnread()
    return
  }

  const panel = notificationsPanelRef.value
  if (panel) await panel.refresh(false)
  else await refreshUnread()
  void loadCounts()
}

async function autoRefresh() {
  if (activeTab.value === 'alerts') {
    if (actionDialog.open) await loadCounts()
    else await loadAlerts(true)
    await refreshUnread()
    return
  }

  if (activeTab.value === 'rules') {
    await Promise.all([loadCounts(), refreshUnread()])
    return
  }

  await loadCounts()
  const panel = notificationsPanelRef.value
  if (panel) await panel.refresh(true)
  else await refreshUnread()
}

function switchTab(tab: AlertTab) {
  if (activeTab.value === tab) return
  takePendingSearch()
  actionError.value = ''
  activeTab.value = tab
}

function selectPulseStat(key: PulseStatKey) {
  if (key === 'unread') {
    switchTab('notifications')
    return
  }

  const nextStatus: AlertStatusFilter = key === 'resolved' ? 'history' : key
  if (activeTab.value !== 'alerts') {
    takePendingSearch()
    filters.status = nextStatus
    filters.page = 1
    actionError.value = ''
    activeTab.value = 'alerts'
    return
  }
  changeStatusFilter(nextStatus)
}

function changeStatusFilter(next: AlertStatusFilter) {
  const searchChanged = takePendingSearch()
  if (next === filters.status && !searchChanged) return
  filters.status = next
  filters.page = 1
  actionError.value = ''
  void loadAlerts(false)
}

function changeRuleTypeFilter(next: string) {
  const searchChanged = takePendingSearch()
  if (next === filters.ruleType && !searchChanged) return
  filters.ruleType = next
  filters.page = 1
  actionError.value = ''
  void loadAlerts(false)
}

function changeSeverityFilter(next: AlertSeverityFilter) {
  const searchChanged = takePendingSearch()
  if (next === filters.severity && !searchChanged) return
  filters.severity = next
  filters.page = 1
  actionError.value = ''
  void loadAlerts(false)
}

function applySearchNow() {
  clearSearchTimer()
  const next = searchInput.value.trim()
  if (next === filters.q) return
  filters.q = next
  filters.page = 1
  actionError.value = ''
  if (activeTab.value === 'alerts') void loadAlerts(false)
}

function clearFilters() {
  clearSearchTimer()
  Object.assign(filters, { ...DEFAULT_FILTERS })
  searchInput.value = ''
  actionError.value = ''
  void loadAlerts(false)
}

function changePage(page: number) {
  if (takePendingSearch()) {
    void loadAlerts(false)
    return
  }
  if (page === filters.page) return
  filters.page = page
  void loadAlerts(false)
}

function canActOn(alert: AlertItem): boolean {
  return alert.status === 'active' || alert.status === 'acknowledged'
}

function operationFailure(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 403) return `无权执行该操作：${errorText(err)}`
    if (err.status === 409) return `告警状态已变化，操作未生效：${errorText(err)}`
    if (err.status === 0) return `网络异常，操作未生效：${errorText(err)}`
  }
  return errorText(err)
}

function openIgnoreDialog(alert: AlertItem) {
  if (!canOperate.value || !canActOn(alert) || ackingId.value !== null || actionDialog.saving) return
  actionDialog.mode = 'ignore'
  actionDialog.alert = alert
  actionDialog.error = ''
  actionDialog.saving = false
  actionDialog.open = true
}

function openResolveDialog(alert: AlertItem) {
  if (!canOperate.value || !canActOn(alert) || ackingId.value !== null || actionDialog.saving) return
  actionDialog.mode = 'resolve'
  actionDialog.alert = alert
  actionDialog.error = ''
  actionDialog.saving = false
  actionDialog.open = true
}

async function submitAlertAction(reason?: string) {
  const alert = actionDialog.alert
  if (!alert || !canOperate.value || actionDialog.saving) return

  actionDialog.saving = true
  actionDialog.error = ''
  try {
    if (actionDialog.mode === 'ignore') {
      const trimmed = (reason ?? '').trim()
      await apiRequest<AlertItem>(`/alerts/${alert.id}/ignore`, {
        method: 'POST',
        body: trimmed ? { reason: trimmed } : {},
      })
      ElMessage.success('告警已忽略')
    } else {
      await apiRequest<AlertItem>(`/alerts/${alert.id}/resolve`, { method: 'POST' })
      ElMessage.success('告警已手动关闭')
    }
    actionDialog.open = false
    actionError.value = ''
    await Promise.all([loadAlerts(true), loadCounts()])
  } catch (err) {
    if (await redirectIfUnauthorized(err)) {
      actionDialog.open = false
      return
    }
    actionDialog.error = operationFailure(err)
    ElMessage.error(actionDialog.error)
    if (err instanceof ApiError && err.status === 409) {
      void loadAlerts(true)
      void loadCounts()
    }
  } finally {
    actionDialog.saving = false
  }
}

async function acknowledgeAlert(alert: AlertItem) {
  if (!canOperate.value || alert.status !== 'active' || ackingId.value !== null || actionDialog.open) {
    return
  }
  ackingId.value = alert.id
  actionError.value = ''
  try {
    await apiRequest<AlertItem>(`/alerts/${alert.id}/ack`, { method: 'POST' })
    ElMessage.success('告警已确认')
    await Promise.all([loadAlerts(true), loadCounts()])
  } catch (err) {
    if (await redirectIfUnauthorized(err)) return
    actionError.value = operationFailure(err)
    ElMessage.error(actionError.value)
    if (err instanceof ApiError && err.status === 409) {
      void loadAlerts(true)
      void loadCounts()
    }
  } finally {
    ackingId.value = null
  }
}

function hasLifecycleInfo(alert: AlertItem): boolean {
  return Boolean(alert.acknowledged_at || alert.ignored_at || alert.resolved_at)
}

function resolutionKindLabel(resolution: string | null): string {
  if (resolution === 'manual') return '手动关闭'
  if (resolution === 'auto') return '自动恢复'
  if (resolution === 'ignored_recovered') return '忽略后恢复'
  return '恢复'
}

function hasDetails(alert: AlertItem): boolean {
  const hasDetailsData = alert.details !== null && Object.keys(alert.details).length > 0
  const hasParams = alert.rule_params !== null && Object.keys(alert.rule_params).length > 0
  return hasDetailsData || hasParams
}

function violationsOf(alert: AlertItem): string[] {
  const raw = alert.details?.violations
  if (!Array.isArray(raw)) return []
  return raw.filter((item): item is string => typeof item === 'string')
}

function prettyJson(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2) ?? '—'
  } catch {
    return '—'
  }
}

watch(activeTab, (tab) => {
  panelBusy.value = false
  if (tab === 'alerts') void loadAlerts(false)
  void loadCounts()
  void refreshUnread()
})

watch(searchInput, (value) => {
  clearSearchTimer()
  const next = value.trim()
  if (next === filters.q) return
  searchTimer = window.setTimeout(() => {
    searchTimer = undefined
    if (next === filters.q) return
    filters.q = next
    filters.page = 1
    if (activeTab.value === 'alerts') void loadAlerts(false)
  }, 320)
})

onMounted(() => {
  void loadAlerts(false)
  void loadCounts()
  void loadRuleCatalog()
  void refreshUnread()
})

onUnmounted(() => {
  clearSearchTimer()
})

useAutoRefresh(autoRefresh, 15000)
</script>

<template>
  <div class="page">
    <PageHeader
      title="告警中心"
      subtitle="集中查看告警并确认、忽略或恢复关闭，调整检测规则，并接收站内通知。"
      :meta="headerMeta"
      :refreshing="headerRefreshing"
      @refresh="refreshCurrent"
    />

    <section class="alert-pulse" aria-label="告警态势与未读通知">
      <div class="alert-pulse__lead">
        <div class="pulse-lead__heading">
          <p class="pulse-kicker">ALERT PULSE</p>
          <h2>告警态势</h2>
        </div>
        <div class="pulse-lead__meta">
          <span class="pulse-sync">
            <i class="live-dot" aria-hidden="true"></i>
            每 15 秒自动刷新<template v-if="lastUpdatedAt"> · 最近 {{ formatShortTime(lastUpdatedAt) }}</template>
          </span>
          <button v-if="countsError" class="pulse-retry" type="button" @click="loadCounts()">
            统计刷新失败，点击重试
          </button>
        </div>
      </div>

      <div class="pulse-stats" role="group" aria-label="按状态或未读通知快速筛选">
        <button
          v-for="stat in PULSE_STATS"
          :key="stat.key"
          type="button"
          class="pulse-stat"
          :class="[
            `pulse-stat--${stat.tone}`,
            { 'is-active': isPulseActive(stat.key), 'is-zero': isZeroStat(stat.key) },
          ]"
          :aria-pressed="isPulseActive(stat.key)"
          :aria-label="`${stat.label}：${pulseCount(stat.key)}${stat.key === 'unread' ? ' 条未读通知' : ' 条告警'}`"
          @click="selectPulseStat(stat.key)"
        >
          <span class="pulse-stat__label">{{ stat.label }}</span>
          <strong>{{ pulseCount(stat.key) }}</strong>
          <small>{{ stat.hint }}</small>
        </button>
      </div>
    </section>

    <div class="center-tabs" role="group" aria-label="告警中心分区">
      <button
        id="alert-tab-alerts"
        type="button"
        class="center-tab"
        :class="{ 'is-active': activeTab === 'alerts' }"
        :aria-pressed="activeTab === 'alerts'"
        aria-controls="alert-tab-content"
        @click="switchTab('alerts')"
      >
        <span class="center-tab__icon" aria-hidden="true"><WarningFilled /></span>
        <span class="center-tab__copy">
          <strong>告警</strong>
          <small>待处理、历史与处置</small>
        </span>
        <span class="center-tab__badge" :class="{ 'is-zero': alertsTabZero }">{{ alertTabBadge }}</span>
      </button>
      <button
        id="alert-tab-rules"
        type="button"
        class="center-tab"
        :class="{ 'is-active': activeTab === 'rules' }"
        :aria-pressed="activeTab === 'rules'"
        aria-controls="alert-tab-content"
        @click="switchTab('rules')"
      >
        <span class="center-tab__icon" aria-hidden="true"><Setting /></span>
        <span class="center-tab__copy">
          <strong>规则设置</strong>
          <small>阈值与型号覆盖</small>
        </span>
        <span class="center-tab__badge">{{ rulesTabBadge }}</span>
      </button>
      <button
        id="alert-tab-notifications"
        type="button"
        class="center-tab"
        :class="{ 'is-active': activeTab === 'notifications' }"
        :aria-pressed="activeTab === 'notifications'"
        aria-controls="alert-tab-content"
        @click="switchTab('notifications')"
      >
        <span class="center-tab__icon" aria-hidden="true"><Bell /></span>
        <span class="center-tab__copy">
          <strong>站内通知</strong>
          <small>未读消息与系统动态</small>
        </span>
        <span class="center-tab__badge" :class="{ 'is-zero': unreadCount === 0 }">{{ unreadCount }}</span>
      </button>
    </div>

    <div id="alert-tab-content" class="tab-content">
      <section v-if="activeTab === 'alerts'" class="alerts-panel" aria-label="告警列表">
        <div v-if="!canOperate" class="notice notice--readonly">
          <Lock aria-hidden="true" />
          <span>当前账号为{{ roleLabel(auth.user?.role) }}，仅可查看告警；确认、忽略和手动关闭需管理员或操作员执行。</span>
        </div>

        <div v-if="actionError" class="inline-alert inline-alert--bad" role="alert">
          <WarningFilled aria-hidden="true" />
          <span>{{ actionError }}</span>
          <button class="inline-alert__dismiss" type="button" @click="actionError = ''">关闭</button>
        </div>

        <section class="filter-bar panel" aria-label="告警筛选">
          <div class="filter-grid">
            <div class="filter-search">
              <el-input
                v-model="searchInput"
                placeholder="搜索关键字、实体或消息"
                clearable
                :prefix-icon="Search"
                aria-label="搜索告警"
                @keyup.enter="applySearchNow"
              />
            </div>
            <el-select
              v-model="statusFilter"
              class="filter-select filter-select--status"
              aria-label="按状态筛选"
            >
              <el-option
                v-for="option in STATUS_OPTIONS"
                :key="option.value || 'all'"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
            <el-select v-model="ruleTypeFilter" class="filter-select" aria-label="按规则类型筛选">
              <el-option label="全部规则类型" value="" />
              <el-option
                v-for="option in ruleTypeOptions"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
            <el-select v-model="severityFilter" class="filter-select" aria-label="按严重级别筛选">
              <el-option label="全部级别" value="" />
              <el-option
                v-for="option in SEVERITY_OPTIONS"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
          </div>
        </section>

        <div class="result-line">
          <div class="result-line__copy">
            <span v-if="alertsLoading && !alertsLoaded">正在读取告警…</span>
            <span v-else>共 <strong>{{ total }}</strong> 条告警</span>
            <span v-for="chip in filterChips" :key="chip" class="result-chip">{{ chip }}</span>
          </div>
          <button
            v-if="hasNonDefaultFilters"
            class="clear-link"
            type="button"
            @click="clearFilters"
          >
            清除筛选
          </button>
        </div>

        <div v-if="listError && alerts.length" class="inline-alert" role="alert">
          <WarningFilled aria-hidden="true" />
          <span>本次刷新失败：{{ listError }}。以下保留最近一次成功的数据。</span>
          <button
            class="text-link inline-alert__retry"
            type="button"
            :disabled="alertsRefreshing"
            @click="loadAlerts(true)"
          >
            重试
          </button>
        </div>

        <div
          v-if="alertsLoading && !alertsLoaded"
          class="alert-skeletons"
          aria-busy="true"
          aria-label="正在读取告警列表"
        >
          <div v-for="index in 3" :key="index" class="alert-card panel alert-skeleton">
            <div class="alert-skeleton__row">
              <span class="skeleton" style="width: 56px; height: 22px"></span>
              <span class="skeleton" style="width: 62px; height: 22px"></span>
            </div>
            <span class="skeleton" style="width: 34%; height: 18px; margin-top: 13px"></span>
            <span class="skeleton" style="width: 50%; height: 11px; margin-top: 9px"></span>
            <span class="skeleton" style="width: 88%; height: 11px; margin-top: 9px"></span>
            <div class="alert-skeleton__facts">
              <span v-for="cell in 4" :key="cell" class="skeleton"></span>
            </div>
          </div>
        </div>

        <section
          v-else-if="!alerts.length"
          class="empty-panel panel"
          :role="listError ? 'alert' : 'status'"
        >
          <div class="empty-panel__mark" aria-hidden="true">
            <WarningFilled v-if="listError" />
            <Bell v-else />
          </div>
          <h2>{{ listError ? '读取告警失败' : emptyCopy.title }}</h2>
          <p>{{ listError || emptyCopy.description }}</p>
          <div class="empty-panel__actions">
            <template v-if="listError">
              <button
                class="btn btn--primary"
                type="button"
                :disabled="alertsLoading"
                @click="loadAlerts(false)"
              >
                {{ alertsLoading ? '正在读取…' : '重试' }}
              </button>
            </template>
            <template v-else>
              <button
                v-if="hasNonDefaultFilters"
                class="btn btn--line"
                type="button"
                @click="clearFilters"
              >
                清除筛选
              </button>
              <button class="btn btn--primary" type="button" @click="loadAlerts(true)">
                <Refresh aria-hidden="true" />重新读取
              </button>
            </template>
          </div>
        </section>

        <template v-else>
          <div class="alert-list" :class="{ 'is-refreshing': alertsRefreshing }">
            <article
              v-for="alert in alerts"
              :key="alert.id"
              class="alert-card panel"
              :class="[`alert-card--${alert.severity}`, `alert-card--status-${alert.status}`]"
            >
              <header class="alert-card__top">
                <div class="alert-badges">
                  <StatusPill
                    :tone="severityTone(alert.severity)"
                    :label="alert.severity_label"
                  />
                  <span class="state-chip" :class="`state-chip--${alert.status}`">
                    <i class="state-chip__dot" aria-hidden="true"></i>{{ alert.status_label }}
                  </span>
                  <span class="alert-id mono">#{{ alert.id }}</span>
                </div>
                <span class="alert-latest" :title="`最近发生：${formatDateTime(alert.last_seen_at)}`">
                  最近发生 {{ formatRelative(alert.last_seen_at) }}
                </span>
              </header>

              <h3 class="alert-title">{{ alert.rule_name }}</h3>
              <p class="alert-entity">
                <span class="alert-entity__tag">实体</span>
                <strong>{{ alert.entity_label }}</strong>
              </p>
              <p class="alert-message">{{ alert.message }}</p>

              <dl class="alert-facts">
                <div>
                  <dt>实体键</dt>
                  <dd class="mono">{{ alert.entity_key }}</dd>
                </div>
                <div>
                  <dt>首次发生</dt>
                  <dd>{{ formatDateTime(alert.first_seen_at) }}</dd>
                </div>
                <div>
                  <dt>最近发生</dt>
                  <dd>{{ formatDateTime(alert.last_seen_at) }}</dd>
                </div>
                <div>
                  <dt>最近更新</dt>
                  <dd>{{ formatDateTime(alert.updated_at) }}</dd>
                </div>
              </dl>

              <div v-if="hasLifecycleInfo(alert)" class="alert-lifecycle" aria-label="处置记录">
                <div v-if="alert.acknowledged_at" class="lifecycle-item lifecycle-item--ack">
                  <span class="lifecycle-dot" aria-hidden="true"></span>
                  <span class="lifecycle-text">
                    确认：<strong>{{ alert.acknowledged_by || '—' }}</strong> · {{ formatDateTime(alert.acknowledged_at) }}
                  </span>
                </div>
                <div v-if="alert.ignored_at" class="lifecycle-item lifecycle-item--ignore">
                  <span class="lifecycle-dot" aria-hidden="true"></span>
                  <span class="lifecycle-text">
                    忽略：<strong>{{ alert.ignored_by || '—' }}</strong> · {{ formatDateTime(alert.ignored_at) }}
                  </span>
                  <span v-if="alert.ignore_reason" class="lifecycle-reason">
                    忽略原因：{{ alert.ignore_reason }}
                  </span>
                </div>
                <div v-if="alert.resolved_at" class="lifecycle-item lifecycle-item--resolve">
                  <span class="lifecycle-dot" aria-hidden="true"></span>
                  <span class="lifecycle-text">
                    {{ resolutionKindLabel(alert.resolution) }}：<strong>{{ alert.resolved_by || '系统自动' }}</strong> · {{ formatDateTime(alert.resolved_at) }}
                  </span>
                </div>
              </div>

              <details v-if="hasDetails(alert)" class="alert-details">
                <summary>
                  <span>查看详情</span>
                  <small v-if="violationsOf(alert).length" class="alert-details__count">
                    {{ violationsOf(alert).length }} 项越限
                  </small>
                  <small v-else class="alert-details__count">details 与规则参数</small>
                  <ArrowDown class="alert-details__chevron" aria-hidden="true" />
                </summary>
                <div class="alert-details__body">
                  <template v-if="violationsOf(alert).length">
                    <p class="detail-label">越限项</p>
                    <ul class="violation-list">
                      <li v-for="(item, index) in violationsOf(alert)" :key="index">{{ item }}</li>
                    </ul>
                  </template>
                  <template v-if="alert.details">
                    <p
                      class="detail-label"
                      :class="{ 'detail-label--spaced': violationsOf(alert).length > 0 }"
                    >
                      详情数据
                    </p>
                    <pre>{{ prettyJson(alert.details) }}</pre>
                  </template>
                  <template v-if="alert.rule_params">
                    <p
                      class="detail-label"
                      :class="{
                        'detail-label--spaced': violationsOf(alert).length > 0 || Boolean(alert.details),
                      }"
                    >
                      触发时规则参数
                    </p>
                    <pre>{{ prettyJson(alert.rule_params) }}</pre>
                  </template>
                </div>
              </details>

              <footer v-if="canOperate && canActOn(alert)" class="alert-actions">
                <span class="alert-actions__note">处置会记录操作人与时间</span>
                <div class="alert-actions__buttons">
                  <button
                    v-if="alert.status === 'active'"
                    class="btn btn--primary alert-btn"
                    type="button"
                    :disabled="ackingId !== null || actionDialog.open"
                    :aria-label="`确认告警 #${alert.id}`"
                    @click="acknowledgeAlert(alert)"
                  >
                    <span v-if="ackingId === alert.id" class="mini-spinner" aria-hidden="true"></span>
                    {{ ackingId === alert.id ? '确认中…' : '确认' }}
                  </button>
                  <button
                    class="btn btn--line alert-btn"
                    type="button"
                    :disabled="ackingId !== null || actionDialog.open"
                    :aria-label="`忽略告警 #${alert.id}`"
                    @click="openIgnoreDialog(alert)"
                  >
                    忽略
                  </button>
                  <button
                    class="btn btn--line alert-btn alert-btn--danger"
                    type="button"
                    :disabled="ackingId !== null || actionDialog.open"
                    :aria-label="`手动关闭告警 #${alert.id}`"
                    @click="openResolveDialog(alert)"
                  >
                    手动关闭
                  </button>
                </div>
              </footer>
            </article>
          </div>

          <div class="pagination-row panel">
            <span class="pagination-note">
              第 {{ filters.page }} / {{ totalPages }} 页 · 每页 {{ PAGE_SIZE }} 条 · 共 {{ total }} 条
            </span>
            <el-pagination
              layout="prev, pager, next"
              :total="total"
              :page-size="PAGE_SIZE"
              :current-page="filters.page"
              :pager-count="5"
              @current-change="changePage"
            />
          </div>
        </template>
      </section>

      <AlertRulesPanel
        v-else-if="activeTab === 'rules'"
        ref="rulesPanelRef"
        :is-admin="isAdmin"
        @busy-change="panelBusy = $event"
      />

      <AlertNotificationsPanel
        v-else
        ref="notificationsPanelRef"
        @unread-change="setUnread"
        @busy-change="panelBusy = $event"
      />
    </div>

    <aside class="channel-card" aria-labelledby="external-channels-title">
      <span class="channel-card__mark" aria-hidden="true"><ChatDotRound /></span>
      <div class="channel-card__copy">
        <p class="channel-card__kicker">EXTERNAL CHANNELS · 规划中</p>
        <h3 id="external-channels-title">外部通知渠道</h3>
        <p>
          当前仅开放站内通知。企业微信、钉钉、SMTP 邮件与 Webhook 外发渠道将在后续版本接入，本页暂不提供配置表单。
        </p>
        <div class="channel-tags" aria-label="规划中的外部通知渠道">
          <span>企业微信</span>
          <span>钉钉</span>
          <span>SMTP 邮件</span>
          <span>Webhook</span>
        </div>
      </div>
    </aside>

    <AlertActionDialog
      v-model="actionDialog.open"
      :mode="actionDialog.mode"
      :alert="actionDialog.alert"
      :loading="actionDialog.saving"
      :error="actionDialog.error"
      @submit="submitAlertAction"
    />
  </div>
</template>

<style scoped>
.alert-pulse {
  position: relative;
  display: grid;
  grid-template-columns: minmax(168px, 0.64fr) minmax(0, 2.8fr);
  gap: 20px;
  align-items: stretch;
  margin-bottom: 16px;
  padding: 17px 20px 17px 22px;
  overflow: hidden;
  color: #eef5ef;
  background:
    radial-gradient(circle at 98% -20%, rgba(122, 223, 209, 0.17), transparent 37%),
    radial-gradient(circle at 2% 115%, rgba(240, 163, 46, 0.11), transparent 35%),
    var(--ink);
  border-radius: var(--radius-lg);
}

.alert-pulse::after {
  content: '';
  position: absolute;
  inset: 0;
  pointer-events: none;
  background-image: repeating-linear-gradient(
    112deg,
    transparent 0,
    transparent 44px,
    rgba(255, 255, 255, 0.025) 44px,
    rgba(255, 255, 255, 0.025) 45px
  );
}

.alert-pulse > * {
  position: relative;
  z-index: 1;
}

.alert-pulse__lead {
  display: flex;
  flex-direction: column;
  justify-content: center;
  min-width: 0;
  padding-right: 19px;
  border-right: 1px solid rgba(255, 255, 255, 0.12);
}

.pulse-lead__heading {
  min-width: 0;
}

.pulse-kicker {
  margin: 0 0 4px;
  color: var(--amber);
  font-family: var(--font-display);
  font-size: 9.5px;
  font-weight: 600;
  letter-spacing: 0.15em;
  line-height: 1.2;
}

.pulse-lead__heading h2 {
  margin: 0;
  color: #f4f9f3;
  font-family: var(--font-display);
  font-size: 22px;
  font-weight: 600;
  line-height: 1.2;
  letter-spacing: 0.02em;
}

.pulse-lead__meta {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 3px;
  margin-top: 8px;
}

.pulse-sync {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
  color: rgba(238, 245, 239, 0.5);
  font-size: 10px;
  line-height: 1.55;
}

.pulse-sync .live-dot {
  flex: 0 0 auto;
  width: 6px;
  height: 6px;
  box-shadow: 0 0 0 3px rgba(240, 163, 46, 0.16);
}

.pulse-retry {
  padding: 0;
  color: #ffd49a;
  background: transparent;
  border: 0;
  font-size: 10px;
  line-height: 1.5;
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

.pulse-stats {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  align-items: stretch;
  min-width: 0;
}

.pulse-stat {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  min-width: 0;
  padding: 5px 11px 6px 13px;
  color: rgba(238, 245, 239, 0.64);
  background: transparent;
  border: 0;
  border-left: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 3px;
  text-align: left;
  cursor: pointer;
  transition: background-color 0.16s ease;
}

.pulse-stat:first-child {
  padding-left: 7px;
  border-left: 0;
}

.pulse-stat:hover {
  background: rgba(255, 255, 255, 0.055);
}

.pulse-stat.is-active {
  background: rgba(240, 163, 46, 0.12);
}

.pulse-stat.is-active::after {
  content: '';
  position: absolute;
  right: 10px;
  bottom: 0;
  left: 10px;
  height: 2px;
  background: var(--amber);
  border-radius: 2px;
}

.pulse-stat__label {
  display: flex;
  align-items: center;
  gap: 5px;
  color: rgba(238, 245, 239, 0.58);
  font-size: 10.5px;
  line-height: 1.35;
  white-space: nowrap;
}

.pulse-stat__label::before {
  content: '';
  flex: 0 0 auto;
  width: 5px;
  height: 5px;
  background: var(--muted-2);
  border-radius: 50%;
}

.pulse-stat--amber .pulse-stat__label::before {
  background: var(--amber);
}

.pulse-stat--coral .pulse-stat__label::before {
  background: #ff907d;
}

.pulse-stat--aqua .pulse-stat__label::before {
  background: var(--aqua-bright);
}

.pulse-stat--muted .pulse-stat__label::before {
  background: #9bada8;
}

.pulse-stat--ok .pulse-stat__label::before {
  background: #a5ddc4;
}

.pulse-stat--unread .pulse-stat__label::before {
  background: #ffc978;
}

.pulse-stat strong {
  color: #f4f9f3;
  font-family: var(--font-display);
  font-size: 26px;
  font-weight: 600;
  line-height: 1.05;
  font-variant-numeric: tabular-nums;
}

.pulse-stat--coral strong {
  color: #ffd9d1;
}

.pulse-stat.is-zero strong {
  color: rgba(238, 245, 239, 0.36);
}

.pulse-stat small {
  max-width: 100%;
  overflow: hidden;
  color: rgba(238, 245, 239, 0.38);
  font-size: 9px;
  line-height: 1.4;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.center-tabs {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 4px;
  margin-bottom: 17px;
  padding: 4px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 7px;
}

.center-tab {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  padding: 9px 11px;
  color: var(--muted);
  background: transparent;
  border: 0;
  border-radius: 4px;
  text-align: left;
  cursor: pointer;
  transition: background-color 0.16s ease, color 0.16s ease;
}

.center-tab:hover {
  color: var(--text);
  background: var(--surface-2);
}

.center-tab.is-active {
  color: #f3f8f3;
  background:
    radial-gradient(circle at 98% 0%, rgba(122, 223, 209, 0.13), transparent 45%),
    var(--ink);
}

.center-tab__icon {
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  width: 31px;
  height: 31px;
  color: var(--muted);
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 4px;
}

.center-tab__icon svg {
  width: 15px;
  height: 15px;
}

.center-tab.is-active .center-tab__icon {
  color: var(--amber);
  background: rgba(255, 255, 255, 0.07);
  border-color: rgba(255, 255, 255, 0.12);
}

.center-tab__copy {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
}

.center-tab__copy strong {
  color: inherit;
  font-family: var(--font-display);
  font-size: 14px;
  font-weight: 600;
  line-height: 1.35;
  letter-spacing: 0.01em;
  white-space: nowrap;
}

.center-tab__copy small {
  overflow: hidden;
  color: var(--muted);
  font-size: 10px;
  line-height: 1.4;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.center-tab.is-active .center-tab__copy strong {
  color: #f6faf5;
}

.center-tab.is-active .center-tab__copy small {
  color: rgba(238, 245, 239, 0.48);
}

.center-tab__badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  min-width: 24px;
  height: 21px;
  padding: 0 6px;
  color: var(--ink);
  background: var(--amber);
  border-radius: 999px;
  font-family: var(--font-display);
  font-size: 11px;
  font-weight: 700;
  line-height: 1;
  font-variant-numeric: tabular-nums;
}

.center-tab__badge.is-zero {
  color: var(--muted);
  background: var(--surface-2);
  border: 1px solid var(--line);
}

.center-tab.is-active .center-tab__badge.is-zero {
  color: rgba(238, 245, 239, 0.55);
  background: rgba(255, 255, 255, 0.08);
  border-color: rgba(255, 255, 255, 0.12);
}

.tab-content {
  min-width: 0;
}

.alerts-panel {
  min-width: 0;
  animation: alert-panel-in 0.22s ease both;
}

@keyframes alert-panel-in {
  from {
    opacity: 0;
    transform: translateY(4px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.notice {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 12px;
  padding: 9px 11px;
  border-radius: 3px;
  font-size: 11.5px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.notice > svg {
  flex: 0 0 auto;
  width: 14px;
  height: 14px;
  margin-top: 2px;
}

.notice--readonly {
  color: var(--ink-2);
  background: var(--aqua-soft);
  border: 1px solid rgba(36, 142, 133, 0.2);
}

.inline-alert {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  margin-bottom: 12px;
  padding: 10px 13px;
  color: #8c4d0d;
  background: var(--amber-soft);
  border: 1px solid rgba(184, 116, 16, 0.22);
  border-radius: 3px;
  font-size: 12px;
  line-height: 1.6;
}

.inline-alert > svg {
  flex: 0 0 auto;
  width: 14px;
  height: 14px;
  margin-top: 2px;
}

.inline-alert--bad {
  color: #8e3c2e;
  background: var(--coral-soft);
  border-color: rgba(216, 90, 70, 0.22);
}

.inline-alert__retry,
.inline-alert__dismiss {
  flex: 0 0 auto;
  margin-left: auto;
  padding: 0;
  color: inherit;
  background: transparent;
  border: 0;
  font-size: 11.5px;
  font-weight: 600;
  text-decoration: underline;
  text-underline-offset: 3px;
  white-space: nowrap;
  cursor: pointer;
}

.inline-alert__retry:disabled {
  opacity: 0.5;
  cursor: default;
}

.filter-bar {
  margin-bottom: 11px;
  padding: 10px 11px;
}

.filter-grid {
  display: grid;
  grid-template-columns: minmax(220px, 1.55fr) minmax(170px, 1.1fr) minmax(150px, 1fr) minmax(125px, 0.76fr);
  gap: 8px;
  align-items: center;
}

.filter-search {
  min-width: 0;
}

.filter-select {
  min-width: 0;
}

.filter-search :deep(.el-input__wrapper),
.filter-select :deep(.el-select__wrapper) {
  min-height: 38px;
  background: var(--surface-2);
  box-shadow: 0 0 0 1px transparent inset;
}

.filter-search :deep(.el-input__wrapper.is-focus),
.filter-select :deep(.el-select__wrapper.is-focused) {
  background: var(--surface);
  box-shadow: 0 0 0 1px var(--aqua) inset;
}

.result-line {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 12px;
  min-height: 26px;
  margin: 0 2px 9px;
  color: var(--muted);
  font-size: 11.5px;
}

.result-line__copy {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px 7px;
  min-width: 0;
}

.result-line__copy strong {
  color: var(--text);
  font-family: var(--font-display);
  font-size: 14px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.result-chip {
  max-width: 220px;
  padding: 1px 7px;
  overflow: hidden;
  color: var(--muted);
  background: rgba(251, 252, 249, 0.7);
  border: 1px solid var(--line);
  border-radius: 2px;
  font-size: 10.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.clear-link {
  flex: 0 0 auto;
  padding: 0;
  color: var(--aqua);
  background: transparent;
  border: 0;
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.5;
  cursor: pointer;
}

.clear-link:hover {
  text-decoration: underline;
  text-underline-offset: 3px;
}

.alert-skeletons,
.alert-list {
  display: flex;
  flex-direction: column;
  gap: 11px;
}

.alert-skeleton {
  display: flex;
  flex-direction: column;
  padding: 16px 18px 16px 21px;
}

.alert-skeleton__row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.alert-skeleton__facts {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
  margin-top: 13px;
}

.alert-skeleton__facts .skeleton {
  height: 39px;
}

.alert-list {
  position: relative;
}

.alert-list.is-refreshing::before {
  content: '';
  position: absolute;
  z-index: 2;
  top: -4px;
  left: 0;
  width: 34%;
  height: 2px;
  background: var(--amber);
  animation: alert-progress 1s ease-in-out infinite;
}

@keyframes alert-progress {
  0% {
    transform: translateX(-100%);
  }
  100% {
    transform: translateX(400%);
  }
}

.alert-card {
  position: relative;
  min-width: 0;
  padding: 15px 18px 15px 21px;
  overflow: hidden;
}

.alert-card::before {
  content: '';
  position: absolute;
  top: 0;
  bottom: 0;
  left: 0;
  width: 3px;
  background: var(--line-strong);
}

.alert-card--critical::before {
  background: var(--coral);
}

.alert-card--warning::before {
  background: var(--amber);
}

.alert-card--info::before {
  background: var(--aqua);
}

.alert-card--status-resolved,
.alert-card--status-ignored {
  background: rgba(251, 252, 249, 0.78);
}

.alert-card__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 10px;
  margin-bottom: 7px;
}

.alert-badges {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  min-width: 0;
}

.alert-id {
  color: var(--muted-2);
  font-size: 10px;
  line-height: 1.4;
}

.state-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  min-height: 22px;
  padding: 2px 8px;
  border: 1px solid var(--line);
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.2;
  white-space: nowrap;
}

.state-chip__dot {
  flex: 0 0 auto;
  width: 6px;
  height: 6px;
  background: currentColor;
  border-radius: 50%;
}

.state-chip--active {
  color: #a43a2a;
  background: #fff2ed;
  border-color: rgba(216, 90, 70, 0.28);
}

.state-chip--acknowledged {
  color: var(--ink-2);
  background: #e7efec;
  border-color: var(--line);
}

.state-chip--ignored {
  color: var(--muted);
  background: #eef2ee;
  border-color: var(--line);
}

.state-chip--resolved {
  color: #146f66;
  background: var(--aqua-soft);
  border-color: rgba(36, 142, 133, 0.18);
}

.state-chip--active .state-chip__dot {
  box-shadow: 0 0 0 3px rgba(216, 90, 70, 0.12);
}

.alert-latest {
  color: var(--muted-2);
  font-size: 10px;
  line-height: 1.5;
  white-space: nowrap;
}

.alert-title {
  margin: 0;
  color: var(--text);
  font-family: var(--font-display);
  font-size: 19px;
  font-weight: 700;
  line-height: 1.32;
  letter-spacing: 0.005em;
  overflow-wrap: anywhere;
}

.alert-entity {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 7px;
  margin: 4px 0 0;
  min-width: 0;
  color: var(--ink-2);
  font-size: 12px;
  line-height: 1.55;
}

.alert-entity__tag {
  flex: 0 0 auto;
  color: var(--muted-2);
  font-size: 9.5px;
  letter-spacing: 0.05em;
}

.alert-entity strong {
  min-width: 0;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.alert-message {
  margin: 7px 0 0;
  color: var(--text);
  font-size: 12.5px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.alert-facts {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 7px 16px;
  margin: 11px 0 0;
  padding: 9px 11px;
  background: #f7f9f6;
  border: 1px solid #e2eae4;
  border-radius: 4px;
}

.alert-facts > div {
  min-width: 0;
}

.alert-facts dt {
  margin-bottom: 2px;
  color: var(--muted-2);
  font-size: 9px;
  line-height: 1.4;
  letter-spacing: 0.04em;
}

.alert-facts dd {
  margin: 0;
  color: var(--text);
  font-size: 11px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.alert-lifecycle {
  display: flex;
  flex-direction: column;
  gap: 5px;
  margin-top: 9px;
  padding: 8px 10px;
  background: #f8faf7;
  border: 1px solid #e4ebe6;
  border-radius: 4px;
}

.lifecycle-item {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 3px 6px;
  min-width: 0;
  color: var(--muted);
  font-size: 11px;
  line-height: 1.6;
}

.lifecycle-item--ack .lifecycle-dot {
  background: var(--aqua);
}

.lifecycle-item--ignore .lifecycle-dot {
  background: var(--amber);
}

.lifecycle-item--resolve .lifecycle-dot {
  background: #5c9c7e;
}

.lifecycle-dot {
  flex: 0 0 auto;
  width: 5px;
  height: 5px;
  margin-top: 4px;
  border-radius: 50%;
}

.lifecycle-text {
  min-width: 0;
  overflow-wrap: anywhere;
}

.lifecycle-text strong {
  color: var(--ink-2);
  font-weight: 600;
}

.lifecycle-reason {
  flex-basis: 100%;
  padding-left: 11px;
  color: var(--ink-2);
  overflow-wrap: anywhere;
}

.alert-details {
  margin-top: 9px;
  padding-top: 8px;
  border-top: 1px solid #e7ede8;
}

.alert-details > summary {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  padding: 2px 0;
  color: var(--aqua);
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.5;
  list-style: none;
  cursor: pointer;
  user-select: none;
}

.alert-details > summary::-webkit-details-marker {
  display: none;
}

.alert-details > summary:hover {
  color: var(--ink-2);
}

.alert-details__count {
  color: var(--muted);
  font-size: 10px;
  font-weight: 400;
}

.alert-details__chevron {
  width: 12px;
  height: 12px;
  color: var(--muted);
  transition: transform 0.18s ease;
}

.alert-details[open] .alert-details__chevron {
  transform: rotate(180deg);
}

.alert-details__body {
  min-width: 0;
  margin-top: 7px;
  padding: 10px 11px;
  background: var(--surface-2);
  border: 1px solid #e0e8e2;
  border-radius: 4px;
}

.detail-label {
  margin: 0 0 5px;
  color: var(--muted);
  font-size: 9.5px;
  font-weight: 600;
  line-height: 1.5;
  letter-spacing: 0.04em;
}

.detail-label--spaced {
  margin-top: 11px;
}

.violation-list {
  display: flex;
  flex-direction: column;
  gap: 3px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.violation-list li {
  position: relative;
  padding-left: 12px;
  color: #8e3c2e;
  font-size: 11.5px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.violation-list li::before {
  content: '';
  position: absolute;
  top: 0.68em;
  left: 2px;
  width: 4px;
  height: 4px;
  background: var(--coral);
  border-radius: 50%;
}

.alert-details pre {
  max-width: 100%;
  max-height: 240px;
  margin: 0;
  overflow: auto;
  color: var(--ink-2);
  font-family: var(--font-mono);
  font-size: 10px;
  line-height: 1.65;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.alert-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 7px 12px;
  margin-top: 11px;
  padding-top: 10px;
  border-top: 1px solid #e8eee9;
}

.alert-actions__note {
  color: var(--muted-2);
  font-size: 9.5px;
  line-height: 1.5;
}

.alert-actions__buttons {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 6px;
  margin-left: auto;
}

.alert-btn {
  height: 31px;
  padding: 0 12px;
  font-size: 12px;
  gap: 5px;
}

.alert-btn--danger {
  color: #9a3f30;
  background: rgba(255, 250, 247, 0.7);
  border-color: rgba(216, 90, 70, 0.34);
}

.alert-btn--danger:hover:not(:disabled) {
  background: var(--coral-soft);
  border-color: var(--coral);
}

.mini-spinner {
  width: 12px;
  height: 12px;
  border: 1.5px solid currentColor;
  border-right-color: transparent;
  border-radius: 50%;
  animation: alert-spin 0.75s linear infinite;
}

@keyframes alert-spin {
  to {
    transform: rotate(360deg);
  }
}

.pagination-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 11px;
  padding: 10px 15px 10px 17px;
}

.pagination-note {
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.5;
}

.pagination-row :deep(.el-pagination) {
  padding: 0;
}

.empty-panel {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 48px 22px 50px;
  text-align: center;
}

.empty-panel__mark {
  display: grid;
  place-items: center;
  width: 46px;
  height: 46px;
  margin-bottom: 13px;
  color: var(--muted);
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 50%;
}

.empty-panel__mark svg {
  width: 19px;
  height: 19px;
}

.empty-panel h2 {
  margin: 0;
  color: var(--text);
  font-family: var(--font-display);
  font-size: 17px;
  font-weight: 600;
  line-height: 1.35;
}

.empty-panel p {
  max-width: 34em;
  margin: 6px 0 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.empty-panel__actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 16px;
}

.channel-card {
  display: flex;
  align-items: flex-start;
  gap: 11px;
  min-width: 0;
  margin-top: 17px;
  padding: 13px 15px;
  background: linear-gradient(135deg, rgba(251, 252, 249, 0.92), rgba(244, 247, 243, 0.85));
  border: 1px dashed var(--line-strong);
  border-radius: var(--radius-md);
}

.channel-card__mark {
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  width: 35px;
  height: 35px;
  color: var(--amber-deep);
  background: var(--amber-soft);
  border-radius: 5px;
}

.channel-card__mark svg {
  width: 17px;
  height: 17px;
}

.channel-card__copy {
  min-width: 0;
}

.channel-card__kicker {
  margin: 0 0 3px;
  color: var(--amber-deep);
  font-family: var(--font-display);
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.1em;
  line-height: 1.3;
}

.channel-card h3 {
  margin: 0;
  color: var(--text);
  font-family: var(--font-display);
  font-size: 15px;
  font-weight: 700;
  line-height: 1.35;
}

.channel-card__copy > p:nth-of-type(2) {
  margin: 4px 0 0;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.channel-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 8px;
}

.channel-tags span {
  display: inline-flex;
  align-items: center;
  min-height: 22px;
  padding: 1px 7px;
  color: var(--muted);
  background: var(--surface);
  border: 1px dashed var(--line-strong);
  border-radius: 3px;
  font-size: 10px;
  line-height: 1.3;
}

@media (max-width: 1020px) {
  .alert-pulse {
    grid-template-columns: 1fr;
    gap: 12px;
    padding: 15px 17px;
  }

  .alert-pulse__lead {
    flex-direction: row;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 5px 16px;
    padding: 0 0 11px;
    border-right: 0;
    border-bottom: 1px solid rgba(255, 255, 255, 0.12);
  }

  .pulse-lead__meta {
    align-items: flex-end;
    margin-top: 0;
  }
}

@media (max-width: 940px) {
  .filter-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .filter-search,
  .filter-select--status {
    grid-column: 1 / -1;
  }
}

@media (max-width: 760px) {
  .pulse-stats {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 6px;
  }

  .pulse-stat,
  .pulse-stat:first-child {
    padding: 8px 9px 9px;
    background: rgba(255, 255, 255, 0.04);
    border-left: 0;
  }

  .pulse-stat:hover {
    background: rgba(255, 255, 255, 0.075);
  }

  .pulse-stat.is-active {
    background: rgba(240, 163, 46, 0.13);
  }

  .pulse-stat.is-active::after {
    right: 8px;
    bottom: 0;
    left: 8px;
  }

  .pulse-stat strong {
    font-size: 23px;
  }

  .center-tab__copy small {
    font-size: 9.5px;
  }

  .alert-card {
    padding: 14px 13px 13px 16px;
  }

  .alert-facts {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .alert-skeleton__facts {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .alert-actions {
    align-items: flex-start;
    flex-direction: column;
  }

  .alert-actions__note {
    order: 2;
  }

  .alert-actions__buttons {
    width: 100%;
    margin-left: 0;
  }

  .alert-btn {
    flex: 1;
    min-width: 76px;
  }
}

@media (max-width: 680px) {
  .center-tabs {
    gap: 3px;
    padding: 3px;
  }

  .center-tab {
    justify-content: center;
    gap: 5px;
    padding: 9px 7px;
  }

  .center-tab__icon {
    display: none;
  }

  .center-tab__copy {
    flex: 0 1 auto;
  }

  .center-tab__copy strong {
    font-size: 13px;
  }

  .center-tab__copy small {
    display: none;
  }

  .center-tab__badge {
    min-width: 21px;
    height: 20px;
    padding: 0 5px;
    font-size: 10px;
  }
}

@media (max-width: 560px) {
  .alert-pulse {
    padding: 13px 12px;
  }

  .pulse-lead__heading h2 {
    font-size: 20px;
  }

  .pulse-lead__meta {
    align-items: flex-start;
  }

  .pulse-stat__label {
    font-size: 10px;
  }

  .pulse-stat small {
    font-size: 8.5px;
  }

  .filter-bar {
    padding: 8px;
  }

  .filter-grid {
    grid-template-columns: 1fr;
    gap: 7px;
  }

  .filter-search,
  .filter-select--status {
    grid-column: auto;
  }

  .result-line {
    align-items: flex-start;
  }

  .alert-title {
    font-size: 18px;
  }

  .alert-latest {
    font-size: 9.5px;
  }

  .alert-facts {
    gap: 6px 10px;
    padding: 8px 9px;
  }

  .alert-actions__note {
    display: none;
  }

  .alert-actions {
    padding-top: 9px;
  }

  .alert-btn {
    padding: 0 8px;
  }

  .pagination-row {
    justify-content: center;
    padding: 10px 9px;
  }

  .pagination-note {
    width: 100%;
    text-align: center;
  }

  .empty-panel {
    padding: 38px 16px 40px;
  }

  .channel-card {
    padding: 12px;
  }

  .alert-skeleton {
    padding: 14px 13px 14px 16px;
  }
}

@media (max-width: 380px) {
  .pulse-sync {
    font-size: 9.5px;
  }

  .alert-btn {
    font-size: 11.5px;
  }
}

@media (max-width: 360px) {
  .center-tab {
    gap: 3px;
    padding: 8px 4px;
  }

  .center-tab__copy strong {
    font-size: 12px;
  }

  .center-tab__badge {
    min-width: 19px;
    padding: 0 4px;
  }
}
</style>
