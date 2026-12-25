// A row's action answered "not found": the row was removed, or is no longer this person's to
// change. Every action on a connection row asks here before it says anything else, so the
// sentence and the re-read happen one way.
import { toaster } from '@varic/ui'
import { statusOf } from '../../../utils/apiError'
import { accessHere } from '../../../utils/connectionAccess'
import { COPY } from './access'

/** Says so and reads the list again, where the row shows as it now is. */
export function sayGone(name: string, reload: () => void): void {
  toaster.create({ description: COPY.gone(name) })
  reload()
}

/** True when that was the answer, and it has been said. Never in a Local workspace, where a
 *  row is nobody else's to take away: the action's own sentence stands. */
export function rowGone(e: unknown, name: string, reload: () => void): boolean {
  if (!accessHere() || statusOf(e) !== 404) return false
  sayGone(name, reload)
  return true
}
