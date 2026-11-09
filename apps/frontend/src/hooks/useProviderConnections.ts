// The connect-a-provider state machine, lifted out of ProjectModal so more than one
// surface can drive it. It owns exactly the parts that were load-bearing there:
//
//   - EPOCH CANCELLATION. A sign-in resolves seconds later, by which time the user may
//     have cancelled, removed or restarted it. Without the generation guard a cancel
//     lands as "Didn't connect" (the user's own choice rendered as an error) and a late
//     success flips the row back to Connected after the credential was already dropped.
//   - ONE CONCURRENT SIGN-IN. `busy` is what the renderer locks every other row's
//     Connect on; MAIN holds one controller per provider family and rejects a second.
//   - THE PASTE LANE AS A PEER OF CONNECT, with `prev` so backing out of "Replace
//     token…" restores the settled row instead of destroying the credential behind it.
//
// What is NOT here is where the credential goes. That is the `transport`: the create
// wizard parks it in a MAIN pending slot to seal on Create, the picker's connect dialog
// seals it onto a project that already exists. Same machine, different destination.
import { useCallback, useRef, useState } from 'react'
import type { Dispatch, SetStateAction } from 'react'
import type { ConnKind, ConnRow, NotLiveReason } from '../types/providers'
import { notLiveReason } from '../components/credentialLive'
import type { CredentialPushResult } from '../components/credentialLive'

export interface ConnTransport {
  /** Start the browser sign-in. Absent ⇒ this surface has no one-click path at all
   *  (cloud: our runner has no browser to sign into), so the row offers only paste.
   *
   *  `live`/`reason` (CredentialPushResult) are how MAIN reports that the credential
   *  was STORED but the running session did not take it. Optional on purpose: a
   *  transport that cannot know (cloud, the create wizard) simply omits them and the
   *  row behaves exactly as it did before. */
  start?: (kind: ConnKind) => Promise<CredentialPushResult & { code?: string }>
  /** Abandon whatever `start` parked, so a removed/replaced row can never be sealed. */
  clear?: (kind: ConnKind) => void
  /** Persist a pasted credential. Absent ⇒ the value is HELD on the row for a later
   *  submit (the create wizard). Resolving {ok:false} reopens the paste lane. */
  save?: (kind: ConnKind, value: string) => Promise<CredentialPushResult>
  /** Shape check on the way in — null accepts, a string is the reason shown. MAIN
   *  applies the same shapes when scraping stdout; without it here a wrong-shaped
   *  secret is accepted and fails at the first run instead. */
  reject: (kind: ConnKind, value: string) => string | null
  /** A credential landed for this provider (connected, or a paste that persisted).
   *  `notLive` is non-null when it landed on DISK only — the caller decides what that
   *  means for its own surface (the connect dialog stays open and resolves false). */
  onSettled?: (kind: ConnKind, notLive: NotLiveReason | null) => void
}

export interface ProviderConnectionsState {
  rows: ConnRow[]
  setRows: Dispatch<SetStateAction<ConnRow[]>>
  add: (kind: ConnKind) => void
  connect: (kind: ConnKind) => void
  cancel: (kind: ConnKind) => void
  remove: (kind: ConnKind) => void
  openPaste: (kind: ConnKind) => void
  tokenChange: (kind: ConnKind, value: string) => void
  saveToken: (kind: ConnKind) => void
  /** Something is in flight. One sign-in at a time is a process guarantee, not a
   *  layout preference — the renderer locks the other rows on this. */
  busy: boolean
  /** The transport has a `start`: a row may offer the browser sign-in. */
  oneClick: boolean
}

