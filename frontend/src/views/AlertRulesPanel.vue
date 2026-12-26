<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Delete, EditPen, Lock, Operation, Plus, Setting, WarningFilled } from '@element-plus/icons-vue'

import StatusPill from '@/components/StatusPill.vue'
import { ApiError, apiRequest, errorText } from '@/api/http'
import { formatDateTime } from '@/lib/format'
import { roleLabel, type Tone } from '@/lib/status'
import { useAuthStore } from '@/stores/auth'

interface RuleValue {
  key: string
  label: string
  value: number | string
  value_type: string
  unit: string
  min: number | null
  max: number | null
  step: number
  description: string
}

interface SeverityOption {
  value: string
  label: string
}

interface AlertRule {
  rule_type: string
  name: string
  description: string
  enabled: boolean
  severity: string
  severity_label: string
  values: RuleValue[]
  severity_options: SeverityOption[]
  updated_at: string | null
  updated_by: string | null
}

interface OpticalOverride {
  model: string
  params: Record<string, number | string>
  updated_at: string | null
  updated_by: string | null
}

interface ValueDialogState {
  open: boolean
  rule: AlertRule | null
  param: RuleValue | null
  draft: string
  error: string
  saving: boolean
}

interface SeverityDialogState {
  open: boolean
  rule: AlertRule | null
  draft: string
  error: string
  saving: boolean
}

interface OverrideDialogState {
  open: boolean
  mode: 'create' | 'edit'
  model: string
  values: Record<string, string>
  error: string
  saving: boolean
}

interface OverrideEntry {
  key: string
  label: string
  value: string
}

const props = defineProps<{ isAdmin: boolean }>()

const emit = defineEmits<{
  'busy-change': [busy: boolean]
}>()

const router = useRouter()
const auth = useAuthStore()

const rules = ref<AlertRule[]>([])
const overrides = ref<OpticalOverride[]>([])
const loading = ref(true)
const refreshing = ref(false)
const initialized = ref(false)
const error = ref('')
const overridesError = ref('')
const actionError = ref('')
const toggleBusy = ref<string | null>(null)

let loadToken = 0
let overridesLoadToken = 0

const valueDialog = reactive<ValueDialogState>({
  open: false,
  rule: null,
  param: null,
  draft: '',
  error: '',
  saving: false,
})

const severityDialog = reactive<SeverityDialogState>({
  open: false,
  rule: null,
  draft: '',
  error: '',
  saving: false,
})

const overrideDialog = reactive<OverrideDialogState>({
  open: false,
  mode: 'create',
  model: '',
  values: {},
  error: '',
  saving: false,
})

const deleteTarget = ref<OpticalOverride | null>(null)
const deleteOpen = ref(false)
const deleteSaving = ref(false)
const deleteError = ref('')

const busy = computed(() => loading.value || refreshing.value)
const opticalRule = computed(() => rules.value.find((rule) => rule.rule_type === 'optical') ?? null)
const opticalFields = computed<RuleValue[]>(() => opticalRule.value?.values ?? [])
const dialogsOpen = computed(
  () => valueDialog.open || severityDialog.open || overrideDialog.open || deleteOpen.value,
)

watch(
  busy,
  (value) => emit('busy-change', value),
  { immediate: true },
)

function ruleNumber(index: number): string {
  return String(index + 1).padStart(2, '0')
}

function severityTone(severity: string): Tone {
  if (severity === 'critical') return 'bad'
  if (severity === 'warning') return 'warn'
  if (severity === 'info') return 'info'
  return 'muted'
}

function severityDescription(value: string): string {
  if (value === 'critical') return '高优先级，建议立即确认并处置'
  if (value === 'warning') return '需要关注，尽快确认、忽略或关闭'
  if (value === 'info') return '仅作提示，通常无需紧急处置'
  return '告警触发时使用的严重程度'
}

function unitSuffix(unit: string): string {
  if (!unit) return ''
  return unit === '%' || unit === '°C' ? unit : ` ${unit}`
}

function formatValueWithUnit(value: number | string, unit: string): string {
  const numeric = typeof value === 'number' ? value : Number(value)
  const text = Number.isFinite(numeric) ? String(numeric) : String(value)
  return `${text}${unitSuffix(unit)}`
}

function rangeText(param: RuleValue): string {
  const minimum = param.min === null ? '不限' : String(param.min)
  const maximum = param.max === null ? '不限' : String(param.max)
  return `${minimum} ~ ${maximum}${unitSuffix(param.unit)}`
}

function stepText(param: RuleValue): string {
  return `${param.step}${unitSuffix(param.unit)}`
}

function paramDescription(param: RuleValue): string {
  return param.description || '用于判定该规则是否触发；修改后从下一轮告警评估开始生效。'
}

function mutationFailure(actionLabel: string, err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 403) return `无权${actionLabel}：${errorText(err)}`
    if (err.status === 409) return `数据状态已变化，${actionLabel}未生效：${errorText(err)}`
    if (err.status === 0) return `网络异常，${actionLabel}未生效：${errorText(err)}`
  }
  return errorText(err)
}

async function handleUnauthorized(err: unknown): Promise<boolean> {
  if (err instanceof ApiError && err.status === 401) {
    auth.clear()
    await router.replace({ name: 'login' })
    return true
  }
  return false
}

function applyRule(next: AlertRule) {
  const index = rules.value.findIndex((rule) => rule.rule_type === next.rule_type)
  if (index >= 0) rules.value.splice(index, 1, next)
  else rules.value.push(next)
}

function applyOverride(next: OpticalOverride) {
  const rows = overrides.value.filter((row) => row.model !== next.model)
  rows.push(next)
  rows.sort((left, right) => left.model.localeCompare(right.model))
  overrides.value = rows
}

async function reloadAll(silent = false) {
  const token = ++loadToken
  if (silent || initialized.value) refreshing.value = true
  else loading.value = true

  try {
    const [rulesResult, overridesResult] = await Promise.allSettled([
      apiRequest<AlertRule[]>('/alerts/rules'),
      apiRequest<OpticalOverride[]>('/alerts/rules/optical/overrides'),
    ])
    if (token !== loadToken) return

    let unauthorized = false
    if (rulesResult.status === 'fulfilled') {
      rules.value = rulesResult.value
      error.value = ''
    } else if (rulesResult.reason instanceof ApiError && rulesResult.reason.status === 401) {
      unauthorized = true
    } else {
      error.value = errorText(rulesResult.reason)
    }

    if (overridesResult.status === 'fulfilled') {
      overrides.value = overridesResult.value
      overridesError.value = ''
    } else if (overridesResult.reason instanceof ApiError && overridesResult.reason.status === 401) {
      unauthorized = true
    } else {
      overridesError.value = errorText(overridesResult.reason)
    }

    if (unauthorized) {
      auth.clear()
      await router.replace({ name: 'login' })
    }
  } finally {
    if (token === loadToken) {
      loading.value = false
      refreshing.value = false
      initialized.value = true
    }
  }
}

async function loadOverrides() {
  const token = ++overridesLoadToken
  try {
    const data = await apiRequest<OpticalOverride[]>('/alerts/rules/optical/overrides')
    if (token !== overridesLoadToken) return
    overrides.value = data
    overridesError.value = ''
  } catch (err) {
    if (token !== overridesLoadToken) return
    if (await handleUnauthorized(err)) return
    overridesError.value = errorText(err)
  }
}

async function refresh(silent = false): Promise<void> {
  if (dialogsOpen.value || busy.value) return
  actionError.value = ''
  await reloadAll(silent)
}

function hasOpenDialog(): boolean {
  return dialogsOpen.value
}

function parseNumericInput(raw: string, param: RuleValue): { error: string; value: number | null } {
  const text = raw.trim()
  if (!text) return { error: `请输入「${param.label}」`, value: null }

  const pattern = param.value_type === 'int' ? /^[+-]?\d+$/ : /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/
  if (!pattern.test(text)) {
    return {
      error: param.value_type === 'int' ? `「${param.label}」必须是整数` : `「${param.label}」必须是数字`,
      value: null,
    }
  }

  const value = Number(text)
  if (!Number.isFinite(value)) {
    return { error: `「${param.label}」必须是有效数字`, value: null }
  }
  if (param.value_type === 'int' && !Number.isInteger(value)) {
    return { error: `「${param.label}」必须是整数`, value: null }
  }
  if (param.min !== null && value < param.min) {
    return { error: `「${param.label}」不能小于 ${formatValueWithUnit(param.min, param.unit)}`, value: null }
  }
  if (param.max !== null && value > param.max) {
    return { error: `「${param.label}」不能大于 ${formatValueWithUnit(param.max, param.unit)}`, value: null }
  }
  return { error: '', value }
}

