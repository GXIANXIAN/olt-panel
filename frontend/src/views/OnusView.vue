<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowRight, Search, WarningFilled } from '@element-plus/icons-vue'

import OnuDetailDrawer from '@/components/OnuDetailDrawer.vue'
import PageHeader from '@/components/PageHeader.vue'
import StatusPill from '@/components/StatusPill.vue'
import { ApiError, errorText, fetchOnus, fetchPorts } from '@/api'
import type { FreshnessMeta, Onu, OnuQuery, Port } from '@/api/types'
import { useAutoRefresh } from '@/composables/useAutoRefresh'
import {
  formatDateTime,
  formatDbm,
  formatDistance,
  formatShortTime,
  ponLabel,
} from '@/lib/format'
import { onuStateMeta } from '@/lib/status'
import { useAuthStore } from '@/stores/auth'

const PAGE_SIZE = 20

type StateFilter = '' | 'online' | 'offline'
type SortField = 'slot' | 'rx' | 'last_seen'
type SortOrder = 'asc' | 'desc'

interface Filters {
  state: StateFilter
  slot: number | null
  port: number | null
  q: string
  page: number
  sort: SortField
  order: SortOrder
}

const DEFAULT_FILTERS: Filters = {
  state: '',
  slot: null,
  port: null,
  q: '',
  page: 1,
  sort: 'slot',
  order: 'asc',
}

const stateTabs: Array<{ value: StateFilter; label: string }> = [
  { value: '', label: '全部' },
  { value: 'online', label: '在线' },
  { value: 'offline', label: '离线' },
]

const sortOptions: Array<{ value: string; label: string }> = [
  { value: 'slot:asc', label: '位置顺序' },
  { value: 'rx:asc', label: 'ONU 收光从低到高' },
  { value: 'last_seen:desc', label: '最近在线优先' },
]

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const onus = ref<Onu[]>([])
const total = ref(0)
const meta = ref<FreshnessMeta | null>(null)
const ports = ref<Port[]>([])
const loading = ref(true)
const refreshing = ref(false)
const error = ref('')
const filters = reactive<Filters>({ ...DEFAULT_FILTERS })
const searchInput = ref('')

const drawerOpen = ref(false)
const selectedOnuId = ref<number | null>(null)

let loadToken = 0
let searchTimer: number | undefined

function firstQuery(value: unknown): string {
  if (Array.isArray(value)) return typeof value[0] === 'string' ? value[0] : ''
  return typeof value === 'string' ? value : ''
}

function optionalInt(raw: string, min: number, max: number): number | null {
  if (!/^\d+$/.test(raw)) return null
  const value = Number(raw)
  return Number.isInteger(value) && value >= min && value <= max ? value : null
}

function parseFilters(query: Record<string, unknown>): Filters {
  const stateRaw = firstQuery(query.state)
  const state: StateFilter = stateRaw === 'online' || stateRaw === 'offline' ? stateRaw : ''
  const slot = optionalInt(firstQuery(query.slot), 0, 32)
  const port = optionalInt(firstQuery(query.port), 0, 255)
  const q = firstQuery(query.q).slice(0, 100)
  const pageRaw = Number(firstQuery(query.page))
  const page = Number.isInteger(pageRaw) && pageRaw > 1 ? pageRaw : 1
  const sortRaw = firstQuery(query.sort)
  const sort: SortField = sortRaw === 'rx' || sortRaw === 'last_seen' ? sortRaw : 'slot'
  const order: SortOrder = sort === 'slot' ? 'asc' : firstQuery(query.order) === 'desc' ? 'desc' : 'asc'
  return { state, slot, port, q, page, sort, order }
}

function toQuery(filtersValue: Filters): Record<string, string> {
  const query: Record<string, string> = {}
  if (filtersValue.state) query.state = filtersValue.state
  if (filtersValue.slot !== null) query.slot = String(filtersValue.slot)
  if (filtersValue.port !== null) query.port = String(filtersValue.port)
  if (filtersValue.q) query.q = filtersValue.q
  if (filtersValue.page > 1) query.page = String(filtersValue.page)
  if (filtersValue.sort !== 'slot' || filtersValue.order !== 'asc') {
    query.sort = filtersValue.sort
    query.order = filtersValue.order
  }
  return query
}

const subtitle = '按状态、PON 口或 SN 查找 ONU，查看在线状态、光功率与距离。'

