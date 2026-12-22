import { csrfHeaders } from '../axios'
import { responseDetail } from '../../utils/apiError'
import { randomUUID } from '../../utils/clientId'
import { isWorkspaceScope } from './chatTypes'
import type { ChatContext, ChatScope, DoneFrameSources, OutgoingAttachment } from './chatTypes'

// Last-resort client stall backstop. Set ~30s LONGER than the server's silence ceiling
// (COMPLETION_STALL_S=180) so on a real stall the server's own honest {error, code:'timeout'}
// frame lands first; this only fires if the pipe itself goes silent (proxy timeout, worker
// kill). Like the server's, it is inactivity-based — it resets on every received chunk.
const SSE_STALL_TIMEOUT_MS = 210000

// The API origin the raw-fetch SSE paths resolve against.
export function apiBase(): string {
  return (window as unknown as { __VARIC_API_BASE__?: string }).__VARIC_API_BASE__ ?? (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? 'http://localhost:8000'
}

// The key each turn in flight was sent with, by the controller that owns its stream: what
// Stop names. Minted here, once per send, so a turn can be stopped before the server has
// said anything -- a new conversation's id arrives with its first frame. Every turn has one:
// the server knows where a turn runs, and a page that guessed wrong (its project's mode not
// loaded yet) must not leave a turn on this computer running past its Stop. Hosted, the
// stop finds nothing and aborting the request is what stops it.
const sentTurns = new WeakMap<AbortController, string>()

export const streamingApi = {
  // Stop means the AI stops. A turn on this computer (a project there, or a workspace chat
  // on the desktop) runs on past a closed stream, so the server is TOLD (`POST chat/stop/`),
  // whichever plane the page thinks it is on -- and told before the caller aborts the
  // stream. Nothing waits on the answer.
  stopChatTurn: (controller: AbortController, scope: ChatScope): void => {
    const turnKey = sentTurns.get(controller)
    if (!turnKey) return
    const url = isWorkspaceScope(scope)
      ? `${apiBase()}/api/devtools/workspaces/${scope.workspaceId}/chat/stop/`
      : `${apiBase()}/api/devtools/chat/stop/?project_id=${scope}`
    void fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
      credentials: 'include',
      keepalive: true,
      body: JSON.stringify({ turn_key: turnKey }),
    }).catch(() => { /* the stream is aborted either way */ })
  },
  streamChatMessage: (
    conversationId: string | null,
    message: string,
    scope: ChatScope,
    onDelta: (delta: string) => void,
    // meta: the ADDITIVE trace keys on a status frame (local server only —
    // cloud/codex send plain strings): detail = full-result text / thinking
    // content; kind = 'result' | 'thinking' | 'cap'; tool = the result's
    // pairing hint (bare tool name). Absent on start lines.
    onStatus: (status: string, meta?: { detail?: string; kind?: string; tool?: string }) => void,
    // `sources`: what the turn consulted. `context`: how full the conversation's context is after it.
    onDone: (conversationId: string, messageId: string, compacted: boolean, tokenData?: { tokens_input: number | null; tokens_output: number | null; cost_usd: number | null; model_used: string | null }, sources?: DoneFrameSources, context?: ChatContext) => void,
    onError: (error: string) => void,
    model?: string,
    attachments: OutgoingAttachment[] = [],
    effort?: string,
    thinking?: boolean,
    localExecution: boolean = false,
    // Which sources this turn may consult, as connection ids. ABSENT means every source
    // — the same absent-key discipline as effort/thinking, and the reason a
    // conversation nobody narrowed still reaches a connection added after it started.
    // `[]` is a real value: consult nothing.
    sources?: string[],
    // The turn's conversation, named by its first frame on this computer — before `done`,
    // so a new chat stopped mid-reply is still the chat it was in.
    onConversation?: (conversationId: string) => void,
  ): AbortController => {
    const controller = new AbortController()
    const base = (window as unknown as { __VARIC_API_BASE__?: string }).__VARIC_API_BASE__ ?? (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? 'http://localhost:8000'
    const turnKey = randomUUID()
    sentTurns.set(controller, turnKey)

    // Byte-silence watchdog, LOCAL ONLY: the local live pipe sends {keepalive}
    // every 60s, so a healthy-but-quiet turn always
    // has bytes flowing — a pipe silent past SSE_STALL_TIMEOUT_MS is dead, and
    // before this the composer's loader would spin forever on it. Cloud chat has
    // NO keepalives (per-round buffering, persist-after-loop): arming this there
    // would abort — and thereby LOSE — a healthy long cloud turn, so cloud keeps
    // its historical behavior until the cloud twin grows keepalives.
    let terminal = false
    let stallTimer: ReturnType<typeof setTimeout> | undefined
    const clearStall = () => { if (stallTimer !== undefined) { clearTimeout(stallTimer); stallTimer = undefined } }
    const armStall = () => {
      if (!localExecution) return
      clearStall()
      stallTimer = setTimeout(() => {
        if (terminal) return
        terminal = true
        onError('The connection went quiet — the reply may still be saved to the conversation. Reload to check.')
        controller.abort()
      }, SSE_STALL_TIMEOUT_MS)
    }

    const url = isWorkspaceScope(scope)
      ? `${base}/api/devtools/workspaces/${scope.workspaceId}/chat/stream/`
      : `${base}/api/devtools/chat/stream/?project_id=${scope}`
    fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
      credentials: 'include',
      // '' = the server resolves the project default (the orchestrator is
      // provider-pin aware). Every live caller passes an explicit model; the
      // transport must not smuggle a hardcoded claude id underneath them.
      // effort is omitted entirely when unarmed (FB-19 honest contract) —
      // an absent key, never an empty string the server would have to clean.
      // thinking follows the same rule: true or absent, never false on the wire.
      body: JSON.stringify({ conversation_id: conversationId, message, model: model ?? '', attachments, ...(sources ? { sources } : {}), ...(effort ? { effort } : {}), ...(thinking ? { thinking: true } : {}), turn_key: turnKey }),
      signal: controller.signal,
    }).then(async res => {
      if (!res.ok || !res.body) {
        clearStall()
        // A first turn refused here (e.g. the subscription's 429) still made its conversation:
        // name it first, as the error frame does, so Retry posts there.
        const made = await res.clone().json().then((b: { conversation_id?: string }) => b?.conversation_id, () => undefined)
        if (made) onConversation?.(made)
        // A pre-stream rejection carries a JSON detail: say it.
        onError(await responseDetail(res, 'Request failed. Please try again.'))
        return
      }
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buf = ''
      armStall()
      while (true) {
        const { done, value } = await reader.read()
        // A read that resolved just before abort() would otherwise still dispatch
        // its frames (only the NEXT read rejects) — a late done/status after Stop
        // must not mutate the stopped buffer. Synchronous from here to dispatch,
        // so this one check closes the race.
        if (controller.signal.aborted) { clearStall(); return }
        if (done) break
        armStall()  // fresh bytes (frames or {keepalive}) → reset the silence timer
        buf += decoder.decode(value, { stream: true })
        const lines = buf.split('\n')
        buf = lines.pop() ?? ''
        for (const line of lines) {
          if (!line.startsWith('data: ')) continue
          const raw = line.slice(6).trim()
          if (!raw) continue
          try {
            const parsed = JSON.parse(raw) as { delta?: string; status?: string; detail?: string; kind?: string; tool?: string; done?: boolean; conversation_id?: string; message_id?: string; error?: string; compacted?: boolean; tokens_input?: number | null; tokens_output?: number | null; cost_usd?: number | null; model_used?: string | null; sources?: DoneFrameSources; context?: ChatContext }
            // A failed first turn still made its conversation: name it first, so Retry posts there.
            if (parsed.error) { clearStall(); terminal = true; if (parsed.conversation_id) onConversation?.(parsed.conversation_id); onError(parsed.error) }
            else if (parsed.done) { clearStall(); terminal = true; onDone(parsed.conversation_id!, parsed.message_id!, parsed.compacted ?? false, { tokens_input: parsed.tokens_input ?? null, tokens_output: parsed.tokens_output ?? null, cost_usd: parsed.cost_usd ?? null, model_used: parsed.model_used ?? null }, parsed.sources, parsed.context ?? undefined) }
            else if (parsed.status) onStatus(parsed.status, (parsed.detail != null || parsed.kind != null) ? { detail: parsed.detail, kind: parsed.kind, tool: parsed.tool } : undefined)
            else if (parsed.delta) onDelta(parsed.delta)
            else if (parsed.conversation_id) onConversation?.(parsed.conversation_id)
          } catch { /* ignore malformed lines */ }
        }
      }
      clearStall()
      // LOCAL: the server persists in its worker even when the pipe dies — say so.
      // Cloud keeps the historical silent end (no background-save promise to make).
      if (localExecution && !terminal) onError('Connection lost — the reply may still be saved to the conversation. Reload to check.')
    }).catch(err => {
      clearStall()
      if ((err as Error).name !== 'AbortError') onError('Request failed. Please try again.')
    })

    return controller
  },
}
