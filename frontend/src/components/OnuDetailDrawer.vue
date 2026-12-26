<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Close, WarningFilled } from '@element-plus/icons-vue'

import StatusPill from '@/components/StatusPill.vue'
import { ApiError, errorText, fetchOnuDetail } from '@/api'
import type { OnuDetail, OnuEvent } from '@/api/types'
import {
  formatDateTime,
  formatDbm,
  formatDistance,
  formatRelative,
  onuLocation,
  ponLabel,
} from '@/lib/format'
import { onuStateMeta, sourceLabel, type Tone } from '@/lib/status'
import { useAuthStore } from '@/stores/auth'

const props = defineProps<{
  modelValue: boolean
  onuId: number | null
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
}>()

const router = useRouter()
const auth = useAuthStore()

const detail = ref<OnuDetail | null>(null)
const loading = ref(false)
const error = ref('')

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})

const state = computed(() =>
  detail.value ? onuStateMeta(detail.value.online_state) : { label: '—', tone: 'muted' as Tone },
)
const stateHint = computed(() => {
  if (!detail.value) return ''
  return detail.value.online_state === 'online'
    ? '当前在线，周期轮询中'
    : detail.value.online_state === 'offline'
      ? '当前离线；光功率与距离可能暂无有效读数'
      : '状态未知，等待下一次轮询'
})

function eventTone(event: OnuEvent): Tone {
  return onuStateMeta(event.to_state).tone
}

function fromLabel(event: OnuEvent): string {
  return event.from_state === 'unknown' ? '未知' : onuStateMeta(event.from_state).label
}

function toLabel(event: OnuEvent): string {
  return onuStateMeta(event.to_state).label
}

async function load(id: number) {
  loading.value = true
  error.value = ''
  try {
    detail.value = await fetchOnuDetail(id)
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      auth.clear()
      emit('update:modelValue', false)
      await router.replace({ name: 'login' })
      return
    }
    error.value = errorText(err)
  } finally {
    loading.value = false
  }
}

function retry() {
  if (props.onuId !== null) void load(props.onuId)
}

watch(
  () => [props.modelValue, props.onuId] as const,
  ([open, id]) => {
    if (!open || id === null) return
    if (!detail.value || detail.value.id !== id) detail.value = null
    void load(id)
  },
  { immediate: true },
)
</script>

