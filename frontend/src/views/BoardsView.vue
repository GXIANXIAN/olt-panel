<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowRight, WarningFilled } from '@element-plus/icons-vue'

import ChassisMap from '@/components/ChassisMap.vue'
import PageHeader from '@/components/PageHeader.vue'
import PonLane from '@/components/PonLane.vue'
import StatusPill from '@/components/StatusPill.vue'
import { ApiError, errorText, fetchBoards, fetchPorts } from '@/api'
import type { Board, BoardList, FreshnessMeta, Port, PortList } from '@/api/types'
import { useAutoRefresh } from '@/composables/useAutoRefresh'
import { formatTemperature } from '@/lib/format'
import { boardStatusMeta, workModeLabel } from '@/lib/status'
import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const boardData = ref<BoardList | null>(null)
const portData = ref<PortList | null>(null)
const loading = ref(true)
const refreshing = ref(false)
const error = ref('')
const selectedSlot = ref<number | null>(parseSlot(route.query.slot))

const boards = computed<Board[]>(() => boardData.value?.items ?? [])
const ports = computed<Port[]>(() => portData.value?.items ?? [])
const ponPorts = computed(() => ports.value.filter((port) => port.port_type === 'pon'))
const meta = computed<FreshnessMeta | null>(
  () => boardData.value?.meta ?? portData.value?.meta ?? null,
)
const presentBoards = computed(() => boards.value.filter((board) => Boolean(board.board_type)))
const abnormalBoards = computed(() =>
  presentBoards.value.filter((board) => board.status !== 'normal'),
)
const ponUp = computed(() => ponPorts.value.filter((port) => port.oper_status === 'up').length)
const onlineOnus = computed(() => ports.value.reduce((sum, port) => sum + port.onu_online_count, 0))
const totalOnus = computed(() => ports.value.reduce((sum, port) => sum + port.onu_total_count, 0))
const subtitle = computed(() =>
  boardData.value
    ? `0 号机框 · ${presentBoards.value.length} 块已安装单板 · ${ponPorts.value.length} 个 PON 端口`
    : '槽位、单板状态与 PON 端口',
)

const tableRows = computed(() => {
  const maxSlot = Math.max(5, ...boards.value.map((board) => board.slot))
  return Array.from({ length: maxSlot + 1 }, (_, slot) => {
    const board = boards.value.find((item) => item.slot === slot) ?? null
    const present = Boolean(board?.board_type)
    return {
      slot,
      board,
      present,
      meta: boardStatusMeta(present ? board?.status ?? 'unknown' : 'empty'),
    }
  })
})

function parseSlot(value: unknown): number | null {
  const raw = Array.isArray(value) ? value[0] : value
  if (typeof raw !== 'string' || !/^\d+$/.test(raw)) return null
  const slot = Number(raw)
  return Number.isInteger(slot) && slot >= 0 && slot <= 32 ? slot : null
}

function selectSlot(slot: number) {
  selectedSlot.value = slot
  void router.replace({ name: 'boards', query: { ...route.query, slot: String(slot) } })
}

