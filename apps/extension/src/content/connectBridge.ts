import type { ContentToWorker } from '../types/messages'

/**
 * The connect page handing over a token — and hearing back that the extension has it.
 *
 * WHICH PAGE MAY DO THIS IS DECIDED BY THE WORKER, not here (R730). This bundle is injected
 * into every http(s) page, and any site could post this shape to set the extension's credential
 * to one it controls. The origin check used to live here, against an app origin baked at build
 * time; the server is now chosen at runtime and content scripts may not read `chrome.storage`,
 * so the worker checks it — on Chrome's own `sender.origin`, against the chosen server
 * (background/serverSwitch.ts `tokenSenderAllowed`). Here only the frame checks remain: the
 * message must come from this page's own window and origin.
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
  /** The page's own `location.origin`. */
  here: string
  /** The page's own window — `event.source` must be it, not a frame's. */
  window: unknown
  send(message: Extract<ContentToWorker, { kind: 'token-granted' }>): Promise<unknown>
  post(message: { source: typeof CONNECTED; account: string }, targetOrigin: string): void
}

export async function handleConnectMessage(event: ConnectEvent, deps: ConnectDeps): Promise<void> {
  if (event.source !== deps.window) return
  const { here } = deps
  if (here === '' || here === 'null' || event.origin !== here) return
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
  deps.post({ source: CONNECTED, account }, here)
}

export function installConnectBridge(): void {
  window.addEventListener('message', (event: MessageEvent) => {
    void handleConnectMessage(event, {
      here: location.origin,
      window,
      send: (message) => chrome.runtime.sendMessage(message),
      post: (message, targetOrigin) => window.postMessage(message, targetOrigin),
    })
  })
}
