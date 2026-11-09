import type { ContentToWorker } from '../types/messages'

/**
 * The connect page handing over a token — and hearing back that the extension has it.
 *
 * ONLY ON THE APP'S OWN ORIGIN. This bundle is injected into every http(s) page, so without
 * that check any site could post this shape and set the extension's credential to one the
 * attacker controls — the designer's next build would then open a pull request in a
 * stranger's project. The origin is baked at build time (environments.mjs), so a page cannot
 * talk its way past it.
 *
 * The token itself is never read here: it goes straight to the worker, which is the only
 * module allowed to hold it. This module's job is to notice, forward, and ACK — and the ack
 * goes out only after the worker has replied ok. The page waits on it to say "connected";
 * silence means "the extension didn't answer", which is the truth whenever it is missing or
 * its store failed. Every dependency is injected so connectBridge.test.ts can drive the gates
 * without a DOM.
 */

const CONNECT = 'varic-extension-connect'
const CONNECTED = 'varic-extension-connected'

export interface ConnectEvent {
  source: unknown
  origin: string
  data: unknown
}

export interface ConnectDeps {
  /** The app origin baked into this build. '' means this build trusts no page at all. */
  appOrigin: string
  /** The page's own `location.origin`. */
  here: string
  /** The page's own window — `event.source` must be it, not a frame's. */
  window: unknown
  send(message: Extract<ContentToWorker, { kind: 'token-granted' }>): Promise<unknown>
  post(message: { source: typeof CONNECTED; account: string }, targetOrigin: string): void
}

export async function handleConnectMessage(event: ConnectEvent, deps: ConnectDeps): Promise<void> {
  if (event.source !== deps.window) return
  const { appOrigin, here } = deps
  if (appOrigin === '' || here !== appOrigin || event.origin !== appOrigin) return
  const data = event.data as { source?: string; token?: string; account?: string } | null
  if (data?.source !== CONNECT) return
  if (typeof data.token !== 'string' || data.token === '') return
  const account = data.account ?? ''
  let reply: unknown
  try {
    reply = await deps.send({ kind: 'token-granted', token: data.token, account })
  } catch {
    return
  }
  if ((reply as { ok?: unknown } | null)?.ok !== true) return
  deps.post({ source: CONNECTED, account }, appOrigin)
}

declare const __VARIC_APP_BASE__: string

export function installConnectBridge(): void {
  const appOrigin =
    typeof __VARIC_APP_BASE__ === 'string' && __VARIC_APP_BASE__ !== '' ? __VARIC_APP_BASE__ : ''
  window.addEventListener('message', (event: MessageEvent) => {
    void handleConnectMessage(event, {
      appOrigin,
      here: location.origin,
      window,
      send: (message) => chrome.runtime.sendMessage(message),
      post: (message, targetOrigin) => window.postMessage(message, targetOrigin),
    })
  })
}
