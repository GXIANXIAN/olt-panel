import { apiRequest, setCsrfToken } from './http'
import type {
  AuthResponse,
  BoardList,
  Device,
  DeviceUpdatePayload,
  OnuDetail,
  OnuList,
  OnuQuery,
  Overview,
  PortList,
} from './types'

export async function login(username: string, password: string): Promise<AuthResponse> {
  const data = await apiRequest<AuthResponse>('/auth/login', {
    method: 'POST',
    body: { username, password },
  })
  setCsrfToken(data.csrf_token)
  return data
}

export async function fetchMe(): Promise<AuthResponse> {
  const data = await apiRequest<AuthResponse>('/auth/me')
  setCsrfToken(data.csrf_token)
  return data
}

export async function logout(): Promise<void> {
  await apiRequest<{ ok: boolean }>('/auth/logout', { method: 'POST' })
  setCsrfToken(null)
}

export function fetchOverview(): Promise<Overview> {
  return apiRequest<Overview>('/overview')
}

export function fetchDevice(): Promise<Device> {
  return apiRequest<Device>('/device')
}

export function updateDevice(payload: DeviceUpdatePayload): Promise<Device> {
  const body: DeviceUpdatePayload = {
    name: payload.name,
    host: payload.host,
    snmp_port: payload.snmp_port,
    current_password: payload.current_password,
  }
  if (payload.community_ro) body.community_ro = payload.community_ro
  return apiRequest<Device>('/device', { method: 'PUT', body })
}

export function fetchBoards(): Promise<BoardList> {
  return apiRequest<BoardList>('/boards')
}

export function fetchPorts(boardSlot?: number): Promise<PortList> {
  const query = new URLSearchParams()
  if (boardSlot !== undefined) query.set('board_slot', String(boardSlot))
  const suffix = query.toString() ? `?${query.toString()}` : ''
  return apiRequest<PortList>(`/ports${suffix}`)
}

export function fetchOnus(query: OnuQuery = {}): Promise<OnuList> {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== '') {
      params.set(key, String(value))
    }
  }
  const suffix = params.toString() ? `?${params.toString()}` : ''
  return apiRequest<OnuList>(`/onus${suffix}`)
}

export function fetchOnuDetail(id: number): Promise<OnuDetail> {
  return apiRequest<OnuDetail>(`/onus/${id}`)
}

export { ApiError, errorText, setCsrfToken } from './http'
