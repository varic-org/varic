// The "project runner status" abstraction — ONE shape (RunnerInstanceOut) that
// both surfaces feed into the shared RunnerPanel:
//   • hosted web → Django GET /projects/{id}/runner/ (devtoolsService.getRunnerStatus)
//   • desktop app → the live Electron supervisor snapshot (window.varic), since the
//     backend is a SIBLING process of the runner child and cannot observe it.
// Keeping the reconciliation here means RunnerPanel never branches on data source for
// rendering — it just consumes a RunnerInstanceOut.
import type { RunnerInstanceOut } from '../services/devtoolsService'

export const STALE_SECONDS = 180

// PROJECT-fact: where this project executes. Pure — no host sniffing. A local project
// viewed on the hosted web is still local (the web placeholder branches on exactly
// isLocalProject && !isAppBackendHost).
export function isLocalProject(executionMode?: string): boolean {
  return executionMode === 'local'
}

// HOST-fact: can this host only HAND OUT varic rather than run it — i.e. is it the hosted
// web build? Named for the one place it is asked (RequireDesktopApp) so the router reads
// as a statement rather than a negation.
//
// A self-hosted server runs with VARIC_WEB_OPERATOR=1 (R445): it has no desktop app
// in front of it, so the browser IS the operator. That lifts this gate ONLY — it does not
// make the web build the desktop app, so a local project still gets the web placeholder.
export function isDistributionOnlyHost(): boolean {
  if (isWebOperatorHost()) return false
  return !isAppBackendHost()
}

// SERVER-fact: is this web app served by a self-hosted server (R445)? Asked by the router
// too, so a direct visit to /get-varic there lands in the app instead of a download page.
// Run-time, from /config.js (the web image writes it from VARIC_WEB_OPERATOR at start), so
// varic.ai and a self-host run the same image (R450); VITE_VARIC_WEB_OPERATOR=1 still lifts
// it for a dev server. The desktop app's cloud window is the same case: the browser IS the
// operator there too, so it reads as one — the same two routes move, and nothing else does.
export function isWebOperatorHost(): boolean {
  return import.meta.env.VITE_VARIC_WEB_OPERATOR === '1' || isWebOperatorConfig() || isCloudWindowHost()
}

function isWebOperatorConfig(): boolean {
  return typeof window !== 'undefined' && window.__VARIC_CONFIG__?.webOperator === true
}

// SERVER-fact: is this a trial server, plain HTTP on its IP (`install.sh --trial`)? From
// /config.js, which the web image writes `trial: true` into under VARIC_TRIAL=1.
export function isTrialServer(): boolean {
  return typeof window !== 'undefined' && window.__VARIC_CONFIG__?.trial === true
}

// HOST-fact: is this hosted page inside the desktop app's cloud window? That window's preload
// sets this ONE inert boolean and nothing else (apps/desktop/lib/cloud-preload.js) — no bridge, no
// API base — so every desktop fact here stays false and the page takes the web path.
// A PRODUCT gate, not a security boundary: any script can set it, and all it lifts is the
// "get the app" redirect in front of screens the signed-in session already answers for.
export function isCloudWindowHost(): boolean {
  return typeof window !== 'undefined' && window.varicCloudWindow === true
}

// HOST-fact: is the signed-in user this install's ONE fixed user? The backend inside the
// desktop app says so on the index.html it serves (core/desktop_spa.py): the app signed that
// user in and no form can do it again, so signing out would leave a login page with no way
// back. Never set on the web, where sign-out is a real act.
export function isFixedUserHost(): boolean {
  return typeof window !== 'undefined' && window.__VARIC_FIXED_USER__ === true
}

// HOST-fact: is this the desktop app? THE desktop check. Said twice, by the two things that
// know: the shell names its backend on the bridge, and that backend marks the page it serves
// — so it also holds for an ordinary browser pointed at the app's backend, which has no
// bridge. The backend keeps every project secret itself, over HTTP, and the shell seals none.
export function isAppBackendHost(): boolean {
  return typeof window !== 'undefined' && (window.varic?.backend === 'django' || isFixedUserHost())
}

