<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { Calendar, InfoFilled, Timer, WarningFilled } from '@element-plus/icons-vue'
import type {
  EChartsOption,
  LineSeriesOption,
  XAxisComponentOption,
  YAxisComponentOption,
} from 'echarts'

import PageHeader from '@/components/PageHeader.vue'
import StatusPill from '@/components/StatusPill.vue'
import TrendChart from '@/components/TrendChart.vue'
import { ApiError, apiRequest, errorText } from '@/api/http'
import type { FreshnessMeta } from '@/api/types'
import { useAutoRefresh } from '@/composables/useAutoRefresh'
import { formatDateTime } from '@/lib/format'
import { onuStateMeta } from '@/lib/status'
import { useAuthStore } from '@/stores/auth'

type RangeKey = '1h' | '24h' | '7d' | '30d' | 'custom'
type TrendGroup = 'device' | 'port' | 'onu'

interface TrendPoint {
  ts: string
  value: number
}

interface TrendSeries {
  key: string
  metric: string
  entity_key: string
  group: TrendGroup
  label: string
  unit: string
  points: TrendPoint[]
}

interface TrendOnuRef {
  id: number
  sn: string
  description: string | null
  model: string | null
  online_state: string
}

interface TrendsResponse {
  range_start: string
  range_end: string
  range_key: string
  resolution: string
  bucket_seconds: number
  series: TrendSeries[]
  onus: TrendOnuRef[]
  generated_at: string
}

interface AppliedQuery {
  range: RangeKey
  start?: string
  end?: string
}

interface TimeGrid {
  isRaw: boolean
  bucketMs: number
  bucketSeconds: number
  axisStart: number
  axisEnd: number
  startMs: number
  endMs: number
  bucketCount: number
}

interface PreparedSeries {
  data: Array<[number, number | null]>
  validCount: number
  lastSampleAt: number | null
}

interface MetricSpec {
  name: string
  metric: string
  unit: string
  color: string
  yAxisIndex: 0 | 1
  dashed?: boolean
  area?: boolean
}

interface LineInput {
  name: string
  unit: string
  color: string
  prepared: PreparedSeries
  yAxisIndex: 0 | 1
  dashed?: boolean
  area?: boolean
}

interface YAxisSpec {
  position: 'left' | 'right'
  min?: number
  max?: number
  scale?: boolean
  tickUnit?: string
  splitLine?: boolean
}

interface ChartView {
  option: EChartsOption | null
  hasData: boolean
  emptyTitle: string
  emptyHint: string
  missing: string[]
  footNote: string
  ariaLabel: string
}

const AUTO_REFRESH_MS = 15000
const MAX_CUSTOM_SPAN_MS = 366 * 24 * 60 * 60 * 1000
const DEFAULT_CUSTOM_SPAN_MS = 24 * 60 * 60 * 1000

const RANGE_OPTIONS: ReadonlyArray<{ key: RangeKey; label: string }> = [
  { key: '1h', label: '1 小时' },
  { key: '24h', label: '24 小时' },
  { key: '7d', label: '7 天' },
  { key: '30d', label: '30 天' },
  { key: 'custom', label: '自定义' },
]

const COLORS = {
  aqua: '#248e85',
  amber: '#e39a28',
  coral: '#d85a46',
  steel: '#3f7d95',
} as const

const PON_PALETTE = [
  '#248e85',
  '#e39a28',
  '#d85a46',
  '#3f7d95',
  '#7c9a55',
  '#986f8a',
  '#c1a44c',
  '#2f6f74',
  '#b06a55',
  '#577c8d',
  '#8b8a4d',
  '#6d6597',
]

const RESOURCE_SPECS: MetricSpec[] = [
  { name: 'CPU 使用率', metric: 'device.cpu_percent', unit: '%', color: COLORS.aqua, yAxisIndex: 0 },
  { name: '内存使用率', metric: 'device.memory_percent', unit: '%', color: COLORS.amber, yAxisIndex: 0 },
  { name: '设备温度', metric: 'device.temperature_c', unit: '°C', color: COLORS.coral, yAxisIndex: 1 },
]

const RESOURCE_AXES: YAxisSpec[] = [
  { position: 'left', min: 0, max: 100, tickUnit: '%', splitLine: true },
  { position: 'right', scale: true, tickUnit: '°C', splitLine: false },
]

const OVERVIEW_SPECS: MetricSpec[] = [
  { name: '在线 ONU', metric: 'device.onu_online', unit: '台', color: COLORS.aqua, yAxisIndex: 0 },
  {
    name: 'ONU 总数',
    metric: 'device.onu_total',
    unit: '台',
    color: '#6f95a0',
    yAxisIndex: 0,
    dashed: true,
  },
  { name: 'PON Up', metric: 'device.pon_up', unit: '个', color: COLORS.amber, yAxisIndex: 0 },
  {
    name: 'PON 总数',
    metric: 'device.pon_total',
    unit: '个',
    color: '#b38753',
    yAxisIndex: 0,
    dashed: true,
  },
]

const OVERVIEW_AXES: YAxisSpec[] = [{ position: 'left', min: 0, splitLine: true }]

const PON_AXES: YAxisSpec[] = [{ position: 'left', min: 0, splitLine: true }]

const ONU_OPTICAL_SPECS: MetricSpec[] = [
  { name: 'ONU 收光 Rx', metric: 'onu.rx_dbm', unit: 'dBm', color: COLORS.aqua, yAxisIndex: 0 },
  { name: 'ONU 发光 Tx', metric: 'onu.tx_dbm', unit: 'dBm', color: COLORS.amber, yAxisIndex: 0 },
  { name: 'OLT 收光 Rx', metric: 'onu.olt_rx_dbm', unit: 'dBm', color: COLORS.coral, yAxisIndex: 0 },
]

const ONU_DISTANCE_SPECS: MetricSpec[] = [
  {
    name: '测距距离',
    metric: 'onu.distance_m',
    unit: 'm',
    color: COLORS.steel,
    yAxisIndex: 0,
    area: true,
  },
]

const ONU_OPTICAL_AXES: YAxisSpec[] = [{ position: 'left', scale: true, splitLine: true }]
const ONU_DISTANCE_AXES: YAxisSpec[] = [{ position: 'left', scale: true, splitLine: true }]

const defaultPickerTime: [Date, Date] = [
  new Date(2000, 0, 1, 0, 0, 0),
  new Date(2000, 0, 1, 23, 59, 59),
]

const axisNumberFormatter = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 })
const valueNumberFormatter = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 1 })
const axisClockFormatter = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
})
const axisSecondsFormatter = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hourCycle: 'h23',
})
const axisDateTimeFormatter = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
})
const axisDateFormatter = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  month: '2-digit',
  day: '2-digit',
})

