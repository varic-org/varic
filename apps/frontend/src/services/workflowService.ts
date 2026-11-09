import api from './axios'

export * from './workflowTypes'
import type { ReviewVerdict, TraceEvent, WorkflowDef, WorkflowDefIn, WorkflowRegistry, WorkflowRunDetail, WorkflowRunRow, WorkflowTemplate } from './workflowTypes'

const BASE = '/api/agent/workflow'

// The client default is 10s (services/axios.ts). Calls that run a MODEL, or post to
// GitHub, routinely exceed that — a run executes the whole workflow inside the
// request. 5 minutes is well past a real review and still bounded.
//
// NOTE: on cloud this budget is NOT the binding one. nginx sets `proxy_read_timeout
// 120s` on /api/ (infra/nginx/snippets/app-api.conf), so a run past 2 minutes comes back as a
// 504 RESPONSE long before this fires. Callers must treat 502/504 as "still running"
// alongside ECONNABORTED/ETIMEDOUT, or they report a red failure over a live run.
const LONG_RUN_TIMEOUT_MS = 300_000

export const workflowService = {
  // project_id is optional and only affects the agent pre-fill models (the palette
  // itself is project-independent) — a Codex-pinned project pre-fills its own vendor.
  getRegistry: (projectId?: number): Promise<WorkflowRegistry> =>
    api.get(`${BASE}/registry/`, projectId != null ? { params: { project_id: projectId } } : undefined)
      .then(r => r.data as WorkflowRegistry),

  listTemplates: (): Promise<WorkflowTemplate[]> =>
    api.get(`${BASE}/templates/`).then(r => r.data as WorkflowTemplate[]),

  listDefinitions: (projectId: number): Promise<WorkflowDef[]> =>
    api.get(`${BASE}/definitions/`, { params: { project_id: projectId } }).then(r => r.data as WorkflowDef[]),

  createDefinition: (payload: WorkflowDefIn): Promise<WorkflowDef> =>
    api.post(`${BASE}/definitions/`, payload).then(r => r.data as WorkflowDef),

  updateDefinition: (defId: number, payload: WorkflowDefIn): Promise<WorkflowDef> =>
    api.put(`${BASE}/definitions/${defId}/`, payload).then(r => r.data as WorkflowDef),

  // project_id is threaded on id-keyed routes so the local orchestrator scopes them to the
  // owning project (cross-project isolation); the cloud backend ignores the extra param.
  deleteDefinition: (defId: number, projectId?: number): Promise<void> =>
    api.delete(`${BASE}/definitions/${defId}/`, { params: projectId ? { project_id: projectId } : {} }).then(() => undefined),

  listRuns: (projectId: number, opts?: { definitionId?: number; limit?: number }): Promise<WorkflowRunRow[]> =>
    api.get(`${BASE}/runs/`, { params: {
      project_id: projectId,
      ...(opts?.definitionId != null ? { definition_id: opts.definitionId } : {}),
      ...(opts?.limit != null ? { limit: opts.limit } : {}),
    } }).then(r => r.data as WorkflowRunRow[]),

  getRun: (runId: number, projectId?: number): Promise<WorkflowRunDetail> =>
    api.get(`${BASE}/runs/${runId}/`, { params: projectId ? { project_id: projectId } : {} }).then(r => r.data as WorkflowRunDetail),

  // ONE step's trace (PR-6): the run detail with `trace` on that row only. Asked by the dock —
  // once for a finished step, every 5 s for a live one, never while the dock is closed.
  getRunTrace: (runId: number, nodeId: string, projectId?: number): Promise<TraceEvent[]> =>
    api.get(`${BASE}/runs/${runId}/`, { params: { trace: nodeId, ...(projectId ? { project_id: projectId } : {}) } })
      .then(r => (r.data as WorkflowRunDetail).node_runs.find(nr => nr.node_id === nodeId)?.trace ?? []),

  // A run executes SYNCHRONOUSLY inside this request — a real-model review of a
  // whole PR diff takes far longer than the client's 10s default, so the browser used
  // to abort while the server kept going, and the UI reported a failure for a run that
  // was in fact about to park at a gate. Give the model-bearing calls their own budget.
  // (Approve is here too: it posts the review to GitHub, another network round trip.)
  runDefinition: (defId: number, projectId?: number, payload?: { trigger_payload: Record<string, unknown> }): Promise<WorkflowRunDetail> =>
    api.post(`${BASE}/definitions/${defId}/run/`, payload ?? {}, {
      params: projectId ? { project_id: projectId } : {}, timeout: LONG_RUN_TIMEOUT_MS,
    }).then(r => r.data as WorkflowRunDetail),

  generateQuery: (projectId: number, connectionId: number, prompt: string): Promise<{ sql: string; warning: string | null }> =>
    api.post(`${BASE}/generate-query/`, { project_id: projectId, connection_id: connectionId, prompt })
      .then(r => r.data as { sql: string; warning: string | null }),

  triggerPrReview: (projectId: number, repo: string, prNumber: number, profile: string): Promise<WorkflowRunDetail> =>
    api.post(`${BASE}/pr-review/`, null, {
      params: { project_id: projectId, repo, pr_number: prNumber, profile },
    }).then(r => r.data as WorkflowRunDetail),

  // Stop a non-terminal run. 409 when it already settled — the caller re-renders
  // the returned terminal status instead of overwriting it.
  cancelRun: (runId: number, projectId?: number): Promise<WorkflowRunDetail> =>
    api.post(`${BASE}/runs/${runId}/cancel/`, null, { params: projectId ? { project_id: projectId } : {} })
      .then(r => r.data as WorkflowRunDetail),

  approveGate: (runId: number, approvedIndices: number[], projectId?: number, verdict?: ReviewVerdict): Promise<WorkflowRunDetail> =>
    api.post(`${BASE}/runs/${runId}/gate/approve/`,
      { approved_indices: approvedIndices, ...(verdict ? { verdict } : {}) },
      { params: projectId ? { project_id: projectId } : {}, timeout: LONG_RUN_TIMEOUT_MS })
      .then(r => r.data as WorkflowRunDetail),
}