function opticalCrossError(values: Record<string, number>): string {
  if (
    values.rx_low_dbm !== undefined &&
    values.rx_high_dbm !== undefined &&
    values.rx_low_dbm >= values.rx_high_dbm
  ) {
    return `ONU Rx 低限（${formatValueWithUnit(values.rx_low_dbm, 'dBm')}）必须小于高限（${formatValueWithUnit(values.rx_high_dbm, 'dBm')}）`
  }
  if (
    values.tx_low_dbm !== undefined &&
    values.tx_high_dbm !== undefined &&
    values.tx_low_dbm >= values.tx_high_dbm
  ) {
    return `ONU Tx 低限（${formatValueWithUnit(values.tx_low_dbm, 'dBm')}）必须小于高限（${formatValueWithUnit(values.tx_high_dbm, 'dBm')}）`
  }
  return ''
}

function crossFieldError(rule: AlertRule, key: string, value: number): string {
  if (rule.rule_type !== 'optical') return ''
  const values: Record<string, number> = {}
  for (const param of rule.values) values[param.key] = Number(param.value)
  values[key] = value
  return opticalCrossError(values)
}

function globalOpticalValues(): Record<string, number> {
  const values: Record<string, number> = {}
  for (const param of opticalFields.value) values[param.key] = Number(param.value)
  return values
}

function openValueDialog(rule: AlertRule, param: RuleValue) {
  if (!props.isAdmin || dialogsOpen.value || toggleBusy.value !== null) return
  valueDialog.rule = rule
  valueDialog.param = param
  valueDialog.draft = String(param.value)
  valueDialog.error = ''
  valueDialog.saving = false
  valueDialog.open = true
}

async function saveValue() {
  const rule = valueDialog.rule
  const param = valueDialog.param
  if (!props.isAdmin || !rule || !param || valueDialog.saving) return

  const check = parseNumericInput(valueDialog.draft, param)
  if (check.error || check.value === null) {
    valueDialog.error = check.error
    return
  }
  const cross = crossFieldError(rule, param.key, check.value)
  if (cross) {
    valueDialog.error = cross
    return
  }

  valueDialog.error = ''
  valueDialog.saving = true
  try {
    const updated = await apiRequest<AlertRule>(
      `/alerts/rules/${encodeURIComponent(rule.rule_type)}/values/${encodeURIComponent(param.key)}`,
      { method: 'PATCH', body: { value: check.value } },
    )
    applyRule(updated)
    valueDialog.open = false
    actionError.value = ''
    const nextValue = updated.values.find((item) => item.key === param.key)
    ElMessage.success(
      nextValue
        ? `「${param.label}」已更新为 ${formatValueWithUnit(nextValue.value, nextValue.unit)}`
        : '规则参数已更新',
    )
  } catch (err) {
    if (await handleUnauthorized(err)) {
      valueDialog.open = false
      return
    }
    valueDialog.error = mutationFailure('保存', err)
    ElMessage.error(valueDialog.error)
  } finally {
    valueDialog.saving = false
  }
}

function openSeverityDialog(rule: AlertRule) {
  if (!props.isAdmin || dialogsOpen.value || toggleBusy.value !== null) return
  severityDialog.rule = rule
  severityDialog.draft = rule.severity
  severityDialog.error = ''
  severityDialog.saving = false
  severityDialog.open = true
}

async function saveSeverity() {
  const rule = severityDialog.rule
  if (!props.isAdmin || !rule || severityDialog.saving) return
  if (!rule.severity_options.some((option) => option.value === severityDialog.draft)) {
    severityDialog.error = '请选择有效的告警级别'
    return
  }

  severityDialog.error = ''
  severityDialog.saving = true
  try {
    const updated = await apiRequest<AlertRule>(
      `/alerts/rules/${encodeURIComponent(rule.rule_type)}/values/severity`,
      { method: 'PATCH', body: { value: severityDialog.draft } },
    )
    applyRule(updated)
    severityDialog.open = false
    actionError.value = ''
    ElMessage.success(`「${rule.name}」的告警级别已调整为「${updated.severity_label}」`)
  } catch (err) {
    if (await handleUnauthorized(err)) {
      severityDialog.open = false
      return
    }
    severityDialog.error = mutationFailure('保存', err)
    ElMessage.error(severityDialog.error)
  } finally {
    severityDialog.saving = false
  }
}

async function toggleRule(rule: AlertRule, next: boolean) {
  if (!props.isAdmin || toggleBusy.value !== null || dialogsOpen.value) return
  if (rule.enabled === next) return

  toggleBusy.value = rule.rule_type
  actionError.value = ''
  try {
    const updated = await apiRequest<AlertRule>(
      `/alerts/rules/${encodeURIComponent(rule.rule_type)}/enabled`,
      { method: 'PATCH', body: { enabled: next } },
    )
    applyRule(updated)
    ElMessage.success(next ? `已启用「${rule.name}」` : `已停用「${rule.name}」`)
  } catch (err) {
    if (await handleUnauthorized(err)) return
    actionError.value = mutationFailure(next ? '启用规则' : '停用规则', err)
    ElMessage.error(actionError.value)
  } finally {
    toggleBusy.value = null
  }
}

function handleToggleChange(rule: AlertRule, raw: unknown) {
  void toggleRule(rule, Boolean(raw))
}

function buildOverrideDraft(row: OpticalOverride | null): Record<string, string> {
  const draft: Record<string, string> = {}
  for (const param of opticalFields.value) {
    const existing = row?.params?.[param.key]
    draft[param.key] = existing === undefined || existing === null ? '' : String(existing)
  }
  return draft
}

function openCreateOverride() {
  if (!props.isAdmin || dialogsOpen.value || toggleBusy.value !== null || !opticalRule.value) return
  overrideDialog.mode = 'create'
  overrideDialog.model = ''
  overrideDialog.values = buildOverrideDraft(null)
  overrideDialog.error = ''
  overrideDialog.saving = false
  overrideDialog.open = true
}

function openEditOverride(row: OpticalOverride) {
  if (!props.isAdmin || dialogsOpen.value || toggleBusy.value !== null || !opticalRule.value) return
  overrideDialog.mode = 'edit'
  overrideDialog.model = row.model
  overrideDialog.values = buildOverrideDraft(row)
  overrideDialog.error = ''
  overrideDialog.saving = false
  overrideDialog.open = true
}

function validateOverrideDraft(): { error: string; values: Record<string, number> | null } {
  const rule = opticalRule.value
  if (!rule) return { error: '光功率规则尚未加载，请刷新后重试', values: null }

  const model = overrideDialog.model.trim()
  if (!model) return { error: '请输入 ONU 型号', values: null }
  if (model.length > 64) return { error: 'ONU 型号不能超过 64 个字符', values: null }
  if (
    overrideDialog.mode === 'create' &&
    overrides.value.some((row) => row.model === model)
  ) {
    return { error: `型号「${model}」已有覆盖，请直接编辑或删除已有覆盖`, values: null }
  }

  const values: Record<string, number> = {}
  for (const param of rule.values) {
    const raw = overrideDialog.values[param.key] ?? ''
    if (!raw.trim()) continue
    const check = parseNumericInput(raw, param)
    if (check.error || check.value === null) return { error: check.error, values: null }
    values[param.key] = check.value
  }

  if (!Object.keys(values).length) {
    return { error: '至少填写一个覆盖值；如需全部继承全局值，请删除该型号覆盖', values: null }
  }

  const merged = { ...globalOpticalValues(), ...values }
  const cross = opticalCrossError(merged)
  if (cross) return { error: cross, values: null }

  return { error: '', values }
}