export function useProviderConnections(
  transport: ConnTransport,
  initial: ConnRow[] = [],
): ProviderConnectionsState {
  const [rows, setRows] = useState<ConnRow[]>(initial)
  // Both refs are re-pointed every render so every handler can be a stable useCallback
  // with no deps: a caller that rebuilds its transport inline (they all do) would
  // otherwise re-create every handler on each keystroke.
  const rowsRef = useRef(rows)
  rowsRef.current = rows
  const tRef = useRef(transport)
  tRef.current = transport
  const epoch = useRef<Record<string, number>>({})

  const patch = useCallback((kind: ConnKind, p: Partial<ConnRow>) => {
    setRows(rs => rs.map(r => (r.kind === kind ? { ...r, ...p } : r)))
  }, [])

  // Any action that ends or restarts an attempt invalidates the one in flight.
  const bump = useCallback((kind: ConnKind) => {
    const next = (epoch.current[kind] ?? 0) + 1
    epoch.current[kind] = next
    return next
  }, [])

  // Choosing a provider only STAGES it. Nothing runs until Connect is pressed.
  const add = useCallback((kind: ConnKind) => {
    setRows(rs => (rs.some(r => r.kind === kind) ? rs : [...rs, { kind, status: 'staged', warning: null }]))
  }, [])

  const connect = useCallback((kind: ConnKind) => {
    const start = tRef.current.start
    if (!start) return
    const mine = bump(kind)
    const current = () => epoch.current[kind] === mine
    patch(kind, { status: 'connecting', error: null, code: null, tokenError: null, warning: null })
    start(kind)
      .then(res => {
        if (!current()) return            // cancelled, removed, or restarted meanwhile
        if (!res.ok) {
          patch(kind, { status: 'failed', error: res.error || 'Connection failed.', code: res.code ?? null })
          return
        }
        // `status` stays honest — the credential IS stored — and the caveat rides
        // beside it. Never `!res.live`: an older shell answers a bare { ok:true }.
        const notLive = notLiveReason(res)
        patch(kind, { status: 'connected', prev: undefined, error: null, code: null, token: '', warning: notLive })
        tRef.current.onSettled?.(kind, notLive)
      })
      .catch(() => { if (current()) patch(kind, { status: 'failed', error: 'Couldn’t connect — try again.' }) })
  }, [bump, patch])

  const cancel = useCallback((kind: ConnKind) => {
    bump(kind)
    const row = rowsRef.current.find(r => r.kind === kind)
    // Backing out of "Replace token…" must not destroy the credential already stored —
    // restore where the row came from and leave the destination alone. A cancel lands
    // during `saving` too: the epoch bump above already orphaned that write's result.
    if ((row?.status === 'paste' || row?.status === 'saving') && row.prev) {
      patch(kind, { status: row.prev, prev: undefined, error: null, tokenError: null, warning: null })
      return
    }
    tRef.current.clear?.(kind)
    // `code` deliberately survives: on Windows 'unsupported' is what stops the row
    // re-offering a one-click Connect that cannot work.
    patch(kind, { status: 'staged', prev: undefined, error: null, tokenError: null, warning: null })
  }, [bump, patch])

  const remove = useCallback((kind: ConnKind) => {
    bump(kind)
    tRef.current.clear?.(kind)
    setRows(rs => rs.filter(r => r.kind !== kind))
  }, [bump])

  // Non-destructive: remember a settled row's status so Cancel can restore it.
  const openPaste = useCallback((kind: ConnKind) => {
    bump(kind)
    setRows(rs => rs.map(r => (r.kind === kind
      ? {
        ...r,
        status: 'paste' as const,
        prev: r.status === 'connected' || r.status === 'token' ? r.status : r.prev,
        error: null,
        tokenError: null,
        warning: null,
      }
      : r)))
  }, [bump])

  const tokenChange = useCallback((kind: ConnKind, value: string) => {
    patch(kind, { token: value, tokenError: null })
  }, [patch])

  const saveToken = useCallback((kind: ConnKind) => {
    const row = rowsRef.current.find(r => r.kind === kind)
    const value = (row?.token ?? '').trim()
    const rejection = tRef.current.reject(kind, value)
    if (rejection) {
      patch(kind, { tokenError: rejection, warning: null })
      return
    }
    // A pasted credential loses to a generated one in MAIN (main.js prefers the pending
    // slot), so clear it rather than silently keeping the older credential.
    const mine = bump(kind)
    const current = () => epoch.current[kind] === mine
    tRef.current.clear?.(kind)
    const save = tRef.current.save
    if (!save) {
      patch(kind, { status: 'token', prev: undefined, token: value, tokenError: null, error: null, warning: null })
      return
    }
    patch(kind, { status: 'saving', tokenError: null, error: null, warning: null })
    save(kind, value)
      .then(res => {
        if (!current()) return
        if (!res.ok) {
          patch(kind, { status: 'paste', tokenError: res.error || 'Couldn’t save it — try again.', warning: null })
          return
        }
        // The value is persisted; drop it from renderer state rather than keeping a
        // secret alive in a component that no longer needs it.
        const notLive = notLiveReason(res)
        patch(kind, { status: 'token', prev: undefined, token: '', tokenError: null, error: null, warning: notLive })
        tRef.current.onSettled?.(kind, notLive)
      })
      .catch(() => { if (current()) patch(kind, { status: 'paste', tokenError: 'Couldn’t save it — try again.', warning: null }) })
  }, [bump, patch])

  const busy = rows.some(r => r.status === 'connecting' || r.status === 'saving')

  return { rows, setRows, add, connect, cancel, remove, openPaste, tokenChange, saveToken, busy, oneClick: !!transport.start }
}
