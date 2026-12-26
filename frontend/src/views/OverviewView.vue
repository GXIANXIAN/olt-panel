<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { ArrowRight, Check, WarningFilled } from '@element-plus/icons-vue'

import ChassisMap from '@/components/ChassisMap.vue'
import PageHeader from '@/components/PageHeader.vue'
import PonLane from '@/components/PonLane.vue'
import StatusPill from '@/components/StatusPill.vue'
import { ApiError, errorText, fetchOverview } from '@/api'
import type { FreshnessMeta, Overview } from '@/api/types'
import { useAutoRefresh } from '@/composables/useAutoRefresh'
import {
  formatDateTime,
  formatPercentInt,
  formatRelative,
  formatUptime,
  onuLocation,
} from '@/lib/format'
import { boardStatusMeta, deviceHealthMeta, onuStateMeta } from '@/lib/status'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const auth = useAuthStore()

const overview = ref<Overview | null>(null)
const loading = ref(true)
const refreshing = ref(false)
const error = ref('')

const device = computed(() => overview.value?.device ?? null)
const summary = computed(() => overview.value?.summary ?? null)
const boards = computed(() => overview.value?.boards ?? [])
const ports = computed(() => overview.value?.ports ?? [])
const ponPorts = computed(() => ports.value.filter((port) => port.port_type === 'pon'))
const offlineOnus = computed(() => overview.value?.offline_onus ?? [])
const abnormalBoards = computed(() =>
  boards.value.filter((board) => Boolean(board.board_type) && board.status !== 'normal'),
)

const meta = computed<FreshnessMeta | null>(() => {
  const value = device.value
  if (!value) return null
  return {
    last_poll_at: value.last_poll_at,
    last_success_at: value.last_success_at,
    data_stale: value.data_stale,
    stale_after_seconds: value.stale_after_seconds,
    poll_interval_seconds: value.poll_interval_seconds,
    device_status: value.status,
    poll_duration_ms: value.poll_duration_ms,
    last_error: value.last_error,
  }
})

const health = computed(() =>
  deviceHealthMeta(meta.value ?? { device_status: 'unknown', data_stale: true }),
)
const onlineRate = computed(() =>
  summary.value ? formatPercentInt(summary.value.onu_online, summary.value.onu_total) : 0,
)
const hasAttention = computed(
  () => offlineOnus.value.length > 0 || abnormalBoards.value.length > 0,
)
const subtitle = computed(() =>
  device.value
    ? `${device.value.name} · 最近一次轮询 ${formatDateTime(device.value.last_poll_at)}`
    : '单台 MA5608T 的实时快照',
)

async function load(silent = false) {
  if (silent) refreshing.value = true
  else if (!overview.value) loading.value = true
  try {
    const data = await fetchOverview()
    overview.value = data
    error.value = ''
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      auth.clear()
      await router.replace({ name: 'login' })
      return
    }
    error.value = errorText(err)
  } finally {
    loading.value = false
    refreshing.value = false
  }
}

function openSlot(slot: number) {
  void router.push({ name: 'boards', query: { slot: String(slot) } })
}

onMounted(() => void load(false))
useAutoRefresh(() => load(true), 15000)
</script>