async function saveOverride() {
  if (!props.isAdmin || overrideDialog.saving) return
  const check = validateOverrideDraft()
  if (check.error || !check.values) {
    overrideDialog.error = check.error
    return
  }

  const model = overrideDialog.model.trim()
  const isEdit = overrideDialog.mode === 'edit'
  overrideDialog.error = ''
  overrideDialog.saving = true
  try {
    const saved = await apiRequest<OpticalOverride>('/alerts/rules/optical/overrides', {
      method: 'PUT',
      body: { model, values: check.values },
    })
    applyOverride(saved)
    overrideDialog.open = false
    actionError.value = ''
    ElMessage.success(isEdit ? `型号 ${model} 的覆盖已更新` : `已为型号 ${model} 新增覆盖`)
    await loadOverrides()
  } catch (err) {
    if (await handleUnauthorized(err)) {
      overrideDialog.open = false
      return
    }
    overrideDialog.error = mutationFailure('保存型号覆盖', err)
    ElMessage.error(overrideDialog.error)
  } finally {
    overrideDialog.saving = false
  }
}

function openDeleteOverride(row: OpticalOverride) {
  if (!props.isAdmin || dialogsOpen.value || toggleBusy.value !== null) return
  deleteTarget.value = row
  deleteError.value = ''
  deleteOpen.value = true
}

async function confirmDeleteOverride() {
  const target = deleteTarget.value
  if (!target || !props.isAdmin || deleteSaving.value) return

  deleteSaving.value = true
  deleteError.value = ''
  try {
    await apiRequest<{ ok: boolean }>(
      `/alerts/rules/optical/overrides/${encodeURIComponent(target.model)}`,
      { method: 'DELETE' },
    )
    overrides.value = overrides.value.filter((row) => row.model !== target.model)
    deleteOpen.value = false
    actionError.value = ''
    ElMessage.success(`已删除型号 ${target.model} 的覆盖，该型号恢复继承全局阈值`)
    await loadOverrides()
  } catch (err) {
    if (await handleUnauthorized(err)) {
      deleteOpen.value = false
      return
    }
    deleteError.value = mutationFailure('删除型号覆盖', err)
    ElMessage.error(deleteError.value)
    if (err instanceof ApiError && err.status === 404) void loadOverrides()
  } finally {
    deleteSaving.value = false
  }
}

function overrideEntries(row: OpticalOverride): OverrideEntry[] {
  const definitions = new Map(opticalFields.value.map((param) => [param.key, param]))
  return Object.entries(row.params).map(([key, raw]) => {
    const definition = definitions.get(key)
    return {
      key,
      label: definition?.label ?? key,
      value: definition ? formatValueWithUnit(raw, definition.unit) : String(raw),
    }
  })
}

function overrideInheritedCount(row: OpticalOverride): number {
  return Math.max(0, opticalFields.value.length - Object.keys(row.params).length)
}

onMounted(() => void reloadAll(false))

defineExpose({ refresh, hasOpenDialog })
</script>

