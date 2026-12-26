<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Hide, WarningFilled } from '@element-plus/icons-vue'

import StatusPill from '@/components/StatusPill.vue'
import type { Tone } from '@/lib/status'

interface AlertActionTarget {
  id: number
  rule_name: string
  entity_label: string
  severity: string
  severity_label: string
  status_label: string
  message: string
}

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    mode: 'ignore' | 'resolve'
    alert: AlertActionTarget | null
    loading?: boolean
    error?: string
  }>(),
  { loading: false, error: '' },
)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  submit: [reason: string | undefined]
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})

const reason = ref('')
const localError = ref('')

const dialogTitle = computed(() => (props.mode === 'ignore' ? '忽略告警' : '手动关闭告警'))
const displayError = computed(() => localError.value || props.error)

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      reason.value = ''
      localError.value = ''
    }
  },
)

function severityTone(severity: string): Tone {
  if (severity === 'critical') return 'bad'
  if (severity === 'warning') return 'warn'
  if (severity === 'info') return 'info'
  return 'muted'
}

function submit() {
  if (props.loading) return
  if (props.mode === 'ignore') {
    const text = reason.value.trim()
    if (text.length > 200) {
      localError.value = '忽略原因不能超过 200 个字符'
      return
    }
    localError.value = ''
    emit('submit', text || undefined)
    return
  }
  localError.value = ''
  emit('submit', undefined)
}