<template>
  <div class="page">
    <PageHeader
      title="总览"
      :subtitle="subtitle"
      :meta="meta"
      :refreshing="refreshing || loading"
      @refresh="load(false)"
    />

    <div v-if="error && overview" class="inline-alert" role="alert">
      <WarningFilled aria-hidden="true" />
      <span>本次刷新失败：{{ error }}。以下保留最近一次成功的数据。</span>
      <button class="text-link" type="button" @click="load(false)">重试</button>
    </div>

    <template v-if="loading && !overview">
      <div class="overview-skeleton">
        <div class="skeleton" style="height: 304px"></div>
        <div class="skeleton" style="height: 142px; margin-top: 16px"></div>
        <div class="skeleton" style="height: 300px; margin-top: 20px"></div>
      </div>
    </template>

    <div v-else-if="!overview" class="state-block" role="alert">
      <div>
        <strong>暂时读不到设备数据</strong>
        <span>{{ error || '监控服务没有返回内容。' }}</span>
      </div>
      <button class="btn btn--line" type="button" @click="load(false)">重试</button>
    </div>

    <template v-else-if="device && summary">
      <section class="hero" aria-labelledby="hero-title">
        <div class="hero__main">
          <p class="hero__kicker">
            <span class="hero__kicker-line" aria-hidden="true"></span>
            <span>{{ device.name }}</span>
            <span class="hero__mode">{{ device.mode === 'mock' ? '模拟数据' : 'SNMP 采集' }}</span>
          </p>
          <div class="hero__identity">
            <h2 id="hero-title">{{ device.model || 'MA5608T' }}</h2>
            <div class="hero__state">
              <StatusPill :tone="health.tone" :label="health.label" />
              <span class="hero__state-note">监控采集中</span>
            </div>
          </div>
          <p class="hero__desc">
            {{ device.sys_descr || '华为 MA5608T 光线路终端' }} · 每 {{ device.poll_interval_seconds }} 秒读取一次设备、单板与光链路状态。
          </p>
          <dl class="hero__facts">
            <div>
              <dt>管理地址</dt>
              <dd class="mono">{{ device.mode === 'mock' ? 'mock://ma5608t' : device.host }}</dd>
            </div>
            <div>
              <dt>固件版本</dt>
              <dd>{{ device.firmware || '—' }}</dd>
            </div>
            <div>
              <dt>运行时长</dt>
              <dd>{{ formatUptime(device.uptime_seconds) }}</dd>
            </div>
            <div>
              <dt>设备位置</dt>
              <dd>{{ device.location || '—' }}</dd>
            </div>
          </dl>
        </div>

        <div class="hero__rack">
          <div class="rack__head">
            <span class="rack__title">机框 0</span>
            <span class="rack__meta">{{ summary.boards_present }} 块单板 · 点击槽位查看</span>
          </div>
          <ChassisMap :boards="boards" @select="openSlot" />
          <div class="rack__legend">
            <span><i class="legend-dot legend-dot--active"></i>主用</span>
            <span><i class="legend-dot legend-dot--ok"></i>正常</span>
            <span><i class="legend-dot legend-dot--bad"></i>异常</span>
            <span><i class="legend-dot legend-dot--empty"></i>空槽</span>
          </div>
        </div>
      </section>

      <section class="meter-bank" aria-label="运行概况">
        <div class="meter meter--onu">
          <span class="meter__label">ONU 在线</span>
          <div class="meter__value">
            <strong>{{ summary.onu_online }}</strong>
            <span>/ {{ summary.onu_total }}</span>
          </div>
          <div class="meter__bar" aria-hidden="true">
            <i :style="{ width: `${onlineRate}%` }"></i>
          </div>
          <span class="meter__note">{{ onlineRate }}% · 离线 {{ summary.onu_offline }} 台</span>
        </div>
        <div class="meter">
          <span class="meter__label">PON 口在线</span>
          <div class="meter__value">
            <strong>{{ summary.pon_up }}</strong>
            <span>/ {{ summary.pon_total }}</span>
          </div>
          <span class="meter__note">
            {{ summary.pon_total - summary.pon_up > 0 ? `${summary.pon_total - summary.pon_up} 个端口 Down` : '全部端口 Up' }}
          </span>
        </div>
        <div class="meter">
          <span class="meter__label">单板正常</span>
          <div class="meter__value">
            <strong>{{ summary.boards_normal }}</strong>
            <span>/ {{ summary.boards_present }}</span>
          </div>
          <span class="meter__note" :class="{ 'meter__note--alert': summary.boards_abnormal > 0 }">
            {{ summary.boards_abnormal > 0 ? `${summary.boards_abnormal} 块需关注` : '单板状态正常' }}
          </span>
        </div>
        <div class="meter">
          <span class="meter__label">本次轮询耗时</span>
          <div class="meter__value">
            <strong>{{ device.poll_duration_ms === 0 ? '< 1' : (device.poll_duration_ms ?? '—') }}</strong>
            <span>ms</span>
          </div>
          <span class="meter__note">周期 {{ device.poll_interval_seconds }} 秒 · 采集</span>
        </div>
      </section>

      <div class="overview-grid">
        <section class="pon-section" aria-labelledby="pon-title">
          <div class="section-head">
            <div>
              <h2 id="pon-title">PON 端口</h2>
              <p>各端口在线 ONU 与链路状态，点击进入对应 ONU 列表。</p>
            </div>
            <RouterLink class="text-link" :to="{ name: 'boards' }">查看机框与端口</RouterLink>
          </div>
          <div v-if="ponPorts.length" class="pon-grid">
            <PonLane v-for="port in ponPorts" :key="port.id" :port="port" />
          </div>
          <p v-else class="empty-note">当前没有发现 PON 端口。</p>
        </section>

        <aside class="attention" aria-labelledby="attention-title">
          <div class="section-head">
            <div>
              <h2 id="attention-title">需关注</h2>
              <p>离线 ONU 与异常单板</p>
            </div>
          </div>

          <template v-if="hasAttention">
            <div v-if="abnormalBoards.length" class="attention__group">
              <h3 class="attention__heading">单板 <span>{{ abnormalBoards.length }}</span></h3>
              <RouterLink
                v-for="board in abnormalBoards"
                :key="board.id"
                class="attention__row"
                :to="{ name: 'boards', query: { slot: String(board.slot) } }"
              >
                <span class="attention__icon attention__icon--bad" aria-hidden="true">
                  <WarningFilled />
                </span>
                <span class="attention__copy">
                  <strong>{{ board.board_type }} <em>槽位 {{ board.slot }}</em></strong>
                  <small>{{ boardStatusMeta(board.status).label }} · {{ board.board_desc || '单板状态异常' }}</small>
                </span>
                <ArrowRight class="attention__arrow" aria-hidden="true" />
              </RouterLink>
            </div>

            <div v-if="offlineOnus.length" class="attention__group">
              <h3 class="attention__heading">
                离线 ONU <span>{{ summary.onu_offline }} 台</span>
              </h3>
              <RouterLink
                v-for="onu in offlineOnus"
                :key="onu.id"
                class="attention__row"
                :to="{ name: 'onus', query: { state: 'offline', q: onu.sn } }"
              >
                <span class="attention__icon attention__icon--bad" aria-hidden="true">
                  <i class="attention__signal"></i>
                </span>
                <span class="attention__copy">
                  <strong>{{ onu.description || '未命名 ONU' }}</strong>
                  <small class="mono">{{ onu.sn }}</small>
                  <small>{{ onuLocation(onu.board_slot, onu.port_no, onu.onu_id) }}</small>
                </span>
                <span class="attention__when">
                  {{ formatRelative(onu.last_seen_at || onu.last_state_change_at) }}
                </span>
              </RouterLink>
            </div>
            <RouterLink
              v-if="summary.onu_offline > offlineOnus.length"
              class="attention__more text-link"
              :to="{ name: 'onus', query: { state: 'offline' } }"
            >
              查看全部 {{ summary.onu_offline }} 台离线 ONU
            </RouterLink>
          </template>

          <div v-else class="attention__clear">
            <span class="attention__clear-mark" aria-hidden="true"><Check /></span>
            <div>
              <strong>全部链路处于正常状态</strong>
              <p>没有离线 ONU 或异常单板。</p>
            </div>
          </div>

          <dl class="device-facts">
            <div>
              <dt>设备型号</dt>
              <dd>{{ device.model || '—' }}</dd>
            </div>
            <div>
              <dt>SN</dt>
              <dd class="mono">{{ device.serial || '—' }}</dd>
            </div>
            <div>
              <dt>最近成功同步</dt>
              <dd>{{ formatDateTime(device.last_success_at) }}</dd>
            </div>
            <div>
              <dt>温度 / CPU / 内存</dt>
              <dd>
                {{ device.temperature_c !== null ? `${device.temperature_c.toFixed(1)} °C` : '—' }}
                <span class="muted">/</span>
                {{ device.cpu_percent !== null ? `${device.cpu_percent.toFixed(1)}%` : '—' }}
                <span class="muted">/</span>
                {{ device.memory_percent !== null ? `${device.memory_percent.toFixed(1)}%` : '—' }}
              </dd>
            </div>
          </dl>

          <p v-if="device.last_error" class="attention__error" role="status">
            上次轮询：{{ device.last_error }}
          </p>
        </aside>
      </div>
    </template>
  </div>
