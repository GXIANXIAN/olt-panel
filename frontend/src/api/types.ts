export type DeviceMode = 'mock' | 'snmp'
export type OnuState = 'online' | 'offline' | 'unknown'
export type DeviceStatus = 'ok' | 'error' | 'unknown'

export interface User {
  id: number
  username: string
  role: string
}

export interface AuthResponse {
  user: User
  csrf_token: string
}

export interface Device {
  id: number
  name: string
  host: string
  snmp_port: number
  community_configured: boolean
  mode: DeviceMode
  model: string | null
  firmware: string | null
  serial: string | null
  sys_descr: string | null
  sys_object_id: string | null
  location: string | null
  uptime_seconds: number | null
  cpu_percent: number | null
  memory_percent: number | null
  temperature_c: number | null
  frame_power_w: number | null
  status: DeviceStatus
  poll_interval_seconds: number
  last_poll_at: string | null
  last_success_at: string | null
  last_error: string | null
  poll_duration_ms: number | null
  data_stale: boolean
  stale_after_seconds: number
}

export interface DeviceUpdatePayload {
  name: string
  host: string
  snmp_port: number
  community_ro?: string
  current_password: string
}

export interface FreshnessMeta {
  last_poll_at: string | null
  last_success_at: string | null
  data_stale: boolean
  stale_after_seconds: number
  poll_interval_seconds: number
  device_status: DeviceStatus
  poll_duration_ms: number | null
  last_error: string | null
}

export interface Board {
  id: number
  slot: number
  board_type: string | null
  board_desc: string | null
  work_mode: string | null
  status: string
  software_version: string | null
  serial: string | null
  temperature_c: number | null
  cpu_percent: number | null
  memory_percent: number | null
  power_w: number | null
  updated_at: string | null
}

export interface Port {
  id: number
  board_slot: number
  port_no: number
  port_type: string
  name: string
  admin_status: string
  oper_status: string
  onu_total_count: number
  onu_online_count: number
  tx_power_dbm: number | null
  updated_at: string | null
}

export interface Onu {
  id: number
  board_slot: number
  port_no: number
  onu_id: number
  sn: string
  model: string | null
  description: string | null
  online_state: OnuState
  last_state_change_at: string | null
  last_seen_at: string | null
  distance_m: number | null
  rx_dbm: number | null
  tx_dbm: number | null
  olt_rx_dbm: number | null
}

export interface OnuEvent {
  from_state: string
  to_state: string
  changed_at: string | null
  source: string
}

export interface OnuDetail extends Onu {
  events: OnuEvent[]
}

export interface OverviewSummary {
  slots_total: number
  boards_present: number
  boards_normal: number
  boards_abnormal: number
  pon_total: number
  pon_up: number
  onu_total: number
  onu_online: number
  onu_offline: number
  onu_unknown: number
}

export interface Overview {
  device: Device
  summary: OverviewSummary
  boards: Board[]
  ports: Port[]
  offline_onus: Onu[]
}

export interface BoardList {
  items: Board[]
  meta: FreshnessMeta
}

export interface PortList {
  items: Port[]
  meta: FreshnessMeta
}

export interface OnuList {
  items: Onu[]
  total: number
  page: number
  page_size: number
  meta: FreshnessMeta
}

export interface OnuQuery {
  board_slot?: number
  port_no?: number
  online_state?: OnuState
  q?: string
  page?: number
  page_size?: number
  sort?: 'slot' | 'port' | 'onu_id' | 'sn' | 'description' | 'state' | 'last_seen' | 'rx'
  order?: 'asc' | 'desc'
}
