import api from '../axios'
import type { VersionState } from './boxesApi'

// One box in the project's workspace, as a member sees it. Never a token.
export interface BoxSummary {
  id: number
  name: string
  os: string
  online: boolean
  last_seen_at: string | null
  is_default: boolean
  enrolled: boolean
  token_prefix: string
  this_computer: boolean
  agent_version: string
  server_version: string
  version_state: VersionState
}

// `cloning` → the new box is copying the code (the project has NOT moved yet);
// `idle` → no move in flight: a move is DONE once the project switched, whatever the old box does;
// `failed` → the latest copy failed and the project stayed where it was (`reason` says why).
export type BoxMoveState = 'idle' | 'cloning' | 'failed'

/** The old box removing its copy after a move. Never blocks the move: the box may be gone. */
export interface BoxCleanup {
  /** Null once the box itself is gone. */
  box_id: number | null
  box_name: string
  state: 'queued' | 'running' | 'failed'
  online: boolean
  /** The server's sentence about it, shown as it is. */
  note: string
}

export interface BoxMoveStatus {
  box: BoxSummary | null
  boxes: BoxSummary[]
  state: BoxMoveState
  target_box_id: number | null
  reason: string
  can_move: boolean
  cleanup: BoxCleanup | null
}

export const boxMoveApi = {
  getBoxMove: (projectId: number): Promise<BoxMoveStatus> =>
    api.get(`/api/devtools/projects/${projectId}/move-box/`).then(r => r.data as BoxMoveStatus),
  moveBox: (projectId: number, boxId: number): Promise<BoxMoveStatus> =>
    api.post(`/api/devtools/projects/${projectId}/move-box/`, { box_id: boxId })
      .then(r => r.data as BoxMoveStatus),
  // Takes back a move that has not landed; 409 with the reason when the new box is copying now.
  cancelMove: (projectId: number): Promise<BoxMoveStatus> =>
    api.delete(`/api/devtools/projects/${projectId}/move-box/`).then(r => r.data as BoxMoveStatus),
}
