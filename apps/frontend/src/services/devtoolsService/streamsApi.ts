import api from '../axios'
import type { BranchesOut, IssueTrackerAnswer, Stream } from './streamTypes'

export const streamsApi = {
  // ── Streams ────────────────────────────────────────────────────────────────
  getStreams: (projectId: number): Promise<Stream[]> =>
    api.get('/api/devtools/streams/', { params: { project_id: projectId } }).then(r => r.data as Stream[]),
  // FB-3: repo branches for the stream target-branch picker (cloud: ls-remote; local: orchestrator proxy).
  // refresh=true bypasses the backend's 5-min cache — the picker opens rarely, so freshness wins.
  getBranches: (projectId: number): Promise<BranchesOut> =>
    api.get('/api/devtools/branches/', { params: { project_id: projectId, refresh: true } }).then(r => r.data as BranchesOut),
  // workBranch: a branch the person already owns, used as the workstream's branch.
  // createIssue: a new issue in the workspace's tracker, named after the workstream.
  createStream: (name: string, projectId: number, targetBranch?: string, workBranch?: string, issueKey?: string, createIssue?: boolean): Promise<Stream> =>
    api.post('/api/devtools/streams/', {
      name,
      ...(targetBranch ? { target_branch: targetBranch } : {}),
      ...(workBranch ? { work_branch: workBranch } : {}),
      ...(issueKey ? { issue_key: issueKey } : {}),
      ...(createIssue ? { create_issue: true } : {}),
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
  unlinkStreamIssue: (streamId: number, projectId: number): Promise<Stream> =>
    api.delete(`/api/devtools/streams/${streamId}/issue/`, { params: { project_id: projectId } })
      .then(r => r.data as Stream),
  renameStream: (streamId: number, name: string, projectId: number): Promise<Stream> =>
    api.patch(`/api/devtools/streams/${streamId}/`, { name }, { params: { project_id: projectId } }).then(r => r.data as Stream),
  // How a workstream's chat asks before a step; also what the next new one starts with.
  setStreamApprovals: (streamId: number, approvals: string, projectId: number): Promise<Stream> =>
    api.patch(`/api/devtools/streams/${streamId}/`, { approvals }, { params: { project_id: projectId } }).then(r => r.data as Stream),
  // Permanently delete a workstream and its chat.
  discardStream: (streamId: number, projectId: number): Promise<void> =>
    api.delete(`/api/devtools/streams/${streamId}/`, { params: { project_id: projectId } }).then(() => undefined),
}
