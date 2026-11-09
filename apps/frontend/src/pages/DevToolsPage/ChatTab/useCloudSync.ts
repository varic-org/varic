// The landing chat's sync, through the shell (cloudSync.ts holds the rules). Desktop only:
// `canSync(window.varic)` is false on the web, where none of this runs.
import { useEffect } from 'react'
import { devtoolsService } from '../../../services'
import type { ConversationSummary, MessageOut } from '../../../services/devtoolsService'
import { canSync, forks, importBody, marker, mergeRows, outbox, settle } from './cloudSync'

const NOT_COPIED = 'Couldn’t copy this chat. Try again.'
const NOT_SAVED = 'This chat hasn’t saved to your Varic server yet. Try again in a moment.'

const bridge = () => (canSync(window.varic) ? window.varic : undefined)

/** Drop a chat here without telling hosted: one write on the local backend, and again is a no-op. */
const dropHere = (workspaceId: number, id: string) =>
  devtoolsService.markChatSynced(workspaceId, id, { deleted: true }).catch(() => {})

const online = () => typeof navigator === 'undefined' || navigator.onLine

/** Send this computer's unsynced landing chats: null when the server could not be reached, else
 *  the chats it refused, by local id, with its sentence, and whether anything landed. */
async function flushChats(workspaceId: number): Promise<{ failed: Map<string, string>; moved: boolean } | null> {
  const b = bridge()
  if (!b?.cloudProjectWrite || !online()) return null
  const failed = new Map<string, string>()
  const dropped = new Set<string>()
  let moved = false
  for (const o of outbox(await devtoolsService.listUnsyncedChats(workspaceId))) {
    if (failed.has(o.id) || dropped.has(o.id)) continue // the rest of a refused chat waits; a dropped one's is gone
    if (o.kind === 'too-big') { failed.set(o.id, o.error); continue }
    const res = await b.cloudProjectWrite(o.kind === 'sync' ? { action: 'chat-sync', workspace_id: o.workspaceId, body: o.body } : { action: 'chat-delete', workspace_id: o.workspaceId, cloud_id: o.cloudId })
    const said = settle(o, res)
    if (said === 'offline') return null
    if (said === 'gone') { await dropHere(workspaceId, o.id); dropped.add(o.id); moved = true; continue }
    // A refused chat says why on its row; one to retry stays quiet. Either way its rest waits.
    if (said !== 'done') { failed.set(o.id, said === 'failed' ? res.error || NOT_SAVED : ''); continue }
    moved = true
    if (o.kind === 'delete') await devtoolsService.markChatSynced(workspaceId, o.id, { cloud_id: o.cloudId, deleted: true })
    else if (res.data) await devtoolsService.markChatSynced(workspaceId, o.id, { cloud_id: res.data.id, client_ids: res.data.synced, title: o.body.title, pinned: o.body.pinned })
  }
  return { failed, moved }
}

/** Fired when a background send changed what the list shows: `useCloudSync` lists again. */
const FLUSHED = 'varic:chats-flushed'
/** The last send's answer per workspace (`flushChats`); none yet reads as online, nothing refused. */
const lastSent = new Map<number, Map<string, string> | null>()
const sending = new Set<number>()
const sameNotes = (a: Map<string, string> | null, b: Map<string, string> | null) =>
  a === b || (!!a && !!b && a.size === b.size && [...a].every(([k, v]) => b.get(k) === v))

/** One send per workspace at a time, never awaited by the list. */
function flushInBackground(workspaceId: number) {
  if (sending.has(workspaceId)) return
  sending.add(workspaceId)
  flushChats(workspaceId)
    // A local error is not "offline": only the server going unanswered (or the OS) says that.
    .catch(() => (online() ? { failed: new Map<string, string>(), moved: false } : null))
    .then(res => {
      const before = lastSent.get(workspaceId) ?? new Map<string, string>()
      const now = res && res.failed
      lastSent.set(workspaceId, now)
      if (res?.moved || !sameNotes(before, now)) window.dispatchEvent(new Event(FLUSHED))
    })
    .finally(() => sending.delete(workspaceId))
}