const portOptions = computed(() =>
  ports.value.map((port) => ({
    value: `${port.board_slot}:${port.port_no}`,
    label: `${ponLabel(port.board_slot, port.port_no)} · ${port.onu_online_count}/${port.onu_total_count} 在线`,
  })),
)

const portKey = computed<string>({
  get: () => (filters.slot !== null && filters.port !== null ? `${filters.slot}:${filters.port}` : ''),
  set: (value) => {
    if (!value) {
      navigate({ ...filters, slot: null, port: null, page: 1 })
      return
    }
    const [slotText, portText] = String(value).split(':')
    const slot = Number(slotText)
    const port = Number(portText)
    if (!Number.isInteger(slot) || !Number.isInteger(port)) return
    navigate({ ...filters, slot, port, page: 1 })
  },
})

const sortKey = computed<string>({
  get: () => `${filters.sort}:${filters.order}`,
  set: (value) => {
    const [sort, order] = String(value).split(':') as [SortField, SortOrder]
    if (!sort || !order) return
    navigate({ ...filters, sort, order, page: 1 })
  },
})

const hasFilters = computed(
  () =>
    Boolean(filters.q) ||
    filters.state !== '' ||
    filters.slot !== null ||
    filters.sort !== 'slot' ||
    filters.order !== 'asc',
)

const stateSummary = computed(() => {
  if (!filters.state) return ''
  return filters.state === 'online' ? '在线' : '离线'
})

const portSummary = computed(() => {
  if (filters.slot === null) return ''
  if (filters.port !== null) return `PON 0/${filters.slot}/${filters.port}`
  return `槽位 ${filters.slot}`
})

function navigate(next: Filters) {
  void router.replace({ name: 'onus', query: toQuery(next) })
}

function clearFilters() {
  navigate({ ...DEFAULT_FILTERS })
}

function setState(value: StateFilter) {
  if (value === filters.state) return
  navigate({ ...filters, state: value, page: 1 })
}

function changePage(page: number) {
  if (page === filters.page) return
  navigate({ ...filters, page })
}

function submitSearch() {
  if (searchTimer !== undefined) window.clearTimeout(searchTimer)
  const q = searchInput.value.trim()
  if (q === filters.q) return
  navigate({ ...filters, q, page: 1 })
}

function openDetail(id: number) {
  selectedOnuId.value = id
  drawerOpen.value = true
}

async function loadPorts() {
  try {
    const data = await fetchPorts()
    ports.value = data.items.filter((port) => port.port_type === 'pon')
  } catch {
    // The port dropdown is a convenience; ONU list still works without it.
  }
}

async function load(silent = false) {
  const token = ++loadToken
  if (silent) refreshing.value = true
  else loading.value = true
  const query: OnuQuery = {
    page: filters.page,
    page_size: PAGE_SIZE,
    sort: filters.sort,
    order: filters.order,
  }
  if (filters.state) query.online_state = filters.state
  if (filters.slot !== null) query.board_slot = filters.slot
  if (filters.port !== null) query.port_no = filters.port
  if (filters.q) query.q = filters.q
  try {
    const data = await fetchOnus(query)
    if (token !== loadToken) return
    onus.value = data.items
    total.value = data.total
    meta.value = data.meta
    error.value = ''
    if (data.total > 0 && data.items.length === 0 && filters.page > 1) {
      navigate({ ...filters, page: 1 })
    }
  } catch (err) {
    if (token !== loadToken) return
    if (err instanceof ApiError && err.status === 401) {
      auth.clear()
      await router.replace({ name: 'login' })
      return
    }
    error.value = errorText(err)
  } finally {
    if (token === loadToken) {
      loading.value = false
      refreshing.value = false
    }
  }
}

watch(
  () => route.query,
  (query) => {
    if (searchTimer !== undefined) window.clearTimeout(searchTimer)
    const next = parseFilters(query as Record<string, unknown>)
    Object.assign(filters, next)
    searchInput.value = next.q
    void load(false)
  },
  { immediate: true },
)

watch(searchInput, (value) => {
  if (searchTimer !== undefined) window.clearTimeout(searchTimer)
  const nextQ = value.trim()
  if (nextQ === filters.q) return
  searchTimer = window.setTimeout(() => {
    if (nextQ !== filters.q) navigate({ ...filters, q: nextQ, page: 1 })
  }, 320)
})

onMounted(() => {
  void loadPorts()
})

