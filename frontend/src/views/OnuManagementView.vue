<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, type Component } from 'vue'
import { ElMessage } from 'element-plus'
import {
  ArrowRight,
  CircleCheck,
  CircleClose,
  Clock,
  EditPen,
  InfoFilled,
  Lock,
  Operation,
  Refresh,
  RefreshLeft,
  RefreshRight,
  Unlock,
  VideoPause,
  VideoPlay,
  WarningFilled,
} from '@element-plus/icons-vue'

import PageHeader from '@/components/PageHeader.vue'
import StatusPill from '@/components/StatusPill.vue'
import { ApiError, apiRequest, errorText } from '@/api/http'
import type { FreshnessMeta } from '@/api/types'
import { formatDateTime } from '@/lib/format'
import type { Tone } from '@/lib/status'
import { useAuthStore } from '@/stores/auth'

type OperationKey = 'update_description' | 'reset' | 'deactivate' | 'activate' | 'reregister'
type OpStatus = 'pending' | 'running' | 'success' | 'failed' | 'unknown'
type FilterStatus = '' | OpStatus
type PageTab = 'console' | 'history'

interface SupportedOperation {
  key: OperationKey
  label: string
  high_risk: boolean
}

interface WriteStatus {
  feature_enabled: boolean
  paused: boolean
  rw_community_configured: boolean
  mode: string
  writable: boolean
  pending: boolean
  pending_operation_id: number | null
  supported_operations: SupportedOperation[]
  unsupported_operations: string[]
  description_persistence_note: string
  generated_at: string
}

interface OnuRow {
  id: number
  sn: string
  description: string | null
  online_state: string
  board_slot: number
  port_no: number
  onu_id: number
  model: string | null
}

interface OnuListResponse {
  items: OnuRow[]
}

interface BoardsMetaResponse {
  meta: FreshnessMeta
}

interface OperationPreview {
  allowed: boolean
  blocked_reason: string | null
  onu: {
    id: number
    sn: string
    description: string | null
    online_state: string
    board_slot: number
    port_no: number
    onu_id: number
  }
  operation: OperationKey
  operation_label: string
  high_risk: boolean
  warnings: string[]
  requirements: {
    confirmed: boolean
    password: boolean
    confirm_text: boolean
    confirm_hint: string | null
    confirm_values_hint: string | null
  }
  current_description: string | null
  proposed_description: string | null
  description_persisted: boolean | null
  mode: string
  paused: boolean
}

interface OperationItem {
  id: number
  device_id: number
  onu_id: number | null
  onu_sn: string
  onu_description: string | null
  operation: OperationKey
  operation_label: string
  params: Record<string, unknown>
  status: OpStatus
  status_label: string
  readback: Record<string, unknown> | null
  error: string | null
  requested_by: string
  source_ip: string | null
  idempotency_key: string
  requested_at: string
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
}

interface OperationListResponse {
  items: OperationItem[]
  total: number
  page: number
  page_size: number
}

interface OperationMeta {
  key: OperationKey
  label: string
  short: string
  description: string
  tone: Tone
  icon: Component
}

const OPERATION_META: Record<OperationKey, OperationMeta> = {
  update_description: {
    key: 'update_description',
    label: '修改描述',
    short: '低风险 · 运行态',
    description: '修改 OLT 上 ONU 的运行描述；回读一致即成功。不会自动写入启动配置。',
    tone: 'info',
    icon: EditPen,
  },
  reset: {
    key: 'reset',
    label: '复位 ONT',
    short: '高危 · 短暂中断',
    description: '让 ONT 重启并重新上线；实测约 52 秒恢复，期间 PON 可能短暂 Down。',
    tone: 'warn',
    icon: RefreshLeft,
  },
  deactivate: {
    key: 'deactivate',
    label: '去激活',
    short: '高危 · 不会自动恢复',
    description: '让 ONT 离线；必须随后执行“激活”，否则不会自行恢复。',
    tone: 'bad',
    icon: VideoPause,
  },
  activate: {
    key: 'activate',
    label: '激活',
    short: '高危 · 恢复操作',
    description: '将已去激活的 ONT 重新激活；等待回读上线。',
    tone: 'ok',
    icon: VideoPlay,
  },
  reregister: {
    key: 'reregister',
    label: '重新注册',
    short: '高危 · 短暂中断',
    description: '让 ONT 重新注册；实测约 8 秒恢复，期间 PON 可能短暂 Down。',
    tone: 'warn',
    icon: RefreshRight,
  },
}

const OPERATION_ORDER: OperationKey[] = [
  'update_description',
  'reset',
  'reregister',
  'deactivate',
  'activate',
]

const STATUS_TONES: Record<OpStatus, Tone> = {
  pending: 'muted',
  running: 'info',
  success: 'ok',
  failed: 'bad',
  unknown: 'warn',
}

const STATUS_LABELS: Record<OpStatus, string> = {
  pending: '等待执行',
  running: '执行中',
  success: '成功',
  failed: '失败',
  unknown: '结果未知',
}

const auth = useAuthStore()
const isAdmin = computed(() => auth.user?.role === 'admin')

const tab = ref<PageTab>('console')
const status = ref<WriteStatus | null>(null)
const boardsMeta = ref<FreshnessMeta | null>(null)
const onus = ref<OnuRow[]>([])
const selectedOnuId = ref<number | null>(null)
const loading = ref(false)
const refreshing = ref(false)
const loadError = ref('')
const statusError = ref('')
const actionError = ref('')

const selectedOnu = computed(() => onus.value.find((item) => item.id === selectedOnuId.value) ?? null)

const writableReason = computed(() => {
  if (!status.value) return '读取写功能状态中'
  if (!status.value.feature_enabled) return '部署总开关已关闭（PANEL_ONU_WRITE_ENABLED=false）'
  if (status.value.paused) return '管理员已暂停写操作'
  if (!status.value.rw_community_configured) return '未配置独立读写 community'
  return ''
})

// ---------------- dialogs / form ----------------
const dialogOpen = ref(false)
const dialogOperation = ref<OperationKey | null>(null)
const preview = ref<OperationPreview | null>(null)
const previewLoading = ref(false)
const previewError = ref('')
const previewStale = ref(false)
const dialogError = ref('')
const submitting = ref(false)
const idempotencyKey = ref('')
const form = reactive({
  description: '',
  confirmText: '',
  password: '',
})
const dialogMeta = computed(() => (dialogOperation.value ? OPERATION_META[dialogOperation.value] : null))
const previewButtonLabel = computed(() => (previewLoading.value ? '正在检查…' : '检查预览与影响'))

function newKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return `op-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`
}

function markStale() {
  if (dialogOperation.value === 'update_description') previewStale.value = true
}