</template>

<style scoped>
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
}

.inline-alert svg {
  width: 15px;
  height: 15px;
  flex: 0 0 auto;
  margin-top: 2px;
}

.inline-alert .text-link {
  margin-left: auto;
  border: 0;
  background: transparent;
  cursor: pointer;
  white-space: nowrap;
}

.overview-skeleton {
  display: flex;
  flex-direction: column;
}

.hero {
  display: grid;
  grid-template-columns: minmax(0, 0.86fr) minmax(500px, 1.14fr);
  gap: 36px;
  align-items: center;
  padding: 32px 34px;
  overflow: hidden;
  color: #eef5ef;
  background:
    radial-gradient(circle at 90% 0%, rgba(122, 223, 209, 0.15), transparent 36%),
    radial-gradient(circle at 0% 100%, rgba(240, 163, 46, 0.12), transparent 31%),
    var(--ink);
  border-radius: var(--radius-lg);
}

.hero__main {
  min-width: 0;
}

.hero__kicker {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin: 0 0 20px;
  color: rgba(238, 245, 239, 0.66);
  font-size: 12px;
  letter-spacing: 0.02em;
}

.hero__kicker-line {
  width: 19px;
  height: 1px;
  background: var(--amber);
}

.hero__mode {
  margin-left: 2px;
  padding: 2px 7px;
  color: #f6c473;
  border: 1px solid rgba(240, 163, 46, 0.3);
  border-radius: 2px;
  font-family: var(--font-display);
  font-size: 10px;
  letter-spacing: 0.05em;
}