onUnmounted(() => {
  if (searchTimer !== undefined) window.clearTimeout(searchTimer)
})

useAutoRefresh(() => load(true), 15000)
</script>

<template>
  <div class="page">
    <PageHeader
      title="ONU 列表"
      :subtitle="subtitle"
      :meta="meta"
      :refreshing="refreshing || loading"
      @refresh="load(true)"
    />

    <div v-if="error" class="inline-alert" role="alert">
      <WarningFilled aria-hidden="true" />
      <span>{{ meta ? `本次刷新失败：${error}。以下保留最近一次成功的数据。` : `读取 ONU 列表失败：${error}` }}</span>
      <button class="text-link" type="button" @click="load(true)">重试</button>
    </div>

    <section class="filter-bar panel" aria-label="ONU 筛选">
      <div class="filter-search">
        <el-input
          v-model="searchInput"
          placeholder="搜索 SN、描述或 ONU ID"
          clearable
          :prefix-icon="Search"
          aria-label="搜索 SN、描述或 ONU ID"
          @keyup.enter="submitSearch"
        />
      </div>
      <div class="state-tabs" role="group" aria-label="按状态筛选">
        <button
          v-for="tab in stateTabs"
          :key="tab.value"
          type="button"
          class="state-tab"
          :class="{ 'state-tab--active': filters.state === tab.value }"
          :aria-pressed="filters.state === tab.value"
          @click="setState(tab.value)"
        >
          {{ tab.label }}
        </button>
      </div>
      <div class="filter-select">
        <el-select v-model="portKey" placeholder="全部 PON 口" clearable aria-label="按 PON 口筛选">
          <el-option
            v-for="option in portOptions"
            :key="option.value"
            :label="option.label"
            :value="option.value"
          />
        </el-select>
      </div>
      <div class="filter-select filter-select--sort">
        <el-select v-model="sortKey" aria-label="排序方式">
          <el-option
            v-for="option in sortOptions"
            :key="option.value"
            :label="option.label"
            :value="option.value"
          />
        </el-select>
      </div>
    </section>

    <div class="result-line">
      <div class="result-line__copy">
        <span>共 <strong>{{ loading && !onus.length ? '—' : total }}</strong> 台 ONU</span>
        <span v-if="stateSummary" class="result-chip">状态 · {{ stateSummary }}</span>
        <span v-if="portSummary" class="result-chip">{{ portSummary }}</span>
        <span v-if="filters.q" class="result-chip">关键字 · {{ filters.q }}</span>
      </div>
      <button v-if="hasFilters" class="text-link clear-link" type="button" @click="clearFilters">
        清除筛选
      </button>
    </div>

    <div class="table-panel panel" :class="{ 'is-loading': loading && onus.length > 0 }">
      <div v-if="loading && !onus.length" class="table-skeleton" aria-busy="true" aria-label="正在读取 ONU 列表">
        <div v-for="index in 6" :key="index" class="table-skeleton__row">
          <span class="skeleton" style="width: 112px"></span>
          <span class="skeleton" style="width: 172px"></span>
          <span class="skeleton" style="width: 54px"></span>
          <span class="skeleton" style="width: 68px"></span>
          <span class="skeleton" style="width: 86px"></span>
          <span class="skeleton" style="width: 74px"></span>
        </div>
      </div>

      <div v-else-if="!onus.length" class="empty-state">
        <div class="empty-state__mark" aria-hidden="true"><Search /></div>
        <strong>{{ error ? '暂时读不到 ONU 数据' : '没有符合条件的 ONU' }}</strong>
        <p v-if="error">{{ error }}</p>
        <p v-else>试试调整状态、PON 口或搜索关键字。</p>
        <div class="empty-state__actions">
          <button v-if="hasFilters" class="btn btn--line" type="button" @click="clearFilters">清除筛选</button>
          <button class="btn btn--primary" type="button" @click="load(true)">重新读取</button>
        </div>
      </div>

      <template v-else>
        <div class="table-scroll">
          <table class="onu-table">
            <thead>
              <tr>
                <th scope="col">位置</th>
                <th scope="col">描述 / SN</th>
                <th scope="col">型号</th>
                <th scope="col">状态</th>
                <th scope="col">ONU 收光</th>
                <th scope="col">OLT 收光</th>
                <th scope="col">距离</th>
                <th scope="col">状态时间</th>
                <th scope="col"><span class="sr-only">操作</span></th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="onu in onus"
                :key="onu.id"
                :class="{ 'is-offline': onu.online_state === 'offline' }"
                @click="openDetail(onu.id)"
              >
                <td>
                  <div class="loc">
                    <span class="loc__pon">{{ ponLabel(onu.board_slot, onu.port_no) }}</span>
                    <small>ONU {{ onu.onu_id }}</small>
                  </div>
                </td>
                <td>
                  <div class="onu-name">
                    <strong>{{ onu.description || '未命名 ONU' }}</strong>
                    <small class="mono">{{ onu.sn }}</small>
                  </div>
                </td>
                <td>
                  <span class="model">{{ onu.model || '—' }}</span>
                </td>
                <td>
                  <StatusPill
                    :tone="onuStateMeta(onu.online_state).tone"
                    :label="onuStateMeta(onu.online_state).label"
                  />
                </td>
                <td class="num mono">{{ formatDbm(onu.rx_dbm) }}</td>
                <td class="num mono">{{ formatDbm(onu.olt_rx_dbm) }}</td>
                <td class="num">{{ formatDistance(onu.distance_m) }}</td>
                <td class="time-cell">
                  <span :title="formatDateTime(onu.last_state_change_at || onu.last_seen_at)">
                    {{ formatShortTime(onu.last_state_change_at || onu.last_seen_at) }}
                  </span>
                  <small>{{ onu.online_state === 'offline' ? '离线时间' : '最近变化' }}</small>
                </td>
                <td class="action-cell">
                  <button
                    class="row-action"
                    type="button"
                    :aria-label="`查看 ${onu.sn} 详情`"
                    @click.stop="openDetail(onu.id)"
                  >
                    详情
                    <ArrowRight aria-hidden="true" />
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="pagination-row">
          <span class="pagination-note">
            每页 {{ PAGE_SIZE }} 台 · 共 {{ total }} 台
          </span>
          <el-pagination
            layout="prev, pager, next"
            :total="total"
            :page-size="PAGE_SIZE"
            :current-page="filters.page"
            @current-change="changePage"
          />
        </div>
      </template>
    </div>

    <OnuDetailDrawer v-model="drawerOpen" :onu-id="selectedOnuId" />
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
  color: var(--amber-deep);
  border: 0;
  background: transparent;
  cursor: pointer;
  white-space: nowrap;
}

