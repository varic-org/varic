// The landing AI Chat in the desktop app runs on this computer and saves its TEXT to the hosted
// workspace, private to its author (Addendum W). The local backend keeps the working copy and
// an outbox; the page carries it through the shell (`cloudProjectWrite` chat-sync / chat-delete /
// chat-share, `cloudRead` conversations / messages). A local project's chats never sync, and the
// web has no bridge: nothing here runs there.
//
// Import-free and React-free: test/chat_cloud_sync.test.mjs RUNS it. useCloudSync.ts is the hook.

export interface SyncMessage {
  client_id: string
  role: 'user' | 'assistant'
  content: string
  model: string
  created_at: string
  attachments: { name: string }[]
}

/** What the local backend says has not reached the hosted copy yet (`…/conversations/unsynced/`). */
export interface UnsyncedChat {
  id: string
  client_id: string
  /** The hosted workspace it was made under: where it is sent, whichever one hosted has active. */
  cloud_workspace_id: number
  /** Null once hosted holds them and nothing changed here since: then they are not sent. */
  title: string | null
  pinned: boolean | null
  cloud_id: string | null
  pending_delete: boolean
  messages: SyncMessage[]
  /** A message of it was found too big to ever sync: the local backend marked it, and it stays here. */
  too_big: boolean
}

export type Outgoing =
  | { kind: 'sync'; id: string; workspaceId: number; body: { client_id: string; title?: string; pinned?: boolean; messages: SyncMessage[] } }
  | { kind: 'delete'; id: string; workspaceId: number; cloudId: string }
  | { kind: 'too-big'; id: string; workspaceId: number; error: string }

export const SAVED_HERE = 'Saved on this computer — syncs when you’re online'
export const SHARE_FILES_NOTE = 'Files stay on your computer: teammates see the text.'
const HOSTED_PREFIX = 'cloud:'
const UNREACHABLE = 'Your Varic server could not be reached.'
/** The most one sync call carries. The shell (apps/desktop/lib/cloudchat.js) and the server
 *  (devtools/chat_sync.py) hold the same number; their tests pin it to this one. The local
 *  backend keeps any one message over it out of `unsynced/`, so every message here fits. */
export const MAX_SYNC_BYTES = 1_000_000
export const TOO_BIG = 'A message is over 1 MB, so it stays on this computer only.'
// Under the shell's and the server's caps (200 messages, 1 MB a call), with room to spare.
const CHUNK_MESSAGES = 100
const CHUNK_BYTES = 512 * 1024
const size = (v: unknown) => new TextEncoder().encode(JSON.stringify(v)).length

const first = (c: UnsyncedChat) => c.messages.reduce((min, x) => (x.created_at < min ? x.created_at : min), c.messages[0]?.created_at ?? '')

/** A chat's messages in calls the server takes; the server appends, so each is idempotent. A
 *  call with no message and no title or pin to carry is not made. */
function chunks(head: { client_id: string; title?: string; pinned?: boolean }, messages: SyncMessage[]) {
  const base = size({ ...head, messages: [] })
  const out = [{ ...head, messages: [] as SyncMessage[] }]
  let bytes = base
  for (const x of messages) {
    const own = size(x) + 1 // and its comma
    const cur = out[out.length - 1]
    if (cur.messages.length && (cur.messages.length >= CHUNK_MESSAGES || bytes + own > CHUNK_BYTES)) { out.push({ ...head, messages: [x] }); bytes = base + own }
    else { cur.messages.push(x); bytes += own }
  }
  return out.filter(b => b.messages.length || 'title' in b || 'pinned' in b)
}

/** What to send, oldest first. A chat deleted here that never reached the server sends nothing. */
export function outbox(chats: UnsyncedChat[]): Outgoing[] {
  return [...chats].sort((a, b) => first(a).localeCompare(first(b))).flatMap((c): Outgoing[] => {
    const workspaceId = c.cloud_workspace_id
    if (c.pending_delete) return c.cloud_id ? [{ kind: 'delete', id: c.id, workspaceId, cloudId: c.cloud_id }] : []
    const messages = [...c.messages].sort((a, b) => a.created_at.localeCompare(b.created_at))
    // A title or pin hosted already holds is left out, so one changed on the web is not undone.
    const head = { client_id: c.client_id, ...(c.title != null && { title: c.title }), ...(c.pinned != null && { pinned: c.pinned }) }
    const sent = chunks(head, messages).map((body): Outgoing => ({ kind: 'sync', id: c.id, workspaceId, body }))
    return c.too_big ? [...sent, { kind: 'too-big', id: c.id, workspaceId, error: TOO_BIG }] : sent
  })
}

