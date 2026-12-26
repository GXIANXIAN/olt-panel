export type Tone = 'ok' | 'warn' | 'bad' | 'muted' | 'info'

export interface StatusMeta {
  label: string
  tone: Tone
}

export function boardStatusMeta(status?: string | null): StatusMeta {
  switch (status) {
    case 'normal':
      return { label: '正常', tone: 'ok' }
    case 'offline':
      return { label: '离线', tone: 'bad' }
    case 'fault':
      return { label: '故障', tone: 'bad' }
    case 'empty':
      return { label: '空槽', tone: 'muted' }
    case 'unknown':
    case undefined:
    case null:
      return { label: '未知', tone: 'warn' }
    default:
      return { label: status, tone: 'warn' }
  }
}

export function workModeLabel(mode?: string | null): string {
  switch (mode) {
    case 'active':
      return '主用'
    case 'standby':
      return '备用'
    case 'service':
      return '业务'
    case 'loadshare':
      return '负荷分担'
    case 'backup':
      return '备份'
    default:
      return mode || '—'
  }
}

export function portStatusMeta(status?: string | null): StatusMeta {
  switch (status) {
    case 'up':
      return { label: 'Up', tone: 'ok' }
    case 'down':
      return { label: 'Down', tone: 'bad' }
    case 'testing':
      return { label: '测试中', tone: 'warn' }
    default:
      return { label: '未知', tone: 'warn' }
  }
}

export function onuStateMeta(state?: string | null): StatusMeta {
  switch (state) {
    case 'online':
      return { label: '在线', tone: 'ok' }
    case 'offline':
      return { label: '离线', tone: 'bad' }
    default:
      return { label: '未知', tone: 'warn' }
  }
}

export function roleLabel(role?: string | null): string {
  switch (role) {
    case 'admin':
      return '管理员'
    case 'operator':
      return '操作员'
    case 'viewer':
      return '只读用户'
    default:
      return role || '—'
  }
}

export function sourceLabel(source?: string | null): string {
  switch (source) {
    case 'poll':
      return '轮询发现'
    default:
      return source || '系统'
  }
}

export function deviceHealthMeta(meta: {
  device_status?: string | null
  data_stale?: boolean
  last_error?: string | null
  last_success_at?: string | null
}): StatusMeta {
  if (meta.device_status === 'error' || meta.last_error) {
    return meta.data_stale ? { label: '数据滞后', tone: 'bad' } : { label: '上次轮询失败', tone: 'warn' }
  }
  if (meta.device_status === 'unknown' && !meta.last_success_at) {
    return { label: '等待首次轮询', tone: 'warn' }
  }
  if (meta.data_stale) return { label: '数据滞后', tone: 'warn' }
  if (meta.device_status === 'ok') return { label: '数据新鲜', tone: 'ok' }
  return { label: '等待首次轮询', tone: 'warn' }
}
