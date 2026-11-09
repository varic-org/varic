import type { SetupStatus } from '../../../services/devtoolsService/setupTypes'

// The How-to-run tab re-reads the setup status at every moment that matters (a verdict, a
// Stop, the end of a run). The header's "Setup repo" control reads it once and polls only a
// run it already knew about, so a run started and finished in the tab left the header on what
// it read at load: a red dot beside a setup that had just been verified. The tab's read is
// handed on here instead of asking the server a second time.

type Listener = (projectId: number, status: SetupStatus) => void

const listeners = new Set<Listener>()

export function publishSetupStatus(projectId: number, status: SetupStatus): void {
  listeners.forEach(l => l(projectId, status))
}

export function onSetupStatus(listener: Listener): () => void {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}
