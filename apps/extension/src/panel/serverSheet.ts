import { esc as escapeHtml } from './escape'
import { LOCK } from './panelIcons'
import { allowsLoopback, canonicalOrigin, probeMessage, probeServer } from '../server'
import type { ServerChoice } from '../server'
import type { ContentToWorker } from '../types/messages'

/**
 * THE SERVER SHEET (R730): which Varic server this extension uses, and the way to change it.
 *
 * The desktop app's chooser, cut down to the panel: one field for another server's address,
 * and Disconnect, which forgets the server and goes back to the first-run screen
 * (serverSetup.ts) — there is no default server to go back to. Choosing runs, in this order —
 *   1. the address must be https (loopback too in a development build);
 *   2. `GET /api/version/` must answer as a Varic server this extension supports; if not,
 *      nothing changes. No Chrome prompt first: the build grants every https site up front
 *      (build.mjs), so choosing a server never stops on an "Allow access?" dialog;
 *   3. the worker switches (`server-set`): signs out, clears unsent work, stores the choice;
 *   4. the panel reloads, so every module reads the new server from boot.
 * A locked server (Chrome policy) shows who set it and offers nothing to press.
 */

export interface ServerSheetDeps {
  server: ServerChoice
  host: HTMLElement
  opener: () => HTMLElement | null
  reload: () => void
}

/**
 * The header's server row: always the host, and in words whether it can be changed. Locked
 * keeps the button (it opens the read-only sheet) but drops "Change".
 */
export function serverControlHtml(server: ServerChoice): string {
  const host = `<span class="k">Server</span><span class="h" id="serverHost">${escapeHtml(server.label)}</span>`
  return server.locked
    ? `${host}<span class="lk">${LOCK}Set by your organisation</span>`
    : `${host}<span class="go">Change</span>`
}

export function serverControlLabel(server: ServerChoice): string {
  return server.locked
    ? `Server: ${server.label}, set by your organisation`
    : `Server: ${server.label}, change server`
}

export function serverSheetHtml(server: ServerChoice): string {
  const name = escapeHtml(server.label)
  if (server.locked) {
    return `<div class="bs-scrim" data-close></div>
<div class="bs sv" role="dialog" aria-modal="true" aria-labelledby="svT">
  <div class="bs-h"><h2 class="bs-t" id="svT">Server</h2><button class="bs-x" data-close aria-label="Close">✕</button></div>
  <p class="sv-now">Using <b>${name}</b></p>
  <p class="sv-note">Your organisation set this server, so it can’t be changed here.</p>
</div>`
  }
  return `<div class="bs-scrim" data-close></div>
<div class="bs sv" role="dialog" aria-modal="true" aria-labelledby="svT">
  <div class="bs-h"><h2 class="bs-t" id="svT">Server</h2><button class="bs-x" data-close aria-label="Close">✕</button></div>
  <p class="sv-now">Using <b>${name}</b></p>
  <form class="sv-form" id="svForm" novalidate>
    <label class="sv-lbl" for="svIn">Use another Varic server</label>
    <input class="bs-f sv-in" id="svIn" type="text" inputmode="url" autocomplete="url" spellcheck="false"
      placeholder="https://varic.your-company.com" aria-describedby="svNote svErr">
    <p class="sv-note" id="svNote">Switching or disconnecting signs you out and clears changes you haven’t sent.</p>
    <p class="sv-err" id="svErr" role="alert"></p>
    <div class="sv-row"><button class="sv-go" id="svGo" type="submit">Use this server</button><button class="sv-back" id="svOff" type="button">Disconnect</button></div>
  </form>
</div>`
}

async function send(message: ContentToWorker): Promise<{ ok?: boolean; error?: string } | null> {
  try {
    return await chrome.runtime.sendMessage<ContentToWorker, { ok?: boolean; error?: string }>(message)
  } catch {
    return null
  }
}

/** What a form choosing a server shows while it works: the sheet's and the first-run screen's. */
export interface ServerFormUi {
  say: (text: string) => void
  busy: (on: boolean, label?: string) => void
  reload: () => void
}

/** Ask the worker to switch (`null` = disconnect); reload on success, say why not otherwise. */
export async function switchTo(origin: string | null, ui: ServerFormUi): Promise<void> {
  const reply = await send({ kind: 'server-set', origin })
  if (reply?.ok === true) {
    ui.reload()
    return
  }
  ui.busy(false)
  ui.say(reply?.error ?? 'The extension didn’t answer. Try again.')
}

/**
 * Steps 1–4 above for what was typed. `current` is the origin already in use ('' for none);
 * typing it again changes nothing and returns false, so the caller can just close.
 */
export async function connectTyped(raw: string, current: string, ui: ServerFormUi): Promise<boolean> {
  const origin = canonicalOrigin(raw, { loopback: allowsLoopback() })
  if (origin === null) {
    ui.say('Enter the server’s https address, like https://varic.your-company.com.')
    return true
  }
  if (origin === current) return false
  ui.busy(true, 'Checking…')
  ui.say('')
  const probe = await probeServer(origin)
  if (!probe.ok) {
    ui.busy(false)
    ui.say(probeMessage(probe, new URL(origin).host))
    return true
  }
  ui.busy(true, 'Switching…')
  await switchTo(origin, ui)
  return true
}