async function loadPreview() {
  if (!dialogOperation.value || selectedOnuId.value === null) return
  if (dialogOperation.value === 'update_description' && !form.description.trim()) {
    previewError.value = '请输入新的描述后再检查预览。'
    preview.value = null
    return
  }
  previewLoading.value = true
  previewError.value = ''
  try {
    const params = dialogOperation.value === 'update_description'
      ? { description: form.description.trim() }
      : {}
    preview.value = await apiRequest<OperationPreview>(
      `/onus/${selectedOnuId.value}/operations/preview`,
      { method: 'POST', body: { operation: dialogOperation.value, params } },
    )
    previewStale.value = false
  } catch (error) {
    preview.value = null
    previewError.value = errorText(error)
  } finally {
    previewLoading.value = false
  }
}

function openOperation(operation: OperationKey) {
  if (!selectedOnu.value) return
  dialogOperation.value = operation
  preview.value = null
  previewError.value = ''
  previewStale.value = false
  dialogError.value = ''
  form.description = selectedOnu.value.description ?? ''
  form.confirmText = ''
  form.password = ''
  idempotencyKey.value = newKey()
  dialogOpen.value = true
  if (operation !== 'update_description') {
    void loadPreview()
  }
}

function onDescriptionInput() {
  markStale()
}
function onDialogClosed() {
  form.password = ''
  form.confirmText = ''
  dialogError.value = ''
  preview.value = null
  previewError.value = ''
}

const canSubmit = computed(() => {
  if (!preview.value || !preview.value.allowed || previewStale.value || submitting.value) return false
  if (dialogOperation.value === 'update_description') return form.description.trim().length > 0
  return form.confirmText.trim().length > 0 && form.password.length > 0
})

async function submitOperation() {
  if (!dialogOperation.value || !canSubmit.value || selectedOnuId.value === null) return
  submitting.value = true
  dialogError.value = ''
  try {
    const params = dialogOperation.value === 'update_description'
      ? { description: form.description.trim() }
      : {}
    const created = await apiRequest<OperationItem>(
      `/onus/${selectedOnuId.value}/operations`,
      {
        method: 'POST',
        body: {
          operation: dialogOperation.value,
          params,
          confirmed: true,
          confirm_text: dialogOperation.value === 'update_description' ? '' : form.confirmText.trim(),
          password: dialogOperation.value === 'update_description' ? null : form.password,
          idempotency_key: idempotencyKey.value,
        },
      },
    )
    dialogOpen.value = false
    ElMessage.success('操作已提交，正在等待回读…')
    await beginPolling(created)
  } catch (error) {
    dialogError.value = errorText(error)
    if (error instanceof ApiError && (error.status === 409 || error.status === 403)) {
      await Promise.all([loadStatus(), loadOperations()])
    }
  } finally {
    submitting.value = false
  }
}

// ---------------- pause / resume ----------------
const pauseDialogOpen = ref(false)
const pauseDialogMode = ref<'pause' | 'resume'>('pause')
const pausePassword = ref('')
const pauseError = ref('')
const pauseSubmitting = ref(false)

function openPauseDialog() {
  pauseDialogMode.value = status.value?.paused ? 'resume' : 'pause'
  pausePassword.value = ''
  pauseError.value = ''
  pauseDialogOpen.value = true
}

async function submitPause() {
  if (!isAdmin.value || !pausePassword.value) return
  pauseSubmitting.value = true
  pauseError.value = ''
  try {
    await apiRequest(`/onu-writes/${pauseDialogMode.value}`, {
      method: 'POST',
      body: { password: pausePassword.value },
    })
    pauseDialogOpen.value = false
    ElMessage.success(pauseDialogMode.value === 'pause' ? '写操作已暂停' : '写操作已恢复')
    await Promise.all([loadStatus(), loadOperations()])
  } catch (error) {
    pauseError.value = errorText(error)
  } finally {
    pausePassword.value = ''
    pauseSubmitting.value = false
  }
}

// ---------------- active operation polling ----------------
const activeOperation = ref<OperationItem | null>(null)
const polling = ref(false)
let pollTimer: number | undefined
let pollToken = 0

function clearPollTimer() {
  if (pollTimer !== undefined) {
    window.clearTimeout(pollTimer)
    pollTimer = undefined
  }
}

async function beginPolling(initial: OperationItem) {
  clearPollTimer()
  const token = ++pollToken
  activeOperation.value = initial
  polling.value = !['success', 'failed', 'unknown'].includes(initial.status)
  if (!polling.value) {
    await afterOperationFinished()
    return
  }
  const tick = async () => {
    if (token !== pollToken) return
    try {
      const latest = await apiRequest<OperationItem>(`/onu-operations/${initial.id}`)
      if (token !== pollToken) return
      activeOperation.value = latest
      if (['success', 'failed', 'unknown'].includes(latest.status)) {
        polling.value = false
        pollTimer = undefined
        await afterOperationFinished()
        return
      }
    } catch (error) {
      // Transient read errors while polling are surfaced but do not duplicate writes.
      actionError.value = `读取操作进度失败：${errorText(error)}`
    }
    pollTimer = window.setTimeout(tick, 1500)
  }
  pollTimer = window.setTimeout(tick, 800)
}

async function afterOperationFinished() {
  await Promise.all([loadStatus(), loadOnus(), loadOperations()])
  if (activeOperation.value?.status === 'success') {
    ElMessage.success(`${activeOperation.value.operation_label} 成功，已完成回读校验`)
  } else if (activeOperation.value?.status === 'failed') {
    ElMessage.error('写操作失败，请查看错误信息')
  } else if (activeOperation.value?.status === 'unknown') {
    ElMessage.warning('操作结果未知：系统未自动重试，请核对回读并人工确认')
  }
}

// ---------------- loading ----------------
async function loadStatus() {
  try {
    status.value = await apiRequest<WriteStatus>('/onu-writes/status')
    statusError.value = ''
    if (status.value.pending_operation_id && !polling.value) {
      try {
        const pending = await apiRequest<OperationItem>(
          `/onu-operations/${status.value.pending_operation_id}`,
        )
        if (!['success', 'failed', 'unknown'].includes(pending.status)) {
          await beginPolling(pending)
        }
      } catch {
        // Status is still usable; the operations tab shows details.
      }
    }
  } catch (error) {
    statusError.value = errorText(error)
  }
}

async function loadOnus() {
  try {
    const response = await apiRequest<OnuListResponse>('/onus?page_size=100')
    onus.value = response.items
    if (selectedOnuId.value === null || !response.items.some((item) => item.id === selectedOnuId.value)) {
      selectedOnuId.value = response.items.find((item) => item.online_state === 'online')?.id
        ?? response.items[0]?.id
        ?? null
    }
  } catch (error) {
    loadError.value = errorText(error)
  }
}

async function loadMeta() {
  try {
    const response = await apiRequest<BoardsMetaResponse>('/boards')
    boardsMeta.value = response.meta
  } catch {
    // Freshness badge is optional.
  }
}