export interface WriteAnswer { ok: boolean; error?: string; status?: number }

/** What one answer means. A delete hosted no longer has is done; a sync of a chat its author
 *  deleted on hosted (410) is `gone`, and the copy here goes too; a 5xx is tried again quietly;
 *  any other refusal will not pass by retrying, so its chat says so. */
export function settle(o: Outgoing, res: WriteAnswer): 'done' | 'gone' | 'offline' | 'retry' | 'failed' {
  if (res.ok || (o.kind === 'delete' && res.status === 404)) return 'done'
  if (o.kind === 'sync' && res.status === 410) return 'gone'
  if (res.error === UNREACHABLE) return 'offline'
  return res.status && res.status >= 500 ? 'retry' : 'failed'
}

interface Row { id: string; cloud_id?: string | null; hosted_only?: boolean; visibility?: 'private' | 'shared'; mine?: boolean }

/** Local copies of a teammate's shared chat: a fork no sync can land (hosted answers 404), from
 *  before a shared chat opened read-only here. They are deleted; hosted keeps the original. */
export function forks(local: Row[], hosted: Row[] | null): string[] {
  const theirs = new Set((hosted ?? []).filter(h => h.mine === false).map(h => h.id))
  return local.filter(l => l.cloud_id && theirs.has(l.cloud_id)).map(l => l.id)
}

/** The sidebar: this computer's chats, then the hosted ones with no copy here (made on the web or
 *  another computer, or a teammate's shared one), keyed `cloud:<id>` so they never meet a local
 *  id. `hosted` null: offline. */
export function mergeRows<L extends Row, H extends Row>(local: L[], hosted: H[] | null): (L | H)[] {
  if (!hosted) return local
  const byId = new Map(hosted.map(h => [h.id, h]))
  const forked = new Set(forks(local, hosted))
  const kept = local.filter(l => !forked.has(l.id))
  const held = new Set(kept.map(r => r.cloud_id).filter(Boolean))
  // Who may see a chat is the hosted copy's (chat-share), so a local row takes it from there.
  const mine = kept.map(l => { const h = l.cloud_id ? byId.get(l.cloud_id) : undefined; return h?.visibility ? { ...l, visibility: h.visibility } : l })
  return [...mine, ...hosted.filter(h => !held.has(h.id)).map(h => ({ ...h, id: `${HOSTED_PREFIX}${h.id}`, hosted_only: true }))]
}

/** The hosted id of a hosted-only sidebar row, else null. */
export function hostedId(id: string): string | null {
  return id.startsWith(HOSTED_PREFIX) ? id.slice(HOSTED_PREFIX.length) : null
}

interface HostedMessage {
  id: string
  role: string
  content: string
  timestamp: string
  model_used?: string | null
  client_id?: string | null
  attachments?: { name: string }[]
}

/** The local import of a hosted chat: text and file names, never bytes. */
export function importBody(chat: { id: string; title?: string | null; pinned?: boolean }, messages: HostedMessage[]) {
  return {
    cloud_id: chat.id,
    title: chat.title ?? '',
    pinned: !!chat.pinned,
    messages: messages.map(x => ({
      cloud_message_id: x.id, client_id: x.client_id ?? null, role: x.role, content: x.content,
      model: x.model_used ?? '', created_at: x.timestamp, attachments: (x.attachments ?? []).map(a => ({ name: a.name })),
    })),
  }
}

/** The line under a chat that has not reached the server: why it was refused, else — while the
 *  server cannot be reached — that it waits here. */
export function marker(row: { unsynced?: boolean }, online: boolean, failed = ''): string {
  if (failed) return `Couldn’t save to your Varic server: ${failed}`
  return row.unsynced && !online ? SAVED_HERE : ''
}

/** The desktop app's own page, with a shell that reads and writes chats. */
export function canSync(bridge: { cloudRead?: unknown; cloudProjectWrite?: unknown } | undefined): boolean {
  return !!bridge?.cloudRead && !!bridge?.cloudProjectWrite
}
