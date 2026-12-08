import { NO_SERVER, hasServer, loadServer } from '../server'
import { mountServerSetup } from './serverSetup'
import type { ServerChoice } from '../server'

/**
 * THE SERVER THIS PANEL WAS OPENED AGAINST, read once at boot (R730).
 *
 * The panel's modules read the app base synchronously in many places (`See the build ↗`, the
 * site lookup, the update notice), so it is resolved once, before any of them run — panel.ts
 * awaits `initPanelServer()` at the top — and never changes while the panel is open: choosing
 * another server reloads the panel, which is also what guarantees no half-switched state.
 *
 * NO SERVER YET (a fresh install) means the panel is only the first-run screen
 * (serverSetup.ts): `initPanelServer` then never resolves, so none of the panel's own modules
 * start. Choosing a server reloads the panel. A locked, unusable policy value is not this
 * case — the normal panel shows it, named "Server not valid", with nothing to change.
 */
let chosen: ServerChoice = NO_SERVER

export async function initPanelServer(): Promise<void> {
  try {
    chosen = await loadServer()
  } catch {
    chosen = NO_SERVER
  }
  if (!hasServer(chosen) && !chosen.locked) await mountServerSetup()
}

export function panelServer(): ServerChoice {
  return chosen
}
