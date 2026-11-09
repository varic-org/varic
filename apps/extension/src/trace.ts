/**
 * The browser half of the build trace (`services/backend/devtools/extension/trace.py`
 * is the server half). Same tag, same hop numbering, so the two halves read as one
 * sequence when you follow a build across the panel console and the server log.
 *
 *   [VARIC-TRACE] 00 panel.build.press  build=bld_ab12 marks=6 origin=http://localhost:3000
 *
 * WHERE TO WATCH IT. The extension runs in three JS contexts and they have SEPARATE
 * consoles — this prints in whichever one the call is made from:
 *   • panel        → the side panel's own devtools (right-click the panel → Inspect)
 *   • service worker → chrome://extensions → "service worker" link
 *   • content script → the PAGE's devtools console
 *
 * OFF ON THE PRODUCTION LANE. `LANE_LABEL` is 'LOCAL' or 'UAT' off environments.mjs and
 * deliberately EMPTY for production (lanes.ts) — so the empty check IS the production
 * check, and it fails closed: a lane the build system does not recognise prints nothing.
 * A customer's console is not a debug surface, and a trace naming build ids and origins is
 * exactly the noise a shipped extension must not print.
 *
 * NEVER TRACE WHAT THE DESIGNER TYPED. Ids, counts and outcomes only — mark labels are
 * customer content and page text can be anything on the page they were standing on.
 */
import { LANE_LABEL } from './lanes'

const TAG = '[VARIC-TRACE]'

export function traceEnabled(): boolean {
  return LANE_LABEL !== ''
}

export function trace(hop: string, event: string, facts: Record<string, unknown> = {}): void {
  if (!traceEnabled()) return
  const body = Object.entries(facts)
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => `${k}=${v}`)
    .join(' ')
  console.log(`${TAG} ${hop} ${event.padEnd(24)} ${body}`)
}