<template>
  <el-drawer
    v-model="visible"
    direction="rtl"
    size="min(470px, 100vw)"
    :with-header="false"
    :append-to-body="true"
    class="onu-drawer"
    aria-label="ONU 详情"
  >
    <div class="drawer">
      <header class="drawer__head">
        <div>
          <p class="drawer__kicker">ONU 详情</p>
          <p v-if="detail" class="drawer__id mono">{{ detail.sn }}</p>
        </div>
        <button
          class="drawer__close"
          type="button"
          aria-label="关闭 ONU 详情"
          title="关闭"
          @click="visible = false"
        >
          <Close />
        </button>
      </header>

      <div v-if="loading && !detail" class="drawer__body">
        <div class="skeleton" style="height: 92px"></div>
        <div class="skeleton" style="height: 148px; margin-top: 16px"></div>
        <div class="skeleton" style="height: 180px; margin-top: 16px"></div>
      </div>

      <div v-else-if="error && !detail" class="drawer__body">
        <div class="drawer__error" role="alert">
          <WarningFilled aria-hidden="true" />
          <div>
            <strong>读取 ONU 详情失败</strong>
            <p>{{ error }}</p>
            <button class="btn btn--line" type="button" @click="retry">重试</button>
          </div>
        </div>
      </div>

      <div v-else-if="detail" class="drawer__body">
        <div class="onu-head">
          <div class="onu-head__copy">
            <p class="onu-head__loc">{{ ponLabel(detail.board_slot, detail.port_no) }} · ONU {{ detail.onu_id }}</p>
            <h2>{{ detail.description || '未命名 ONU' }}</h2>
            <p class="onu-head__sn mono">{{ detail.sn }}</p>
          </div>
          <StatusPill :tone="state.tone" :label="state.label" />
        </div>
        <p class="onu-state-hint">{{ stateHint }}</p>

        <section class="optics" aria-label="光功率读数">
          <div class="optic">
            <span class="optic__label">ONU 收光 <i>Rx</i></span>
            <strong>{{ formatDbm(detail.rx_dbm) }}</strong>
            <small>下行光功率</small>
          </div>
          <div class="optic optic--olt">
            <span class="optic__label">OLT 收光 <i>Rx</i></span>
            <strong>{{ formatDbm(detail.olt_rx_dbm) }}</strong>
            <small>PON 口上行接收</small>
          </div>
          <div class="optic">
            <span class="optic__label">ONU 发光 <i>Tx</i></span>
            <strong>{{ formatDbm(detail.tx_dbm) }}</strong>
            <small>上行发射功率</small>
          </div>
        </section>

        <dl class="facts">
          <div>
            <dt>位置</dt>
            <dd>{{ onuLocation(detail.board_slot, detail.port_no, detail.onu_id) }}</dd>
          </div>
          <div>
            <dt>设备型号</dt>
            <dd>{{ detail.model || '—' }}</dd>
          </div>
          <div>
            <dt>测距距离</dt>
            <dd>{{ formatDistance(detail.distance_m) }}</dd>
          </div>
          <div>
            <dt>状态</dt>
            <dd>{{ state.label }}</dd>
          </div>
          <div>
            <dt>最后状态变化</dt>
            <dd>
              {{ formatDateTime(detail.last_state_change_at) }}
              <small v-if="detail.last_state_change_at">{{ formatRelative(detail.last_state_change_at) }}</small>
            </dd>
          </div>
          <div>
            <dt>最后在线</dt>
            <dd>
              {{ formatDateTime(detail.last_seen_at) }}
              <small v-if="detail.last_seen_at">{{ formatRelative(detail.last_seen_at) }}</small>
            </dd>
          </div>
        </dl>

        <section class="events" aria-labelledby="events-title">
          <div class="events__head">
            <h3 id="events-title">状态变化记录</h3>
            <span>{{ detail.events.length }} 条</span>
          </div>
          <ol v-if="detail.events.length" class="timeline">
            <li v-for="(event, index) in detail.events" :key="`${event.changed_at}-${index}`" class="timeline__item">
              <span class="timeline__dot" :class="`timeline__dot--${eventTone(event)}`" aria-hidden="true"></span>
              <div class="timeline__copy">
                <p>
                  <span>{{ fromLabel(event) }}</span>
                  <i aria-hidden="true">→</i>
                  <strong>{{ toLabel(event) }}</strong>
                </p>
                <time>{{ formatDateTime(event.changed_at) }}</time>
                <small>{{ sourceLabel(event.source) }}</small>
              </div>
            </li>
          </ol>
          <p v-else class="events__empty">暂无状态变化记录。</p>
        </section>
      </div>
    </div>
  </el-drawer>
</template>

<style scoped>
.drawer {
  display: flex;
  flex-direction: column;
  min-height: 100%;
  color: var(--text);
  background: var(--surface);
}

.drawer__head {
  position: sticky;
  top: 0;
  z-index: 2;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 21px 24px 16px;
  background: var(--surface);
  border-bottom: 1px solid var(--line);
}

.drawer__kicker {
  margin: 0 0 3px;
  color: var(--aqua);
  font-family: var(--font-display);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.1em;
}

.drawer__id {
  margin: 0;
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 11px;
}

.drawer__close {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  flex: 0 0 auto;
  color: var(--muted);
  background: transparent;
  border: 1px solid var(--line);
  border-radius: 3px;
  cursor: pointer;
}

.drawer__close:hover {
  color: var(--text);
  border-color: var(--line-strong);
}

.drawer__close svg {
  width: 15px;
  height: 15px;
}

.drawer__body {
  padding: 23px 24px 34px;
}

.drawer__error {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 14px;
  color: #8e3c2e;
  background: var(--coral-soft);
  border: 1px solid rgba(216, 90, 70, 0.2);
  border-radius: 4px;
}

.drawer__error > svg {
  width: 16px;
  height: 16px;
  flex: 0 0 auto;
  margin-top: 2px;
}

.drawer__error strong {
  display: block;
  font-size: 13px;
}

.drawer__error p {
  margin: 4px 0 12px;
  font-size: 11.5px;
  line-height: 1.6;
}

.onu-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.onu-head__copy {
  min-width: 0;
}

.onu-head__loc {
  margin: 0 0 8px;
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 10.5px;
}

.onu-head h2 {
  margin: 0 0 7px;
  font-family: var(--font-display);
  font-size: 27px;
  font-weight: 700;
  line-height: 1.2;
  overflow-wrap: anywhere;
}

.onu-head__sn {
  margin: 0;
  color: var(--muted);
  font-size: 11.5px;
  overflow-wrap: anywhere;
}