function formatAxisTick(ms: number, spanMs: number): string {
  if (!Number.isFinite(ms)) return ''
  if (spanMs <= 10 * 60 * 1000) {
    return axisSecondsFormatter.format(ms).replace(/\//g, '-')
  }
  if (spanMs <= 6 * 60 * 60 * 1000) {
    return axisClockFormatter.format(ms).replace(/\//g, '-')
  }
  if (spanMs <= 48 * 60 * 60 * 1000) {
    return axisDateTimeFormatter.format(ms).replace(/\//g, '-')
  }
  return axisDateFormatter.format(ms).replace(/\//g, '-')
}

function formatAxisNumber(value: number): string {
  return Number.isFinite(value) ? axisNumberFormatter.format(value) : ''
}

function formatMetricValue(value: number, unit: string): string {
  if (!Number.isFinite(value)) return '—'
  if (unit === '%') return `${value.toFixed(1)}%`
  if (unit === '°C') return `${value.toFixed(1)} °C`
  if (unit === 'dBm') return `${value.toFixed(2)} dBm`
  if (unit === 'm') return `${valueNumberFormatter.format(value)} m`
  return `${valueNumberFormatter.format(value)}${unit ? ` ${unit}` : ''}`
}

function escapeHtml(input: string): string {
  return input.replace(/[&<>"']/g, (character) => {
    switch (character) {
      case '&':
        return '&amp;'
      case '<':
        return '&lt;'
      case '>':
        return '&gt;'
      case '"':
        return '&quot;'
      default:
        return '&#39;'
    }
  })
}

function formatSpan(startMs: number, endMs: number): string {
  const totalMinutes = Math.round(Math.max(0, endMs - startMs) / 60000)
  if (totalMinutes <= 0) return '不足 1 分钟'
  const days = Math.floor(totalMinutes / 1440)
  const hours = Math.floor((totalMinutes % 1440) / 60)
  const minutes = totalMinutes % 60
  if (days === 1 && hours === 0 && minutes === 0) return '24 小时'
  const parts: string[] = []
  if (days > 0) parts.push(`${days} 天`)
  if (hours > 0) parts.push(`${hours} 小时`)
  if (minutes > 0) parts.push(`${minutes} 分钟`)
  return parts.join(' ')
}

function rangeLabel(key: string): string {
  switch (key) {
    case '1h':
      return '1 小时'
    case '24h':
      return '24 小时'
    case '7d':
      return '7 天'
    case '30d':
      return '30 天'
    case 'custom':
      return '自定义'
    default:
      return key || '—'
  }
}

function describeResolution(resolution: string, bucketSeconds: number): string {
  if (resolution === 'raw') return '原始采样点'
  if (resolution === '1m') return '60 秒桶均值'
  if (resolution === '1h') return '1 小时桶均值'
  return bucketSeconds > 0 ? `${bucketSeconds} 秒桶均值` : '聚合采样'
}

function ponName(series: TrendSeries): string {
  const label = series.label.replace(/\s*在线\s*ONU\s*$/i, '').trim()
  if (label) return label
  const match = /^port:(\d+):(\d+):online_onus$/.exec(series.key)
  return match ? `PON 0/${match[1]}/${match[2]}` : series.key
}

function parsePortOrder(series: TrendSeries): [number, number] {
  const match = /^port:(\d+):(\d+)/.exec(series.key)
  if (!match) return [Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER]
  return [Number(match[1] ?? 0), Number(match[2] ?? 0)]
}

function onuName(onu: TrendOnuRef): string {
  return onu.description?.trim() || onu.sn
}

function onuOptionLabel(onu: TrendOnuRef): string {
  const description = onu.description?.trim()
  return description ? `${description} · ${onu.sn}` : onu.sn
}

const router = useRouter()
const auth = useAuthStore()

const range = ref<RangeKey>('24h')
const customRange = ref<string[] | null>(null)
const customError = ref('')
const appliedQuery = ref<AppliedQuery>({ range: '24h' })
const data = ref<TrendsResponse | null>(null)
const loading = ref(true)
const refreshing = ref(false)
const error = ref('')
const selectedPonKeys = ref<string[]>([])
const ponTouched = ref(false)
const selectedOnuSn = ref('')
const loadedSignature = ref('')
const isNarrow = ref(false)

let requestSeq = 0
let activeController: AbortController | null = null
let narrowQuery: MediaQueryList | null = null

const onus = computed<TrendOnuRef[]>(() => data.value?.onus ?? [])

const selectedOnu = computed<TrendOnuRef | null>(
  () => onus.value.find((onu) => onu.sn === selectedOnuSn.value) ?? null,
)

const onuKey = computed(() => (selectedOnuSn.value ? `onu:${selectedOnuSn.value}` : ''))

const ponAll = computed<TrendSeries[]>(() => {
  const list = (data.value?.series ?? []).filter(
    (series) => series.group === 'port' && series.key.endsWith(':online_onus'),
  )
  return [...list].sort((left, right) => {
    const [leftSlot, leftPort] = parsePortOrder(left)
    const [rightSlot, rightPort] = parsePortOrder(right)
    return leftSlot - rightSlot || leftPort - rightPort || left.key.localeCompare(right.key)
  })
})

const ponLabels = computed<Record<string, string>>(() => {
  const labels: Record<string, string> = {}
  const used = new Map<string, number>()
  for (const series of ponAll.value) {
    const base = ponName(series)
    const seen = used.get(base) ?? 0
    used.set(base, seen + 1)
    labels[series.key] = seen === 0 ? base : `${base} (${seen + 1})`
  }
  return labels
})

const ponColorMap = computed<Record<string, string>>(() => {
  const colors: Record<string, string> = {}
  ponAll.value.forEach((series, index) => {
    colors[series.key] = PON_PALETTE[index % PON_PALETTE.length] ?? COLORS.aqua
  })
  return colors
})

const allPonSelected = computed(
  () => ponAll.value.length > 0 && selectedPonKeys.value.length === ponAll.value.length,
)

const timeGrid = computed<TimeGrid | null>(() => {
  const payload = data.value
  if (!payload) return null
  const startMs = Date.parse(payload.range_start)
  const endMs = Date.parse(payload.range_end)
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs) || endMs <= startMs) return null

  const raw = payload.resolution === 'raw' || !(payload.bucket_seconds > 0)
  if (raw) {
    return {
      isRaw: true,
      bucketMs: 0,
      bucketSeconds: 0,
      axisStart: startMs,
      axisEnd: endMs,
      startMs,
      endMs,
      bucketCount: 0,
    }
  }

  const bucketSeconds = payload.bucket_seconds
  const bucketMs = bucketSeconds * 1000
  const axisStart = Math.floor(startMs / bucketMs) * bucketMs
  let axisEnd = Math.floor(endMs / bucketMs) * bucketMs
  if (axisEnd < axisStart) axisEnd = axisStart
  const bucketCount = Math.floor((axisEnd - axisStart) / bucketMs) + 1
  return {
    isRaw: false,
    bucketMs,
    bucketSeconds,
    axisStart,
    axisEnd,
    startMs,
    endMs,
    bucketCount,
  }
})

const rangeStartIso = computed(() => data.value?.range_start ?? '')
const rangeEndIso = computed(() => data.value?.range_end ?? '')
const rangeStartText = computed(() => formatDateTime(rangeStartIso.value))
const rangeEndText = computed(() => formatDateTime(rangeEndIso.value))
const rangeWindowText = computed(() => `${rangeStartText.value} → ${rangeEndText.value}`)
const generatedText = computed(() => formatDateTime(data.value?.generated_at ?? null))
const rangeText = computed(() => rangeLabel(data.value?.range_key ?? appliedQuery.value.range))

const spanText = computed(() => {
  const startMs = Date.parse(rangeStartIso.value)
  const endMs = Date.parse(rangeEndIso.value)
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs)) return '—'
  return formatSpan(startMs, endMs)
})

const latestSampleAt = computed<number | null>(() => {
  const payload = data.value
  if (!payload) return null
  let latest = -Infinity
  for (const series of payload.series) {
    for (const point of series.points) {
      const ts = Date.parse(point.ts)
      if (Number.isFinite(ts) && ts > latest) latest = ts
    }
  }
  return Number.isFinite(latest) ? latest : null
})

const latestSampleIso = computed(() =>
  latestSampleAt.value === null ? null : new Date(latestSampleAt.value).toISOString(),
)
const latestSampleText = computed(() => formatDateTime(latestSampleIso.value))

const resolutionText = computed(() => data.value?.resolution ?? '—')
const isRawResolution = computed(() => data.value?.resolution === 'raw')
const resolutionDetail = computed(() =>
  describeResolution(data.value?.resolution ?? '', data.value?.bucket_seconds ?? 0),
)
const bucketCount = computed(() => timeGrid.value?.bucketCount ?? 0)
const bucketText = computed(() => {
  if (isRawResolution.value) return '真实时间点'
  return `${valueNumberFormatter.format(bucketCount.value)} 桶`
})
const bucketDetail = computed(() => {
  if (isRawResolution.value) return '不补桶，仅真实采样点'
  return `每桶 ${data.value?.bucket_seconds ?? 0} 秒 · 缺桶填 null`
})

const headerMeta = computed<FreshnessMeta | null>(() => {
  const payload = data.value
  if (!payload) return null
  return {
    last_poll_at: latestSampleIso.value,
    last_success_at: payload.generated_at,
    data_stale: Boolean(error.value),
    stale_after_seconds: (AUTO_REFRESH_MS / 1000) * 3,
    poll_interval_seconds: AUTO_REFRESH_MS / 1000,
    device_status: error.value ? 'error' : 'ok',
    poll_duration_ms: null,
    last_error: error.value || null,
  }
})

function prepareSeries(source: TrendSeries, grid: TimeGrid): PreparedSeries {
  const clean: Array<{ ts: number; value: number }> = []
  for (const point of source.points ?? []) {
    const ts = Date.parse(point.ts)
    const value = Number(point.value)
    if (Number.isFinite(ts) && Number.isFinite(value)) clean.push({ ts, value })
  }
  clean.sort((left, right) => left.ts - right.ts)
  const lastSampleAt = clean.length ? (clean[clean.length - 1]?.ts ?? null) : null

  if (grid.isRaw) {
    return {
      data: clean.map((point) => [point.ts, point.value] as [number, number]),
      validCount: clean.length,
      lastSampleAt,
    }
  }

  const buckets = new Map<number, number>()
  for (const point of clean) {
    const bucket = Math.floor(point.ts / grid.bucketMs) * grid.bucketMs
    if (bucket < grid.axisStart || bucket > grid.axisEnd) continue
    buckets.set(bucket, point.value)
  }

  const dataPoints: Array<[number, number | null]> = []
  for (let index = 0; index < grid.bucketCount; index += 1) {
    const ts = grid.axisStart + index * grid.bucketMs
    const value = buckets.get(ts)
    dataPoints.push([ts, value === undefined ? null : value])
  }
  return { data: dataPoints, validCount: buckets.size, lastSampleAt }
}

function collectMetricLines(
  specs: MetricSpec[],
  matcher: (series: TrendSeries) => boolean,
  grid: TimeGrid | null,
): { lines: LineInput[]; missing: string[] } {
  const lines: LineInput[] = []
  const missing: string[] = []
  const pool = data.value?.series ?? []
  for (const spec of specs) {
    const source = pool.find((series) => matcher(series) && series.metric === spec.metric)
    if (!source || !grid) {
      missing.push(spec.name)
      continue
    }
    const prepared = prepareSeries(source, grid)
    if (prepared.validCount === 0) {
      missing.push(spec.name)
      continue
    }
    lines.push({
      name: spec.name,
      unit: spec.unit,
      color: spec.color,
      prepared,
      yAxisIndex: spec.yAxisIndex,
      dashed: spec.dashed,
      area: spec.area,
    })
  }
  return { lines, missing }
}

