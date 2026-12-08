import { esc as escapeHtml } from './escape'
import { MARK } from './panelIcons'
import { PANEL_CSS } from './panelStyles'
import { connectTyped } from './serverSheet'
import { CLIENT_VERSION } from '../clientVersion'
import { LANE_LABEL } from '../lanes'
import type { ServerFormUi } from './serverSheet'

/**
 * THE FIRST-RUN SCREEN (R730): a fresh install has no server, so the whole panel is this one
 * step until the designer names theirs. No build points anywhere by default — not the hosted
 * service, not a staging server — so nothing (sign-in, projects, marks) shows before a server
 * is chosen, and nothing can reach a server the designer never typed.
 *
 * Same checks as the server sheet (`connectTyped`): https, a `/api/version/` probe, then the
 * worker's switch; success reloads the panel into its normal screens.
 */
export function serverSetupHtml(): string {
  const ver = LANE_LABEL ? `v${CLIENT_VERSION} · ${LANE_LABEL}` : `v${CLIENT_VERSION}`
  return `<main class="setup">
  <span class="mk">${MARK}</span>
  <h1 class="su-t" id="suT">Connect to your Varic server</h1>
  <form class="sv-form" id="svForm" novalidate aria-labelledby="suT">
    <label class="sv-lbl" for="svIn">Server address</label>
    <input class="bs-f sv-in" id="svIn" type="text" inputmode="url" autocomplete="url" spellcheck="false"
      placeholder="https://varic.your-company.com" aria-describedby="svNote svErr">
    <p class="sv-note" id="svNote">The address you open Varic at in your browser.</p>
    <p class="sv-err" id="svErr" role="alert"></p>
    <div class="sv-row"><button class="sv-go" id="svGo" type="submit">Connect</button></div>
  </form>
  <p class="su-v">${escapeHtml(ver)}</p>
</main>`
}

/** Paint the screen and wait: it never resolves, because connecting reloads the panel. */
export function mountServerSetup(): Promise<never> {
  const style = document.createElement('style')
  style.textContent = PANEL_CSS
  document.head.append(style)
  document.body.className = 'panel'
  document.body.innerHTML = serverSetupHtml()
  const find = <T extends HTMLElement>(sel: string): T => document.querySelector<T>(sel) as T
  const ui: ServerFormUi = {
    say: (text) => {
      find('#svErr').textContent = text
    },
    busy: (on, label = 'Connect') => {
      const go = find<HTMLButtonElement>('#svGo')
      go.disabled = on
      go.textContent = label
    },
    reload: () => location.reload(),
  }
  find<HTMLFormElement>('#svForm').addEventListener('submit', (event) => {
    event.preventDefault()
    void connectTyped(find<HTMLInputElement>('#svIn').value, '', ui)
  })
  find<HTMLInputElement>('#svIn').focus()
  return new Promise<never>(() => {})
}