<template>
  <section class="rules-section" aria-labelledby="rules-title">
    <div class="rules-head">
      <div class="rules-head__copy">
        <p class="eyebrow">DETECTION RULES</p>
        <h2 id="rules-title">检测规则</h2>
        <p>阈值逐项保存，只影响所选参数；调整从下一轮告警评估开始生效。</p>
      </div>
      <div class="rules-head__tools">
        <span v-if="rules.length" class="rules-count">{{ rules.length }} 条规则</span>
        <span v-if="isAdmin" class="role-chip role-chip--admin">管理员可编辑</span>
        <span v-else class="role-chip"><Lock aria-hidden="true" />只读查看</span>
      </div>
    </div>

    <div v-if="!isAdmin" class="notice notice--info">
      <Lock aria-hidden="true" />
      <span>当前账号为{{ roleLabel(auth.user?.role) }}，可查看规则与型号覆盖，但不能修改；编辑仅限管理员。</span>
    </div>

    <div v-if="actionError" class="inline-alert inline-alert--bad" role="alert">
      <WarningFilled aria-hidden="true" />
      <span>{{ actionError }}</span>
      <button class="inline-alert__dismiss" type="button" @click="actionError = ''">关闭</button>
    </div>

    <div v-if="error && rules.length" class="inline-alert" role="alert">
      <WarningFilled aria-hidden="true" />
      <span>本次刷新失败：{{ error }}。以下保留最近一次成功读取的规则。</span>
      <button class="text-link inline-alert__retry" type="button" :disabled="busy" @click="refresh(false)">
        重试
      </button>
    </div>

    <div
      v-if="busy && !rules.length"
      class="rules-skeleton"
      aria-busy="true"
      aria-label="正在读取告警规则"
    >
      <div v-for="index in 3" :key="index" class="rule-skeleton panel">
        <span class="skeleton" style="width: 190px; height: 19px"></span>
        <span class="skeleton" style="width: 68%; height: 10px; margin-top: 10px"></span>
        <span class="skeleton" style="width: 100%; height: 86px; margin-top: 16px"></span>
        <span class="skeleton" style="width: 128px; height: 9px; margin-top: 14px"></span>
      </div>
    </div>

    <div
      v-else-if="!rules.length"
      class="state-block rules-error"
      :role="error ? 'alert' : 'status'"
    >
      <div>
        <strong>{{ error ? '读取告警规则失败' : '暂无告警规则' }}</strong>
        <span>{{ error || '监控服务尚未返回任何规则。' }}</span>
      </div>
      <button class="btn btn--line" type="button" :disabled="busy" @click="refresh(false)">
        {{ busy ? '正在读取…' : error ? '重试' : '重新读取' }}
      </button>
    </div>

    <div v-else class="rules-stack">
      <template v-for="(rule, ruleIndex) in rules" :key="rule.rule_type">
        <article
          class="rule-card panel"
          :class="{ 'is-disabled': !rule.enabled }"
          :aria-labelledby="`rule-title-${rule.rule_type}`"
        >
          <header class="rule-card__head">
            <div class="rule-card__intro">
              <div class="rule-card__kicker">
                <span class="rule-index mono">{{ ruleNumber(ruleIndex) }}</span>
                <span class="rule-type mono">{{ rule.rule_type }}</span>
                <span v-if="!rule.enabled" class="rule-off">已停用</span>
              </div>
              <h3 :id="`rule-title-${rule.rule_type}`">{{ rule.name }}</h3>
              <p>{{ rule.description }}</p>
            </div>

            <div class="rule-controls" aria-label="规则控制">
              <div class="rule-control">
                <span class="rule-control__label">告警级别</span>
                <div class="rule-control__value">
                  <StatusPill :tone="severityTone(rule.severity)" :label="rule.severity_label" />
                  <button
                    v-if="isAdmin"
                    class="mini-edit"
                    type="button"
                    :disabled="toggleBusy !== null || dialogsOpen"
                    :aria-label="`修改 ${rule.name} 的告警级别`"
                    @click="openSeverityDialog(rule)"
                  >
                    <EditPen aria-hidden="true" />修改
                  </button>
                </div>
              </div>
              <div class="rule-control">
                <span class="rule-control__label">启用规则</span>
                <div class="rule-control__value rule-control__value--switch">
                  <span class="switch-copy">{{ rule.enabled ? '已启用' : '已停用' }}</span>
                  <el-switch
                    :model-value="rule.enabled"
                    :loading="toggleBusy === rule.rule_type"
                    :disabled="!isAdmin || toggleBusy !== null || dialogsOpen"
                    :aria-label="`${rule.enabled ? '停用' : '启用'}规则：${rule.name}`"
                    @change="handleToggleChange(rule, $event)"
                  />
                </div>
              </div>
            </div>
          </header>

          <div class="rule-values">
            <div class="values-head" :class="{ 'values-head--readonly': !isAdmin }" aria-hidden="true">
              <span>参数</span>
              <span>当前值</span>
              <span v-if="isAdmin">操作</span>
            </div>
            <ul class="value-list">
              <li
                v-for="param in rule.values"
                :key="param.key"
                class="value-row"
                :class="{ 'value-row--readonly': !isAdmin }"
              >
                <div class="value-info">
                  <div class="value-title">
                    <strong>{{ param.label }}</strong>
                    <code>{{ param.key }}</code>
                  </div>
                  <p class="value-desc">{{ paramDescription(param) }}</p>
                  <div class="value-meta">
                    <span>范围 {{ rangeText(param) }}</span>
                    <span>步长 {{ stepText(param) }}</span>
                    <span>{{ param.value_type === 'int' ? '整数' : '数值' }}</span>
                  </div>
                </div>
                <div class="value-current">
                  <strong class="mono">{{ formatValueWithUnit(param.value, param.unit) }}</strong>
                </div>
                <div v-if="isAdmin" class="value-action">
                  <button
                    class="mini-edit"
                    type="button"
                    :disabled="toggleBusy !== null || dialogsOpen"
                    :aria-label="`修改 ${rule.name} 的 ${param.label}`"
                    @click="openValueDialog(rule, param)"
                  >
                    <EditPen aria-hidden="true" />修改
                  </button>
                </div>
              </li>
            </ul>
          </div>

          <footer class="rule-foot">
            <span class="rule-foot__item">最后更新：<strong>{{ rule.updated_by || '系统默认' }}</strong></span>
            <span class="rule-foot__item mono">{{ formatDateTime(rule.updated_at) }}</span>
            <span class="rule-foot__note">仅保存当前修改项，其余参数保持不变</span>
          </footer>
        </article>

        <section
          v-if="rule.rule_type === 'optical'"
          class="override-panel panel"
          aria-labelledby="optical-overrides-title"
        >
          <header class="override-head">
            <div class="override-head__copy">
              <p class="eyebrow eyebrow--amber">MODEL OVERRIDES</p>
              <h3 id="optical-overrides-title">按 ONU 型号覆盖</h3>
              <p>为特定 ONU 型号单独设置光功率阈值；留空的参数继承上方全局值。</p>
            </div>
            <div class="override-head__tools">
              <span v-if="overrides.length" class="override-count">{{ overrides.length }} 个型号</span>
              <button
                v-if="isAdmin"
                class="btn btn--primary override-add"
                type="button"
                :disabled="toggleBusy !== null || dialogsOpen || busy"
                @click="openCreateOverride"
              >
                <Plus aria-hidden="true" />新增型号覆盖
              </button>
            </div>
          </header>

          <div v-if="busy && !overrides.length" class="override-loading" aria-busy="true">
            <span class="skeleton" style="height: 48px"></span>
            <span class="skeleton" style="height: 48px"></span>
          </div>

          <div
            v-else-if="!overrides.length"
            class="override-empty"
            :role="overridesError ? 'alert' : 'status'"
          >
            <div class="override-empty__mark" aria-hidden="true">
              <Setting />
            </div>
            <div class="override-empty__copy">
              <strong>{{ overridesError ? '读取型号覆盖失败' : '尚未配置型号覆盖' }}</strong>
              <p v-if="overridesError">{{ overridesError }}</p>
              <p v-else-if="isAdmin">
                当前所有 ONU 型号都使用全局光功率阈值；点击“新增型号覆盖”可为特定型号单独设限。
              </p>
              <p v-else>当前所有 ONU 型号都使用全局光功率阈值；型号覆盖由管理员维护。</p>
            </div>
            <button
              v-if="overridesError"
              class="btn btn--line"
              type="button"
              :disabled="busy"
              @click="refresh(false)"
            >
              {{ busy ? '正在读取…' : '重试' }}
            </button>
          </div>

          <template v-else>
            <div v-if="overridesError" class="inline-alert inline-alert--bad" role="alert">
              <WarningFilled aria-hidden="true" />
              <span>本次刷新型号覆盖失败：{{ overridesError }}。以下保留最近一次成功的数据。</span>
              <button class="text-link inline-alert__retry" type="button" :disabled="busy" @click="refresh(false)">
                重试
              </button>
            </div>

            <ul class="override-list">
              <li v-for="row in overrides" :key="row.model" class="override-row">
                <div class="override-row__model">
                  <span class="override-model-label">ONU 型号</span>
                  <strong class="mono">{{ row.model }}</strong>
                </div>
                <div class="override-row__body">
                  <div class="override-chips">
                    <span v-for="entry in overrideEntries(row)" :key="entry.key" class="override-chip">
                      <span>{{ entry.label }}</span>
                      <strong class="mono">{{ entry.value }}</strong>
                    </span>
                    <span v-if="overrideInheritedCount(row) > 0" class="override-chip override-chip--inherit">
                      其余 {{ overrideInheritedCount(row) }} 项继承全局
                    </span>
                  </div>
                  <div class="override-meta">
                    更新：{{ row.updated_by || '—' }} · {{ formatDateTime(row.updated_at) }}
                  </div>
                </div>
                <div v-if="isAdmin" class="override-row__actions">
                  <button
                    class="mini-edit"
                    type="button"
                    :disabled="toggleBusy !== null || dialogsOpen"
                    :aria-label="`编辑型号 ${row.model} 的覆盖`"
                    @click="openEditOverride(row)"
                  >
                    <EditPen aria-hidden="true" />编辑
                  </button>
                  <button
                    class="mini-delete"
                    type="button"
                    :disabled="toggleBusy !== null || dialogsOpen"
                    :aria-label="`删除型号 ${row.model} 的覆盖`"
                    @click="openDeleteOverride(row)"
                  >
                    <Delete aria-hidden="true" />删除
                  </button>
                </div>
              </li>
            </ul>
          </template>
        </section>
      </template>
    </div>

    <!-- 独立修改单个数值参数 -->
    <el-dialog
      v-model="valueDialog.open"
      :title="valueDialog.param ? `修改 ${valueDialog.param.label}` : '修改规则参数'"
      width="500px"
      top="11vh"
      append-to-body
      destroy-on-close
      modal-class="alert-rule-overlay"
      :close-on-click-modal="!valueDialog.saving"
      :close-on-press-escape="!valueDialog.saving"
      :show-close="!valueDialog.saving"
    >
      <template #header>
        <div class="dialog-head">
          <span class="dialog-head__mark dialog-head__mark--param" aria-hidden="true">
            <Operation />
          </span>
          <div class="dialog-head__copy">
            <p class="dialog-head__kicker">RULE PARAMETER</p>
            <h2>修改「{{ valueDialog.param?.label || '规则参数' }}」</h2>
          </div>
        </div>
      </template>

      <div v-if="valueDialog.rule && valueDialog.param" class="dialog-body">
        <div class="rule-context">
          <span class="context-rule">{{ valueDialog.rule.name }}</span>
          <code class="context-key">{{ valueDialog.param.key }}</code>
        </div>
        <p class="dialog-desc">{{ paramDescription(valueDialog.param) }}</p>

        <div class="constraint-strip" aria-label="参数约束">
          <div>
            <span>允许范围</span>
            <strong>{{ rangeText(valueDialog.param) }}</strong>
          </div>
          <div>
            <span>步长</span>
            <strong>{{ stepText(valueDialog.param) }}</strong>
          </div>
          <div>
            <span>类型</span>
            <strong>{{ valueDialog.param.value_type === 'int' ? '整数' : '数值' }}</strong>
          </div>
        </div>

        <label class="dialog-field">
          <span class="dialog-field__label">
            新的参数值
            <small>当前 {{ formatValueWithUnit(valueDialog.param.value, valueDialog.param.unit) }}</small>
          </span>
          <div class="number-input-wrap">
            <el-input
              v-model="valueDialog.draft"
              class="mono-input"
              :inputmode="valueDialog.param.value_type === 'int' ? 'numeric' : 'decimal'"
              :disabled="valueDialog.saving"
              placeholder="请输入新的参数值"
              aria-label="新的参数值"
              @input="valueDialog.error = ''"
              @keyup.enter="saveValue"
            />
            <span v-if="valueDialog.param.unit" class="number-input-unit">
              {{ valueDialog.param.unit }}
            </span>
          </div>
          <span class="dialog-field__hint">
            本次只提交并保存这一项；其余参数保持不变。{{
              valueDialog.param.value_type === 'int' ? '请输入整数。' : '支持小数。'
            }}
          </span>
        </label>

        <div v-if="valueDialog.error" class="dialog-error" role="alert">
          <WarningFilled aria-hidden="true" />
          <span>{{ valueDialog.error }}</span>
        </div>
      </div>

      <template #footer>
        <div class="dialog-actions">
          <button
            class="btn btn--line"
            type="button"
            :disabled="valueDialog.saving"
            @click="valueDialog.open = false"
          >
            取消
          </button>
          <button
            class="btn btn--primary"
            type="button"
            :disabled="valueDialog.saving"
            @click="saveValue"
          >
            <span v-if="valueDialog.saving" class="mini-spinner" aria-hidden="true"></span>
            {{ valueDialog.saving ? '正在保存…' : '保存修改' }}
          </button>
        </div>
      </template>
    </el-dialog>

    <!-- 独立修改严重级别 -->
    <el-dialog
      v-model="severityDialog.open"
      :title="severityDialog.rule ? `修改 ${severityDialog.rule.name} 的告警级别` : '修改告警级别'"
      width="460px"
      top="13vh"
      append-to-body
      destroy-on-close
      modal-class="alert-rule-overlay"
      :close-on-click-modal="!severityDialog.saving"
      :close-on-press-escape="!severityDialog.saving"
      :show-close="!severityDialog.saving"
    >
      <template #header>
        <div class="dialog-head">
          <span class="dialog-head__mark dialog-head__mark--severity" aria-hidden="true">
            <WarningFilled />
          </span>
          <div class="dialog-head__copy">
            <p class="dialog-head__kicker">ALERT SEVERITY</p>
            <h2>修改告警级别</h2>
          </div>
        </div>
      </template>

      <div v-if="severityDialog.rule" class="dialog-body">
        <div class="rule-context">
          <span class="context-rule">{{ severityDialog.rule.name }}</span>
          <code class="context-key">{{ severityDialog.rule.rule_type }}</code>
        </div>
        <p class="dialog-desc">
          选择该规则触发时写入告警的严重级别；已产生的历史告警级别不会回溯修改。
        </p>

        <div class="severity-choices" role="radiogroup" aria-label="告警级别">
          <label
            v-for="option in severityDialog.rule.severity_options"
            :key="option.value"
            class="severity-choice"
            :class="[
              `severity-choice--${option.value}`,
              { 'is-selected': severityDialog.draft === option.value },
            ]"
          >
            <input
              v-model="severityDialog.draft"
              type="radio"
              name="alert-rule-severity"
              :value="option.value"
              :disabled="severityDialog.saving"
              :aria-label="option.label"
            />
            <span class="severity-choice__dot" aria-hidden="true"></span>
            <span class="severity-choice__copy">
              <strong>{{ option.label }}</strong>
              <small>{{ severityDescription(option.value) }}</small>
            </span>
            <span class="severity-choice__key mono">{{ option.value }}</span>
          </label>
        </div>

        <div v-if="severityDialog.error" class="dialog-error" role="alert">
          <WarningFilled aria-hidden="true" />
          <span>{{ severityDialog.error }}</span>
        </div>
      </div>

      <template #footer>
        <div class="dialog-actions">
          <button
            class="btn btn--line"
            type="button"
            :disabled="severityDialog.saving"
            @click="severityDialog.open = false"
          >
            取消
          </button>
          <button
            class="btn btn--primary"
            type="button"
            :disabled="severityDialog.saving"
            @click="saveSeverity"
          >
            <span v-if="severityDialog.saving" class="mini-spinner" aria-hidden="true"></span>
            {{ severityDialog.saving ? '正在保存…' : '保存级别' }}
          </button>
        </div>
      </template>
    </el-dialog>

    <!-- 新增 / 编辑型号覆盖 -->
    <el-dialog
      v-model="overrideDialog.open"
      :title="overrideDialog.mode === 'edit' ? `编辑型号覆盖 · ${overrideDialog.model}` : '新增型号覆盖'"
      width="640px"
      top="4vh"
      append-to-body
      destroy-on-close
      modal-class="alert-rule-overlay"
      :close-on-click-modal="!overrideDialog.saving"
      :close-on-press-escape="!overrideDialog.saving"
      :show-close="!overrideDialog.saving"
    >
      <template #header>
        <div class="dialog-head">
          <span
            class="dialog-head__mark"
            :class="overrideDialog.mode === 'edit' ? 'dialog-head__mark--edit' : 'dialog-head__mark--add'"
            aria-hidden="true"
          >
            <EditPen v-if="overrideDialog.mode === 'edit'" />
            <Plus v-else />
          </span>
          <div class="dialog-head__copy">
            <p class="dialog-head__kicker">MODEL OVERRIDE</p>
            <h2>{{ overrideDialog.mode === 'edit' ? '编辑型号覆盖' : '新增型号覆盖' }}</h2>
          </div>
        </div>
      </template>

      <div class="dialog-body">
        <div class="rule-context">
          <span class="context-rule">ONU 光功率越限</span>
          <code class="context-key">optical</code>
        </div>
        <p class="dialog-desc">
          为指定 ONU 型号覆盖全局光功率阈值；留空的字段继承全局值（占位提示中显示当前全局值），至少填写一项。
        </p>

        <label class="dialog-field override-model-field">
          <span class="dialog-field__label">
            ONU 型号
            <small>{{ overrideDialog.mode === 'edit' ? '编辑时不可修改型号' : '必填 · 1–64 个字符' }}</small>
          </span>
          <el-input
            v-model="overrideDialog.model"
            class="mono-input"
            maxlength="64"
            :disabled="overrideDialog.mode === 'edit' || overrideDialog.saving"
            placeholder="例如 ONT-DEMO-1"
            aria-label="ONU 型号"
            @input="overrideDialog.error = ''"
          />
        </label>

        <div class="override-fields">
          <div v-for="param in opticalFields" :key="param.key" class="override-field">
            <div class="override-field__head">
              <label class="override-field__label" :for="`override-${param.key}`">
                {{ param.label }}
                <code>{{ param.key }}</code>
              </label>
              <span class="override-field__inherit">
                留空继承全局 · 当前 {{ formatValueWithUnit(param.value, param.unit) }}
              </span>
            </div>
            <div class="number-input-wrap">
              <el-input
                :id="`override-${param.key}`"
                v-model="overrideDialog.values[param.key]"
                :inputmode="param.value_type === 'int' ? 'numeric' : 'decimal'"
                :disabled="overrideDialog.saving"
                :placeholder="`继承全局（${formatValueWithUnit(param.value, param.unit)}）`"
                :aria-label="`${param.label} 覆盖值，留空继承全局`"
                @input="overrideDialog.error = ''"
                @keyup.enter="saveOverride"
              />
              <span v-if="param.unit" class="number-input-unit">{{ param.unit }}</span>
            </div>
            <p class="override-field__meta">
              <template v-if="param.description">{{ param.description }} · </template>
              范围 {{ rangeText(param) }} · 步长 {{ stepText(param) }}
            </p>
          </div>
        </div>

        <div v-if="overrideDialog.error" class="dialog-error" role="alert">
          <WarningFilled aria-hidden="true" />
          <span>{{ overrideDialog.error }}</span>
        </div>
        <p class="override-dialog__note">
          保存后仅覆盖填写的字段，其余参数继续跟随全局规则；清空某个字段表示该字段恢复继承全局。
        </p>
      </div>

      <template #footer>
        <div class="dialog-actions">
          <button
            class="btn btn--line"
            type="button"
            :disabled="overrideDialog.saving"
            @click="overrideDialog.open = false"
          >
            取消
          </button>
          <button
            class="btn btn--primary"
            type="button"
            :disabled="overrideDialog.saving"
            @click="saveOverride"
          >
            <span v-if="overrideDialog.saving" class="mini-spinner" aria-hidden="true"></span>
            {{ overrideDialog.saving ? '正在保存…' : overrideDialog.mode === 'edit' ? '保存覆盖' : '新增并保存' }}
          </button>
        </div>
      </template>
    </el-dialog>

    <!-- 删除型号覆盖确认 -->
    <el-dialog
      v-model="deleteOpen"
      :title="deleteTarget ? `删除型号覆盖 · ${deleteTarget.model}` : '删除型号覆盖'"
      width="460px"
      top="16vh"
      append-to-body
      destroy-on-close
      modal-class="alert-rule-overlay"
      :close-on-click-modal="!deleteSaving"
      :close-on-press-escape="!deleteSaving"
      :show-close="!deleteSaving"
    >
      <template #header>
        <div class="dialog-head">
          <span class="dialog-head__mark dialog-head__mark--danger" aria-hidden="true">
            <Delete />
          </span>
          <div class="dialog-head__copy">
            <p class="dialog-head__kicker">REMOVE OVERRIDE</p>
            <h2>删除型号覆盖</h2>
          </div>
        </div>
      </template>

      <div v-if="deleteTarget" class="dialog-body">
        <p class="delete-copy">
          确认删除型号 <strong class="mono">{{ deleteTarget.model }}</strong> 的独立阈值覆盖吗？
        </p>
        <div class="delete-summary">
          <div class="override-chips">
            <span v-for="entry in overrideEntries(deleteTarget)" :key="entry.key" class="override-chip">
              <span>{{ entry.label }}</span>
              <strong class="mono">{{ entry.value }}</strong>
            </span>
          </div>
        </div>
        <p class="delete-hint">
          删除后，该型号的 ONU 将重新继承光功率规则的全局阈值；已产生的告警不会被删除。此操作不可撤销。
        </p>
        <div v-if="deleteError" class="dialog-error" role="alert">
          <WarningFilled aria-hidden="true" />
          <span>{{ deleteError }}</span>
        </div>
      </div>

      <template #footer>
        <div class="dialog-actions">
          <button
            class="btn btn--line"
            type="button"
            :disabled="deleteSaving"
            @click="deleteOpen = false"
          >
            取消
          </button>
          <button
            class="btn btn--danger"
            type="button"
            :disabled="deleteSaving || !deleteTarget"
            @click="confirmDeleteOverride"
          >
            <span v-if="deleteSaving" class="mini-spinner" aria-hidden="true"></span>
            {{ deleteSaving ? '正在删除…' : '确认删除' }}
          </button>
        </div>
      </template>
    </el-dialog>
  </section>