export function createServerSheet({ server, host, opener, reload }: ServerSheetDeps): { open: () => void } {
  const find = <T extends HTMLElement>(sel: string): T | null => host.querySelector<T>(sel)

  function close(): void {
    host.hidden = true
    host.innerHTML = ''
    opener()?.focus()
  }

  function say(text: string): void {
    const err = find<HTMLElement>('#svErr')
    if (err) err.textContent = text
  }

  function busy(on: boolean, label = 'Use this server'): void {
    const go = find<HTMLButtonElement>('#svGo')
    if (go) {
      go.disabled = on
      go.textContent = label
    }
    const off = find<HTMLButtonElement>('#svOff')
    if (off) off.disabled = on
  }

  const ui: ServerFormUi = { say, busy, reload }

  function open(): void {
    host.innerHTML = serverSheetHtml(server)
    host.hidden = false
    for (const el of Array.from(host.querySelectorAll<HTMLElement>('[data-close]'))) {
      el.addEventListener('click', close)
    }
    find<HTMLFormElement>('#svForm')?.addEventListener('submit', (event) => {
      event.preventDefault()
      void connectTyped(find<HTMLInputElement>('#svIn')?.value ?? '', server.apiBase, ui).then((acted) => {
        if (!acted) close()
      })
    })
    find<HTMLButtonElement>('#svOff')?.addEventListener('click', () => {
      busy(true, 'Disconnecting…')
      void switchTo(null, ui)
    })
    ;(find<HTMLElement>('#svIn') ?? find<HTMLElement>('.bs-x'))?.focus()
  }

  host.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !host.hidden) {
      event.preventDefault()
      close()
    }
    // Keep Tab inside the dialog while it is open.
    if (event.key === 'Tab' && !host.hidden) {
      const stops = Array.from(
        host.querySelectorAll<HTMLElement>('button:not([disabled]), input'),
      )
      if (stops.length === 0) return
      const first = stops[0]
      const last = stops[stops.length - 1]
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }
  })

  return { open }
}

/** The sheet's own rules; the frame (.bs-wrap, .bs, .bs-h, .bs-t, .bs-x, .bs-f) is the branch sheet's. */
export const SERVER_CSS = `
.sv-now { margin: 0 0 12px; font: 400 12px var(--font); color: var(--panel-soft); }
.sv-now b { color: var(--panel-ink); font-weight: 600; word-break: break-all; }
.sv-lbl { display: block; margin: 0 0 6px; font: 600 11.5px var(--font); color: var(--panel-ink); }
.sv-note { margin: 8px 0 0; font: 400 11px var(--font); line-height: 1.45; color: var(--panel-soft); }
.sv-err { margin: 6px 0 0; font: 500 11px var(--font); line-height: 1.45; color: var(--warn); }
.sv-err:empty { display: none; }
.sv-row { display: flex; gap: 8px; margin-top: 12px; flex-wrap: wrap; }
.sv-go, .sv-back { border-radius: 7px; padding: 7px 12px; font: 600 12px var(--font); cursor: pointer; }
.sv-go { background: var(--pick); border: 1px solid var(--pick); color: #fff; }
.sv-back { background: transparent; border: 1px solid var(--panel-4); color: var(--panel-ink); }
.sv-go:disabled, .sv-back:disabled { opacity: .55; cursor: default; }
.sv-go:focus-visible, .sv-back:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px; }
/* The server row under the header: the whole row is the button, the host the part that may
   shrink. Not .ph-scoped — it sits outside .ph to span the panel. 50px left = 17 pad + 23
   mark + 10 gap, so the row lines up with the name. */
.ph .who { min-width: 0; }
.ph { border-bottom: none; padding-bottom: 10px; }
.srv { flex: none; display: flex; align-items: center; gap: 8px; width: 100%;
  padding: 7px 17px 7px 50px;
  border: 0; border-top: 1px solid var(--panel-line); border-bottom: 1px solid var(--panel-line);
  background: transparent; font: 400 11px var(--font); color: var(--panel-ink); text-align: left; cursor: pointer; }
.srv .k { flex: none; color: var(--panel-soft); }
.srv .h { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 500; }
.srv .go { flex: none; font-weight: 700; color: var(--pick-text); }
.srv:hover { background: var(--panel-3); }
.srv:hover .go { text-decoration: underline; text-underline-offset: 2px; }
.srv:focus-visible { outline: 2px solid var(--pick); outline-offset: -2px; }
.srv.locked { cursor: default; }
.srv.locked:hover { background: transparent; }
.srv .lk { flex: none; display: inline-flex; align-items: center; gap: 4px; color: var(--panel-soft); }
.srv .lk svg { flex: none; display: block; }
/* The first-run screen (serverSetup.ts): one step, top-aligned, the header's own padding. */
.setup { display: flex; flex-direction: column; gap: 4px; padding: 22px 17px; }
.setup .mk { margin-bottom: 8px; }
.su-t { margin: 0 0 12px; font: 650 15px var(--font); color: var(--panel-ink); }
.su-v { margin: 18px 0 0; font: 400 10.5px var(--font); color: var(--panel-soft); }
`