async function load(silent = false) {
  if (silent) refreshing.value = true
  else if (!boardData.value) loading.value = true
  try {
    const [nextBoards, nextPorts] = await Promise.all([fetchBoards(), fetchPorts()])
    boardData.value = nextBoards
    portData.value = nextPorts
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

watch(
  () => route.query.slot,
  (value) => {
    selectedSlot.value = parseSlot(value)
  },
)

onMounted(() => void load(false))
useAutoRefresh(() => load(true), 15000)
</script>

<template>
  <div class="page">
    <PageHeader
      title="机框与端口"
      :subtitle="subtitle"
      :meta="meta"
      :refreshing="refreshing || loading"
      @refresh="load(false)"
    />

    <div v-if="error && boardData" class="inline-alert" role="alert">
      <WarningFilled aria-hidden="true" />
      <span>本次刷新失败：{{ error }}。以下保留最近一次成功的数据。</span>
      <button class="text-link" type="button" @click="load(false)">重试</button>
    </div>

    <template v-if="loading && !boardData">
      <div class="boards-skeleton">
        <div class="skeleton" style="height: 300px"></div>
        <div class="skeleton" style="height: 360px; margin-top: 20px"></div>
      </div>
    </template>

    <div v-else-if="!boardData" class="state-block" role="alert">
      <div>
        <strong>单板信息暂时不可用</strong>
        <span>{{ error || '监控服务没有返回内容。' }}</span>
      </div>
      <button class="btn btn--line" type="button" @click="load(false)">重试</button>
    </div>

    <template v-else>
      <section class="rack-panel" aria-labelledby="rack-title">
        <div class="rack-panel__head">
          <div>
            <p class="rack-panel__kicker">机框 0</p>
            <h2 id="rack-title">六槽位机框</h2>
          </div>
          <div class="rack-stats" aria-label="机框统计">
            <div>
              <span>已安装</span>
              <strong>{{ presentBoards.length }}</strong>
              <small>/ {{ 6 }} 槽</small>
            </div>
            <div>
              <span>PON Up</span>
              <strong>{{ ponUp }}</strong>
              <small>/ {{ ponPorts.length }}</small>
            </div>
            <div>
              <span>ONU 在线</span>
              <strong>{{ onlineOnus }}</strong>
              <small>/ {{ totalOnus }}</small>
            </div>
            <div :class="{ 'rack-stats__alert': abnormalBoards.length > 0 }">
              <span>需关注</span>
              <strong>{{ abnormalBoards.length }}</strong>
              <small>项</small>
            </div>
          </div>
        </div>
        <ChassisMap :boards="boards" :selected-slot="selectedSlot" @select="selectSlot" />
        <p class="rack-panel__hint">绿色为运行正常，琥珀色为主用单板，珊瑚色为离线或故障。点击槽位高亮对应单板。</p>
      </section>

      <div class="boards-layout">
        <section class="board-section" aria-labelledby="board-table-title">
          <div class="section-head">
            <div>
              <h2 id="board-table-title">单板明细</h2>
              <p>槽位、工作模式、软件版本与序列号。</p>
            </div>
            <span class="section-count">{{ presentBoards.length }} 块在架</span>
          </div>
          <div class="table-scroll">
            <table class="board-table">
              <thead>
                <tr>
                  <th scope="col">槽位</th>
                  <th scope="col">单板</th>
                  <th scope="col">状态</th>
                  <th scope="col">工作模式</th>
                  <th scope="col">软件版本</th>
                  <th scope="col">序列号</th>
                  <th scope="col">温度</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="row in tableRows"
                  :key="row.slot"
                  :class="{
                    'is-empty': !row.present,
                    'is-selected': selectedSlot === row.slot,
                    'is-alert': row.present && row.meta.tone === 'bad',
                  }"
                  @click="selectSlot(row.slot)"
                >
                  <td>
                    <button
                      class="slot-select"
                      type="button"
                      :aria-label="`选中槽位 ${row.slot}`"
                      :aria-pressed="selectedSlot === row.slot"
                      @click.stop="selectSlot(row.slot)"
                    >
                      <span class="slot-select__num">{{ String(row.slot).padStart(2, '0') }}</span>
                    </button>
                  </td>
                  <td>
                    <template v-if="row.present && row.board">
                      <div class="board-name">
                        <strong>{{ row.board.board_type }}</strong>
                        <small v-if="row.board.board_desc">{{ row.board.board_desc }}</small>
                      </div>
                    </template>
                    <span v-else class="board-empty">空槽</span>
                  </td>
                  <td>
                    <StatusPill v-if="row.present" :tone="row.meta.tone" :label="row.meta.label" />
                    <span v-else class="muted">—</span>
                  </td>
                  <td>
                    <span v-if="row.present && row.board">
                      {{ workModeLabel(row.board.work_mode) }}
                    </span>
                    <span v-else class="muted">—</span>
                  </td>
                  <td>
                    <span v-if="row.present && row.board?.software_version" class="mono version">
                      {{ row.board.software_version }}
                    </span>
                    <span v-else class="muted">—</span>
                  </td>
                  <td>
                    <span v-if="row.present && row.board?.serial" class="mono serial">
                      {{ row.board.serial }}
                    </span>
                    <span v-else class="muted">—</span>
                  </td>
                  <td>
                    <span v-if="row.present && row.board" class="temp tnum">
                      {{ formatTemperature(row.board.temperature_c) }}
                    </span>
                    <span v-else class="muted">—</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <aside class="board-aside">
          <div class="section-head">
            <div>
              <h2>PON 端口</h2>
              <p>点击任一端口查看其 ONU。</p>
            </div>
          </div>
          <div v-if="ponPorts.length" class="pon-grid">
            <PonLane v-for="port in ponPorts" :key="port.id" :port="port" />
          </div>
          <p v-else class="empty-note">未发现 PON 端口。</p>

          <div v-if="abnormalBoards.length" class="rack-note">
            <WarningFilled aria-hidden="true" />
            <div>
              <strong>有 {{ abnormalBoards.length }} 块单板不在正常状态</strong>
              <p>
                <template v-for="(board, index) in abnormalBoards" :key="board.id">
                  {{ index > 0 ? '、' : '' }}槽位 {{ board.slot }} {{ board.board_type }}
                  （{{ boardStatusMeta(board.status).label }}）
                </template>
              </p>
            </div>
          </div>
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

.inline-alert > svg {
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

.boards-skeleton {
  display: flex;
  flex-direction: column;
}

.rack-panel {
  padding: 22px 24px 18px;
  color: #eef5ef;
  background:
    radial-gradient(circle at 96% 0%, rgba(122, 223, 209, 0.12), transparent 32%),
    var(--ink);
  border-radius: var(--radius-lg);
}

.rack-panel__head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 24px;
  margin-bottom: 16px;
}

.rack-panel__kicker {
  margin: 0 0 5px;
  color: var(--amber);
  font-family: var(--font-display);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.13em;
}

.rack-panel h2 {
  margin: 0;
  font-family: var(--font-display);
  font-size: 25px;
  font-weight: 600;
  letter-spacing: 0.015em;
}

.rack-stats {
  display: flex;
  align-items: stretch;
  gap: 0;
}

.rack-stats > div {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 3px 4px;
  min-width: 96px;
  padding: 0 17px;
  border-left: 1px solid rgba(255, 255, 255, 0.13);
}

.rack-stats > div:first-child {
  padding-left: 0;
  border-left: 0;
}

.rack-stats span {
  width: 100%;
  color: rgba(238, 245, 239, 0.45);
  font-size: 10px;
  letter-spacing: 0.03em;
}

.rack-stats strong {
  color: #f2f8f2;
  font-family: var(--font-display);
  font-size: 24px;
  font-weight: 600;
  line-height: 1;
}

.rack-stats small {
  color: rgba(238, 245, 239, 0.43);
  font-family: var(--font-display);
  font-size: 11px;
}

.rack-stats__alert strong {
  color: #ffae9d;
}

.rack-panel__hint {
  margin: 11px 2px 0;
  color: rgba(238, 245, 239, 0.43);
  font-size: 10.5px;
}

.boards-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.45fr) minmax(300px, 0.75fr);
  gap: 26px;
  align-items: start;
  margin-top: 28px;
}