function buildTooltipHtml(params: unknown, lines: LineInput[]): string {
  const list: unknown[] = Array.isArray(params) ? params : params == null ? [] : [params]
  let timestamp: number | null = null
  const rows: string[] = []

  for (const item of list) {
    if (!item || typeof item !== 'object') continue
    const record = item as {
      seriesName?: unknown
      seriesIndex?: unknown
      value?: unknown
      data?: unknown
      axisValue?: unknown
    }
    const name = typeof record.seriesName === 'string' ? record.seriesName : ''
    const index = typeof record.seriesIndex === 'number' ? record.seriesIndex : -1
    const line = lines.find((entry) => entry.name === name) ?? (index >= 0 ? lines[index] : undefined)

    let pointTs: number | null = null
    let value: number | null = null
    const pair = Array.isArray(record.value)
      ? record.value
      : Array.isArray(record.data)
        ? record.data
        : null
    if (pair) {
      const parsedTs = Number(pair[0])
      if (Number.isFinite(parsedTs)) pointTs = parsedTs
      const candidate = pair[1]
      if (typeof candidate === 'number' && Number.isFinite(candidate)) value = candidate
    } else if (typeof record.value === 'number' && Number.isFinite(record.value)) {
      value = record.value
    }
    if (pointTs === null) {
      const parsedAxis = Number(record.axisValue)
      if (Number.isFinite(parsedAxis)) pointTs = parsedAxis
    }
    if (timestamp === null && pointTs !== null) timestamp = pointTs
    if (!line || value === null) continue

    rows.push(
      '<div style="display:flex;align-items:center;justify-content:space-between;gap:22px;line-height:1.75;">' +
        '<span style="display:inline-flex;align-items:center;gap:7px;min-width:0;color:#d6e5e1;">' +
        `<i style="display:inline-block;width:7px;height:7px;flex:0 0 auto;border-radius:50%;background:${line.color};"></i>` +
        `<span style="overflow-wrap:anywhere;">${escapeHtml(line.name)}</span>` +
        '</span>' +
        `<strong style="color:#fffaf1;font-family:'Cascadia Mono','Consolas',monospace;font-size:11px;font-weight:600;white-space:nowrap;">${escapeHtml(formatMetricValue(value, line.unit))}</strong>` +
        '</div>',
    )
  }

  const heading =
    timestamp === null
      ? ''
      : `<div style="margin-bottom:5px;color:#93aaa6;font-family:'Cascadia Mono','Consolas',monospace;font-size:10px;letter-spacing:.01em;">${escapeHtml(
          formatDateTime(new Date(timestamp).toISOString()),
        )}<span style="margin-left:5px;color:#6d8986;font-family:inherit;">Asia/Shanghai</span></div>`
  const body = rows.length
    ? rows.join('')
    : '<div style="color:#f4c170;font-size:11px;line-height:1.6;">该时刻无有效采样，不插值</div>'
  return `<div style="padding:9px 12px 10px;min-width:188px;max-width:300px;">${heading}<div>${body}</div></div>`
}

function buildChartOption(lines: LineInput[], axes: YAxisSpec[], grid: TimeGrid): EChartsOption {
  const spanMs = Math.max(1, grid.endMs - grid.startMs)
  const usedAxes = new Set<number>(lines.map((line) => line.yAxisIndex))

  const yAxis: YAxisComponentOption[] = axes.map((axis, index) => {
    const visible = usedAxes.has(index)
    return {
      type: 'value',
      show: visible,
      position: axis.position,
      min: axis.min,
      max: axis.max,
      scale: axis.scale ?? false,
      splitNumber: 4,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: {
        color: '#667e80',
        fontSize: 10.5,
        margin: 8,
        formatter: (value: number) => `${formatAxisNumber(value)}${axis.tickUnit ?? ''}`,
      },
      splitLine: {
        show: visible && axis.splitLine !== false,
        lineStyle: { color: '#e4ece7', type: 'dashed' },
      },
    }
  })

  const xAxis: XAxisComponentOption = {
    type: 'time',
    min: grid.axisStart,
    max: grid.axisEnd,
    axisLine: { lineStyle: { color: '#c7d5ce' } },
    axisTick: { show: false },
    axisLabel: {
      color: '#667e80',
      fontSize: 10.5,
      margin: 9,
      hideOverlap: true,
      formatter: (value: number) => formatAxisTick(value, spanMs),
    },
    splitLine: { show: true, lineStyle: { color: '#e8eee9', type: 'dashed' } },
  }

  const series: LineSeriesOption[] = lines.map((line) => {
    const total = line.prepared.data.length
    const sparse =
      total > 0 &&
      line.prepared.validCount > 0 &&
      (line.prepared.validCount <= 48 || line.prepared.validCount / total < 0.45)
    return {
      type: 'line',
      name: line.name,
      data: line.prepared.data,
      yAxisIndex: line.yAxisIndex,
      connectNulls: false,
      smooth: false,
      showSymbol: sparse,
      symbol: 'circle',
      symbolSize: sparse ? 5 : 4,
      lineStyle: {
        color: line.color,
        width: 2,
        type: line.dashed ? 'dashed' : 'solid',
      },
      itemStyle: {
        color: line.color,
        borderColor: '#fbfcf9',
        borderWidth: sparse ? 1 : 0,
      },
      areaStyle: line.area ? { color: 'rgba(63, 125, 149, 0.1)' } : undefined,
      emphasis: { focus: 'series' },
      animation: false,
    }
  })

  return {
    animation: false,
    color: lines.map((line) => line.color),
    grid: { left: 2, right: 6, top: 44, bottom: 2, containLabel: true },
    legend: {
      type: 'scroll',
      top: 0,
      left: 0,
      right: 0,
      icon: 'roundRect',
      itemWidth: 11,
      itemHeight: 4,
      itemGap: 14,
      textStyle: {
        color: '#4e6869',
        fontSize: 11,
        fontFamily: "'Microsoft YaHei UI', 'Microsoft YaHei', sans-serif",
      },
      inactiveColor: '#b6c4bf',
      pageIconColor: '#248e85',
      pageIconInactiveColor: '#b6c4bf',
      pageTextStyle: { color: '#6f8788', fontSize: 10 },
      formatter: (name: string) => {
        const line = lines.find((entry) => entry.name === name)
        return line ? `${name}（${line.unit}）` : name
      },
      data: lines.map((line) => line.name),
    },
    tooltip: {
      trigger: 'axis',
      confine: true,
      transitionDuration: 0,
      backgroundColor: 'rgba(11, 36, 43, 0.97)',
      borderColor: 'rgba(122, 223, 209, 0.28)',
      borderWidth: 1,
      padding: 0,
      extraCssText: 'border-radius: 5px; box-shadow: 0 12px 28px rgba(4, 20, 24, 0.3);',
      textStyle: {
        color: '#eef5ef',
        fontSize: 11.5,
        fontFamily: "'Microsoft YaHei UI', 'Microsoft YaHei', sans-serif",
      },
      axisPointer: {
        type: 'line',
        lineStyle: { color: 'rgba(17, 42, 47, 0.42)', width: 1, type: 'dashed' },
      },
      formatter: (params: unknown) => buildTooltipHtml(params, lines),
    },
    xAxis,
    yAxis,
    series,
  }
}

function describeChart(title: string, lines: LineInput[], subject = ''): string {
  const payload = data.value
  if (!payload || lines.length === 0) return `${title}趋势图：当前时段无有效采样。`
  const period = `${formatDateTime(payload.range_start)} 至 ${formatDateTime(payload.range_end)}（Asia/Shanghai）`
  return `${title}趋势图${subject ? `，${subject}` : ''}：${lines.map((line) => line.name).join('、')}；查询周期 ${period}；空段为无有效采样，不插值。`
}

const resourceView = computed<ChartView>(() => {
  const grid = timeGrid.value
  const { lines, missing } = collectMetricLines(
    RESOURCE_SPECS,
    (series) => series.group === 'device',
    grid,
  )
  const hasData = grid !== null && lines.length > 0
  return {
    option: hasData && grid ? buildChartOption(lines, RESOURCE_AXES, grid) : null,
    hasData,
    emptyTitle: '当前时段没有设备资源采样',
    emptyHint: 'CPU、内存与温度尚无采样；可切换时间范围，或确认轮询正常后重试。',
    missing,
    footNote: missing.length ? `无采样：${missing.join('、')}` : `序列 ${lines.length} 条`,
    ariaLabel: describeChart('设备资源', lines),
  }
})

const overviewView = computed<ChartView>(() => {
  const grid = timeGrid.value
  const { lines, missing } = collectMetricLines(
    OVERVIEW_SPECS,
    (series) => series.group === 'device',
    grid,
  )
  const hasData = grid !== null && lines.length > 0
  return {
    option: hasData && grid ? buildChartOption(lines, OVERVIEW_AXES, grid) : null,
    hasData,
    emptyTitle: '当前时段没有在线概况采样',
    emptyHint: 'ONU 与 PON 的数量快照尚未入库；可切换时间范围，或确认轮询正常后重试。',
    missing,
    footNote: missing.length ? `无采样：${missing.join('、')}` : `序列 ${lines.length} 条`,
    ariaLabel: describeChart('在线概况', lines),
  }
})