async function loadOperations() {
  loadingOps.value = true
  try {
    const params = new URLSearchParams()
    params.set('page', String(opPage.value))
    params.set('page_size', String(opPageSize))
    if (opStatusFilter.value) params.set('status', opStatusFilter.value)
    const response = await apiRequest<OperationListResponse>(`/onu-operations?${params.toString()}`)
    operations.value = response.items
    opTotal.value = response.total
    // If the filter emptied the last page, step back to a valid page.
    if (response.items.length === 0 && response.total > 0 && opPage.value > 1) {
      opPage.value = Math.max(1, Math.ceil(response.total / opPageSize))
      await loadOperations()
    }
  } catch (error) {
    opError.value = errorText(error)
  } finally {
    loadingOps.value = false
  }
}

async function loadAll(refresh = false) {
  if (refresh) refreshing.value = true
  else loading.value = true
  loadError.value = ''
  try {
    await Promise.all([loadStatus(), loadOnus(), loadMeta()])
    await loadOperations()
    await loadStatus()
  } finally {
    loading.value = false
    refreshing.value = false
  }
}

function onTab(next: PageTab) {
  tab.value = next
  if (next === 'history') void loadOperations()
}

function openHistory() {
  onTab('history')
}

async function changeFilter() {
  opPage.value = 1
  await loadOperations()
}

function changePage(page: number) {
  opPage.value = page
  void loadOperations()
}

const opPage = ref(1)
const opPageSize = 10
const opTotal = ref(0)
const opStatusFilter = ref<FilterStatus>('')
const operations = ref<OperationItem[]>([])
const loadingOps = ref(false)
const opError = ref('')
const totalPages = computed(() => Math.max(1, Math.ceil(opTotal.value / opPageSize)))

function readbackSummary(op: OperationItem): string {
  const rb = op.readback
  if (!rb) return '—'
  if (op.operation === 'update_description' && typeof rb.description === 'string') {
    return `回读：${rb.description}`
  }
  const parts: string[] = []
  if (typeof rb.run_status === 'number') parts.push(`状态 ${rb.run_status === 1 ? '在线' : rb.run_status === 2 ? '离线' : rb.run_status}`)
  if (typeof rb.active === 'number') parts.push(`active=${rb.active}`)
  if (typeof rb.description === 'string') parts.push(`描述 ${rb.description}`)
  return parts.length ? `回读：${parts.join(' · ')}` : '—'
}

function onuLabel(row: OnuRow): string {
  return `${row.description || '未命名'} · ${row.sn} · ${row.online_state === 'online' ? '在线' : row.online_state === 'offline' ? '离线' : '未知'}`
}

onMounted(async () => {
  await loadAll()
})

onBeforeUnmount(() => {
  pollToken += 1
  clearPollTimer()
})
</script>

