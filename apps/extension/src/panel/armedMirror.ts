import { MODE_HINT } from './panelShell'
import { activeTabId } from './tabAction'
import { isMode } from '../overlay/modeDock'
import type { Mode } from '../overlay/modeDock'

/**
 * THE PANEL'S MODE ROW IS A MIRROR OF THE PAGE, and a mirror has to be told.
 *
 * A mode can be disarmed or switched on the page itself — Esc down the ladder, the dock's ✕,
 * the dock's own mode buttons, a recording starting. The panel used to learn none of that: its
 * button stayed pressed over a page with nothing armed, and the next press, meant to arm,
 * was read as "disarm the armed one" and did nothing visible. So the page announces every
 * change (`ArmedBroadcast`, sent from captureController's arm and disarm), and this module
 * decides what the panel does with it. Split out of panel.ts, which is at the file ceiling;
 * its `setArmed` is the one place the row's pressed state and hint move, from a press or from
 * the page.
 */

export const ARMED_KIND = 'overlay-armed'
export const DISARMED_STATUS = 'Marks are kept — press Build when ready.'

/** What the status line says for an armed state. One sentence per mode, or the disarmed line. */
export function armedStatus(mode: Mode | null): string {
  return mode === null ? DISARMED_STATUS : MODE_HINT[mode]
}

/**
 * The mode a broadcast reports, or `undefined` when the message is not one, is not from the
 * tab this panel is looking at, names a mode this build cannot arm, or says nothing new.
 * `undefined` and `null` are different answers: null is "the page disarmed".
 */
export function reportedMode(
  message: unknown,
  senderTab: number | undefined,
  activeTab: number | null,
  current: Mode | null,
): Mode | null | undefined {
  const report = message as { kind?: unknown; mode?: unknown } | null
  if (report?.kind !== ARMED_KIND) return undefined
  // Another window's page disarming must not unpress this window's row.
  if (senderTab === undefined || senderTab !== activeTab) return undefined
  const mode = report.mode === null ? null : isMode(report.mode) ? report.mode : undefined
  return mode === current ? undefined : mode
}

/** The listener half: ask which tab the panel is looking at, then apply what `reportedMode` says. */
export async function followPage(
  message: unknown,
  senderTab: number | undefined,
  current: () => Mode | null,
  apply: (mode: Mode | null) => void,
): Promise<void> {
  if ((message as { kind?: unknown } | null)?.kind !== ARMED_KIND) return
  const mode = reportedMode(message, senderTab, await activeTabId(), current())
  if (mode !== undefined) apply(mode)
}