const ponView = computed<ChartView>(() => {
  const grid = timeGrid.value
  const all = ponAll.value
  const selected = all.filter((series) => selectedPonKeys.value.includes(series.key))
  const lines: LineInput[] = []
  if (grid) {
    for (const series of selected) {
      const prepared = prepareSeries(series, grid)
      if (prepared.validCount === 0) continue
      lines.push({
        name: ponLabels.value[series.key] ?? series.key,
        unit: '台',
        color: ponColorMap.value[series.key] ?? COLORS.aqua,
        prepared,
        yAxisIndex: 0,
      })
    }
  }
  const hasData = lines.length > 0

  let emptyTitle = '当前时段没有 PON 在线采样'
  let emptyHint = '端口级在线 ONU 数尚未入库，或该设备未上报 PON 口数据；可切换时间范围后重试。'
  if (all.length > 0 && selected.length === 0) {
    emptyTitle = '未选择 PON 口'
    emptyHint = '在上方点选至少一个 PON 口，或点击“全选”，查看各 PON 口在线 ONU 数。'
  } else if (all.length > 0 && selected.length > 0 && lines.length === 0) {
    emptyTitle = '所选 PON 口没有有效采样'
    emptyHint = '当前时段内所选端口的在线 ONU 数没有有效采样；可切换其他 PON 口或时间范围。'
  }

  return {
    option: hasData && grid ? buildChartOption(lines, PON_AXES, grid) : null,
    hasData,
    emptyTitle,
    emptyHint,
    missing: [],
    footNote: all.length
      ? `已选 ${selected.length} / ${all.length} 个 PON 口`
      : '无 PON 口采样',
    ariaLabel: describeChart('PON 在线 ONU', lines),
  }
})

function onuEmptyCopy(kind: 'optical' | 'distance'): { title: string; hint: string } {
  if (onus.value.length === 0) {
    return {
      title: '当前没有 ONU 记录',
      hint: '面板尚未采集到 ONU 列表，暂时无法展示光功率与测距。',
    }
  }
  const onu = selectedOnu.value
  if (!onu) {
    return {
      title: '请选择一台 ONU',
      hint: '在上方 ONU 下拉框中选择一台 ONU，查看其光功率与测距趋势。',
    }
  }
  const offline = onu.online_state !== 'online'
  if (kind === 'optical') {
    return offline
      ? {
          title: '该 ONU 当前离线，没有光功率采样',
          hint: '离线 ONU 通常不上报收光、发光与 OLT 收光；可改选其他 ONU，或切换时间范围。',
        }
      : {
          title: '所选 ONU 在此时段没有光功率采样',
          hint: 'ONU 光功率约 5 分钟采样一次；可能尚未产生新采样或已被保留策略清理。',
        }
  }
  return offline
    ? {
        title: '该 ONU 当前离线，没有测距采样',
        hint: '离线 ONU 通常不上报测距距离；可改选其他 ONU，或切换时间范围。',
      }
    : {
        title: '所选 ONU 在此时段没有测距采样',
        hint: '测距距离约 5 分钟采样一次；可能尚未产生新采样或已被保留策略清理。',
      }
}

const onuOpticalView = computed<ChartView>(() => {
  const grid = timeGrid.value
  const { lines, missing } = collectMetricLines(
    ONU_OPTICAL_SPECS,
    (series) => series.group === 'onu' && series.entity_key === onuKey.value,
    grid,
  )
  const empty = onuEmptyCopy('optical')
  const hasData = grid !== null && lines.length > 0
  return {
    option: hasData && grid ? buildChartOption(lines, ONU_OPTICAL_AXES, grid) : null,
    hasData,
    emptyTitle: empty.title,
    emptyHint: empty.hint,
    missing,
    footNote: missing.length ? `无采样：${missing.join('、')}` : `序列 ${lines.length} 条`,
    ariaLabel: describeChart(
      'ONU 光功率',
      lines,
      selectedOnu.value ? `${onuName(selectedOnu.value)}（${selectedOnu.value.sn}）` : '',
    ),
  }
})

const onuDistanceView = computed<ChartView>(() => {
  const grid = timeGrid.value
  const { lines, missing } = collectMetricLines(
    ONU_DISTANCE_SPECS,
    (series) => series.group === 'onu' && series.entity_key === onuKey.value,
    grid,
  )
  const empty = onuEmptyCopy('distance')
  const hasData = grid !== null && lines.length > 0
  return {
    option: hasData && grid ? buildChartOption(lines, ONU_DISTANCE_AXES, grid) : null,
    hasData,
    emptyTitle: empty.title,
    emptyHint: empty.hint,
    missing,
    footNote: missing.length ? `无采样：${missing.join('、')}` : `序列 ${lines.length} 条`,
    ariaLabel: describeChart(
      'ONU 测距',
      lines,
      selectedOnu.value ? `${onuName(selectedOnu.value)}（${selectedOnu.value.sn}）` : '',
    ),
  }
})

const onuOpticalSubtitle = computed(() => {
  const onu = selectedOnu.value
  return onu
    ? `${onuName(onu)} · ${onu.sn} 的 ONU 收光、ONU 发光与 OLT 收光，共用左轴。`
    : '从上方选择一台 ONU，查看 ONU 收光、ONU 发光与 OLT 收光。'
})

const onuDistanceSubtitle = computed(() => {
  const onu = selectedOnu.value
  return onu
    ? `${onuName(onu)} · ${onu.sn} 的测距距离，单独以 m 为单位展示。`
    : '从上方选择一台 ONU，查看测距距离。'
})

function setPonKeys(keys: string[]) {
  const wanted = new Set(keys)
  selectedPonKeys.value = ponAll.value
    .filter((series) => wanted.has(series.key))
    .map((series) => series.key)
  ponTouched.value = true
}