.hero__identity {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 12px 18px;
}

.hero__identity h2 {
  margin: 0 0 -4px;
  color: #f1f7f2;
  font-family: var(--font-display);
  font-size: clamp(55px, 7.3vw, 100px);
  font-weight: 700;
  line-height: 0.84;
  letter-spacing: -0.005em;
}

.hero__state {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-bottom: 4px;
}

.hero__state-note {
  color: rgba(238, 245, 239, 0.46);
  font-size: 11px;
}

.hero__desc {
  max-width: 30em;
  margin: 22px 0 22px;
  color: rgba(238, 245, 239, 0.64);
  font-size: 12.5px;
  line-height: 1.8;
}

.hero__facts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0;
  margin: 0;
  border-top: 1px solid rgba(255, 255, 255, 0.12);
}

.hero__facts > div {
  min-width: 0;
  padding: 11px 14px 0 0;
}

.hero__facts dt {
  margin-bottom: 3px;
  color: rgba(238, 245, 239, 0.4);
  font-size: 10px;
  letter-spacing: 0.04em;
}

.hero__facts dd {
  margin: 0;
  overflow: hidden;
  color: rgba(244, 250, 245, 0.88);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.hero__rack {
  min-width: 0;
}

.rack__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
}

.rack__title {
  font-family: var(--font-display);
  font-size: 14px;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.rack__meta {
  color: rgba(238, 245, 239, 0.47);
  font-size: 10.5px;
}

.rack__legend {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 16px;
  margin-top: 12px;
  color: rgba(238, 245, 239, 0.55);
  font-size: 10.5px;
}

.rack__legend span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.legend-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.legend-dot--active,
.legend-dot--ok {
  background: var(--aqua-bright);
}

.legend-dot--active {
  background: var(--amber);
}

.legend-dot--bad {
  background: #ef725d;
}

.legend-dot--empty {
  background: rgba(255, 255, 255, 0.28);
}

.meter-bank {
  display: grid;
  grid-template-columns: 1.3fr 1fr 1fr 1.05fr;
  margin-top: 16px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
}

.meter {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 142px;
  padding: 19px 22px 16px;
  border-left: 1px solid var(--line);
}

.meter:first-child {
  border-left: 0;
}

.meter__label {
  color: var(--muted);
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.035em;
}

.meter__value {
  display: flex;
  align-items: baseline;
  gap: 7px;
  margin-top: 8px;
  color: var(--muted);
  font-family: var(--font-display);
}

.meter__value strong {
  color: var(--text);
  font-size: 43px;
  font-weight: 600;
  line-height: 0.9;
  letter-spacing: -0.015em;
}

.meter__value span {
  color: var(--muted);
  font-family: var(--font-display);
  font-size: 17px;
}

.meter__bar {
  height: 3px;
  margin-top: 16px;
  overflow: hidden;
  background: #dfe8e2;
  border-radius: 2px;
}

.meter__bar i {
  display: block;
  height: 100%;
  background: var(--aqua);
  border-radius: inherit;
}

.meter__note {
  margin-top: auto;
  padding-top: 12px;
  color: var(--muted);
  font-size: 11px;
}

.meter__note--alert {
  color: #a43a2a;
}

.overview-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.55fr) minmax(290px, 0.75fr);
  gap: 26px;
  align-items: start;
  margin-top: 31px;
}

