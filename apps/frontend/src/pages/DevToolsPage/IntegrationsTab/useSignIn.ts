// Connect with sign-in, the stateful half: send the browser to the vendor, poll one row while
// it is away, and say what happened. The words are `signIn.ts`'s.
import { useCallback, useEffect, useRef, useState } from 'react'
import { toaster } from '@varic/ui'
import { connectionService, scopeParams } from '../../../services/connectionService'
import type { ConnectionScope } from '../../../services/connectionService'
import type { Connection, SignInStart, SignInStartIn } from '../../../services/connectionTypes'
import type { CatalogPreset } from '../../../services/integrationsCatalogTypes'
import { failureText } from './install'
import { POLL_MS, WAIT_MS, settledToast, shownOf, signInReturn, vendorOf } from './signIn'
import type { Shown, SignInStatus } from './signIn'
import { rowGone } from './rowGone'

/** The desktop app sends the vendor's page to the system browser, where the person's own
 *  sign-ins live; a browser opens a tab. */
const desktop = () => Boolean(window.varic?.openExternal)

/**
 * Start (or restart) a sign-in and send the browser on its way.
 *
 * THE TAB OPENS FIRST, synchronously inside the click, so a popup blocker allows it; the
 * vendor's address is only known once the server answers, and is then set on that tab. If
 * the blocker refused even that, this page goes itself — the callback brings it back.
 */
export async function openSignIn(scope: ConnectionScope | null, body: Omit<SignInStartIn, 'desktop'>): Promise<SignInStart> {
  const onDesktop = desktop()
  const tab = onDesktop ? null : window.open('', '_blank')
  // The vendor's page (any address someone typed) must not reach back into this one.
  if (tab) tab.opener = null
  try {
    const got = await connectionService.signInStart({ ...(scope ? scopeParams(scope) : {}), ...body, desktop: onDesktop })
    if (!got.authorize_url) tab?.close()
    else if (onDesktop) void window.varic!.openExternal(got.authorize_url)
    else if (tab) tab.location.href = got.authorize_url
    else window.location.assign(got.authorize_url)
    return got
  } catch (e) {
    tab?.close()
    throw e
  }
}

/** The doors' Connect (Browse's preset pane, the by-address form): start, close the dialog,
 *  and remember the row so its Cancel takes focus. A failure stays in the dialog. */
export function useSignInConnect(scope: ConnectionScope | null, deps: {
  setBusy: (b: boolean) => void, setError: (e: string) => void, close: () => void, load: () => void,
}) {
  const [startedId, setStartedId] = useState<number | null>(null)
  const connect = async (body: Omit<SignInStartIn, 'desktop'>) => {
    deps.setBusy(true); deps.setError('')
    try {
      setStartedId((await openSignIn(scope, body)).conn_id)
      deps.close()
    } catch (e) {
      deps.setError(failureText(e))
    } finally {
      deps.setBusy(false)
      deps.load()
    }
  }
  return { startedId, connect }
}

/** One signed-in row: its status, polled every 2 s while it waits and the page is visible
 *  (and at once when the window regains focus), for at most 15 minutes. */
export function useSignInRow(row: Connection, presets: CatalogPreset[] | null, onSettled: () => void) {
  const [status, setStatus] = useState<SignInStatus | null>(null)
  const [timedOut, setTimedOut] = useState(false)
  const [busy, setBusy] = useState(false)
  const since = useRef<number | null>(null)
  const prev = useRef<Shown>('loading')
  // A refresh the window's focus asked for must not move the reader's focus.
  const quiet = useRef(false)
  const [settledLoud, setSettledLoud] = useState(0)
  const vendor = vendorOf(row, presets)

  const refresh = useCallback((fromFocus = false) => {
    quiet.current = fromFocus
    return connectionService.signInStatus(row.id).then(setStatus).catch(() => undefined)
  }, [row.id])
  useEffect(() => { void refresh() }, [refresh])

  const shown = shownOf(status, timedOut)
  useEffect(() => {
    const said = settledToast(prev.current, shown, vendor)
    if (said) {
      toaster.create({ description: said })
      if (!quiet.current) setSettledLoud(n => n + 1)
      onSettled()
    }
    prev.current = shown
  }, [shown, vendor, onSettled])

  useEffect(() => {
    if (status?.state !== 'waiting' || timedOut) return
    if (since.current === null) since.current = Date.now()
    const start = since.current
    const tick = () => {
      if (Date.now() - start > WAIT_MS) { setTimedOut(true); return }
      if (document.visibilityState === 'visible') void refresh()
    }
    const id = window.setInterval(tick, POLL_MS)
    const onFocus = () => { void refresh(true) }
    window.addEventListener('focus', onFocus)
    return () => { window.clearInterval(id); window.removeEventListener('focus', onFocus) }
  }, [status?.state, timedOut, refresh])

  const connect = async () => {
    setBusy(true); setTimedOut(false); since.current = null
    try {
      const got = await openSignIn(null, { conn_id: row.id })
      if (got.authorize_url) setStatus(s => (s ? { ...s, state: 'waiting', error_code: '' } : s))
      await refresh()
    } catch (e) {
      if (!rowGone(e, row.name, onSettled)) toaster.create({ description: `Couldn’t start signing in to ${vendor}. Try again.` })
    } finally {
      setBusy(false)
    }
  }
  const act = (call: (id: number) => Promise<SignInStatus>, failed: string) => async () => {
    setBusy(true)
    try { setStatus(await call(row.id)); setTimedOut(false); since.current = null; onSettled() } catch (e) { if (!rowGone(e, row.name, onSettled)) toaster.create({ description: failed }) } finally { setBusy(false) }
  }
  const cancel = act(connectionService.signInCancel, `Couldn’t cancel signing in to ${vendor}. Try again.`)
  const disconnect = act(connectionService.signOut, `Couldn’t disconnect ${row.name}. It is unchanged — try again.`)

  return { status, shown, vendor, busy, connect, cancel, disconnect, settledLoud }
}

/** The tab the callback landed on (`?signin=…&conn=…&code=…`): one toast, then the query goes. */
export function useSignInLanding(conns: Connection[], loaded: boolean, presets: CatalogPreset[] | null) {
  useEffect(() => {
    if (!loaded) return
    const byId = (id: number) => { const c = conns.find(r => r.id === id); return c ? vendorOf(c, presets) : '' }
    const said = signInReturn(window.location.search, byId)
    if (!said) return
    toaster.create({ description: said })
    const url = new URL(window.location.href)
    for (const k of ['signin', 'code']) url.searchParams.delete(k)
    window.history.replaceState({}, '', url.toString())
  }, [loaded, conns, presets])
}