</template>

<style scoped>
.rules-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 18px;
  margin-bottom: 14px;
}

.rules-head__copy {
  min-width: 0;
}

.eyebrow {
  margin: 0 0 4px;
  color: var(--aqua);
  font-family: var(--font-display);
  font-size: 9.5px;
  font-weight: 600;
  letter-spacing: 0.14em;
  line-height: 1.2;
}

.eyebrow--amber {
  color: var(--amber-deep);
}

.rules-head h2 {
  margin: 0;
  color: var(--text);
  font-family: var(--font-display);
  font-size: 22px;
  font-weight: 700;
  line-height: 1.25;
  letter-spacing: 0.01em;
}

.rules-head__copy > p:last-child {
  margin: 4px 0 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.6;
}

.rules-head__tools {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
}

.rules-count {
  display: inline-flex;
  align-items: center;
  min-height: 26px;
  padding: 2px 8px;
  color: var(--muted);
  background: rgba(251, 252, 249, 0.7);
  border: 1px solid var(--line);
  border-radius: 3px;
  font-size: 10.5px;
  white-space: nowrap;
}

.role-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-height: 26px;
  padding: 2px 8px;
  color: var(--muted);
  background: #eef2ee;
  border: 1px solid var(--line);
  border-radius: 3px;
  font-size: 10.5px;
  font-weight: 600;
  white-space: nowrap;
}

