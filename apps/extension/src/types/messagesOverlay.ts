import type { Mode } from '../overlay/modeDock'

/**
 * Sent by the page whenever the mode armed on it changes, by ANY route — the panel's own
 * press, Esc down the ladder, the dock's ✕ or its mode buttons, a recording starting. The
 * panel's mode row mirrors this; without it the row stayed pressed over a disarmed page.
 * Fire-and-forget, for the same reason `DraftBroadcast` is.
 */
export type ArmedBroadcast = { kind: 'overlay-armed'; mode: Mode | null }