// A LOCAL project whose runner is supervised by the desktop shell: the narrow one — it means
// "the supervisor IPC bridge is reachable", which an ordinary browser on the app's backend
// does not have. Everything else goes through the HTTP path.
export function isLocalDesktopRunner(executionMode?: string): boolean {
  return isLocalProject(executionMode) && typeof window !== 'undefined' && !!window.varic
}

// Map a supervisor child ({status, exitCode}) → the unified RunnerInstanceOut.
// status ∈ down|starting|up|exited. A nonzero exit CODE is a crash; a kill (SIGTERM →
// exitCode null) or clean exit (0) is an intentional stop.
export function normalizeLocalRunner(child: RunnerChildState | undefined): RunnerInstanceOut {
  const base: RunnerInstanceOut = {
    state: 'pending', up: false, desired: 'up', desired_generation: 0,
    observed_generation: 0, systemd_active: false, healthy: false,
    last_status_at: null, last_error: '', host: 'local', slug: 'local',
    attempt: 0, max_attempts: 0, next_retry_at: null,
    status_label: 'Not running', can_retry: false, activity: '',
  }
  if (!child) return base
  switch (child.status) {
    case 'up':
      // last_status_at is fabricated to "now" ONLY to satisfy `up`-gated freshness
      // consumers (runnerTone's stale check). It is a live process, not a heartbeat —
      // do NOT surface it as an age for local (RunnerPanel shows "live" instead).
      return {
        ...base, state: 'up', up: true, systemd_active: true, healthy: true,
        last_status_at: new Date().toISOString(), status_label: 'Running', activity: 'Active',
      }
    case 'starting':
      return { ...base, state: 'provisioning', status_label: 'Starting…', activity: 'Starting' }
    case 'exited': {
      const code = child.exitCode
      const sig = child.exitSignal
      // Nonzero exit code = crash. exitCode null means killed by signal: SIGTERM is
      // our own intentional stop; any other signal (SIGSEGV/SIGKILL/OOM) is a crash.
      const crashed = (typeof code === 'number' && code !== 0) || (code == null && !!sig && sig !== 'SIGTERM')
      if (crashed) {
        const reason = typeof code === 'number' ? `code ${code}` : `signal ${sig}`
        return { ...base, state: 'failed', last_error: `Stopped unexpectedly (${reason})`, status_label: 'Crashed' }
      }
      return { ...base, status_label: 'Stopped' }
    }
    case 'down':
    default:
      return { ...base, status_label: 'Stopped' }
  }
}

export type RunnerTone = 'success' | 'warning' | 'danger' | 'neutral'

// Status → badge tone + status-dot color token. Drives the trust signal. Keys off
// up/freshness/failed/label so it works for BOTH the cloud DTO and the local one
// (which reuses state='pending' for a stopped runner — hence the label check).
export function runnerTone(s: RunnerInstanceOut, ageSeconds: number | null): { tone: RunnerTone; dot: string } {
  if (s.up) {
    if (ageSeconds !== null && ageSeconds > STALE_SECONDS) return { tone: 'warning', dot: 'warning.solid' }
    return { tone: 'success', dot: 'success.solid' }
  }
  if (s.state === 'failed') return { tone: 'danger', dot: 'danger.solid' }
  // TRIPWIRE: this label sniff exists only because the LOCAL runner reuses
  // state='pending' for "stopped" (the shared-DTO overload). If a second local-only
  // field appears or a third consumer reads this DTO, split RunnerInstanceOut into a
  // discriminated cloud|local union and switch on the tag instead of sniffing labels.
  const label = s.status_label.toLowerCase()
  if (label.includes('stop') || label.includes('offline') || label.includes('not running')) {
    return { tone: 'neutral', dot: 'fg.muted' }
  }
  // Starting… / Waiting for capacity / Retrying / Provisioning
  return { tone: 'warning', dot: 'warning.solid' }
}

export function heartbeatAgeSeconds(lastStatusAt: string | null, now: number): number | null {
  if (!lastStatusAt) return null
  return Math.max(0, Math.floor((now - new Date(lastStatusAt).getTime()) / 1000))
}

export function formatAge(seconds: number | null): string {
  if (seconds === null) return 'never'
  if (seconds < 60) return `${seconds}s ago`
  const m = Math.floor(seconds / 60)
  const s = seconds % 60
  return `${m}m ${s}s ago`
}