function close() {
  if (!props.loading) visible.value = false
}
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="dialogTitle"
    width="520px"
    top="12vh"
    append-to-body
    destroy-on-close
    modal-class="alert-action-overlay"
    :close-on-click-modal="!loading"
    :close-on-press-escape="!loading"
    :show-close="!loading"
  >
    <template #header>
      <div class="action-head">
        <span
          class="action-head__mark"
          :class="mode === 'ignore' ? 'action-head__mark--ignore' : 'action-head__mark--resolve'"
          aria-hidden="true"
        >
          <Hide v-if="mode === 'ignore'" />
          <WarningFilled v-else />
        </span>
        <div class="action-head__copy">
          <p class="action-head__kicker">{{ mode === 'ignore' ? 'IGNORE ALERT' : 'RESOLVE ALERT' }}</p>
          <h2>{{ dialogTitle }}</h2>
        </div>
      </div>
    </template>

    <div v-if="alert" class="action-body">
      <div class="action-target">
        <div class="action-target__badges">
          <StatusPill :tone="severityTone(alert.severity)" :label="alert.severity_label" />
          <span class="action-target__state">{{ alert.status_label }}</span>
          <span class="action-target__id mono">#{{ alert.id }}</span>
        </div>
        <strong class="action-target__rule">{{ alert.rule_name }}</strong>
        <span class="action-target__entity">{{ alert.entity_label }}</span>
        <p class="action-target__message">{{ alert.message }}</p>
      </div>

      <template v-if="mode === 'ignore'">
        <label class="action-field">
          <span class="action-field__label">
            忽略原因
            <small>可选 · 最多 200 字</small>
          </span>
          <el-input
            v-model="reason"
            type="textarea"
            :rows="3"
            maxlength="200"
            show-word-limit
            resize="none"
            :disabled="loading"
            placeholder="例如：计划内割接 / 已知光衰，稍后处理"
            aria-label="忽略原因（可选）"
            @input="localError = ''"
          />
          <span class="action-field__hint">
            原因会连同操作人与时间记录在告警信息中；忽略后若触发条件恢复，告警仍会自动关闭。
          </span>
        </label>
      </template>

      <div v-else class="action-explain">
        <p class="action-explain__lead">确认手动关闭这条告警吗？</p>
        <ul>
          <li>关闭后会记录操作人、时间以及“手动关闭”的恢复方式。</li>
          <li>只要触发条件仍然存在，不会立即重复生成同一条告警；条件恢复后再次出现才会重新告警。</li>
        </ul>
      </div>

      <div v-if="displayError" class="action-error" role="alert">
        <WarningFilled aria-hidden="true" />
        <span>{{ displayError }}</span>
      </div>
    </div>

    <template #footer>
      <div class="action-footer">
        <button class="btn btn--line" type="button" :disabled="loading" @click="close">取消</button>
        <button
          class="btn action-confirm"
          :class="mode === 'ignore' ? 'btn--primary' : 'btn--danger'"
          type="button"
          :disabled="loading || !alert"
          @click="submit"
        >
          <span v-if="loading" class="mini-spinner" aria-hidden="true"></span>
          <template v-if="mode === 'ignore'">
            {{ loading ? '正在忽略…' : '确认忽略' }}
          </template>
          <template v-else>
            {{ loading ? '正在关闭…' : '确认关闭' }}
          </template>
        </button>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.action-head {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.action-head__mark {
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  width: 38px;
  height: 38px;
  border-radius: 6px;
}

.action-head__mark svg {
  width: 18px;
  height: 18px;
}

.action-head__mark--ignore {
  color: var(--amber-deep);
  background: var(--amber-soft);
}

.action-head__mark--resolve {
  color: #a43a2a;
  background: var(--coral-soft);
}

.action-head__copy {
  min-width: 0;
}

.action-head__kicker {
  margin: 0 0 3px;
  color: var(--aqua);
  font-family: var(--font-display);
  font-size: 9.5px;
  font-weight: 600;
  letter-spacing: 0.14em;
  line-height: 1.2;
}

.action-head h2 {
  margin: 0;
  color: var(--text);
  font-family: var(--font-display);
  font-size: 20px;
  font-weight: 700;
  line-height: 1.2;
  letter-spacing: 0.01em;
}

.action-body {
  min-width: 0;
}

.action-target {
  min-width: 0;
  padding: 12px 13px;
  background: var(--surface-2);
  border: 1px solid #dfe8e1;
  border-radius: 4px;
}

.action-target__badges {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 7px;
}

.action-target__state {
  display: inline-flex;
  align-items: center;
  min-height: 22px;
  padding: 2px 8px;
  color: var(--muted);
  background: #edf2ed;
  border: 1px solid var(--line);
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.2;
  white-space: nowrap;
}

.action-target__id {
  color: var(--muted-2);
  font-size: 10px;
}

.action-target__rule {
  display: block;
  color: var(--text);
  font-family: var(--font-display);
  font-size: 15px;
  font-weight: 700;
  line-height: 1.35;
  overflow-wrap: anywhere;
}

.action-target__entity {
  display: block;
  margin-top: 2px;
  color: var(--ink-2);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.action-target__message {
  margin: 7px 0 0;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.action-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 14px;
  min-width: 0;
}

.action-field__label {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px;
  color: var(--text);
  font-size: 12px;
  font-weight: 600;
}

.action-field__label small {
  color: var(--muted-2);
  font-size: 10px;
  font-weight: 400;
}

.action-field :deep(.el-textarea__inner) {
  min-height: 88px !important;
  padding: 9px 11px 24px;
  color: var(--text);
  background: var(--surface-2);
  border-radius: var(--radius-sm);
  box-shadow: 0 0 0 1px var(--line) inset;
  font-family: var(--font-body);
  font-size: 12.5px;
  line-height: 1.65;
  resize: none;
}

.action-field :deep(.el-textarea__inner:hover) {
  box-shadow: 0 0 0 1px var(--line-strong) inset;
}

.action-field :deep(.el-textarea__inner:focus) {
  background: var(--surface);
  box-shadow: 0 0 0 1px var(--aqua) inset;
}

.action-field :deep(.el-input__count) {
  right: 9px;
  bottom: 6px;
  color: var(--muted-2);
  background: transparent;
  font-size: 9.5px;
  line-height: 1.4;
}

.action-field__hint {
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.65;
}

.action-explain {
  margin-top: 14px;
  padding: 11px 12px;
  background: var(--amber-soft);
  border: 1px solid rgba(184, 116, 16, 0.2);
  border-radius: 4px;
}

.action-explain__lead {
  margin: 0;
  color: #744509;
  font-size: 12.5px;
  font-weight: 600;
}

.action-explain ul {
  margin: 6px 0 0;
  padding-left: 17px;
  color: #7e5215;
  font-size: 11.5px;
  line-height: 1.7;
}

.action-explain li + li {
  margin-top: 2px;
}

.action-error {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  margin-top: 12px;
  padding: 9px 11px;
  color: #8e3c2e;
  background: var(--coral-soft);
  border: 1px solid rgba(216, 90, 70, 0.22);
  border-radius: 3px;
  font-size: 11.5px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.action-error > svg {
  flex: 0 0 auto;
  width: 14px;
  height: 14px;
  margin-top: 2px;
}

.action-footer {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 8px;
}

.action-footer .btn {
  height: 37px;
}

.action-confirm {
  min-width: 112px;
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
  animation: action-spin 0.75s linear infinite;
}

@keyframes action-spin {
  to {
    transform: rotate(360deg);
  }
}

:global(.alert-action-overlay .el-dialog) {
  max-width: calc(100vw - 24px);
  padding: 0;
  overflow: hidden;
  background: var(--surface);
  border: 1px solid rgba(204, 216, 209, 0.9);
  border-radius: 8px;
  box-shadow: 0 24px 64px rgba(6, 26, 31, 0.24);
}

:global(.alert-action-overlay .el-dialog .el-dialog__header) {
  margin: 0;
  padding: 18px 56px 14px 22px;
  border-bottom: 1px solid var(--line);
}

:global(.alert-action-overlay .el-dialog .el-dialog__body) {
  padding: 16px 22px 4px;
}

:global(.alert-action-overlay .el-dialog .el-dialog__footer) {
  padding: 14px 22px 18px;
  border-top: 1px solid #e6ede8;
}

:global(.alert-action-overlay .el-dialog .el-dialog__headerbtn) {
  top: 13px;
  right: 10px;
  width: 34px;
  height: 34px;
  border-radius: 4px;
}

:global(.alert-action-overlay .el-dialog .el-dialog__headerbtn .el-dialog__close) {
  color: var(--muted);
}

:global(.alert-action-overlay .el-dialog .el-dialog__headerbtn:hover .el-dialog__close) {
  color: var(--text);
}

@media (max-width: 560px) {
  :global(.alert-action-overlay .el-dialog) {
    max-width: calc(100vw - 20px);
    margin-top: 8vh !important;
  }

  :global(.alert-action-overlay .el-dialog .el-dialog__header) {
    padding: 15px 48px 12px 16px;
  }

  :global(.alert-action-overlay .el-dialog .el-dialog__body) {
    padding: 13px 16px 2px;
  }

  :global(.alert-action-overlay .el-dialog .el-dialog__footer) {
    padding: 12px 16px 15px;
  }

  .action-head {
    gap: 10px;
  }

  .action-head__mark {
    width: 34px;
    height: 34px;
  }

  .action-head h2 {
    font-size: 18px;
  }

  .action-target {
    padding: 10px 11px;
  }

  .action-footer .btn {
    flex: 1;
  }
}
</style>