function togglePon(key: string) {
  const next = new Set(selectedPonKeys.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  setPonKeys([...next])
}

function selectAllPon() {
  setPonKeys(ponAll.value.map((series) => series.key))
}

function clearPon() {
  setPonKeys([])
}

function syncPonSelection() {
  const available = ponAll.value.map((series) => series.key)
  if (!ponTouched.value) {
    selectedPonKeys.value = available
    return
  }
  const chosen = new Set(selectedPonKeys.value)
  selectedPonKeys.value = available.filter((key) => chosen.has(key))
}

function pickDefaultOnu(list: TrendOnuRef[], seriesList: TrendSeries[]): string {
  if (list.length === 0) return ''
  const withData = new Set<string>()
  for (const series of seriesList) {
    if (series.group !== 'onu' || !series.entity_key.startsWith('onu:')) continue
    if ((series.points ?? []).length === 0) continue
    withData.add(series.entity_key.slice(4))
  }
  const preferred = list.find((onu) => onu.online_state === 'online' && withData.has(onu.sn))
  if (preferred) return preferred.sn
  const sampled = list.find((onu) => withData.has(onu.sn))
  if (sampled) return sampled.sn
  const online = list.find((onu) => onu.online_state === 'online')
  return (online ?? list[0])?.sn ?? ''
}

function syncOnuSelection() {
  const list = data.value?.onus ?? []
  if (list.length === 0) {
    selectedOnuSn.value = ''
    return
  }
  if (selectedOnuSn.value && list.some((onu) => onu.sn === selectedOnuSn.value)) return
  selectedOnuSn.value = pickDefaultOnu(list, data.value?.series ?? [])
}

function applyPayload(payload: TrendsResponse, signature: string) {
  data.value = payload
  if (loadedSignature.value !== signature) {
    loadedSignature.value = signature
    ponTouched.value = false
  }
  syncPonSelection()
  syncOnuSelection()
}

function querySignature(query: AppliedQuery): string {
  return query.range === 'custom' ? `custom:${query.start ?? ''}|${query.end ?? ''}` : query.range
}

function buildTrendPath(query: AppliedQuery): string {
  const params = new URLSearchParams()
  params.set('range', query.range)
  if (query.range === 'custom' && query.start && query.end) {
    params.set('start', query.start)
    params.set('end', query.end)
  }
  return `/trends?${params.toString()}`
}

function sameQuery(left: AppliedQuery, right: AppliedQuery): boolean {
  return (
    left.range === right.range &&
    (left.range !== 'custom' || (left.start === right.start && left.end === right.end))
  )
}

async function load(mode: 'replace' | 'refresh') {
  if (mode === 'refresh' && (loading.value || refreshing.value)) return
  const effectiveMode = mode === 'refresh' && data.value === null ? 'replace' : mode
  const query: AppliedQuery = { ...appliedQuery.value }
  if (query.range === 'custom' && (!query.start || !query.end)) return
  const signature = querySignature(query)

  const seq = ++requestSeq
  activeController?.abort()
  const controller = new AbortController()
  activeController = controller

  if (effectiveMode === 'replace') {
    loading.value = true
    refreshing.value = false
  } else {
    refreshing.value = true
  }
  error.value = ''

  try {
    const payload = await apiRequest<TrendsResponse>(buildTrendPath(query), {
      signal: controller.signal,
    })
    if (seq !== requestSeq) return
    applyPayload(payload, signature)
  } catch (caught) {
    if (seq !== requestSeq) return
    if (caught instanceof DOMException && caught.name === 'AbortError') return
    if (caught instanceof ApiError && caught.status === 401) {
      auth.clear()
      await router.replace({ name: 'login' })
      return
    }
    error.value = errorText(caught)
  } finally {
    if (seq === requestSeq) {
      loading.value = false
      refreshing.value = false
      activeController = null
    }
  }
}

function pad2(value: number): string {
  return String(value).padStart(2, '0')
}

function toPickerValue(date: Date): string {
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}T${pad2(
    date.getHours(),
  )}:${pad2(date.getMinutes())}:${pad2(date.getSeconds())}`
}

function setDefaultCustomRange() {
  const end = new Date()
  end.setSeconds(0, 0)
  const start = new Date(end.getTime() - DEFAULT_CUSTOM_SPAN_MS)
  customRange.value = [toPickerValue(start), toPickerValue(end)]
}

type CustomValidation =
  | { ok: true; startIso: string; endIso: string }
  | { ok: false; message: string }

function validateCustomSelection(value: string[] | null | undefined): CustomValidation {
  if (!Array.isArray(value) || value.length !== 2 || !value[0] || !value[1]) {
    return { ok: false, message: '请选择开始与结束时间' }
  }
  const start = new Date(value[0])
  const end = new Date(value[1])
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) {
    return { ok: false, message: '时间格式无效，请重新选择开始与结束时间' }
  }
  if (end.getTime() <= start.getTime()) {
    return { ok: false, message: '结束时间必须晚于开始时间' }
  }
  if (end.getTime() - start.getTime() > MAX_CUSTOM_SPAN_MS) {
    return { ok: false, message: '自定义时间范围不能超过 366 天' }
  }
  return { ok: true, startIso: start.toISOString(), endIso: end.toISOString() }
}

function setCustomError(message: string) {
  customError.value = data.value ? `${message}。当前图表仍为上一次有效查询。` : message
}

function applyCustomSelection(): boolean {
  const validation = validateCustomSelection(customRange.value)
  if (!validation.ok) {
    setCustomError(validation.message)
    return false
  }
  customError.value = ''
  const next: AppliedQuery = {
    range: 'custom',
    start: validation.startIso,
    end: validation.endIso,
  }
  if (sameQuery(appliedQuery.value, next) && data.value && !error.value) return true
  appliedQuery.value = next
  void load('replace')
  return true
}

function selectRange(next: RangeKey) {
  if (next === range.value) return
  range.value = next
  customError.value = ''
  if (next === 'custom') {
    if (!validateCustomSelection(customRange.value).ok) setDefaultCustomRange()
    applyCustomSelection()
    return
  }
  appliedQuery.value = { range: next }
  void load('replace')
}

function handleCustomChange(value: unknown) {
  if (range.value !== 'custom') return
  if (Array.isArray(value)) {
    const next = value.filter(
      (item): item is string => typeof item === 'string' && item.length > 0,
    )
    customRange.value = next.length === 2 ? next : null
  } else {
    customRange.value = null
  }
  applyCustomSelection()
}

function refreshNow() {
  if (loading.value || refreshing.value) return
  if (range.value === 'custom') {
    const validation = validateCustomSelection(customRange.value)
    if (!validation.ok) {
      setCustomError(validation.message)
      return
    }
    customError.value = ''
    const next: AppliedQuery = {
      range: 'custom',
      start: validation.startIso,
      end: validation.endIso,
    }
    const changed = !sameQuery(appliedQuery.value, next)
    appliedQuery.value = next
    void load(changed ? 'replace' : 'refresh')
    return
  }
  void load('refresh')
}

function retry() {
  if (data.value) {
    refreshNow()
    return
  }
  if (loading.value || refreshing.value) return
  void load('replace')
}

async function autoRefresh() {
  if (range.value === 'custom' && customError.value) return
  await load('refresh')
}

function syncNarrow(event: MediaQueryListEvent) {
  isNarrow.value = event.matches
}

onMounted(() => {
  narrowQuery = window.matchMedia('(max-width: 680px)')
  isNarrow.value = narrowQuery.matches
  narrowQuery.addEventListener('change', syncNarrow)
  void load('replace')
})

onUnmounted(() => {
  requestSeq += 1
  activeController?.abort()
  activeController = null
  narrowQuery?.removeEventListener('change', syncNarrow)
  narrowQuery = null
})

useAutoRefresh(autoRefresh, AUTO_REFRESH_MS)
</script>

<template>
  <div class="page trends-page">
    <PageHeader
      title="历史趋势"
      subtitle="只读采样回看：设备资源、PON 口与 ONU 光链路指标随时间的变化；缺失区间不插值，断点即无有效采样。"
      :meta="headerMeta"
      :refreshing="loading || refreshing"
      @refresh="refreshNow"
    />

    <div v-if="error && data" class="inline-alert" role="alert">
      <WarningFilled aria-hidden="true" />
      <span>本次查询失败：{{ error }}。以下保留上一次成功的数据（{{ rangeWindowText }}）。</span>
      <button class="text-link" type="button" @click="retry">重试</button>
    </div>

    <section class="query-panel panel" aria-label="时间范围筛选">
      <div class="query-row">
        <div class="query-lead">
          <span class="query-kicker">时间范围</span>
          <div class="range-tabs" role="group" aria-label="选择时间范围">
            <button
              v-for="option in RANGE_OPTIONS"
              :key="option.key"
              type="button"
              class="range-tab"
              :class="{ 'range-tab--active': range === option.key }"
              :aria-pressed="range === option.key"
              @click="selectRange(option.key)"
            >
              {{ option.label }}
            </button>
          </div>
        </div>
        <p class="auto-note" title="每 15 秒自动刷新；页面不可见时暂停，重新可见时立即刷新">
          <span class="live-dot" aria-hidden="true"></span>
          <span>每 15 秒自动刷新</span>
          <span class="auto-note__sep" aria-hidden="true">·</span>
          <span>页面不可见时暂停</span>
        </p>
      </div>

      <div v-if="range === 'custom'" class="custom-row">
        <el-date-picker
          v-model="customRange"
          class="custom-picker"
          type="datetimerange"
          range-separator="至"
          start-placeholder="开始时间"
          end-placeholder="结束时间"
          format="YYYY-MM-DD HH:mm"
          value-format="YYYY-MM-DDTHH:mm:ss"
          :default-time="defaultPickerTime"
          :single-panel="isNarrow"
          :clearable="true"
          popper-class="trend-date-popper"
          aria-label="自定义时间范围"
          @change="handleCustomChange"
        />
        <span class="custom-hint">
          <Calendar aria-hidden="true" />
          <span>选择后自动查询 · 最长 366 天 · 提交为 ISO UTC</span>
        </span>
      </div>
      <p v-if="customError" class="custom-error" role="alert">
        <WarningFilled aria-hidden="true" />
        <span>{{ customError }}</span>
      </p>
    </section>

    <div
      v-if="loading && !data"
      class="trends-skeleton"
      aria-busy="true"
      aria-label="正在读取历史趋势"
    >
      <div class="skeleton skeleton-ledger" aria-hidden="true"></div>
      <div class="skeleton-grid" aria-hidden="true">
        <div class="skeleton skeleton-card"></div>
        <div class="skeleton skeleton-card"></div>
        <div class="skeleton skeleton-card skeleton-card--wide"></div>
        <div class="skeleton skeleton-card"></div>
      </div>
      <p class="skeleton-caption">
        <Timer aria-hidden="true" />
        <span>正在读取采样区间并生成时间轴…</span>
      </p>
    </div>

    <div v-else-if="!data" class="state-block" role="alert">
      <div>
        <strong>读不到历史趋势</strong>
        <span>{{ error || '监控服务没有返回采样数据。' }}</span>
      </div>
      <button class="btn btn--line" type="button" @click="retry">重试</button>
    </div>

    <template v-else>
      <section class="ledger" aria-label="当前查询元信息">
        <div class="ledger__head">
          <p class="ledger__kicker">
            <span class="ledger__rule" aria-hidden="true"></span>
            <span>当前查询 · {{ rangeText }}</span>
          </p>
          <span class="ledger__tz">Asia/Shanghai · UTC+08:00</span>
        </div>
        <div class="ledger__body">
          <div class="ledger__window">
            <span class="ledger__label">查询周期</span>
            <p class="ledger__period">
              <time :datetime="rangeStartIso" :title="`UTC: ${rangeStartIso}`">{{ rangeStartText }}</time>
              <span class="ledger__arrow" aria-hidden="true">→</span>
              <time :datetime="rangeEndIso" :title="`UTC: ${rangeEndIso}`">{{ rangeEndText }}</time>
            </p>
            <span class="ledger__span">窗口跨度 {{ spanText }}</span>
          </div>
          <dl class="ledger__facts">
            <div>
              <dt>resolution</dt>
              <dd>
                <span class="ledger__res mono">{{ resolutionText }}</span>
                <small>{{ resolutionDetail }}</small>
              </dd>
            </div>
            <div>
              <dt>时间轴</dt>
              <dd>
                <span class="mono">{{ bucketText }}</span>
                <small>{{ bucketDetail }}</small>
              </dd>
            </div>
            <div>
              <dt>最近采样</dt>
              <dd class="mono">{{ latestSampleText }}</dd>
            </div>
            <div>
              <dt>查询生成</dt>
              <dd class="mono">{{ generatedText }}</dd>
            </div>
          </dl>
        </div>
        <p class="ledger__note">
          时间按 Asia/Shanghai 展示 · 最近采样取本次返回序列的最后有效点 · ONU 光功率与测距约 5 分钟采样
        </p>
      </section>

      <div
        class="charts-grid"
        :class="{ 'is-loading': loading || refreshing }"
        :aria-busy="loading || refreshing"
      >
        <article class="panel chart-card chart-card--resource" aria-labelledby="trend-resource-title">
          <header class="chart-head">
            <div class="chart-title">
              <p class="chart-kicker">
                <span class="chart-kicker__index">01</span>
                <span>DEVICE LOAD</span>
              </p>
              <h2 id="trend-resource-title">设备资源</h2>
              <p class="chart-sub">CPU 与内存使用率共用左轴，设备温度走右轴；双轴刻度均标注单位。</p>
            </div>
            <div class="chart-units" aria-label="图表单位">
              <span class="unit-chip"><i>左轴</i>%</span>
              <span class="unit-chip"><i>右轴</i>°C</span>
            </div>
          </header>
          <TrendChart
            :option="resourceView.option"
            :has-data="resourceView.hasData"
            :empty-title="resourceView.emptyTitle"
            :empty-hint="resourceView.emptyHint"
            :aria-label="resourceView.ariaLabel"
            height="clamp(246px, 25vw, 292px)"
          />
          <footer class="chart-foot">
            <span class="chart-foot__sampling">断点/空段 = 无有效采样，不插值</span>
            <span class="chart-foot__aside">{{ resourceView.footNote }}</span>
          </footer>
        </article>

        <article class="panel chart-card chart-card--overview" aria-labelledby="trend-online-title">
          <header class="chart-head">
            <div class="chart-title">
              <p class="chart-kicker">
                <span class="chart-kicker__index">02</span>
                <span>ONLINE SUMMARY</span>
              </p>
              <h2 id="trend-online-title">在线概况</h2>
              <p class="chart-sub">ONU 在线 / 总数与 PON Up / 总数；总数用虚线区分，单位随图例标注。</p>
            </div>
            <div class="chart-units" aria-label="图表单位">
              <span class="unit-chip"><i>ONU</i>台</span>
              <span class="unit-chip"><i>PON</i>个</span>
            </div>
          </header>
          <TrendChart
            :option="overviewView.option"
            :has-data="overviewView.hasData"
            :empty-title="overviewView.emptyTitle"
            :empty-hint="overviewView.emptyHint"
            :aria-label="overviewView.ariaLabel"
            height="clamp(246px, 25vw, 292px)"
          />
          <footer class="chart-foot">
            <span class="chart-foot__sampling">断点/空段 = 无有效采样，不插值</span>
            <span class="chart-foot__aside">{{ overviewView.footNote }}</span>
          </footer>
        </article>

        <article class="panel chart-card chart-card--pon" aria-labelledby="trend-pon-title">
          <header class="chart-head">
            <div class="chart-title">
              <p class="chart-kicker">
                <span class="chart-kicker__index">03</span>
                <span>PON PORTS</span>
              </p>
              <h2 id="trend-pon-title">PON 在线 ONU</h2>
              <p class="chart-sub">各 PON 口在线 ONU 数（台）；默认全选当前有数据的端口，支持多选与全选。</p>
            </div>
            <div class="chart-units" aria-label="图表单位">
              <span class="unit-chip"><i>单位</i>台</span>
            </div>
          </header>

          <div v-if="ponAll.length" class="pon-picker">
            <div class="pon-picker__head">
              <span class="pon-picker__label">
                PON 口
                <span class="pon-picker__count">{{ selectedPonKeys.length }} / {{ ponAll.length }}</span>
              </span>
              <div class="pon-picker__actions">
                <button
                  class="text-link pon-action"
                  type="button"
                  :disabled="allPonSelected"
                  @click="selectAllPon"
                >
                  全选
                </button>
                <button
                  class="text-link pon-action"
                  type="button"
                  :disabled="selectedPonKeys.length === 0"
                  @click="clearPon"
                >
                  清空
                </button>
              </div>
            </div>
            <div class="pon-chips" role="group" aria-label="PON 口多选">
              <button
                v-for="series in ponAll"
                :key="series.key"
                type="button"
                class="pon-chip"
                :class="{ 'pon-chip--on': selectedPonKeys.includes(series.key) }"
                :aria-pressed="selectedPonKeys.includes(series.key)"
                :title="`切换 ${ponLabels[series.key] || series.key}`"
                @click="togglePon(series.key)"
              >
                <i
                  class="pon-chip__dot"
                  :style="{
                    borderColor: ponColorMap[series.key],
                    background: selectedPonKeys.includes(series.key)
                      ? ponColorMap[series.key]
                      : 'transparent',
                  }"
                  aria-hidden="true"
                ></i>
                <span>{{ ponLabels[series.key] || series.key }}</span>
              </button>
            </div>
          </div>

          <TrendChart
            :option="ponView.option"
            :has-data="ponView.hasData"
            :empty-title="ponView.emptyTitle"
            :empty-hint="ponView.emptyHint"
            :aria-label="ponView.ariaLabel"
            height="clamp(252px, 25vw, 308px)"
          />
          <footer class="chart-foot">
            <span class="chart-foot__sampling">断点/空段 = 无有效采样，不插值</span>
            <span class="chart-foot__aside">{{ ponView.footNote }}</span>
          </footer>
        </article>

        <section class="panel focus-bar" aria-labelledby="trend-onu-focus-title">
          <div class="focus-bar__copy">
            <p class="chart-kicker"><span>ONU FOCUS</span></p>
            <h2 id="trend-onu-focus-title">ONU 光功率与测距</h2>
            <p class="focus-bar__hint">
              光功率与测距约 5 分钟采样一次；下拉列表包含离线 ONU，选中后会展示对应的无数据空态。
            </p>
          </div>
          <div class="focus-bar__control">
            <label class="focus-bar__field-label" for="trend-onu-select">选择 ONU</label>
            <el-select
              id="trend-onu-select"
              v-model="selectedOnuSn"
              class="onu-select"
              filterable
              :disabled="onus.length === 0"
              :placeholder="onus.length ? '选择 ONU（可搜索描述 / SN）' : '当前没有 ONU 记录'"
              popper-class="trend-onu-popper"
              aria-label="选择 ONU"
            >
              <el-option
                v-for="onu in onus"
                :key="onu.sn"
                :label="onuOptionLabel(onu)"
                :value="onu.sn"
              >
                <div class="onu-opt">
                  <span class="onu-opt__name">{{ onu.description || '未命名 ONU' }}</span>
                  <span class="onu-opt__side">
                    <span class="onu-opt__sn mono">{{ onu.sn }}</span>
                    <span
                      class="onu-opt__state"
                      :class="`onu-opt__state--${onu.online_state}`"
                    >
                      {{ onuStateMeta(onu.online_state).label }}
                    </span>
                  </span>
                </div>
              </el-option>
            </el-select>
            <div v-if="selectedOnu" class="focus-meta">
              <StatusPill
                :tone="onuStateMeta(selectedOnu.online_state).tone"
                :label="onuStateMeta(selectedOnu.online_state).label"
              />
              <span class="focus-meta__model">{{ selectedOnu.model || '型号未上报' }}</span>
              <span class="focus-meta__sn mono">{{ selectedOnu.sn }}</span>
            </div>
            <p v-else class="focus-meta focus-meta__empty">
              {{ onus.length ? '请在上方选择一台 ONU' : '面板尚未采集到 ONU 列表' }}
            </p>
          </div>
        </section>

        <article
          class="panel chart-card chart-card--onu-optical"
          aria-labelledby="trend-onu-optical-title"
        >
          <header class="chart-head">
            <div class="chart-title">
              <p class="chart-kicker">
                <span class="chart-kicker__index">04</span>
                <span>ONU OPTICAL</span>
              </p>
              <h2 id="trend-onu-optical-title">ONU 光功率</h2>
              <p class="chart-sub">{{ onuOpticalSubtitle }}</p>
            </div>
            <div class="chart-units" aria-label="图表单位">
              <span class="unit-chip"><i>单位</i>dBm</span>
            </div>
          </header>
          <TrendChart
            :option="onuOpticalView.option"
            :has-data="onuOpticalView.hasData"
            :empty-title="onuOpticalView.emptyTitle"
            :empty-hint="onuOpticalView.emptyHint"
            :aria-label="onuOpticalView.ariaLabel"
            height="clamp(246px, 25vw, 292px)"
          />
          <footer class="chart-foot">
            <span class="chart-foot__sampling">断点/空段 = 无有效采样，不插值</span>
            <span class="chart-foot__aside">{{ onuOpticalView.footNote }}</span>
          </footer>
        </article>

        <article
          class="panel chart-card chart-card--onu-distance"
          aria-labelledby="trend-onu-distance-title"
        >
          <header class="chart-head">
            <div class="chart-title">
              <p class="chart-kicker">
                <span class="chart-kicker__index">05</span>
                <span>ONU RANGING</span>
              </p>
              <h2 id="trend-onu-distance-title">ONU 测距</h2>
              <p class="chart-sub">{{ onuDistanceSubtitle }}</p>
            </div>
            <div class="chart-units" aria-label="图表单位">
              <span class="unit-chip"><i>单位</i>m</span>
            </div>
          </header>
          <TrendChart
            :option="onuDistanceView.option"
            :has-data="onuDistanceView.hasData"
            :empty-title="onuDistanceView.emptyTitle"
            :empty-hint="onuDistanceView.emptyHint"
            :aria-label="onuDistanceView.ariaLabel"
            height="clamp(246px, 25vw, 292px)"
          />
          <footer class="chart-foot">
            <span class="chart-foot__sampling">断点/空段 = 无有效采样，不插值</span>
            <span class="chart-foot__aside">{{ onuDistanceView.footNote }}</span>
          </footer>
        </article>
      </div>

      <aside class="sampling-note" aria-label="采样与插值说明">
        <span class="sampling-note__mark" aria-hidden="true"><InfoFilled /></span>
        <p>
          <strong>读图约定</strong>：断点/空段 = 无有效采样，不插值。1m / 1h 按
          <code>range_start</code>、<code>range_end</code> 与 <code>bucket_seconds</code>
          生成完整时间轴，缺失桶填入 <code>null</code>，折线在空桶处断开；raw 仅使用真实采样点。时间统一按
          Asia/Shanghai 展示，ONU 光功率与测距约 5 分钟采样一次。
        </p>
      </aside>
    </template>
  </div>
</template>

<style scoped>
.trends-page {
  min-width: 0;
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

.state-block {
  flex-wrap: wrap;
  row-gap: 10px;
}

.state-block > div {
  min-width: 0;
}

/* ---------- query toolbar ---------- */
.query-panel {
  margin-bottom: 14px;
  padding: 13px 16px;
}

.query-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 18px;
}

.query-lead {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px 12px;
  min-width: 0;
}

.query-kicker {
  color: var(--muted);
  font-family: var(--font-display);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.08em;
  white-space: nowrap;
}

.range-tabs {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 2px;
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 4px;
}

.range-tab {
  height: 34px;
  padding: 0 13px;
  color: var(--muted);
  background: transparent;
  border: 0;
  border-radius: 2px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
  transition:
    background-color 0.16s ease,
    color 0.16s ease;
}

.range-tab:hover:not(.range-tab--active) {
  color: var(--text);
  background: rgba(36, 142, 133, 0.07);
}

.range-tab--active {
  color: var(--ink);
  background: var(--amber);
  box-shadow: 0 1px 0 rgba(11, 36, 43, 0.08);
}

.auto-note {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  color: var(--muted);
  font-size: 10.5px;
  white-space: nowrap;
}

.auto-note .live-dot {
  width: 6px;
  height: 6px;
}

.auto-note__sep {
  color: var(--line-strong);
}

.custom-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin-top: 11px;
  padding-top: 11px;
  border-top: 1px dashed var(--line);
}

.custom-picker,
.custom-picker :deep(.el-date-editor) {
  width: 100%;
  max-width: 440px;
  flex: 0 1 440px;
  --el-date-editor-datetimerange-width: 100%;
  --el-date-editor-width: 100%;
}

.custom-picker :deep(.el-date-editor.el-input__wrapper),
.custom-picker.el-date-editor.el-input__wrapper,
.custom-picker :deep(.el-range-editor.el-input__wrapper) {
  width: 100%;
  min-height: 40px;
  background: var(--surface-2);
  box-shadow: 0 0 0 1px var(--line) inset;
}

.custom-picker :deep(.el-range-editor.is-active),
.custom-picker :deep(.el-date-editor.is-focus .el-input__wrapper) {
  background: var(--surface);
  box-shadow: 0 0 0 1px var(--aqua) inset;
}

.custom-picker :deep(.el-range-input) {
  color: var(--text);
  font-family: var(--font-mono);
  font-size: 11.5px;
}

.custom-picker :deep(.el-range-separator) {
  padding: 0 3px;
  color: var(--muted);
  font-size: 11px;
}

.custom-picker :deep(.el-range__icon),
.custom-picker :deep(.el-range__close-icon) {
  color: var(--muted);
  font-size: 13px;
}

.custom-hint {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.55;
}

.custom-hint svg {
  width: 12px;
  height: 12px;
  flex: 0 0 auto;
  color: var(--aqua);
}

.custom-error {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  margin: 9px 0 0;
  padding: 8px 10px;
  color: #8e3c2e;
  background: var(--coral-soft);
  border: 1px solid rgba(216, 90, 70, 0.22);
  border-radius: 3px;
  font-size: 11.5px;
  line-height: 1.55;
}

.custom-error svg {
  width: 13px;
  height: 13px;
  flex: 0 0 auto;
  margin-top: 2px;
}

/* ---------- loading skeleton ---------- */
.trends-skeleton {
  min-width: 0;
}

.skeleton-ledger {
  height: 136px;
  margin-bottom: 16px;
  border-radius: var(--radius-md);
}

.skeleton-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.skeleton-card {
  height: 350px;
  border-radius: var(--radius-md);
}

.skeleton-card--wide {
  grid-column: 1 / -1;
  height: 396px;
}

.skeleton-caption {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  margin: 14px 0 0;
  color: var(--muted);
  font-size: 11px;
}

.skeleton-caption svg {
  width: 13px;
  height: 13px;
}

/* ---------- query ledger ---------- */
.ledger {
  position: relative;
  overflow: hidden;
  margin-bottom: 16px;
  padding: 16px 22px 13px;
  color: #eaf3ed;
  background:
    radial-gradient(circle at 96% -10%, rgba(122, 223, 209, 0.16), transparent 38%),
    radial-gradient(circle at 2% 120%, rgba(240, 163, 46, 0.11), transparent 34%),
    var(--ink);
  border: 1px solid rgba(11, 36, 43, 0.92);
  border-radius: var(--radius-md);
}

.ledger__head {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 14px;
  margin-bottom: 11px;
}

.ledger__kicker {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  color: rgba(238, 245, 239, 0.7);
  font-size: 10.5px;
  letter-spacing: 0.04em;
}

.ledger__rule {
  width: 18px;
  height: 1px;
  background: var(--amber);
}

.ledger__tz {
  color: rgba(238, 245, 239, 0.52);
  font-family: var(--font-mono);
  font-size: 9.5px;
  letter-spacing: 0.01em;
  white-space: nowrap;
}

.ledger__body {
  position: relative;
  z-index: 1;
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.08fr);
  gap: 12px 30px;
  align-items: end;
}

.ledger__window {
  min-width: 0;
}

.ledger__label {
  display: block;
  margin-bottom: 5px;
  color: rgba(238, 245, 239, 0.54);
  font-size: 9.5px;
  letter-spacing: 0.06em;
}

.ledger__period {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 3px 9px;
  margin: 0;
  color: #f3f8f2;
  font-family: var(--font-display);
  font-size: clamp(16px, 1.55vw, 21px);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1.25;
  letter-spacing: 0.01em;
  overflow-wrap: anywhere;
}

.ledger__period time {
  white-space: nowrap;
}

.ledger__arrow {
  color: var(--amber);
  font-family: var(--font-body);
  font-size: 14px;
}

.ledger__span {
  display: block;
  margin-top: 5px;
  color: rgba(238, 245, 239, 0.52);
  font-size: 10px;
}

.ledger__facts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 9px 0;
  margin: 0;
}

.ledger__facts > div {
  min-width: 0;
  padding: 1px 14px 1px 14px;
  border-left: 1px solid rgba(255, 255, 255, 0.1);
}

.ledger__facts dt {
  margin-bottom: 3px;
  color: rgba(238, 245, 239, 0.52);
  font-size: 9px;
  letter-spacing: 0.05em;
  text-transform: uppercase;
}

.ledger__facts dd {
  margin: 0;
  color: #eef5ef;
  font-size: 10.5px;
  line-height: 1.45;
  overflow-wrap: anywhere;
}

.ledger__facts dd small {
  display: block;
  margin-top: 2px;
  color: rgba(238, 245, 239, 0.5);
  font-family: var(--font-body);
  font-size: 9.5px;
  line-height: 1.45;
}

.ledger__res {
  display: inline-block;
  padding: 1px 6px;
  color: #f4c170;
  border: 1px solid rgba(240, 163, 46, 0.32);
  border-radius: 2px;
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1.35;
}

.ledger__note {
  position: relative;
  z-index: 1;
  margin: 11px 0 0;
  padding-top: 9px;
  color: rgba(238, 245, 239, 0.5);
  border-top: 1px solid rgba(255, 255, 255, 0.09);
  font-size: 9.5px;
  line-height: 1.6;
}

/* ---------- chart grid ---------- */
.charts-grid {
  position: relative;
  display: grid;
  grid-template-columns: repeat(12, minmax(0, 1fr));
  gap: 16px;
  align-items: stretch;
  transition: opacity 0.18s ease;
}

.charts-grid > * {
  min-width: 0;
}

.charts-grid.is-loading {
  opacity: 0.68;
}

.charts-grid.is-loading::before {
  content: '';
  position: absolute;
  z-index: 6;
  top: -2px;
  left: 0;
  width: 34%;
  height: 2px;
  background: var(--amber);
  border-radius: 2px;
  animation: trends-progress 1.05s ease-in-out infinite;
}

@keyframes trends-progress {
  0% {
    transform: translateX(-110%);
  }
  100% {
    transform: translateX(400%);
  }
}

.chart-card {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 17px 20px 10px;
  overflow: hidden;
}

.chart-card--resource,
.chart-card--overview,
.chart-card--onu-optical,
.chart-card--onu-distance {
  grid-column: span 6;
}

.chart-card--pon,
.focus-bar {
  grid-column: 1 / -1;
}

.chart-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 16px;
  margin-bottom: 9px;
}

.chart-title {
  flex: 1 1 240px;
  min-width: 0;
}

.chart-kicker {
  display: flex;
  align-items: center;
  gap: 7px;
  margin: 0 0 5px;
  color: var(--aqua);
  font-family: var(--font-display);
  font-size: 9.5px;
  font-weight: 600;
  letter-spacing: 0.11em;
  text-transform: uppercase;
}

.chart-kicker__index {
  display: inline-grid;
  place-items: center;
  min-width: 21px;
  height: 16px;
  padding: 0 4px;
  color: var(--ink);
  background: var(--amber);
  border-radius: 2px;
  font-size: 9.5px;
  font-weight: 700;
  letter-spacing: 0;
}

.chart-title h2,
.focus-bar h2 {
  margin: 0 0 4px;
  color: var(--text);
  font-family: var(--font-display);
  font-size: 19px;
  font-weight: 700;
  line-height: 1.2;
  letter-spacing: 0.005em;
}

.chart-sub {
  margin: 0;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.chart-units {
  display: flex;
  flex: 0 0 auto;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 5px;
}

.unit-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 22px;
  padding: 0 7px;
  color: var(--text);
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 2px;
  font-family: var(--font-mono);
  font-size: 10px;
  white-space: nowrap;
}

.unit-chip i {
  color: var(--muted-2);
  font-family: var(--font-body);
  font-size: 9px;
  font-style: normal;
  letter-spacing: 0.02em;
}

.chart-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 4px 12px;
  margin-top: 4px;
  padding-top: 9px;
  color: var(--muted-2);
  border-top: 1px dashed #dde6e0;
  font-size: 10px;
  line-height: 1.5;
}

.chart-foot__sampling {
  color: var(--muted);
}

.chart-foot__sampling::before {
  content: '';
  display: inline-block;
  width: 12px;
  margin-right: 5px;
  vertical-align: middle;
  border-top: 1px dashed var(--muted-2);
}

.chart-foot__aside {
  color: var(--muted);
  text-align: right;
  overflow-wrap: anywhere;
}

/* ---------- PON multi-select ---------- */
.pon-picker {
  margin: 0 0 8px;
  padding: 9px 12px 10px;
  background: var(--surface-2);
  border: 1px solid #dde6e0;
  border-radius: 4px;
}

.pon-picker__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 7px;
}

.pon-picker__label {
  color: var(--text);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.02em;
}

.pon-picker__count {
  margin-left: 5px;
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 400;
}

.pon-picker__actions {
  display: flex;
  align-items: center;
  gap: 14px;
}

.pon-action {
  padding: 0;
  color: var(--aqua);
  background: transparent;
  border: 0;
  border-bottom: 1px solid transparent;
  font-size: 10.5px;
  font-weight: 600;
  cursor: pointer;
}

.pon-action:hover:not(:disabled) {
  border-bottom-color: currentColor;
}

.pon-action:disabled {
  color: var(--muted-2);
  opacity: 0.55;
  cursor: default;
}

.pon-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.pon-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 28px;
  padding: 3px 9px;
  color: var(--muted);
  background: rgba(251, 252, 249, 0.62);
  border: 1px solid var(--line);
  border-radius: 2px;
  font-size: 10.5px;
  font-weight: 500;
  line-height: 1.3;
  text-align: left;
  cursor: pointer;
  transition:
    border-color 0.15s ease,
    background-color 0.15s ease,
    color 0.15s ease;
}

.pon-chip:hover {
  color: var(--text);
  border-color: var(--line-strong);
}

.pon-chip--on {
  color: var(--ink);
  background: var(--surface);
  border-color: var(--line-strong);
  font-weight: 600;
  box-shadow: inset 0 -2px 0 var(--aqua);
}

.pon-chip__dot {
  width: 7px;
  height: 7px;
  flex: 0 0 auto;
  border: 1px solid;
  border-radius: 50%;
}

/* ---------- ONU focus bar ---------- */
.focus-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px 28px;
  padding: 15px 20px 16px;
  background:
    radial-gradient(circle at 100% 0%, rgba(36, 142, 133, 0.08), transparent 38%),
    var(--surface);
}

.focus-bar__copy {
  flex: 1 1 300px;
  min-width: 0;
}

.focus-bar__copy .chart-kicker {
  margin-bottom: 5px;
}

.focus-bar__copy .chart-kicker::before {
  content: '';
  width: 16px;
  height: 1px;
  background: var(--aqua);
}

.focus-bar__hint {
  max-width: 47em;
  margin: 0;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.6;
}

.focus-bar__control {
  display: flex;
  flex: 0 1 440px;
  flex-direction: column;
  gap: 7px;
  width: 100%;
  min-width: 0;
}

.focus-bar__field-label {
  color: var(--text);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.03em;
}

.onu-select {
  width: 100%;
}

.onu-select :deep(.el-select__wrapper) {
  min-height: 42px;
  padding: 0 12px;
  background: var(--surface-2);
  box-shadow: 0 0 0 1px var(--line) inset;
}

.onu-select :deep(.el-select__wrapper.is-focused) {
  background: var(--surface);
  box-shadow: 0 0 0 1px var(--aqua) inset;
}

.onu-select :deep(.el-select__selected-item) {
  font-size: 12.5px;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
}

.onu-select :deep(.el-select__placeholder) {
  color: var(--muted-2);
  font-weight: 400;
}

.focus-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 9px;
  min-height: 22px;
  margin: 0;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.5;
}

.focus-meta__model {
  white-space: nowrap;
}

.focus-meta__sn {
  overflow-wrap: anywhere;
}

.focus-meta__empty {
  color: var(--muted-2);
}

.onu-opt {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  padding: 2px 0;
}

.onu-opt__name {
  overflow: hidden;
  color: var(--text);
  font-size: 12px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.onu-opt__side {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  min-width: 0;
  color: var(--muted);
  font-size: 10px;
}

.onu-opt__sn {
  overflow: hidden;
  color: var(--muted);
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.onu-opt__state {
  flex: 0 0 auto;
  font-size: 9.5px;
  font-weight: 600;
}

.onu-opt__state--online {
  color: #146f66;
}

.onu-opt__state--offline {
  color: #a43a2a;
}

.onu-opt__state--unknown {
  color: var(--amber-deep);
}

/* ---------- reading note ---------- */
.sampling-note {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  margin-top: 16px;
  padding: 11px 15px 12px;
  color: var(--muted);
  background: rgba(251, 252, 249, 0.62);
  border: 1px dashed var(--line-strong);
  border-radius: var(--radius-md);
  font-size: 11px;
  line-height: 1.75;
}

.sampling-note__mark {
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  flex: 0 0 auto;
  margin-top: 1px;
  color: var(--aqua);
  background: var(--aqua-soft);
  border-radius: 50%;
}

.sampling-note__mark svg {
  width: 12px;
  height: 12px;
}

.sampling-note p {
  margin: 0;
  overflow-wrap: anywhere;
}

.sampling-note strong {
  color: var(--text);
  font-weight: 600;
}

.sampling-note code {
  padding: 1px 4px;
  color: var(--ink-2);
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 2px;
  font-family: var(--font-mono);
  font-size: 10px;
}

/* ---------- teleported poppers ---------- */
:global(.trend-date-popper) {
  max-width: calc(100vw - 16px);
}

:global(.trend-date-popper .el-picker-panel) {
  border-color: var(--line);
  box-shadow: 0 14px 36px rgba(11, 36, 43, 0.22);
}

:global(.trend-date-popper .el-date-range-picker__content.is-left) {
  border-right-color: var(--line);
}

:global(.trend-date-popper .el-picker-panel__footer) {
  background: var(--surface-2);
  border-top-color: var(--line);
}

:global(.trend-date-popper .el-date-range-picker.single-panel) {
  width: min(322px, calc(100vw - 16px));
}

:global(.trend-onu-popper .el-select-dropdown__item) {
  height: auto;
  min-height: 42px;
  padding: 6px 12px;
  line-height: 1.4;
}

:global(.trend-onu-popper .el-select-dropdown__item.is-selected) {
  background: var(--aqua-soft);
}

/* ---------- responsive ---------- */
@media (max-width: 1180px) {
  .chart-card--resource,
  .chart-card--overview,
  .chart-card--onu-optical,
  .chart-card--onu-distance {
    grid-column: 1 / -1;
  }

  .ledger__body {
    grid-template-columns: 1fr;
    gap: 12px;
  }

  .ledger__facts {
    padding-top: 10px;
    border-top: 1px solid rgba(255, 255, 255, 0.09);
  }
}

@media (max-width: 760px) {
  .skeleton-grid {
    grid-template-columns: 1fr;
  }

  .skeleton-card--wide {
    grid-column: auto;
  }

  .skeleton-card {
    height: 300px;
  }

  .skeleton-card--wide {
    height: 360px;
  }

  .skeleton-ledger {
    height: 184px;
  }

  .focus-bar__control {
    flex-basis: 100%;
  }

  .chart-card {
    padding: 15px 15px 9px;
  }

  .chart-title h2,
  .focus-bar h2 {
    font-size: 18px;
  }

  .ledger {
    padding: 14px 15px 12px;
  }
}

@media (max-width: 680px) {
  .query-panel {
    padding: 11px 11px 10px;
  }

  .query-lead {
    align-items: flex-start;
    flex-direction: column;
    width: 100%;
    gap: 7px;
  }

  .range-tabs {
    width: 100%;
  }

  .range-tab {
    flex: 1 1 0;
    min-width: 0;
    height: 36px;
    padding: 0 4px;
    font-size: 11.5px;
  }

  .auto-note {
    flex-wrap: wrap;
    white-space: normal;
    line-height: 1.6;
  }

  .custom-row {
    margin-top: 10px;
    padding-top: 10px;
  }

  .custom-picker,
  .custom-picker :deep(.el-date-editor) {
    flex: 1 1 100%;
    max-width: 100%;
  }

  .custom-hint {
    align-items: flex-start;
    font-size: 10px;
  }

  .chart-head {
    gap: 8px 12px;
  }

  .chart-units {
    justify-content: flex-start;
  }

  .pon-picker {
    padding: 8px 9px 9px;
  }

  .pon-chip {
    min-height: 30px;
  }

  .focus-bar {
    align-items: flex-start;
    padding: 14px 13px 15px;
    gap: 11px;
  }

  .chart-foot {
    font-size: 9.5px;
  }

  .ledger__period {
    font-size: 16px;
  }

  .ledger__facts > div {
    padding: 1px 9px;
  }

  .sampling-note {
    padding: 10px 11px 11px;
    font-size: 10.5px;
  }
}

@media (max-width: 560px) {
  .chart-card {
    padding: 14px 12px 9px;
  }

  .chart-title {
    flex-basis: 100%;
  }

  .chart-sub {
    font-size: 11px;
  }

  .ledger__facts {
    gap: 8px 0;
  }

  .ledger__facts dd {
    font-size: 10px;
  }

  .ledger__facts dd small {
    font-size: 9px;
  }

  .ledger__tz {
    font-size: 9px;
  }

  .skeleton-grid {
    gap: 12px;
  }
}
</style>