<template>
  <div class="page onu-admin">
    <PageHeader
      title="ONU 管理"
      subtitle="受控写操作：仅支持已真机验证的描述修改、复位、激活/去激活与重新注册；每次 SET 都需预览、确认、执行与回读校验。"
      :meta="boardsMeta"
      :refreshing="refreshing"
      @refresh="loadAll(true)"
    />

    <div v-if="loadError" class="notice notice--bad" role="alert">
      <WarningFilled aria-hidden="true" /><span>{{ loadError }}</span>
    </div>
    <div v-if="statusError" class="notice notice--bad" role="alert">
      <WarningFilled aria-hidden="true" /><span>写功能状态读取失败：{{ statusError }}</span>
    </div>

    <section v-if="status" class="status-board panel" aria-label="写功能状态">
      <div class="status-board__main">
        <div class="status-board__eyebrow"><span class="eyebrow-chip">WRITE CONTROL</span> · 阶段 3</div>
        <div class="status-board__title">
          <span class="status-dot" :class="status.writable ? 'is-ok' : 'is-paused'" aria-hidden="true"></span>
          <strong>{{ status.writable ? '写功能可用' : status.paused ? '写操作已暂停' : '写功能不可用' }}</strong>
          <StatusPill
            :tone="status.paused ? 'warn' : status.writable ? 'ok' : 'muted'"
            :label="status.paused ? '管理员暂停' : status.writable ? '默认启用' : '受限'"
          />
        </div>
        <p class="status-board__note">
          当前模式：<strong>{{ status.mode === 'snmp' ? 'SNMP（生产）' : status.mode }}</strong>。
          独立读写 community：<strong>{{ status.rw_community_configured ? '已配置（不回显）' : '未配置' }}</strong>。
          <template v-if="status.paused">新写操作将被拒绝，直到管理员输入密码恢复。</template>
          <template v-else-if="!status.writable">{{ writableReason }}。</template>
        </p>
        <p v-if="status.paused" class="status-board__pause-note" role="status">
          <WarningFilled aria-hidden="true" /> 应急停写已生效。已有的操作会继续完成，新的写操作不会发送到 OLT。
        </p>
      </div>
      <div class="status-board__side">
        <button
          v-if="isAdmin"
          class="btn"
          :class="status.paused ? 'btn--primary' : 'btn--line'"
          type="button"
          data-testid="write-switch"
          @click="openPauseDialog"
        >
          <Unlock v-if="status.paused" aria-hidden="true" /><Lock v-else aria-hidden="true" />
          {{ status.paused ? '恢复写操作' : '暂停写操作' }}
        </button>
        <span v-if="!isAdmin" class="muted-note">暂停/恢复仅管理员可操作</span>
        <span v-if="status.pending" class="pending-note"><Refresh class="spin" aria-hidden="true" /> 有操作正在执行</span>
      </div>
    </section>

    <div v-if="status?.paused" class="notice notice--warn" role="status">
      <Lock aria-hidden="true" /><span>写操作已由管理员暂停；恢复前不会向 OLT 发送任何 SET。</span>
    </div>
    <div v-if="status && !status.rw_community_configured" class="notice notice--warn" role="status">
      <InfoFilled aria-hidden="true" /><span>未配置独立读写 community，写功能保持不可用；请先由部署侧通过 CLI 写入加密凭据。</span>
    </div>

    <div class="tabs" role="tablist" aria-label="ONU 管理导航">
      <button
        class="tab"
        :class="{ 'is-active': tab === 'console' }"
        role="tab"
        :aria-selected="tab === 'console'"
        type="button"
        @click="onTab('console')"
      >
        <Operation aria-hidden="true" /> 操作台
      </button>
      <button
        class="tab"
        :class="{ 'is-active': tab === 'history' }"
        role="tab"
        :aria-selected="tab === 'history'"
        type="button"
        @click="onTab('history')"
      >
        <Clock aria-hidden="true" /> 操作记录
        <span v-if="opTotal" class="tab__count">{{ opTotal }}</span>
      </button>
    </div>

    <!-- ================= console ================= -->
    <template v-if="tab === 'console'">
      <section v-if="activeOperation" class="result-card panel" :class="`result-card--${activeOperation.status}`" aria-live="polite">
        <div class="result-card__head">
          <div>
            <span class="eyebrow-chip">LAST OPERATION</span>
            <h2>
              {{ activeOperation.operation_label }} · {{ activeOperation.onu_description || '未命名' }}
              <StatusPill :tone="STATUS_TONES[activeOperation.status]" :label="activeOperation.status_label" />
            </h2>
          </div>
          <span class="muted-note">操作 #{{ activeOperation.id }} · {{ activeOperation.requested_by }}</span>
        </div>
        <div v-if="polling" class="result-card__polling">
          <Refresh class="spin" aria-hidden="true" />
          <span>正在等待回读结果… 页面将每 1.5 秒自动更新；结果未知时不会自动重试。</span>
        </div>
        <p v-if="activeOperation.error" class="result-card__error" role="alert">{{ activeOperation.error }}</p>
        <dl class="result-grid">
          <div><dt>目标 SN</dt><dd class="mono">{{ activeOperation.onu_sn }}</dd></div>
          <div><dt>请求时间</dt><dd>{{ formatDateTime(activeOperation.requested_at) }}</dd></div>
          <div><dt>完成时间</dt><dd>{{ activeOperation.finished_at ? formatDateTime(activeOperation.finished_at) : '—' }}</dd></div>
          <div><dt>耗时</dt><dd>{{ activeOperation.duration_ms !== null ? `${(activeOperation.duration_ms / 1000).toFixed(1)} 秒` : '—' }}</dd></div>
          <div v-if="activeOperation.operation === 'update_description' && activeOperation.params.description">
            <dt>新描述</dt><dd>{{ activeOperation.params.description }}</dd>
          </div>
          <div class="result-grid__wide"><dt>回读摘要</dt><dd>{{ readbackSummary(activeOperation) }}</dd></div>
        </dl>
        <div v-if="activeOperation.operation === 'update_description' && activeOperation.status === 'success'" class="notice notice--warn">
          <WarningFilled aria-hidden="true" /><span>描述已修改并回读成功，但仅作用于运行配置，未持久化；OLT 重启后可能回退，需在 OLT 维护窗口人工 save。</span>
        </div>
      </section>

      <section class="target-panel panel" aria-labelledby="target-title">
        <div class="section-head">
          <div>
            <span class="eyebrow-chip">TARGET</span>
            <h2 id="target-title">选择目标 ONU</h2>
          </div>
          <span class="section-hint">仅支持单台、单次、串行执行</span>
        </div>
        <div class="target-row">
          <label class="field field--grow" for="onu-select">
            <span>目标 ONU</span>
            <select id="onu-select" v-model.number="selectedOnuId" class="select" aria-label="选择目标 ONU">
              <option v-for="row in onus" :key="row.id" :value="row.id">{{ onuLabel(row) }}</option>
            </select>
          </label>
          <div v-if="selectedOnu" class="target-summary">
            <div class="target-summary__chip">
              <StatusPill :tone="selectedOnu.online_state === 'online' ? 'ok' : selectedOnu.online_state === 'offline' ? 'bad' : 'warn'" :label="selectedOnu.online_state === 'online' ? '在线' : selectedOnu.online_state === 'offline' ? '离线' : '未知'" />
              <span>{{ selectedOnu.model || '型号未知' }}</span>
            </div>
            <span>位置 <strong>{{ selectedOnu.board_slot }}/{{ selectedOnu.port_no }}/{{ selectedOnu.onu_id }}</strong></span>
            <span>SN <strong class="mono">{{ selectedOnu.sn }}</strong></span>
            <span>数据库 ID <strong>{{ selectedOnu.id }}</strong></span>
          </div>
          <p v-if="!selectedOnu" class="muted-note">暂无可选 ONU，等待轮询后再试。</p>
        </div>
      </section>

      <section class="ops-grid" aria-label="可选写操作">
        <button
          v-for="key in OPERATION_ORDER"
          :key="key"
          class="op-card"
          :class="[`op-card--${OPERATION_META[key].tone}`, { 'is-disabled': !status?.writable || !selectedOnu }]"
          type="button"
          :disabled="!status?.writable || !selectedOnu || submitting"
          data-testid="operation-card"
          @click="openOperation(key)"
        >
          <span class="op-card__icon"><component :is="OPERATION_META[key].icon" aria-hidden="true" /></span>
          <span class="op-card__copy">
            <span class="op-card__head">
              <strong>{{ OPERATION_META[key].label }}</strong>
              <span class="op-card__badge">{{ OPERATION_META[key].short }}</span>
            </span>
            <span class="op-card__desc">{{ OPERATION_META[key].description }}</span>
          </span>
          <span class="op-card__arrow" aria-hidden="true">→</span>
        </button>
      </section>

      <section v-if="status" class="scope-panel panel">
        <div class="scope-panel__copy">
          <span class="eyebrow-chip">SCOPE &amp; SAFETY</span>
          <h2>边界与提示</h2>
          <ul>
            <li><strong>不纳入：</strong>重新发现、删除/解绑、模板绑定、新建授权、CLI save 通道；仅使用 SNMP SET。</li>
            <li><strong>描述不持久化：</strong>{{ status.description_persistence_note }}</li>
            <li><strong>高危操作：</strong>reset、激活/去激活、重新注册必须再输入当前账号密码，并输入目标 SN 或 ID 确认。</li>
            <li><strong>回读：</strong>复位/重新注册/激活等待上线（上限 120 秒），去激活等待离线（上限 30 秒）；超时标记“结果未知”且不自动重试。</li>
            <li><strong>一次性：</strong>同一设备同一时刻只允许一个写操作；前端每次确认带幂等键，重试不会重复发送 SET。</li>
          </ul>
        </div>
        <div class="scope-panel__side">
          <div class="scope-stat"><span>写功能</span><strong>{{ status.writable ? '可用' : '不可用' }}</strong></div>
          <div class="scope-stat"><span>已支持操作</span><strong>{{ status.supported_operations.length }} 项</strong></div>
          <div class="scope-stat"><span>操作记录</span><strong>{{ opTotal }} 条</strong></div>
          <button class="btn btn--line" type="button" @click="openHistory"><Clock aria-hidden="true" /> 查看操作记录</button>
        </div>
      </section>
    </template>

    <!-- ================= history ================= -->
    <template v-else>
      <section class="history-panel panel" aria-labelledby="history-title">
        <div class="section-head">
          <div>
            <span class="eyebrow-chip">WRITE LEDGER</span>
            <h2 id="history-title">操作记录</h2>
            <p class="section-sub">每条记录包含目标、参数、执行状态、回读结果、操作人与来源 IP；密码与 community 永不记录。</p>
          </div>
          <div class="history-tools">
            <label class="field field--inline">
              <span>状态</span>
              <select v-model="opStatusFilter" class="select select--compact" aria-label="按状态筛选操作记录" @change="changeFilter">
                <option value="">全部状态</option>
                <option v-for="key in (['pending', 'running', 'success', 'failed', 'unknown'] as OpStatus[])" :key="key" :value="key">{{ STATUS_LABELS[key] }}</option>
              </select>
            </label>
            <button class="btn btn--line" type="button" :disabled="loadingOps" @click="loadOperations">
              <Refresh :class="{ spin: loadingOps }" aria-hidden="true" /> 刷新
            </button>
          </div>
        </div>
        <div v-if="opError" class="notice notice--bad" role="alert"><WarningFilled aria-hidden="true" /><span>{{ opError }}</span></div>
        <div v-if="loadingOps && !operations.length" class="empty-state"><Refresh class="spin" aria-hidden="true" /> 正在读取操作记录…</div>
        <div v-else-if="!operations.length" class="empty-state">
          <Operation aria-hidden="true" />
          <strong>{{ opStatusFilter ? '当前筛选没有操作记录' : '还没有写操作记录' }}</strong>
          <p>在“操作台”选择目标并完成一次写操作后，记录会出现在这里；操作前请确认维护窗口。</p>
          <button class="btn btn--primary" type="button" @click="onTab('console')">前往操作台</button>
        </div>
        <template v-else>
          <div class="table-wrap">
            <table class="op-table">
              <thead>
                <tr>
                  <th>时间</th><th>操作</th><th>目标</th><th>操作人</th><th>状态</th><th>耗时</th><th>回读 / 错误</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in operations" :key="row.id">
                  <td>
                    <div class="cell-main">{{ formatDateTime(row.requested_at) }}</div>
                    <div class="cell-sub">#{{ row.id }} · {{ row.source_ip || '—' }}</div>
                  </td>
                  <td>
                    <div class="cell-main">{{ row.operation_label }}</div>
                    <div class="cell-sub">{{ OPERATION_META[row.operation]?.short || row.operation }}</div>
                  </td>
                  <td>
                    <div class="cell-main">{{ row.onu_description || '未命名' }}</div>
                    <div class="cell-sub mono">{{ row.onu_sn }}</div>
                    <div v-if="row.operation === 'update_description' && row.params.description" class="cell-sub">新描述：{{ row.params.description }}</div>
                  </td>
                  <td>{{ row.requested_by }}</td>
                  <td><StatusPill :tone="STATUS_TONES[row.status]" :label="row.status_label" /></td>
                  <td>{{ row.duration_ms !== null ? `${(row.duration_ms / 1000).toFixed(1)}s` : '—' }}</td>
                  <td>
                    <div class="cell-main">{{ readbackSummary(row) }}</div>
                    <div v-if="row.error" class="cell-error" role="alert">{{ row.error }}</div>
                    <div v-if="row.operation === 'update_description' && row.status === 'success'" class="cell-sub">仅运行态 · 未持久化</div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="pagination">
            <span>共 {{ opTotal }} 条 · 第 {{ opPage }} / {{ totalPages }} 页</span>
            <div class="pagination__btns">
              <button class="btn btn--line btn--small" type="button" :disabled="opPage <= 1 || loadingOps" @click="changePage(opPage - 1)">上一页</button>
              <button class="btn btn--line btn--small" type="button" :disabled="opPage >= totalPages || loadingOps" @click="changePage(opPage + 1)">下一页</button>
            </div>
          </div>
        </template>
      </section>
    </template>

    <!-- ================= operation dialog ================= -->
    <el-dialog
      v-model="dialogOpen"
      :title="dialogMeta ? `确认操作 · ${dialogMeta.label}` : '确认操作'"
      width="min(720px, calc(100vw - 24px))"
      append-to-body
      :close-on-click-modal="false"
      :close-on-press-escape="!submitting"
      :show-close="!submitting"
      @closed="onDialogClosed"
    >
      <div v-if="dialogMeta && selectedOnu" class="op-dialog">
        <div class="op-dialog__target">
          <div class="target-summary__chip">
            <StatusPill :tone="selectedOnu.online_state === 'online' ? 'ok' : selectedOnu.online_state === 'offline' ? 'bad' : 'warn'" :label="selectedOnu.online_state === 'online' ? '在线' : selectedOnu.online_state === 'offline' ? '离线' : '未知'" />
            <strong>{{ selectedOnu.description || '未命名' }}</strong>
          </div>
          <span>SN <strong class="mono">{{ selectedOnu.sn }}</strong> · 数据库 ID <strong>{{ selectedOnu.id }}</strong> · 位置 {{ selectedOnu.board_slot }}/{{ selectedOnu.port_no }}/{{ selectedOnu.onu_id }}</span>
        </div>

        <div class="op-dialog__lead"><component :is="dialogMeta.icon" aria-hidden="true" /><span>{{ dialogMeta.description }}</span></div>

        <label v-if="dialogOperation === 'update_description'" class="field">
          <span>新的 ONU 描述（最多 128 字节 UTF-8）</span>
          <input
            v-model="form.description"
            class="input"
            type="text"
            maxlength="128"
            placeholder="请输入新的描述"
            aria-label="新的 ONU 描述"
            :disabled="submitting"
            @input="onDescriptionInput"
          />
          <span class="field-hint">当前描述：{{ selectedOnu.description || '—' }}。仅修改运行配置，未持久化。</span>
        </label>

        <div v-if="dialogOperation === 'update_description'" class="notice notice--warn">
          <WarningFilled aria-hidden="true" /><span>描述修改不会写入 OLT 启动配置；OLT 重启后可能回退。需要在 OLT 维护窗口人工 save。</span>
        </div>

        <div v-if="dialogOperation === 'update_description' && !preview && !previewLoading" class="preview-prompt">
          <button class="btn btn--line" type="button" :disabled="!form.description.trim()" data-testid="preview-button" @click="loadPreview">
            <InfoFilled aria-hidden="true" /> {{ previewButtonLabel }}
          </button>
          <span class="muted-note">先检查预览与影响，再执行。</span>
        </div>

        <div v-if="previewLoading" class="preview-box preview-box--loading"><Refresh class="spin" aria-hidden="true" /> 正在检查目标、约束与影响…</div>
        <div v-else-if="previewError" class="notice notice--bad" role="alert"><WarningFilled aria-hidden="true" /><span>{{ previewError }}</span></div>
        <div v-else-if="preview" class="preview-box" :class="{ 'preview-box--blocked': !preview.allowed }">
          <div class="preview-box__head">
            <strong>影响预览</strong>
            <StatusPill :tone="preview.allowed ? 'ok' : 'bad'" :label="preview.allowed ? '允许执行' : '当前不可执行'" />
            <span v-if="previewStale" class="stale-hint">描述已变化，请重新检查预览</span>
          </div>
          <p v-if="preview.blocked_reason" class="preview-blocked" role="alert">{{ preview.blocked_reason }}</p>
          <ul class="warning-list">
            <li v-for="item in preview.warnings" :key="item"><WarningFilled aria-hidden="true" /><span>{{ item }}</span></li>
          </ul>
          <div v-if="preview.operation === 'update_description'" class="preview-change">
            <span>当前：{{ preview.current_description || '—' }}</span>
            <ArrowRight aria-hidden="true" />
            <span>修改为：{{ preview.proposed_description || '—' }}</span>
          </div>
          <div class="preview-req">
            <span><InfoFilled aria-hidden="true" /> 确认提交：{{ preview.allowed ? '需要' : '先解决阻塞项' }}</span>
            <span><Lock aria-hidden="true" /> 当前密码：{{ preview.requirements.password ? '高危操作需重新输入' : '无需' }}</span>
            <span><Operation aria-hidden="true" /> SN/ID：{{ preview.requirements.confirm_text ? '需输入匹配' : '无需输入' }}</span>
          </div>
        </div>

        <div v-if="dialogOperation === 'update_description' && preview && preview.allowed" class="preview-prompt">
          <button class="btn btn--line btn--small" type="button" :disabled="previewLoading || submitting" @click="loadPreview">
            <Refresh aria-hidden="true" /> 重新检查预览
          </button>
        </div>

        <div v-if="dialogOperation && dialogOperation !== 'update_description'" class="danger-form">
          <label class="field">
            <span>{{ preview?.requirements.confirm_hint || '请输入目标确认文本' }}</span>
            <input
              v-model="form.confirmText"
              class="input"
              type="text"
              autocomplete="off"
              :placeholder="preview?.requirements.confirm_values_hint ? `输入 SN 或 ID（${preview.requirements.confirm_values_hint}）` : '输入 ONU 的 SN 或 ID'"
              aria-label="输入目标 SN 或 ONU ID"
              :disabled="submitting"
            />
            <span class="field-hint">服务端会校验；只接受该 ONU 的 SN 或数据库 ID。</span>
          </label>
          <label class="field">
            <span>当前账号密码（高危操作再次验证）</span>
            <input
              v-model="form.password"
              class="input"
              type="password"
              autocomplete="current-password"
              placeholder="请输入当前登录账号的密码"
              aria-label="当前账号密码"
              :disabled="submitting"
            />
            <span class="field-hint">仅用于本次服务端校验，不保存、不写审计参数、不回显。</span>
          </label>
        </div>

        <div v-if="dialogError" class="notice notice--bad" role="alert"><WarningFilled aria-hidden="true" /><span>{{ dialogError }}</span></div>
      </div>
      <template #footer>
        <div class="dialog-footer">
          <span class="dialog-footer__hint">提交后由服务端校验角色、开关、密码、确认文本与幂等键；不通过不会发送 SET。</span>
          <button class="btn btn--line" type="button" :disabled="submitting" @click="dialogOpen = false">取消</button>
          <button
            class="btn btn--primary"
            type="button"
            :disabled="!canSubmit"
            :aria-busy="submitting"
            data-testid="submit-operation"
            @click="submitOperation"
          >
            <Refresh v-if="submitting" class="spin" aria-hidden="true" />
            <component :is="dialogMeta?.icon || Operation" v-else aria-hidden="true" />
            {{ submitting ? '正在提交…' : dialogOperation === 'update_description' ? '确认修改描述' : `确认执行${dialogMeta?.label || ''}` }}
          </button>
        </div>
      </template>
    </el-dialog>

    <!-- ================= pause dialog ================= -->
    <el-dialog
      v-model="pauseDialogOpen"
      :title="pauseDialogMode === 'pause' ? '暂停写操作' : '恢复写操作'"
      width="min(480px, calc(100vw - 24px))"
      append-to-body
      :close-on-click-modal="false"
      :close-on-press-escape="!pauseSubmitting"
    >
      <div class="pause-dialog">
        <div class="pause-dialog__icon"><Lock v-if="pauseDialogMode === 'pause'" aria-hidden="true" /><Unlock v-else aria-hidden="true" /></div>
        <p v-if="pauseDialogMode === 'pause'">
          暂停后，所有新的写操作都会在发送 SET 前被拒绝；进行中的操作会继续完成。需要恢复写操作时，管理员再次输入当前密码。
        </p>
        <p v-else>恢复后，operator 与 admin 可再次按角色执行已验证的四项写操作。</p>
        <label class="field">
          <span>当前管理员密码</span>
          <input
            v-model="pausePassword"
            class="input"
            type="password"
            autocomplete="current-password"
            placeholder="请输入当前登录账号的密码"
            aria-label="管理员当前密码"
            :disabled="pauseSubmitting"
            @keyup.enter="submitPause"
          />
        </label>
        <div v-if="pauseError" class="notice notice--bad" role="alert"><WarningFilled aria-hidden="true" /><span>{{ pauseError }}</span></div>
      </div>
      <template #footer>
        <div class="dialog-footer">
          <span class="dialog-footer__hint">仅 admin 可用；操作会写入审计。</span>
          <button class="btn btn--line" type="button" :disabled="pauseSubmitting" @click="pauseDialogOpen = false">取消</button>
          <button class="btn btn--primary" type="button" :disabled="!pausePassword || pauseSubmitting" :aria-busy="pauseSubmitting" @click="submitPause">
            {{ pauseSubmitting ? '正在提交…' : pauseDialogMode === 'pause' ? '确认暂停写操作' : '确认恢复写操作' }}
          </button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.onu-admin { display: flex; flex-direction: column; gap: 16px; min-width: 0; }