.pon-section {
  min-width: 0;
}

.pon-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}

.attention {
  min-width: 0;
  padding: 18px 18px 16px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
}

.attention .section-head {
  margin-bottom: 6px;
}

.attention__group + .attention__group {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--line);
}

.attention__heading {
  display: flex;
  justify-content: space-between;
  margin: 0 0 4px;
  color: var(--muted);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.05em;
}

.attention__heading span {
  font-weight: 500;
  letter-spacing: 0;
}

.attention__row {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 0;
  border-bottom: 1px solid #e3eae5;
}

.attention__row:last-of-type {
  border-bottom: 0;
  padding-bottom: 3px;
}

.attention__row:hover .attention__copy strong {
  color: var(--aqua);
}

.attention__icon {
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  flex: 0 0 auto;
  margin-top: 1px;
  border-radius: 50%;
}

.attention__icon--bad {
  color: var(--coral);
  background: var(--coral-soft);
}

.attention__icon svg {
  width: 12px;
  height: 12px;
}

.attention__signal {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: currentColor;
}

.attention__copy {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
}

.attention__copy strong {
  overflow: hidden;
  color: var(--text);
  font-size: 12.5px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.attention__copy em {
  margin-left: 3px;
  color: var(--muted);
  font-size: 10.5px;
  font-style: normal;
  font-weight: 500;
}

.attention__copy small {
  overflow: hidden;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.5;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.attention__arrow {
  width: 13px;
  height: 13px;
  flex: 0 0 auto;
  margin-top: 4px;
  color: var(--muted-2);
}

.attention__when {
  flex: 0 0 auto;
  padding-top: 2px;
  color: var(--muted);
  font-size: 10px;
  white-space: nowrap;
}

.attention__more {
  display: inline-block;
  margin-top: 7px;
  font-size: 11.5px;
}

.attention__clear {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 16px 2px 13px;
}

.attention__clear-mark {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  flex: 0 0 auto;
  color: var(--aqua);
  border: 1px solid rgba(36, 142, 133, 0.32);
  border-radius: 50%;
}

.attention__clear-mark svg {
  width: 14px;
  height: 14px;
}

.attention__clear strong {
  display: block;
  color: var(--text);
  font-size: 12.5px;
  font-weight: 600;
}

.attention__clear p {
  margin: 2px 0 0;
  color: var(--muted);
  font-size: 11px;
}

.device-facts {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 11px 15px;
  margin: 16px 0 0;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}

.device-facts dt {
  margin-bottom: 2px;
  color: var(--muted);
  font-size: 10px;
}

.device-facts dd {
  margin: 0;
  overflow: hidden;
  color: var(--text);
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.attention__error {
  margin: 12px 0 0;
  padding-top: 10px;
  border-top: 1px solid var(--line);
  color: #9e3727;
  font-size: 10.5px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

@media (max-width: 1160px) {
  .hero {
    grid-template-columns: 1fr;
    gap: 28px;
  }
  .pon-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 960px) {
  .overview-grid {
    grid-template-columns: 1fr;
  }
  .pon-grid {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
}

@media (max-width: 760px) {
  .meter-bank {
    grid-template-columns: 1fr 1fr;
  }
  .meter:nth-child(3) {
    border-left: 0;
    border-top: 1px solid var(--line);
  }
  .meter:nth-child(4) {
    border-top: 1px solid var(--line);
  }
  .meter:nth-child(2) {
    border-left: 1px solid var(--line);
  }
  .pon-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 560px) {
  .hero {
    padding: 23px 18px 20px;
    border-radius: 10px;
  }
  .hero__identity h2 {
    font-size: 59px;
  }
  .hero__facts {
    grid-template-columns: 1fr;
  }
  .hero__facts > div {
    padding: 8px 0 0;
  }
  .meter {
    padding: 15px 14px 13px;
    min-height: 125px;
  }
  .meter__value strong {
    font-size: 35px;
  }
  .pon-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .attention {
    padding: 15px 13px 13px;
  }
}
</style>
