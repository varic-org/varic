import api from '../axios'
import type { RunnerInstanceOut } from './projectTypes'

export const runnerApi = {
  getRunnerToken: (projectId?: number): Promise<{ token: string }> =>
    api.get('/api/devtools/runner-token/', { params: projectId != null ? { project_id: projectId } : undefined }).then(r => r.data as { token: string }),
  getRunnerStatus: (projectId: number): Promise<RunnerInstanceOut> =>
    api.get(`/api/devtools/projects/${projectId}/runner/`).then(r => r.data as RunnerInstanceOut),
  retryRunner: (projectId: number): Promise<RunnerInstanceOut> =>
    api.post(`/api/devtools/projects/${projectId}/runner/retry/`, {}).then(r => r.data as RunnerInstanceOut),
  // Cloud runner control. The LOCAL equivalents go through the Electron supervisor
  // (`window.varic.runnerControl`) and never touch the backend at all — same three words,
  // two different machines, which is why the panel branches on execution mode.
  stopRunner: (projectId: number): Promise<RunnerInstanceOut> =>
    api.post(`/api/devtools/projects/${projectId}/runner/stop/`, {}).then(r => r.data as RunnerInstanceOut),
  startRunner: (projectId: number): Promise<RunnerInstanceOut> =>
    api.post(`/api/devtools/projects/${projectId}/runner/start/`, {}).then(r => r.data as RunnerInstanceOut),
  restartRunner: (projectId: number): Promise<RunnerInstanceOut> =>
    api.post(`/api/devtools/projects/${projectId}/runner/restart/`, {}).then(r => r.data as RunnerInstanceOut),
}