.board-section {
  min-width: 0;
}

.section-count {
  flex: 0 0 auto;
  color: var(--muted);
  font-family: var(--font-display);
  font-size: 11px;
  letter-spacing: 0.04em;
}

.table-scroll {
  overflow-x: auto;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
}

.board-table {
  width: 100%;
  min-width: 760px;
  border-collapse: collapse;
  font-size: 12px;
  text-align: left;
}

.board-table th {
  padding: 11px 12px;
  color: var(--muted);
  background: var(--surface-2);
  border-bottom: 1px solid var(--line);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.025em;
  white-space: nowrap;
}

.board-table td {
  padding: 13px 12px;
  border-bottom: 1px solid #e3eae5;
  vertical-align: middle;
}

.board-table tr:last-child td {
  border-bottom: 0;
}

.board-table tbody tr {
  cursor: pointer;
}

.board-table tbody tr:hover td {
  background: #f6f9f5;
}

.board-table tbody tr.is-selected td {
  background: rgba(240, 163, 46, 0.09);
}

.board-table tbody tr.is-alert td:first-child {
  box-shadow: inset 2px 0 0 var(--coral);
}

.board-table tbody tr.is-empty td {
  color: var(--muted);
}

.board-table th:first-child,
.board-table td:first-child {
  padding-left: 16px;
  width: 58px;
}

