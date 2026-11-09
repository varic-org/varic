import axios, { type AxiosInstance } from 'axios'
import type {
  BoxFleet,
  HostWorkRow,
  HostWorkState,
  Run,
  RunJobSummary,
  RunJobDetail,
} from './types'

export function createOpsClient(baseURL = '/ops'): OpsClient {
  const http: AxiosInstance = axios.create({ baseURL, withCredentials: true })
  return {
    http,
    baseURL,
    runs: (limit = 100) =>
      http.get<Run[]>('/runs', { params: { limit } }).then((r) => r.data),
    runJobs: (runId: number) =>
      http.get<RunJobSummary[]>(`/runs/${runId}/jobs`).then((r) => r.data),
    job: (jobId: number) =>
      http.get<RunJobDetail>(`/jobs/${jobId}`).then((r) => r.data),
    jobLog: (jobId: number) =>
      http.get<string>(`/jobs/${jobId}/log`, { responseType: 'text' }).then((r) => r.data),
    jobLogUrl: (jobId: number) => `${baseURL}/jobs/${jobId}/log`,
    boxes: () => http.get<BoxFleet>('/boxes').then((r) => r.data),
    hostWork: (state: HostWorkState | 'active' = 'active') =>
      http.get<HostWorkRow[]>('/host-work', { params: { state } }).then((r) => r.data),
  }
}

export interface OpsClient {
  http: AxiosInstance
  baseURL: string
  runs: (limit?: number) => Promise<Run[]>
  runJobs: (runId: number) => Promise<RunJobSummary[]>
  job: (jobId: number) => Promise<RunJobDetail>
  jobLog: (jobId: number) => Promise<string>
  jobLogUrl: (jobId: number) => string
  boxes: () => Promise<BoxFleet>
  hostWork: (state?: HostWorkState | 'active') => Promise<HostWorkRow[]>
}
