import api from '../axios'
import type { DeliverAsCheck, TicketRow } from './ticketTypes'
import type { ExtractedTicket, NewTicketForm, TicketBatchProblem } from './chatTypes'
import type { RunStatusOut, RunnerInstanceOut } from './projectTypes'

export const ticketsApi = {
  // `light`: every field but `raw_markdown` (served ''). For the board's poll only.
  getTickets: (projectId: number, params?: { status?: string; light?: boolean }): Promise<TicketRow[]> =>
    api.get('/api/devtools/tickets/', { params: { ...params, project_id: projectId } }).then(r => r.data),
  createTicket: (data: NewTicketForm, projectId: number): Promise<TicketRow> =>
    api.post('/api/devtools/tickets/', data, { params: { project_id: projectId } }).then(r => r.data),
  patchTicket: (id: string, data: { current_status: string; new_status: string }, projectId: number): Promise<TicketRow> =>
    api.patch(`/api/devtools/tickets/${id}/`, data, { params: { project_id: projectId } }).then(r => r.data),
  updateTicket: (id: string, data: { what_to_do: string; acceptance_criteria: string[]; notes: string; prerequisites: string[]; runner_branch?: string; status?: string; type?: string }, projectId: number): Promise<TicketRow> =>
    api.put(`/api/devtools/tickets/${id}/`, data, { params: { project_id: projectId } }).then(r => r.data),
  // Push the finished work again (and open its pull request) without re-running the ticket.
  retryTicketDelivery: (id: string, projectId: number): Promise<TicketRow> =>
    api.post(`/api/devtools/tickets/${id}/retry-delivery/`, null, { params: { project_id: projectId } }).then(r => r.data),
  // Push under a different name. `branchTemplate`: null = suggest a pattern from the name
  // (check) / save none (push); a string = preview it (check) / save it once the push succeeds.
  checkDeliverAs: (id: string, projectId: number, branch: string, branchTemplate: string | null, signal?: AbortSignal): Promise<DeliverAsCheck> =>
    api.post(`/api/devtools/tickets/${id}/deliver-as/check/`, { branch, branch_template: branchTemplate }, { params: { project_id: projectId }, signal }).then(r => r.data as DeliverAsCheck),
  deliverAs: (id: string, projectId: number, branch: string, branchTemplate: string | null): Promise<TicketRow> =>
    api.post(`/api/devtools/tickets/${id}/deliver-as/`, { branch, branch_template: branchTemplate }, { params: { project_id: projectId } }).then(r => r.data as TicketRow),
  // Stop a queued or running ticket. A running one comes back still `in_progress` with
  // `stop_requested`: the runner ends the model CLI and the board's poll shows it blocked.
  stopTicket: (ticketId: string, projectId: number): Promise<TicketRow> =>
    api.post(`/api/devtools/tickets/${ticketId}/stop/`, {}, { params: { project_id: projectId } }).then(r => r.data),
  deleteTicket: (ticketId: string, projectId: number): Promise<void> =>
    api.delete(`/api/devtools/tickets/${ticketId}/`, { params: { project_id: projectId } }).then(() => undefined),
  // planId: Build provenance. Approving the drafts IS the Build — this is the call
  // that stamps the plan built and gives each ticket its plan_id +
  // built_from_revision, so a Build that omits it produces orphan tickets and a
  // plan the server still considers unbuilt.
  createTicketsBatch: async (conversationId: string, tickets: ExtractedTicket[], projectId: number, planId?: string, planRevision?: number, planContent?: string): Promise<TicketRow[]> => {
    // `plan_revision` is what the human actually approved. Omitting it leaves the
    // server's stale-plan guard unreachable (it would compare the current revision
    // with itself), so an edit landing between draft and approve would be snapshotted
    // as though it had been blessed.
    const response = await api.post(`/api/devtools/tickets/batch/?project_id=${projectId}`, {
      conversation_id: conversationId,
      tickets,
      ...(planId ? { plan_id: planId } : {}),
      ...(planId && planRevision !== undefined ? { plan_revision: planRevision } : {}),
      // The DOCUMENT the human approved. An external editor edit moves the plan's bytes
      // without moving its revision, so the revision alone let Build freeze text nobody
      // had read — R140's exact promise, broken (PR #451).
      ...(planId && planContent !== undefined ? { plan_content: planContent } : {}),
    })
    return response.data as TicketRow[]
  },
  // Read-only pre-flight for createTicketsBatch: same body, writes nothing, always 200 —
  // the problems are the payload. Server-side it runs the very checks creation refuses
  // from, so a clean answer here is a promise creation keeps. `signal` lets a newer
  // keystroke cancel an in-flight check.
  validateTicketsBatch: async (conversationId: string, tickets: ExtractedTicket[], projectId: number, signal?: AbortSignal): Promise<TicketBatchProblem[]> => {
    const response = await api.post(`/api/devtools/tickets/validate/?project_id=${projectId}`, { conversation_id: conversationId, tickets }, { signal })
    return (response.data as { problems?: TicketBatchProblem[] }).problems ?? []
  },
  runTicket: (ticketId: string, projectId: number): Promise<{ id: number; status: string; created_at: string }> =>
    api.post(`/api/devtools/tickets/${ticketId}/run/`, {}, { params: { project_id: projectId } }).then(r => r.data as { id: number; status: string; created_at: string }),
  // 404 when the ticket has never been claimed ("No run job found") — the caller
  // treats that as "never ran", not as an error.
  getRunStatus: (ticketId: string, projectId: number): Promise<RunStatusOut> =>
    api.get(`/api/devtools/tickets/${ticketId}/run-status/`, { params: { project_id: projectId } }).then(r => r.data as RunStatusOut),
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
