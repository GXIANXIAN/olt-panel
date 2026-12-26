const dateTimeFormatter = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hour12: false,
})

const shortFormatter = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
})

export function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return dateTimeFormatter.format(date).replace(/\//g, '-')
}

export function formatShortTime(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return shortFormatter.format(date).replace(/\//g, '-')
}

export function formatRelative(value?: string | null, nowMs = Date.now()): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  const seconds = Math.max(0, Math.round((nowMs - date.getTime()) / 1000))
  if (seconds < 5) return '刚刚'
  if (seconds < 60) return `${seconds} 秒前`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes} 分钟前`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} 小时前`
  const days = Math.floor(hours / 24)
  return `${days} 天前`
}

export function formatDbm(value?: number | null): string {
  if (value === null || value === undefined) return '—'
  return `${value.toFixed(2)} dBm`
}

export function formatDistance(value?: number | null): string {
  if (value === null || value === undefined) return '—'
  if (value < 1000) return `${value} m`
  return `${(value / 1000).toFixed(2)} km`
}

export function formatTemperature(value?: number | null): string {
  if (value === null || value === undefined) return '—'
  return `${value.toFixed(1)} °C`
}

export function formatPercent(value?: number | null): string {
  if (value === null || value === undefined) return '—'
  return `${value.toFixed(1)}%`
}

export function formatUptime(seconds?: number | null): string {
  if (seconds === null || seconds === undefined) return '—'
  const days = Math.floor(seconds / 86400)
  const hours = Math.floor((seconds % 86400) / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  if (days > 0) return `${days} 天 ${hours} 小时 ${minutes} 分`
  if (hours > 0) return `${hours} 小时 ${minutes} 分`
  return `${minutes} 分钟`
}

export function formatPercentInt(part: number, total: number): number {
  if (!total) return 0
  return Math.round((part / total) * 100)
}

export function onuLocation(slot: number, portNo: number, onuId: number): string {
  return `0/${slot}/${portNo} · ONU ${onuId}`
}

export function ponLabel(slot: number, portNo: number): string {
  return `GPON 0/${slot}/${portNo}`
}