.role-chip svg {
  width: 11px;
  height: 11px;
}

.role-chip--admin {
  color: #146f66;
  background: var(--aqua-soft);
  border-color: rgba(36, 142, 133, 0.18);
}

.notice {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 13px;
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

.notice--info {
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

.rules-skeleton {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.rule-skeleton {
  display: flex;
  flex-direction: column;
  padding: 18px 20px;
}

.rules-error {
  align-items: center;
}

.rules-error > div {
  min-width: 0;
}

.rules-error > div span {
  display: block;
  overflow-wrap: anywhere;
}

.rules-error .btn {
  flex: 0 0 auto;
  margin-left: auto;
}

.rules-stack {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.rule-card {
  min-width: 0;
  padding: 17px 20px 13px;
}

.rule-card.is-disabled {
  background: #fafbf8;
}

.rule-card.is-disabled .rule-values {
  opacity: 0.7;
}

.rule-card__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 13px 20px;
}

.rule-card__intro {
  flex: 1 1 320px;
  min-width: 0;
}

.rule-card__kicker {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 5px;
}

.rule-index {
  color: var(--amber-deep);
  font-family: var(--font-display);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.08em;
}

.rule-type {
  color: var(--muted);
  font-size: 9.5px;
  background: var(--surface-2);
  border: 1px solid #e1e9e3;
  border-radius: 2px;
  padding: 1px 5px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.rule-off {
  display: inline-flex;
  align-items: center;
  min-height: 20px;
  padding: 1px 6px;
  color: var(--muted);
  background: #edf2ed;
  border: 1px solid var(--line);
  border-radius: 999px;
  font-size: 9.5px;
  font-weight: 600;
  line-height: 1.2;
}

.rule-card h3 {
  margin: 0;
  color: var(--text);
  font-family: var(--font-display);
  font-size: 19px;
  font-weight: 700;
  line-height: 1.3;
  letter-spacing: 0.005em;
  overflow-wrap: anywhere;
}

.rule-card__intro > p {
  margin: 4px 0 0;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.rule-controls {
  display: flex;
  flex: 0 0 258px;
  flex-direction: column;
  gap: 5px;
  width: 258px;
  padding: 7px 10px;
  background: var(--surface-2);
  border: 1px solid #e0e8e2;
  border-radius: 4px;
}

.rule-control {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 29px;
  min-width: 0;
}

.rule-control__label {
  flex: 0 0 auto;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.3;
}

.rule-control__value {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 6px;
  min-width: 0;
}

.rule-control__value--switch {
  gap: 7px;
}

.switch-copy {
  color: var(--muted);
  font-size: 10px;
  white-space: nowrap;
}

.mini-edit,
.mini-delete {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 3px;
  min-height: 27px;
  padding: 0 6px;
  color: var(--aqua);
  background: transparent;
  border: 1px solid transparent;
  border-radius: 3px;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.2;
  white-space: nowrap;
  cursor: pointer;
}

.mini-edit svg,
.mini-delete svg {
  width: 11px;
  height: 11px;
  flex: 0 0 auto;
}

.mini-edit:hover:not(:disabled) {
  background: var(--aqua-soft);
  border-color: rgba(36, 142, 133, 0.24);
}

.mini-delete {
  color: #a43a2a;
}

.mini-delete:hover:not(:disabled) {
  background: var(--coral-soft);
  border-color: rgba(216, 90, 70, 0.22);
}

.mini-edit:disabled,
.mini-delete:disabled {
  opacity: 0.45;
  cursor: default;
}

.rule-values {
  margin-top: 14px;
  border-top: 1px solid #e2eae4;
  min-width: 0;
}

.values-head,
.value-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 140px 82px;
  column-gap: 14px;
  align-items: center;
}

.values-head--readonly,
.value-row--readonly {
  grid-template-columns: minmax(0, 1fr) 140px;
}

.values-head {
  padding: 9px 11px 6px;
  color: var(--muted-2);
  font-size: 9.5px;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.values-head span:nth-child(2) {
  text-align: right;
}

.values-head span:last-child {
  text-align: right;
}

.value-list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.value-row {
  min-width: 0;
  padding: 11px;
  border-top: 1px solid #e8eee9;
}

.value-info {
  min-width: 0;
}

.value-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px 7px;
  min-width: 0;
}

.value-title strong {
  color: var(--text);
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.4;
}

.value-title code {
  color: var(--muted-2);
  font-family: var(--font-mono);
  font-size: 9.5px;
  line-height: 1.4;
  overflow-wrap: anywhere;
}

.value-desc {
  margin: 3px 0 0;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.value-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 6px;
  margin-top: 5px;
}

.value-meta span {
  display: inline-flex;
  align-items: center;
  min-height: 19px;
  padding: 0 5px;
  color: var(--muted);
  background: var(--surface-2);
  border: 1px solid #e6ede8;
  border-radius: 2px;
  font-size: 9.5px;
  line-height: 1.4;
}

.value-current {
  min-width: 0;
  text-align: right;
}

.value-current strong {
  color: var(--ink);
  font-size: 15px;
  font-weight: 600;
  line-height: 1.35;
  white-space: nowrap;
}

.value-action {
  text-align: right;
}

.rule-foot {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 12px;
  margin-top: 2px;
  padding: 9px 11px 1px;
  border-top: 1px solid #e8eee9;
  color: var(--muted);
  font-size: 10px;
  line-height: 1.55;
}

.rule-foot__item strong {
  color: var(--ink-2);
  font-weight: 600;
}

.rule-foot__note {
  margin-left: auto;
  color: var(--muted-2);
  font-size: 9.5px;
}

.override-panel {
  min-width: 0;
  padding: 16px 20px 17px;
  border-top-color: var(--aqua);
}

.override-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 16px;
}

.override-head__copy {
  flex: 1 1 300px;
  min-width: 0;
}

.override-head h3 {
  margin: 0;
  color: var(--text);
  font-family: var(--font-display);
  font-size: 18px;
  font-weight: 700;
  line-height: 1.35;
}

.override-head__copy > p:last-child {
  margin: 3px 0 0;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.6;
}

.override-head__tools {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
}

.override-count {
  color: var(--muted);
  font-size: 10.5px;
  white-space: nowrap;
}

.override-add {
  height: 34px;
  padding: 0 11px;
  font-size: 11.5px;
}

.override-loading {
  display: grid;
  gap: 8px;
  margin-top: 13px;
  padding-top: 13px;
  border-top: 1px solid #e4ebe6;
}

.override-empty {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px 12px;
  margin-top: 13px;
  padding-top: 13px;
  border-top: 1px solid #e4ebe6;
}

.override-empty__mark {
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  width: 36px;
  height: 36px;
  color: var(--muted);
  background: var(--surface-2);
  border: 1px solid #e0e8e2;
  border-radius: 50%;
}

.override-empty__mark svg {
  width: 15px;
  height: 15px;
}

.override-empty__copy {
  flex: 1 1 220px;
  min-width: 0;
}

.override-empty__copy strong {
  display: block;
  color: var(--text);
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.45;
}

.override-empty__copy p {
  margin: 2px 0 0;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.override-empty > .btn {
  flex: 0 0 auto;
  height: 32px;
  font-size: 11.5px;
}

.override-list {
  margin: 13px 0 0;
  padding: 0;
  border-top: 1px solid #e4ebe6;
  list-style: none;
}

.override-row {
  display: grid;
  grid-template-columns: minmax(118px, 0.55fr) minmax(0, 2.2fr) auto;
  align-items: start;
  gap: 10px 16px;
  padding: 12px 0;
  border-bottom: 1px solid #e8eee9;
  min-width: 0;
}

.override-row:last-child {
  padding-bottom: 2px;
  border-bottom: 0;
}

.override-row__model {
  min-width: 0;
  padding-top: 1px;
}

.override-model-label {
  display: block;
  margin-bottom: 2px;
  color: var(--muted-2);
  font-size: 9.5px;
  letter-spacing: 0.03em;
}

.override-row__model strong {
  display: block;
  color: var(--ink);
  font-size: 13px;
  font-weight: 600;
  line-height: 1.45;
  overflow-wrap: anywhere;
}

.override-row__body {
  min-width: 0;
}

.override-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.override-chip {
  display: inline-flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px;
  min-height: 23px;
  padding: 2px 7px;
  color: var(--muted);
  background: var(--surface-2);
  border: 1px solid #e0e8e2;
  border-radius: 3px;
  font-size: 10px;
  line-height: 1.45;
  overflow-wrap: anywhere;
}

.override-chip strong {
  color: var(--ink-2);
  font-size: 10.5px;
  font-weight: 600;
}

.override-chip--inherit {
  color: var(--muted-2);
  background: transparent;
  border-style: dashed;
}

.override-meta {
  margin-top: 5px;
  color: var(--muted-2);
  font-size: 9.5px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.override-row__actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 2px;
  padding-top: 5px;
}

/* Shared dialogs: teleported to body, so the modal shell is styled globally under a unique overlay class. */
.dialog-head {
  display: flex;
  align-items: center;
  gap: 11px;
  min-width: 0;
}

.dialog-head__mark {
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  width: 36px;
  height: 36px;
  color: var(--aqua);
  background: var(--aqua-soft);
  border-radius: 6px;
}

.dialog-head__mark svg {
  width: 17px;
  height: 17px;
}

.dialog-head__mark--param {
  color: var(--aqua);
  background: var(--aqua-soft);
}

.dialog-head__mark--severity {
  color: var(--amber-deep);
  background: var(--amber-soft);
}

.dialog-head__mark--add,
.dialog-head__mark--edit {
  color: #146f66;
  background: var(--aqua-soft);
}

.dialog-head__mark--danger {
  color: #a43a2a;
  background: var(--coral-soft);
}

.dialog-head__copy {
  min-width: 0;
}

.dialog-head__kicker {
  margin: 0 0 3px;
  color: var(--aqua);
  font-family: var(--font-display);
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.14em;
  line-height: 1.2;
}

.dialog-head h2 {
  margin: 0;
  color: var(--text);
  font-family: var(--font-display);
  font-size: 19px;
  font-weight: 700;
  line-height: 1.3;
  letter-spacing: 0.005em;
  overflow-wrap: anywhere;
}

.dialog-body {
  min-width: 0;
}

.rule-context {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  min-width: 0;
}

.context-rule {
  color: var(--ink-2);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.context-key {
  display: inline-flex;
  align-items: center;
  min-height: 21px;
  padding: 1px 6px;
  color: var(--muted);
  background: var(--surface-2);
  border: 1px solid #e1e9e3;
  border-radius: 2px;
  font-family: var(--font-mono);
  font-size: 9.5px;
  line-height: 1.4;
  overflow-wrap: anywhere;
}

.dialog-desc {
  margin: 6px 0 0;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.constraint-strip {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  margin-top: 12px;
  overflow: hidden;
  background: var(--surface-2);
  border: 1px solid #e0e8e2;
  border-radius: 4px;
}

.constraint-strip > div {
  min-width: 0;
  padding: 8px 10px;
  border-left: 1px solid #e0e8e2;
}

.constraint-strip > div:first-child {
  border-left: 0;
}

.constraint-strip span {
  display: block;
  margin-bottom: 2px;
  color: var(--muted-2);
  font-size: 9px;
  line-height: 1.4;
}

.constraint-strip strong {
  display: block;
  color: var(--text);
  font-size: 11px;
  font-weight: 600;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.dialog-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  margin-top: 13px;
}

.dialog-field__label {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px;
  color: var(--text);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.45;
}

.dialog-field__label small {
  color: var(--muted-2);
  font-size: 10px;
  font-weight: 400;
}

.number-input-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.number-input-wrap .el-input {
  flex: 1;
  min-width: 0;
}

.number-input-unit {
  flex: 0 0 auto;
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 10.5px;
  white-space: nowrap;
}

.dialog-field :deep(.el-input__wrapper),
.override-field :deep(.el-input__wrapper) {
  min-height: 40px;
  background: var(--surface-2);
  box-shadow: 0 0 0 1px transparent inset;
}

.dialog-field :deep(.el-input__wrapper.is-focus),
.override-field :deep(.el-input__wrapper.is-focus) {
  background: var(--surface);
  box-shadow: 0 0 0 1px var(--aqua) inset;
}

.dialog-field :deep(.el-input.is-disabled .el-input__wrapper),
.override-field :deep(.el-input.is-disabled .el-input__wrapper) {
  background: #eef2ee;
  box-shadow: 0 0 0 1px var(--line) inset;
}

.mono-input :deep(.el-input__inner),
.override-field :deep(.el-input__inner) {
  font-family: var(--font-mono);
  letter-spacing: 0.01em;
}

.dialog-field__hint {
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.65;
}

.dialog-error {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  margin-top: 11px;
  padding: 9px 11px;
  color: #8e3c2e;
  background: var(--coral-soft);
  border: 1px solid rgba(216, 90, 70, 0.22);
  border-radius: 3px;
  font-size: 11.5px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.dialog-error > svg {
  flex: 0 0 auto;
  width: 14px;
  height: 14px;
  margin-top: 2px;
}

.dialog-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 8px;
}

.dialog-actions .btn {
  height: 37px;
}

.btn--danger {
  color: #fff8f4;
  background: #b94735;
  border-color: #b94735;
}

.btn--danger:hover:not(:disabled) {
  background: #a53a2a;
  border-color: #a53a2a;
}

.mini-spinner {
  width: 12px;
  height: 12px;
  border: 1.5px solid currentColor;
  border-right-color: transparent;
  border-radius: 50%;
  animation: rules-spin 0.75s linear infinite;
}

@keyframes rules-spin {
  to {
    transform: rotate(360deg);
  }
}

.severity-choices {
  display: flex;
  flex-direction: column;
  gap: 7px;
  margin-top: 12px;
}

.severity-choice {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  padding: 9px 11px;
  background: var(--surface-2);
  border: 1px solid #e0e8e2;
  border-radius: 4px;
  cursor: pointer;
  transition: border-color 0.16s ease, background-color 0.16s ease;
}

.severity-choice:hover {
  border-color: var(--line-strong);
  background: var(--surface);
}

.severity-choice.is-selected {
  background: #f2faf7;
  border-color: var(--aqua);
  box-shadow: 0 0 0 1px var(--aqua) inset;
}

.severity-choice input {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
}

.severity-choice:has(input:focus-visible) {
  outline: 2px solid var(--amber);
  outline-offset: 2px;
}

.severity-choice__dot {
  flex: 0 0 auto;
  width: 11px;
  height: 11px;
  border: 2px solid currentColor;
  border-radius: 50%;
  background: transparent;
}

.severity-choice.is-selected .severity-choice__dot {
  background: currentColor;
  box-shadow: inset 0 0 0 2px var(--surface);
}

.severity-choice--info {
  color: var(--aqua);
}

.severity-choice--warning {
  color: var(--amber-deep);
}

.severity-choice--critical {
  color: var(--coral);
}

.severity-choice__copy {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
}

.severity-choice__copy strong {
  color: var(--text);
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.4;
}

.severity-choice__copy small {
  color: var(--muted);
  font-size: 10px;
  line-height: 1.5;
}

.severity-choice__key {
  flex: 0 0 auto;
  color: var(--muted-2);
  font-size: 9px;
}

.override-model-field {
  margin-top: 12px;
}

.override-fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 14px;
  margin-top: 13px;
}

.override-field {
  min-width: 0;
}

.override-field__head {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin-bottom: 5px;
}

.override-field__label {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 5px;
  color: var(--text);
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.45;
}

.override-field__label code {
  color: var(--muted-2);
  font-family: var(--font-mono);
  font-size: 9px;
  font-weight: 400;
}

.override-field__inherit {
  color: var(--muted-2);
  font-size: 9.5px;
  line-height: 1.5;
}

.override-field__meta {
  margin: 4px 0 0;
  color: var(--muted);
  font-size: 9.5px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.override-dialog__note {
  margin: 11px 0 0;
  padding: 8px 10px;
  color: var(--muted);
  background: var(--surface-2);
  border: 1px solid #e5ece7;
  border-radius: 3px;
  font-size: 10px;
  line-height: 1.65;
}

.delete-copy {
  margin: 0;
  color: var(--text);
  font-size: 12.5px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.delete-copy strong {
  color: var(--ink);
  font-weight: 600;
}

.delete-summary {
  margin-top: 10px;
  padding: 9px 10px;
  background: var(--surface-2);
  border: 1px solid #e1e9e3;
  border-radius: 4px;
}

.delete-hint {
  margin: 10px 0 0;
  color: var(--muted);
  font-size: 11px;
  line-height: 1.7;
}

:global(.alert-rule-overlay .el-dialog) {
  max-width: calc(100vw - 24px);
  padding: 0;
  overflow: hidden;
  background: var(--surface);
  border: 1px solid rgba(204, 216, 209, 0.9);
  border-radius: 8px;
  box-shadow: 0 24px 64px rgba(6, 26, 31, 0.24);
}

:global(.alert-rule-overlay .el-dialog .el-dialog__header) {
  margin: 0;
  padding: 16px 56px 13px 22px;
  border-bottom: 1px solid var(--line);
}

:global(.alert-rule-overlay .el-dialog .el-dialog__body) {
  max-height: calc(88vh - 152px);
  padding: 14px 22px 7px;
  overflow-y: auto;
}

:global(.alert-rule-overlay .el-dialog .el-dialog__footer) {
  padding: 12px 22px 17px;
  border-top: 1px solid #e6ede8;
}

:global(.alert-rule-overlay .el-dialog .el-dialog__headerbtn) {
  top: 11px;
  right: 9px;
  width: 34px;
  height: 34px;
  border-radius: 4px;
}

:global(.alert-rule-overlay .el-dialog .el-dialog__headerbtn .el-dialog__close) {
  color: var(--muted);
}

:global(.alert-rule-overlay .el-dialog .el-dialog__headerbtn:hover .el-dialog__close) {
  color: var(--text);
}

@media (max-width: 860px) {
  .rule-controls {
    flex: 1 1 100%;
    flex-direction: row;
    flex-wrap: wrap;
    gap: 7px 20px;
    width: 100%;
  }

  .rule-control {
    flex: 1 1 190px;
  }

  .override-row {
    grid-template-columns: minmax(110px, 0.6fr) minmax(0, 1.6fr) auto;
  }
}

@media (max-width: 700px) {
  .value-row,
  .value-row--readonly {
    grid-template-columns: minmax(0, 1fr) auto;
    column-gap: 10px;
    row-gap: 8px;
    padding: 11px 4px;
  }

  .values-head {
    display: none;
  }

  .value-row:first-child {
    border-top: 0;
  }

  .value-info {
    grid-column: 1 / -1;
  }

  .value-current {
    text-align: left;
  }

  .value-row--readonly .value-current {
    grid-column: 1 / -1;
  }

  .value-action {
    grid-column: 2;
    grid-row: 2;
    justify-self: end;
  }

  .override-row {
    grid-template-columns: minmax(0, 1fr) auto;
    row-gap: 7px;
  }

  .override-row__body {
    grid-column: 1 / -1;
    grid-row: 2;
  }

  .override-row__actions {
    grid-column: 2;
    grid-row: 1;
    padding-top: 2px;
  }

  .override-row__actions .mini-edit,
  .override-row__actions .mini-delete {
    padding: 0 4px;
  }

  .rule-foot__note {
    width: 100%;
    margin-left: 0;
  }
}

@media (max-width: 560px) {
  .rules-head h2 {
    font-size: 20px;
  }

  .rule-card,
  .override-panel {
    padding-left: 14px;
    padding-right: 14px;
  }

  .rule-card {
    padding-top: 14px;
  }

  .rule-card__head {
    gap: 11px;
  }

  .rule-card h3 {
    font-size: 18px;
  }

  .rule-controls {
    gap: 5px 12px;
    padding: 6px 8px;
  }

  .rule-control {
    flex-basis: 100%;
  }

  .values-head,
  .value-row {
    padding-left: 2px;
    padding-right: 2px;
  }

  .rule-foot {
    padding-left: 2px;
    padding-right: 2px;
  }

  .override-panel {
    padding-bottom: 14px;
  }

  .override-head__tools {
    width: 100%;
  }

  .override-add {
    flex: 1;
  }

  .override-empty {
    align-items: flex-start;
  }

  .override-row {
    grid-template-columns: minmax(0, 1fr);
    gap: 6px;
    padding: 12px 0;
  }

  .override-row__body {
    grid-column: 1;
    grid-row: 2;
  }

  .override-row__actions {
    grid-column: 1;
    grid-row: 3;
    justify-content: flex-start;
    padding-top: 2px;
  }

  .override-row__actions .mini-edit,
  .override-row__actions .mini-delete {
    padding: 0 7px;
  }

  .rules-error {
    align-items: flex-start;
    flex-direction: column;
  }

  .rules-error .btn {
    margin-left: 0;
  }

  .override-fields {
    grid-template-columns: 1fr;
    gap: 11px;
  }

  .dialog-actions .btn {
    flex: 1;
  }

  .severity-choice__key {
    display: none;
  }

  :global(.alert-rule-overlay .el-dialog) {
    max-width: calc(100vw - 20px);
    margin-top: 4vh !important;
  }

  :global(.alert-rule-overlay .el-dialog .el-dialog__header) {
    padding: 14px 48px 11px 16px;
  }

  :global(.alert-rule-overlay .el-dialog .el-dialog__body) {
    max-height: calc(90vh - 138px);
    padding: 12px 16px 5px;
  }

  :global(.alert-rule-overlay .el-dialog .el-dialog__footer) {
    padding: 11px 16px 14px;
  }

  .dialog-head {
    gap: 9px;
  }

  .dialog-head__mark {
    width: 33px;
    height: 33px;
  }

  .dialog-head h2 {
    font-size: 17px;
  }

  .constraint-strip > div {
    padding: 7px 7px;
  }

  .constraint-strip strong {
    font-size: 10px;
  }
}

@media (max-width: 400px) {
  .rule-control__value {
    gap: 4px;
  }

  .override-chip {
    font-size: 9.5px;
  }

  .override-chip strong {
    font-size: 10px;
  }
}
</style>
