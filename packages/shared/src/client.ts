import axios, { type AxiosInstance } from 'axios'
import type { BoxFleet, HostWorkRow, HostWorkState } from './types'

export function createOpsClient(baseURL = '/ops'): OpsClient {
  const http: AxiosInstance = axios.create({ baseURL, withCredentials: true })
  return {
    http,
    baseURL,
    boxes: () => http.get<BoxFleet>('/boxes').then((r) => r.data),
    hostWork: (state: HostWorkState | 'active' = 'active') =>
      http.get<HostWorkRow[]>('/host-work', { params: { state } }).then((r) => r.data),
  }
}

export interface OpsClient {
  http: AxiosInstance
  baseURL: string
  boxes: () => Promise<BoxFleet>
  hostWork: (state?: HostWorkState | 'active') => Promise<HostWorkRow[]>
}