/** The workspace's chats on the desktop: this computer's list merged with the hosted chats it
 *  has no copy of, read at once; what waited is sent behind it, and a send that changes the
 *  list lists again. Anything else (a project, the web) is `local` unchanged. */
export async function syncedList(workspaceId: number, local: () => Promise<ConversationSummary[]>): Promise<ConversationSummary[]> {
  const b = bridge()
  if (!b?.cloudRead) return local()
  flushInBackground(workspaceId)
  const sent = online() ? lastSent.get(workspaceId) ?? new Map<string, string>() : null
  const reachable = sent !== null
  const [rows, hosted] = await Promise.all([local(), reachable ? b.cloudRead('conversations') : null])
  const theirs = hosted?.signedIn && hosted.rows ? hosted.rows as ConversationSummary[] : null
  // A local copy of a teammate's shared chat can never sync: it goes, here only -- hosted
  // refuses its author's chat to anyone else, so a queued delete would never settle.
  for (const id of forks(rows, theirs)) void dropHere(workspaceId, id)
  return mergeRows(rows, theirs).map(r => ({ ...r, sync_note: marker(r, reachable, sent?.get(r.id)) }))
}

/** A hosted chat's messages, read where they are: a teammate's shared chat is never taken in. */
export async function readHosted(cloudId: string): Promise<MessageOut[] | null> {
  const read = await bridge()?.cloudRead?.('messages', cloudId)
  return (read?.data as { messages?: MessageOut[] } | undefined)?.messages ?? null
}

/** Take a hosted chat of one's own in, whole: the import skips what this computer holds, by id,
 *  so another device's messages arrive whatever their time. The local id, or null. */
export async function importHosted(workspaceId: number, chat: { id: string; title?: string | null; pinned?: boolean }): Promise<string | null> {
  const messages = await readHosted(chat.id)
  if (!messages) return null
  return (await devtoolsService.importChat(workspaceId, importBody(chat, messages))).id
}

/** "Copy to my chats" on a teammate's shared chat: hosted copies it as the caller's own, and
 *  that copy is taken in here. The local id; a failure throws the sentence to show. */
export async function copyHosted(workspaceId: number, cloudId: string): Promise<string> {
  const res = await bridge()?.cloudProjectWrite?.({ action: 'chat-copy', cloud_id: cloudId })
  if (!res?.ok || !res.data) throw new Error(res?.error || NOT_COPIED)
  const local = await importHosted(workspaceId, { id: res.data.id, title: res.data.title ?? '', pinned: false }).catch(() => null)
  if (!local) throw new Error(NOT_COPIED)
  return local
}

/** Share or unshare: a desktop landing chat's hosted copy, else the chat where it is. */
export async function shareChat(conv: ConversationSummary, workspaceId: number, share: boolean): Promise<ConversationSummary> {
  const b = bridge()
  if (!b?.cloudProjectWrite || conv.project_id != null) {
    return (share ? devtoolsService.shareConversation : devtoolsService.unshareConversation)(conv.id, workspaceId)
  }
  if (!conv.cloud_id) throw new Error(NOT_SAVED)
  const res = await b.cloudProjectWrite({ action: 'chat-share', cloud_id: conv.cloud_id, shared: share })
  if (!res.ok) throw new Error(res.error || NOT_SAVED)
  return { ...conv, visibility: share ? 'shared' : 'private' }
}

/** Re-read the list when the connection or the hosted side changes: what waited goes out. */
export function useCloudSync(active: boolean, refresh: () => void) {
  useEffect(() => {
    if (!active || !bridge()) return
    window.addEventListener('online', refresh)
    window.addEventListener(FLUSHED, refresh)
    const off = window.varic?.onCloudChanged?.(refresh)
    return () => { window.removeEventListener('online', refresh); window.removeEventListener(FLUSHED, refresh); off?.() }
  }, [active, refresh])
}
