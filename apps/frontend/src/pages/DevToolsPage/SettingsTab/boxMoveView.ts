// What Settings › Box draws for a move, decided without a DOM. The move is done once the project
// has switched boxes; the old box's cleanup is a note beside it, never a step the page waits on.
// React-free with type-only imports, so the node runner executes the real thing.

import type { BoxMoveStatus } from '../../../services/devtoolsService/boxMoveApi'

export interface MoveView {
  moving: boolean
  /** A move that has not landed can be taken back — the way out of one queued on an offline box. */
  cancellable: boolean
  /** `removable`: the offline old box an admin may remove instead of waiting for it. */
  cleanup: { text: string; removable: { id: number; name: string } | null } | null
}

export function moveView(s: BoxMoveStatus): MoveView {
  const moving = s.state === 'cloning'
  const cancellable = moving && s.can_move
  const c = s.cleanup
  if (!c) return { moving, cancellable, cleanup: null }
  return {
    moving,
    cancellable,
    cleanup: {
      text: c.note || (c.online
        ? `Removing the copy on ${c.box_name}…`
        : `${c.box_name} is offline. Its copy of the code is removed when it reconnects.`),
      removable: !c.online && c.box_id !== null ? { id: c.box_id, name: c.box_name } : null,
    },
  }
}