.onu-state-hint {
  margin: 12px 0 0;
  padding: 9px 11px;
  color: var(--muted);
  background: var(--surface-2);
  border-left: 2px solid var(--line-strong);
  font-size: 11.5px;
  line-height: 1.55;
}

.optics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  margin-top: 20px;
  padding: 16px 15px 14px;
  color: #eef5ef;
  background:
    radial-gradient(circle at 100% 0%, rgba(122, 223, 209, 0.12), transparent 45%),
    var(--ink);
  border-radius: var(--radius-md);
}

.optic {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 0 12px;
  border-left: 1px solid rgba(255, 255, 255, 0.13);
}

.optic:first-child {
  padding-left: 0;
  border-left: 0;
}

.optic:last-child {
  padding-right: 0;
}

.optic__label {
  color: rgba(238, 245, 239, 0.57);
  font-size: 10.5px;
  white-space: nowrap;
}

.optic__label i {
  margin-left: 3px;
  color: rgba(238, 245, 239, 0.36);
  font-family: var(--font-display);
  font-size: 9px;
  font-style: normal;
  letter-spacing: 0.05em;
}

.optic strong {
  margin: 12px 0 4px;
  color: #f3f8f2;
  font-family: var(--font-display);
  font-size: 22px;
  font-weight: 600;
  letter-spacing: -0.01em;
  line-height: 1;
  white-space: nowrap;
}

.optic--olt strong {
  color: #f3c372;
}

.optic small {
  color: rgba(238, 245, 239, 0.37);
  font-size: 9.5px;
}

.facts {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0 20px;
  margin: 19px 0 0;
  padding: 0 2px;
}

.facts > div {
  min-width: 0;
  padding: 10px 0;
  border-bottom: 1px solid #e2eae4;
}

.facts dt {
  margin-bottom: 4px;
  color: var(--muted);
  font-size: 10.5px;
}

.facts dd {
  margin: 0;
  color: var(--text);
  font-size: 12px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.facts dd small {
  display: inline-block;
  margin-left: 6px;
  color: var(--muted-2);
  font-size: 10px;
}

.events {
  margin-top: 24px;
}

.events__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  margin-bottom: 7px;
}

.events__head h3 {
  margin: 0;
  font-family: var(--font-display);
  font-size: 15px;
  font-weight: 600;
}

.events__head span {
  color: var(--muted);
  font-size: 10.5px;
}

.timeline {
  margin: 0;
  padding: 0;
  list-style: none;
}

.timeline__item {
  position: relative;
  display: flex;
  gap: 11px;
  padding: 10px 0;
  border-bottom: 1px solid #e2eae4;
}

.timeline__item:last-child {
  border-bottom: 0;
}

.timeline__dot {
  width: 7px;
  height: 7px;
  flex: 0 0 auto;
  margin-top: 6px;
  border-radius: 50%;
  background: var(--muted-2);
}

.timeline__dot--ok {
  background: var(--aqua);
  box-shadow: 0 0 0 4px rgba(36, 142, 133, 0.11);
}

.timeline__dot--bad {
  background: var(--coral);
  box-shadow: 0 0 0 4px rgba(216, 90, 70, 0.1);
}

.timeline__dot--warn {
  background: var(--amber);
}

.timeline__copy {
  min-width: 0;
}

.timeline__copy p {
  display: flex;
  align-items: center;
  gap: 5px;
  margin: 0 0 3px;
  color: var(--muted);
  font-size: 11.5px;
}

.timeline__copy p strong {
  color: var(--text);
  font-weight: 600;
}

.timeline__copy p i {
  color: var(--muted-2);
  font-style: normal;
}

.timeline__copy time {
  display: block;
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 10.5px;
}

.timeline__copy small {
  display: block;
  margin-top: 2px;
  color: var(--muted-2);
  font-size: 10px;
}

.events__empty {
  margin: 8px 0 0;
  padding: 14px 0;
  color: var(--muted);
  border-top: 1px solid #e2eae4;
  font-size: 11.5px;
}

@media (max-width: 420px) {
  .drawer__head {
    padding: 17px 16px 13px;
  }
  .drawer__body {
    padding: 18px 16px 28px;
  }
  .optics {
    padding: 14px 11px 12px;
  }
  .optic {
    padding: 0 8px;
  }
  .optic strong {
    font-size: 17px;
  }
  .facts {
    gap: 0 14px;
  }
}
</style>