.filter-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding: 11px 12px;
  margin-bottom: 14px;
}

.filter-search {
  flex: 1 1 250px;
  min-width: 190px;
}

.filter-search :deep(.el-input__wrapper) {
  min-height: 38px;
  background: var(--surface-2);
  box-shadow: 0 0 0 1px transparent inset;
}

.filter-search :deep(.el-input__wrapper.is-focus) {
  background: var(--surface);
  box-shadow: 0 0 0 1px var(--aqua) inset;
}

.state-tabs {
  display: inline-flex;
  align-items: center;
  gap: 1px;
  padding: 2px;
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 3px;
}

.state-tab {
  min-width: 51px;
  height: 32px;
  padding: 0 12px;
  color: var(--muted);
  background: transparent;
  border: 0;
  border-radius: 2px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.state-tab:hover {
  color: var(--text);
}

.state-tab--active {
  color: var(--ink);
  background: var(--amber);
}

.filter-select {
  flex: 0 0 170px;
}

.filter-select--sort {
  flex-basis: 170px;
}

.filter-select :deep(.el-select__wrapper) {
  min-height: 38px;
  background: var(--surface-2);
  box-shadow: 0 0 0 1px transparent inset;
}

.filter-select :deep(.el-select__wrapper.is-focused) {
  background: var(--surface);
  box-shadow: 0 0 0 1px var(--aqua) inset;
}

.result-line {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 26px;
  margin: 0 2px 10px;
  color: var(--muted);
  font-size: 11.5px;
}

.result-line__copy {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 7px 10px;
}

.result-line__copy strong {
  color: var(--text);
  font-family: var(--font-display);
  font-size: 14px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.result-chip {
  padding: 1px 7px;
  color: var(--muted);
  background: rgba(251, 252, 249, 0.7);
  border: 1px solid var(--line);
  border-radius: 2px;
  font-size: 10.5px;
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.clear-link {
  flex: 0 0 auto;
  padding: 0;
  background: transparent;
  border: 0;
  cursor: pointer;
}

.table-panel {
  position: relative;
  overflow: hidden;
}

.table-panel.is-loading::before {
  content: '';
  position: absolute;
  z-index: 3;
  top: 0;
  left: 0;
  width: 35%;
  height: 2px;
  background: var(--amber);
  animation: table-progress 1s ease-in-out infinite;
}

@keyframes table-progress {
  0% {
    transform: translateX(-100%);
  }
  100% {
    transform: translateX(400%);
  }
}

.table-scroll {
  overflow-x: auto;
}

.onu-table {
  width: 100%;
  min-width: 965px;
  border-collapse: collapse;
  text-align: left;
  font-size: 12px;
}

.onu-table th {
  padding: 11px 12px;
  color: var(--muted);
  background: var(--surface-2);
  border-bottom: 1px solid var(--line);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.025em;
  white-space: nowrap;
}

.onu-table th:first-child {
  padding-left: 20px;
}

.onu-table th:last-child {
  padding-right: 18px;
}

.onu-table td {
  padding: 13px 12px;
  border-bottom: 1px solid #e3eae5;
  vertical-align: middle;
}

.onu-table tbody tr {
  cursor: pointer;
}

.onu-table tbody tr:last-child td {
  border-bottom: 0;
}

.onu-table tbody tr:hover td {
  background: #f6f9f5;
}

.onu-table tbody tr.is-offline td:first-child {
  box-shadow: inset 2px 0 0 var(--coral);
}

.onu-table tbody tr.is-offline td {
  background: #fcf8f5;
}

.onu-table tbody tr.is-offline:hover td {
  background: #faf2ee;
}

.loc {
  display: flex;
  flex-direction: column;
  gap: 3px;
  white-space: nowrap;
}

.loc__pon {
  color: var(--text);
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 600;
}

.loc small {
  color: var(--muted);
  font-size: 10px;
}

.onu-name {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 170px;
}

.onu-name strong {
  overflow: hidden;
  color: var(--text);
  font-size: 12.5px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.onu-name small {
  color: var(--muted);
  font-size: 10px;
  overflow-wrap: anywhere;
  letter-spacing: 0.03em;
}

.model {
  color: var(--muted);
  font-size: 11px;
  white-space: nowrap;
}

.num {
  color: var(--text);
  font-size: 11.5px;
  white-space: nowrap;
}

.time-cell {
  white-space: nowrap;
}

.time-cell span {
  display: block;
  color: var(--text);
  font-family: var(--font-mono);
  font-size: 10.5px;
}

.time-cell small {
  display: block;
  margin-top: 2px;
  color: var(--muted-2);
  font-size: 9.5px;
}

.action-cell {
  text-align: right;
  padding-left: 4px !important;
  padding-right: 16px !important;
}

.row-action {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  height: 29px;
  padding: 0 8px;
  color: var(--aqua);
  background: transparent;
  border: 1px solid transparent;
  border-radius: 3px;
  font-size: 11.5px;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
}

.row-action svg {
  width: 12px;
  height: 12px;
}

.row-action:hover {
  border-color: rgba(36, 142, 133, 0.35);
  background: var(--aqua-soft);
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

.table-skeleton {
  padding: 8px 20px;
}

.table-skeleton__row {
  display: flex;
  align-items: center;
  gap: 32px;
  height: 56px;
  border-bottom: 1px solid #e8eee9;
}

.table-skeleton__row:last-child {
  border-bottom: 0;
}

.table-skeleton__row .skeleton {
  height: 10px;
}

.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 52px 24px 56px;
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
  max-width: 28em;
  margin: 6px 0 0;
  color: var(--muted);
  font-size: 12px;
  overflow-wrap: anywhere;
}

.empty-state__actions {
  display: flex;
  gap: 8px;
  margin-top: 17px;
}

@media (max-width: 860px) {
  .filter-search {
    flex-basis: 100%;
  }
  .filter-select,
  .filter-select--sort {
    flex: 1 1 145px;
  }
}

@media (max-width: 560px) {
  .filter-bar {
    padding: 9px;
  }
  .state-tabs {
    flex: 1 1 auto;
  }
  .state-tab {
    flex: 1;
    min-width: 0;
  }
  .filter-select,
  .filter-select--sort {
    flex: 1 1 100%;
  }
  .result-line {
    align-items: flex-start;
    flex-direction: column;
    gap: 6px;
  }
  .pagination-row {
    justify-content: center;
    padding: 12px 10px;
  }
  .pagination-note {
    width: 100%;
    text-align: center;
  }
}
</style>
