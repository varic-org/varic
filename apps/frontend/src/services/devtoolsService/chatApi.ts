import api from '../axios'
import type { ChatContext, ChatProjectsOut, ChatScope, CompactionPoint, ContextAction, ConversationSummary, CreatedMessage, ExtractedTicket, MessageOut, PlanDetail } from './chatTypes'
import { isWorkspaceScope } from './chatTypes'
import type { UnsyncedChat } from '../../pages/DevToolsPage/ChatTab/cloudSync'

type Transcript = { compaction_log: CompactionPoint[]; messages: MessageOut[]; total_input_tokens: number; total_output_tokens: number; total_tokens_used: number; total_cost_usd: number | null; context?: ChatContext | null }

// A conversation route in its scope: the workspace's path, else the project's with
// `?project_id=`. Each caller spells both paths literally so the API parity scan sees them.
const at = (scope: ChatScope, workspacePath: (workspaceId: number) => string, projectPath: string) =>
  isWorkspaceScope(scope)
    ? { url: workspacePath(scope.workspaceId), params: {} }
    : { url: projectPath, params: { project_id: scope } }


export const chatApi = {
  // Voice: POST the raw recorded audio blob; the server (or, on desktop, varic.ai via
  // the orchestrator proxy) transcribes with faster-whisper and returns the text.
  // skipAuthRedirect: a 401 (e.g. expired cloud session) must NOT navigate the user
  // away — the caller surfaces it as an inline mic error and keeps the composer intact.
  transcribe: (audio: Blob): Promise<string> =>
    api.post('/api/devtools/transcribe/', audio, {
      headers: { 'Content-Type': audio.type || 'audio/webm' },
      timeout: 60000,
      skipAuthRedirect: true,
    }).then(r => (r.data as { text: string }).text),
  listConversations: (scope: ChatScope, streamId?: number | null): Promise<ConversationSummary[]> =>
    (isWorkspaceScope(scope)
      ? api.get(`/api/devtools/workspaces/${scope.workspaceId}/conversations/`)
      : api.get('/api/devtools/conversations/', { params: { project_id: scope, ...(streamId != null ? { stream_id: streamId } : {}) } })
    ).then(r => r.data as ConversationSummary[]),
  renameConversation: (id: string, title: string, scope: ChatScope): Promise<ConversationSummary> => {
    const { url, params } = at(scope, w => `/api/devtools/workspaces/${w}/conversations/${id}/`, `/api/devtools/conversations/${id}/`)
    return api.patch(url, { title }, { params }).then(r => r.data as ConversationSummary)
  },
  // Which sources this conversation's turns may consult. The SAME conversation PATCH the
  // rename uses — a narrowing is a property of the conversation, not an event, so it does
  // not earn a route of its own. `[]` is a real value (consult nothing); the caller sends
  // this only once someone has narrowed, so an untouched conversation keeps no row at all
  // and therefore keeps meaning "every source".
  setConversationSources: (id: string, sources: string[], scope: ChatScope): Promise<ConversationSummary> => {
    const { url, params } = at(scope, w => `/api/devtools/workspaces/${w}/conversations/${id}/`, `/api/devtools/conversations/${id}/`)
    return api.patch(url, { sources }, { params }).then(r => r.data as ConversationSummary)
  },
  // The workspace's other projects a chat may read (`devtools/chat_projects.py`): the
  // Sources picker's Projects rows. Exactly the ids a send may tick.
  chatProjects: (scope: ChatScope): Promise<ChatProjectsOut> => {
    const { url, params } = at(scope, w => `/api/devtools/workspaces/${w}/chat/projects/`, '/api/devtools/chat/projects/')
    return api.get(url, { params }).then(r => r.data as ChatProjectsOut)
  },
  deleteConversation: (id: string, scope: ChatScope): Promise<void> => {
    const { url, params } = at(scope, w => `/api/devtools/workspaces/${w}/conversations/${id}/`, `/api/devtools/conversations/${id}/`)
    return api.delete(url, { params }).then(() => undefined)
  },
  togglePinConversation: (id: string, scope: ChatScope): Promise<ConversationSummary> => {
    const { url, params } = at(scope, w => `/api/devtools/workspaces/${w}/conversations/${id}/toggle-pin/`, `/api/devtools/conversations/${id}/toggle-pin/`)
    return api.patch(url, {}, { params }).then(r => r.data as ConversationSummary)
  },
  getConversationMessages: (id: string, scope: ChatScope): Promise<Transcript> => {
    const { url, params } = at(scope, w => `/api/devtools/workspaces/${w}/conversations/${id}/messages/`, `/api/devtools/conversations/${id}/messages/`)
    return api.get(url, { params }).then(r => r.data as Transcript)
  },
  // The conversation's context measured against another model: what sending on it would do.
  // `context` null: the server could not work it out for that model.
  conversationContext: (id: string, model: string, scope: ChatScope): Promise<{ context: ChatContext | null; action: ContextAction }> => {
    const { url, params } = at(scope, w => `/api/devtools/workspaces/${w}/conversations/${id}/context/`, `/api/devtools/conversations/${id}/context/`)
    return api.get(url, { params: { ...params, model } }).then(r => r.data as { context: ChatContext | null; action: ContextAction })
  },
  // A 409 is an answer (too short, a reply still being written), not a failure: it resolves
  // with the server's sentence so nothing throws.
  compressConversation: (id: string, scope: ChatScope): Promise<{ context: ChatContext } | { refused: unknown }> => {
    const { url, params } = at(scope, w => `/api/devtools/workspaces/${w}/conversations/${id}/compress/`, `/api/devtools/conversations/${id}/compress/`)
    return api.post(url, {}, { params, validateStatus: s => (s >= 200 && s < 300) || s === 409 })
      .then(r => (r.status === 409 ? { refused: (r.data as { detail?: unknown })?.detail } : { context: (r.data as { context: ChatContext }).context }))
  },
  // R560: sharing is the workspace's business whichever project (if any) the chat is about.
  shareConversation: (id: string, workspaceId: number): Promise<ConversationSummary> =>
    api.post(`/api/devtools/workspaces/${workspaceId}/conversations/${id}/share/`).then(r => r.data as ConversationSummary),
  unshareConversation: (id: string, workspaceId: number): Promise<ConversationSummary> =>
    api.post(`/api/devtools/workspaces/${workspaceId}/conversations/${id}/unshare/`).then(r => r.data as ConversationSummary),
  // The landing chat's outbox on this computer (desktop only, Addendum W): what has not reached
  // the hosted copy, noting what has, and taking a hosted chat in.
  listUnsyncedChats: (workspaceId: number): Promise<UnsyncedChat[]> =>
    api.get(`/api/devtools/workspaces/${workspaceId}/conversations/unsynced/`).then(r => r.data as UnsyncedChat[]),
  markChatSynced: (workspaceId: number, id: string, body: { cloud_id?: string; client_ids?: string[]; deleted?: boolean; title?: string; pinned?: boolean }): Promise<void> =>
    api.post(`/api/devtools/workspaces/${workspaceId}/conversations/${id}/synced/`, body).then(() => undefined),
  importChat: (workspaceId: number, body: unknown): Promise<{ id: string }> =>
    api.post(`/api/devtools/workspaces/${workspaceId}/conversations/import/`, body).then(r => r.data as { id: string }),
  // A teammate's shared chat, copied into a new private chat of the caller's own.
  copyConversation: (id: string, workspaceId: number): Promise<ConversationSummary> =>
    api.post(`/api/devtools/workspaces/${workspaceId}/conversations/${id}/copy/`).then(r => r.data as ConversationSummary),
  extractTickets: async (conversationId: string, projectId: number): Promise<ExtractedTicket[]> => {
    const response = await api.post(`/api/devtools/chat/extract-tickets/?project_id=${projectId}`, { conversation_id: conversationId })
    return response.data as ExtractedTicket[]
  },
  // A plan artifact, read by message id (the plan's key on both planes).
  getPlan: (messageId: string, projectId: number): Promise<PlanDetail> =>
    api.get(`/api/devtools/plans/${messageId}/`, { params: { project_id: projectId } }).then(r => r.data as PlanDetail),
  // Save the pane's edits. `baseRevision` is the revision the editor loaded from —
  // the server compares it and answers 409 (body = the CURRENT PlanDetail) rather than
  // clobbering an edit made outside the app. There is no force flag by design.
  // `baseContent` is the document the pane was SHOWING. The revision cannot stand in for
  // it on the local plane: an edit made in the user's own editor moves the canonical
  // bytes without moving the counter, and the server syncs those bytes into its row on
  // every read — so without this the server compared the file against itself and the
  // save silently overwrote the editor's work (PR #451).
  updatePlan: (messageId: string, projectId: number, content: string, baseRevision: number,
               baseContent?: string): Promise<PlanDetail> =>
    api.put(`/api/devtools/plans/${messageId}/`,
      { content, base_revision: baseRevision, ...(baseContent === undefined ? {} : { base_content: baseContent }) },
      { params: { project_id: projectId } }).then(r => r.data as PlanDetail),
  // Refill from the model's original bytes. The transcript copy is immutable, so this
  // is always available and always reversible.
  restorePlan: (messageId: string, projectId: number): Promise<PlanDetail> =>
    api.post(`/api/devtools/plans/${messageId}/restore/`, {},
      { params: { project_id: projectId } }).then(r => r.data as PlanDetail),
  toggleHighlight: (messageId: string, projectId: number): Promise<{ id: string; highlighted: boolean }> =>
    api.patch(`/api/devtools/chat/messages/${messageId}/toggle-highlight/?project_id=${projectId}`).then(r => r.data),
  createMessage: (conversationId: string, role: string, content: string, projectId: number): Promise<CreatedMessage> =>
    api.post(`/api/devtools/chat/messages/?project_id=${projectId}`, { conversation_id: conversationId, role, content }).then(r => r.data as CreatedMessage),
}