.board-table th:last-child,
.board-table td:last-child {
  padding-right: 16px;
}

.slot-select {
  display: inline-grid;
  place-items: center;
  min-width: 34px;
  height: 30px;
  padding: 0 6px;
  color: var(--text);
  background: transparent;
  border: 1px solid transparent;
  border-radius: 3px;
  cursor: pointer;
}

.slot-select:hover,
.is-selected .slot-select {
  border-color: var(--amber);
  background: rgba(240, 163, 46, 0.14);
}

.slot-select__num {
  font-family: var(--font-display);
  font-size: 18px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.board-name {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.board-name strong {
  color: var(--text);
  font-family: var(--font-display);
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.01em;
}

.board-name small {
  color: var(--muted);
  font-size: 10px;
}

.board-empty {
  color: var(--muted-2);
  font-size: 11.5px;
}

.version {
  display: inline-block;
  max-width: 180px;
  color: var(--text);
  font-size: 10.5px;
  line-height: 1.45;
  overflow-wrap: anywhere;
}

.serial {
  color: var(--text);
  font-size: 10.5px;
  white-space: nowrap;
}

.temp {
  color: var(--text);
  font-family: var(--font-display);
  font-size: 12px;
  white-space: nowrap;
}

.board-aside {
  min-width: 0;
}

.pon-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 9px;
}

.board-aside :deep(.pon-lane) {
  min-height: 138px;
  padding: 12px 11px 10px;
}

.board-aside :deep(.pon-lane__num) {
  font-size: 27px;
}

.board-aside :deep(.pon-lane__counts strong) {
  font-size: 18px;
}

.rack-note {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  margin-top: 16px;
  padding: 12px 13px;
  color: #8e3c2e;
  background: var(--coral-soft);
  border: 1px solid rgba(216, 90, 70, 0.18);
  border-radius: var(--radius-sm);
}

.rack-note > svg {
  width: 15px;
  height: 15px;
  flex: 0 0 auto;
  margin-top: 2px;
}

.rack-note strong {
  display: block;
  font-size: 11.5px;
  font-weight: 600;
}

.rack-note p {
  margin: 3px 0 0;
  font-size: 10.5px;
  line-height: 1.65;
}

@media (max-width: 1160px) {
  .boards-layout {
    grid-template-columns: 1fr;
  }
  .pon-grid {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
}

@media (max-width: 760px) {
  .rack-panel {
    padding: 18px 15px 15px;
  }
  .rack-panel__head {
    align-items: flex-start;
    flex-direction: column;
    gap: 14px;
  }
  .rack-stats {
    width: 100%;
    justify-content: space-between;
  }
  .rack-stats > div {
    min-width: 0;
    padding: 0 10px;
  }
  .pon-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 440px) {
  .rack-stats > div {
    padding: 0 7px;
  }
  .rack-stats span {
    font-size: 9px;
  }
  .rack-stats strong {
    font-size: 20px;
  }
}
</style>