.panel { position: relative; background: var(--surface, #fff); border: 1px solid var(--line, #d9e2dc); border-radius: 6px; padding: 20px 22px; min-width: 0; }
.eyebrow-chip { display: inline-block; padding: 2px 7px; border-radius: 2px; background: #e6efea; color: #2f5f51; font-family: var(--font-mono, monospace); font-size: 10px; letter-spacing: .1em; font-weight: 700; }
.mono { font-family: var(--font-mono, monospace); }
.muted-note { color: var(--muted, #70817b); font-size: 12px; }
.section-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; margin-bottom: 14px; }
.section-head h2 { margin: 3px 0 0; font-family: var(--font-display, inherit); font-size: 21px; }
.section-hint, .section-sub { margin: 5px 0 0; color: var(--muted, #70817b); font-size: 12px; line-height: 1.6; }
.notice { display: flex; align-items: flex-start; gap: 8px; border: 1px solid var(--line, #d9e2dc); border-radius: 4px; padding: 10px 12px; font-size: 12px; line-height: 1.65; }
.notice svg { width: 15px; height: 15px; flex: 0 0 auto; margin-top: 2px; }
.notice--bad { border-color: #e9c2b8; background: #fdf3ef; color: #8e3c26; }
.notice--warn { border-color: #ead6a4; background: #fdf8e9; color: #795c16; }

.status-board { display: flex; justify-content: space-between; gap: 24px; align-items: flex-start; background: linear-gradient(120deg, #f6faf8, #ffffff 60%); }
.status-board__eyebrow { font-family: var(--font-mono, monospace); font-size: 10px; letter-spacing: .09em; color: var(--muted, #70817b); }
.status-board__title { display: flex; align-items: center; gap: 8px; margin-top: 8px; flex-wrap: wrap; }
.status-board__title strong { font-family: var(--font-display, inherit); font-size: 21px; }
.status-dot { width: 9px; height: 9px; border-radius: 50%; background: #c68349; box-shadow: 0 0 0 4px rgba(198, 131, 73, .12); }
.status-dot.is-ok { background: #2f9276; box-shadow: 0 0 0 4px rgba(47, 146, 118, .12); }
.status-dot.is-paused { background: #c68349; }
.status-board__note { margin: 10px 0 0; color: var(--muted, #566b65); font-size: 12px; line-height: 1.7; max-width: 72ch; }
.status-board__pause-note { display: flex; align-items: center; gap: 6px; margin: 10px 0 0; color: #795c16; font-size: 12px; }
.status-board__pause-note svg { width: 14px; height: 14px; }
.status-board__side { display: flex; flex-direction: column; align-items: flex-end; gap: 8px; flex: 0 0 auto; }
.pending-note { display: inline-flex; align-items: center; gap: 5px; color: #4e6e84; font-size: 12px; }
.pending-note svg { width: 13px; height: 13px; }
.tabs { display: flex; gap: 8px; border-bottom: 1px solid var(--line, #d9e2dc); margin-top: 2px; overflow-x: auto; }
.tab { display: inline-flex; align-items: center; gap: 6px; padding: 9px 15px; background: transparent; border: 0; border-bottom: 2px solid transparent; color: var(--muted, #566b65); font: inherit; font-size: 13px; cursor: pointer; white-space: nowrap; }
.tab svg { width: 14px; height: 14px; }
.tab.is-active { color: var(--ink, #173b36); border-bottom-color: #2b8b70; font-weight: 700; }
.tab__count { padding: 0 6px; border-radius: 9px; background: #e6efea; color: #2f5f51; font-size: 11px; font-weight: 700; }

.target-row { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 16px; }
.field { display: flex; flex-direction: column; gap: 5px; min-width: 0; font-size: 12px; color: var(--muted, #566b65); }
.field--grow { flex: 1 1 360px; min-width: 220px; }
.field--inline { flex-direction: row; align-items: center; gap: 7px; }
.field > span:first-child { font-weight: 600; color: var(--text, #23433c); }
.field-hint { color: var(--muted, #70817b); font-size: 11px; line-height: 1.6; }
.input, .select { width: 100%; box-sizing: border-box; padding: 9px 11px; border: 1px solid var(--line, #cfdbd5); border-radius: 4px; background: #fff; color: var(--text, #173b36); font: inherit; font-size: 13px; }
.input:focus, .select:focus { outline: 2px solid rgba(43, 139, 112, .25); border-color: #2b8b70; }
.input:disabled { background: #f3f6f4; color: #8b9c96; }
.select--compact { width: auto; min-width: 110px; padding: 6px 8px; font-size: 12px; }
.target-summary { display: flex; flex-wrap: wrap; gap: 8px 14px; align-items: center; font-size: 12px; color: var(--muted, #566b65); padding-bottom: 3px; }
.target-summary strong { color: var(--text, #23433c); font-weight: 600; }
.target-summary__chip { display: inline-flex; align-items: center; gap: 6px; }

.ops-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.op-card { display: flex; align-items: stretch; gap: 12px; text-align: left; min-width: 0; padding: 14px 15px; background: #fff; border: 1px solid var(--line, #d9e2dc); border-left: 3px solid #b9cac2; border-radius: 5px; color: inherit; font: inherit; cursor: pointer; transition: border-color .15s, box-shadow .15s, transform .15s; }
.op-card:hover:not(:disabled) { border-color: #86b3a4; box-shadow: 0 3px 12px rgba(24, 65, 55, .08); transform: translateY(-1px); }
.op-card:disabled, .op-card.is-disabled { opacity: .52; cursor: not-allowed; box-shadow: none; transform: none; }
.op-card--warn { border-left-color: #c58a35; }
.op-card--bad { border-left-color: #b65b43; }
.op-card--ok { border-left-color: #2c8f73; }
.op-card--info { border-left-color: #4b84a3; }
.op-card__icon { display: grid; place-items: center; flex: 0 0 32px; width: 32px; height: 32px; border-radius: 50%; background: #eef4f1; color: #2e6557; }
.op-card__icon svg { width: 16px; height: 16px; }
.op-card__copy { display: flex; flex-direction: column; gap: 5px; min-width: 0; flex: 1; }
.op-card__head { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; }
.op-card__head strong { font-family: var(--font-display, inherit); font-size: 16px; color: var(--text, #173b36); }
.op-card__badge { padding: 2px 6px; border-radius: 2px; background: #f1f5f2; color: #5a6e67; font-size: 10px; }
.op-card__desc { color: var(--muted, #60736d); font-size: 12px; line-height: 1.65; }
.op-card__arrow { align-self: center; color: #9db0a9; font-size: 18px; flex: 0 0 auto; }

.scope-panel { display: flex; gap: 28px; align-items: flex-start; }
.scope-panel__copy { flex: 1; min-width: 0; }
.scope-panel h2 { margin: 4px 0 8px; font-family: var(--font-display, inherit); font-size: 20px; }
.scope-panel ul { margin: 0; padding-left: 18px; color: var(--muted, #566b65); font-size: 12px; line-height: 1.9; }
.scope-panel li strong { color: var(--text, #2a463e); }
.scope-panel__side { flex: 0 0 190px; display: flex; flex-direction: column; gap: 8px; }
.scope-stat { display: flex; justify-content: space-between; align-items: baseline; border-bottom: 1px dashed var(--line, #dce5e0); padding-bottom: 6px; font-size: 12px; color: var(--muted, #60736d); }
.scope-stat strong { color: var(--text, #173b36); font-size: 14px; }

.result-card { border-left: 3px solid #4b84a3; }
.result-card--success { border-left-color: #2c8f73; }
.result-card--failed { border-left-color: #b65b43; }
.result-card--unknown { border-left-color: #c58a35; }
.result-card__head { display: flex; justify-content: space-between; gap: 14px; flex-wrap: wrap; }
.result-card__head h2 { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 4px 0 0; font-family: var(--font-display, inherit); font-size: 20px; }
.result-card__polling { display: flex; align-items: center; gap: 7px; margin-top: 12px; padding: 9px 11px; background: #f0f6fa; border: 1px solid #d4e3ec; border-radius: 4px; color: #4b6c80; font-size: 12px; }
.result-card__polling svg { width: 14px; height: 14px; flex: 0 0 auto; }
.result-card__error { margin: 12px 0 0; padding: 9px 11px; background: #fdf3ef; border: 1px solid #e9c2b8; border-radius: 4px; color: #8e3c26; font-size: 12px; line-height: 1.65; overflow-wrap: anywhere; }
.result-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px 18px; margin: 13px 0 0; }
.result-grid div { min-width: 0; }
.result-grid__wide { grid-column: 1 / -1; }
.result-grid dt { color: var(--muted, #70817b); font-size: 11px; }
.result-grid dd { margin: 3px 0 0; color: var(--text, #23433c); font-size: 12px; overflow-wrap: anywhere; }
.result-card .notice { margin-top: 12px; }

.history-tools { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
.table-wrap { overflow-x: auto; max-width: 100%; margin-top: 12px; border: 1px solid var(--line, #d9e2dc); border-radius: 4px; }
.op-table { width: 100%; min-width: 960px; border-collapse: collapse; font-size: 12px; text-align: left; }
.op-table th { padding: 10px 11px; background: #f5f9f7; color: var(--muted, #566b65); font-size: 11px; font-weight: 600; white-space: nowrap; border-bottom: 1px solid var(--line, #d9e2dc); }
.op-table td { padding: 11px; vertical-align: top; border-bottom: 1px solid #edf2ef; color: var(--text, #23433c); line-height: 1.55; overflow-wrap: anywhere; }
.op-table tr:last-child td { border-bottom: 0; }
.cell-main { color: var(--text, #23433c); font-weight: 500; }
.cell-sub { margin-top: 3px; color: var(--muted, #70817b); font-size: 11px; }
.cell-error { margin-top: 5px; padding: 6px 8px; border-radius: 3px; background: #fdf3ef; color: #8e3c26; font-size: 11px; line-height: 1.6; }
.pagination { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px; margin-top: 12px; color: var(--muted, #60736d); font-size: 12px; }
.pagination__btns { display: flex; gap: 7px; }
.empty-state { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; padding: 36px 18px; margin-top: 12px; border: 1px dashed var(--line, #d9e2dc); border-radius: 4px; text-align: center; color: var(--muted, #60736d); font-size: 12px; }
.empty-state > svg { width: 26px; height: 26px; color: #8aa69d; }
.empty-state strong { color: var(--text, #173b36); font-family: var(--font-display, inherit); font-size: 16px; }
.empty-state p { margin: 0 0 5px; max-width: 48ch; line-height: 1.65; }

.op-dialog { display: flex; flex-direction: column; gap: 12px; font-size: 12px; }
.op-dialog__target { display: flex; flex-wrap: wrap; gap: 7px 14px; align-items: center; padding: 10px 12px; background: #f5f9f7; border: 1px solid var(--line, #d9e2dc); border-radius: 4px; color: var(--muted, #566b65); }
.op-dialog__lead { display: flex; gap: 7px; align-items: flex-start; color: var(--text, #23433c); line-height: 1.65; }
.op-dialog__lead svg { width: 15px; height: 15px; flex: 0 0 auto; margin-top: 2px; color: #2b8b70; }
.preview-prompt { display: flex; align-items: center; flex-wrap: wrap; gap: 9px; }
.preview-box { border: 1px solid var(--line, #cfdbd5); border-radius: 4px; padding: 12px 14px; background: #fbfdfc; display: flex; flex-direction: column; gap: 9px; }
.preview-box--blocked { border-color: #e9c2b8; background: #fff9f6; }
.preview-box--loading { flex-direction: row; align-items: center; gap: 7px; color: var(--muted, #60736d); }
.preview-box__head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.preview-box__head strong { font-family: var(--font-display, inherit); font-size: 15px; }
.stale-hint { color: #9a641c; font-size: 11px; }
.preview-blocked { margin: 0; color: #8e3c26; line-height: 1.65; }
.warning-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.warning-list li { display: flex; gap: 6px; align-items: flex-start; color: #70571d; line-height: 1.65; }
.warning-list svg { width: 13px; height: 13px; flex: 0 0 auto; margin-top: 2px; color: #b27a23; }
.preview-change { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; padding: 8px 10px; background: #eef4f1; border-radius: 3px; overflow-wrap: anywhere; }
.preview-change svg { width: 14px; height: 14px; color: #5b7c71; }
.preview-req { display: flex; flex-wrap: wrap; gap: 6px 16px; color: var(--muted, #60736d); font-size: 11px; }
.preview-req span { display: inline-flex; align-items: center; gap: 4px; }
.preview-req svg { width: 12px; height: 12px; }
.danger-form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; padding: 12px; border: 1px solid #edd6c9; border-radius: 4px; background: #fffaf6; }
.dialog-footer { display: flex; align-items: center; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
.dialog-footer__hint { margin-right: auto; color: var(--muted, #70817b); font-size: 11px; line-height: 1.6; text-align: left; }
.pause-dialog { display: flex; flex-direction: column; gap: 12px; font-size: 12px; color: var(--muted, #566b65); line-height: 1.7; }
.pause-dialog p { margin: 0; }
.pause-dialog__icon { display: inline-grid; place-items: center; width: 32px; height: 32px; border-radius: 50%; background: #f6efe2; color: #9a641c; }
.pause-dialog__icon svg { width: 15px; height: 15px; }

.btn { display: inline-flex; align-items: center; justify-content: center; gap: 6px; min-height: 34px; padding: 7px 14px; border: 1px solid var(--line, #cfdbd5); border-radius: 4px; background: #fff; color: var(--text, #23433c); font: inherit; font-size: 12px; font-weight: 600; cursor: pointer; white-space: nowrap; }
.btn svg { width: 14px; height: 14px; }
.btn--primary { color: #fff; border-color: #b16d23; background: #c37b28; }
.btn--primary:hover:not(:disabled) { background: #a8691f; }
.btn--line:hover:not(:disabled) { border-color: #86b3a4; background: #f6faf8; }
.btn:disabled { opacity: .5; cursor: not-allowed; }
.btn--small { min-height: 30px; padding: 5px 10px; font-size: 11px; }
.spin { animation: spin 1.2s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

@media (max-width: 980px) {
  .scope-panel { flex-direction: column; gap: 14px; }
  .scope-panel__side { flex: 1 1 auto; width: 100%; flex-direction: row; flex-wrap: wrap; align-items: center; }
  .scope-stat { flex: 1 1 120px; }
  .result-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 700px) {
  .panel { padding: 15px 14px; }
  .status-board { flex-direction: column; gap: 12px; }
  .status-board__side { align-items: flex-start; flex-direction: row; flex-wrap: wrap; }
  .ops-grid { grid-template-columns: 1fr; }
  .section-head { flex-direction: column; gap: 10px; }
  .danger-form { grid-template-columns: 1fr; }
  .result-grid { grid-template-columns: 1fr; }
  .dialog-footer { justify-content: stretch; }
  .dialog-footer__hint { flex: 1 1 100%; }
  .dialog-footer .btn { flex: 1 1 auto; }
  .op-table { min-width: 860px; }
  .op-card__badge { white-space: normal; }
}
</style>
