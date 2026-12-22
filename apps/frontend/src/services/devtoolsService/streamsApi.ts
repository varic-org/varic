import api from '../axios'
import type { TicketRow } from './ticketTypes'
import type { BranchesOut, FilePatch, IssueTrackerAnswer, Stream, StreamChanges } from './streamTypes'

export const streamsApi = {
  // ── Streams ────────────────────────────────────────────────────────────────
  getStreams: (projectId: number): Promise<Stream[]> =>
    api.get('/api/devtools/streams/', { params: { project_id: projectId } }).then(r => r.data as Stream[]),
  // FB-3: repo branches for the stream target-branch picker (cloud: ls-remote; local: orchestrator proxy).
  // refresh=true bypasses the backend's 5-min cache — the picker opens rarely, so freshness wins.
  getBranches: (projectId: number): Promise<BranchesOut> =>
    api.get('/api/devtools/branches/', { params: { project_id: projectId, refresh: true } }).then(r => r.data as BranchesOut),
  // FB-27/FB-30: workBranch = a branch the user already owns, used as the stream's WORK branch
  // instead of a minted runner/stream-<id>. Omitted keys keep the request byte-identical to
  // before for the default (start-fresh) shape.
  // createIssue: a new issue in the workspace's tracker, named after the workstream.
  // chat: built by chatting instead of from tickets.
  createStream: (name: string, projectId: number, targetBranch?: string, workBranch?: string, issueKey?: string, createIssue?: boolean, chat?: boolean): Promise<Stream> =>
    api.post('/api/devtools/streams/', {
      name,
      ...(targetBranch ? { target_branch: targetBranch } : {}),
      ...(workBranch ? { work_branch: workBranch } : {}),
      ...(issueKey ? { issue_key: issueKey } : {}),
      ...(createIssue ? { create_issue: true } : {}),
      ...(chat ? { chat: true } : {}),
    }, { params: { project_id: projectId } }).then(r => r.data as Stream),
  // The workspace's tracker, while connected: whether the dialog may offer "create one".
  getIssueTracker: (projectId: number): Promise<IssueTrackerAnswer> =>
    api.get('/api/devtools/issue-tracker/', { params: { project_id: projectId } })
      .then(r => r.data as IssueTrackerAnswer),
  // The dialog's one question answered: stored only while the workspace has none (else 409).
  fillIssueTracker: (projectId: number, tracker: string, scope: string): Promise<void> =>
    api.post('/api/devtools/issue-tracker/', { tracker, scope }, { params: { project_id: projectId } })
      .then(() => undefined),
  // The branch the New-workstream dialog would mint now; `createIssue`: a ticket will be created,
  // shown where its key goes as `<ticket_id>`. A bad key is a 422 {detail, field}.
  previewStreamBranch: (projectId: number, name: string, issueKey: string, targetBranch: string, createIssue: boolean, signal?: AbortSignal): Promise<{ branch: string }> =>
    api.post('/api/devtools/branch-preview/', { name, issue_key: issueKey, target_branch: targetBranch, create_issue: createIssue },
      { params: { project_id: projectId }, signal }).then(r => r.data as { branch: string }),
  // A workstream's one implementing issue. The branch is never renamed by a link.
  linkStreamIssue: (streamId: number, issueKey: string, projectId: number): Promise<Stream> =>
    api.put(`/api/devtools/streams/${streamId}/issue/`, { issue_key: issueKey }, { params: { project_id: projectId } })
      .then(r => r.data as Stream),
  // "Link UF-1394 to this workstream", from a ticket drafted in its chat.
  linkChatIssue: (conversationId: string, issueKey: string, projectId: number): Promise<Stream> =>
    api.post(`/api/devtools/chat/${conversationId}/link-issue/`, { issue_key: issueKey }, { params: { project_id: projectId } })
      .then(r => r.data as Stream),
  unlinkStreamIssue: (streamId: number, projectId: number): Promise<Stream> =>
    api.delete(`/api/devtools/streams/${streamId}/issue/`, { params: { project_id: projectId } })
      .then(r => r.data as Stream),
  // Fork a General conversation into a new stream (creates the stream + a stream-scoped
  // conversation seeded with a summary of the source thread).
  promoteStream: (conversationId: string, projectId: number, name?: string, targetBranch?: string, workBranch?: string): Promise<{ stream: Stream; seed_conversation_id: string }> =>
    api.post(`/api/devtools/conversations/${conversationId}/promote/`, {
      name,
      ...(targetBranch ? { target_branch: targetBranch } : {}),
      ...(workBranch ? { work_branch: workBranch } : {}),
    }, { params: { project_id: projectId } })
      .then(r => r.data as { stream: Stream; seed_conversation_id: string }),
  renameStream: (streamId: number, name: string, projectId: number): Promise<Stream> =>
    api.patch(`/api/devtools/streams/${streamId}/`, { name }, { params: { project_id: projectId } }).then(r => r.data as Stream),
  // How a chat-built workstream asks before a step; also what the next new one starts with.
  setStreamApprovals: (streamId: number, approvals: string, projectId: number): Promise<Stream> =>
    api.patch(`/api/devtools/streams/${streamId}/`, { approvals }, { params: { project_id: projectId } }).then(r => r.data as Stream),
  archiveStream: (streamId: number, projectId: number): Promise<Stream> =>
    api.post(`/api/devtools/streams/${streamId}/archive/`, {}, { params: { project_id: projectId } }).then(r => r.data as Stream),
  // Permanently delete a stream (irreversible). Tickets move to General; its chat is deleted.
  discardStream: (streamId: number, projectId: number): Promise<void> =>
    api.delete(`/api/devtools/streams/${streamId}/`, { params: { project_id: projectId } }).then(() => undefined),
  assignTicketStream: (ticketId: string, streamId: number | null, projectId: number): Promise<TicketRow> =>
    api.post(`/api/devtools/tickets/${ticketId}/assign-stream/`, { stream_id: streamId }, { params: { project_id: projectId } }).then(r => r.data as TicketRow),
  syncStream: (streamId: number, projectId: number): Promise<Stream> =>
    api.post(`/api/devtools/streams/${streamId}/sync/`, {}, { params: { project_id: projectId } }).then(r => r.data as Stream),
  shipStream: (streamId: number, projectId: number): Promise<Stream> =>
    api.post(`/api/devtools/streams/${streamId}/ship/`, {}, { params: { project_id: projectId } }).then(r => r.data as Stream),
  resolveStreamConflict: (streamId: number, choice: string, projectId: number): Promise<Stream> =>
    api.post(`/api/devtools/streams/${streamId}/resolve-conflict/`, { choice }, { params: { project_id: projectId } }).then(r => r.data as Stream),
  // ─── Changes (the in-app diff, R120–R122) ──────────────────────────────────
  // Summary first, patches on demand: the pane renders one file at a time, so shipping every
  // patch up front would be payload we mostly throw away. Cloud reads GitHub's compare, local
  // reads the on-disk clone — same path, same shape, the orchestrator forks internally.
  getStreamChanges: (streamId: number, projectId: number): Promise<StreamChanges> =>
    api.get(`/api/devtools/streams/${streamId}/changes/`, { params: { project_id: projectId } })
      .then(r => r.data as StreamChanges),
  // head_sha is a consistency stamp, not a cache key: a run landing between the summary and this
  // fetch would otherwise mix two snapshots silently. The server 409s instead, and the pane
  // offers a reload rather than rendering a patch that belongs to a file list it never showed.
  getStreamFilePatch: (
    streamId: number,
    projectId: number,
    path: string,
    headSha: string,
  ): Promise<FilePatch> =>
    api.get(`/api/devtools/streams/${streamId}/changes/file/`, {
      params: { project_id: projectId, path, head_sha: headSha },
    }).then(r => r.data as FilePatch),
}
