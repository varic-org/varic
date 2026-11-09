import { button, clear, el } from './dom'

/**
 * The mode dock (§3.1), in the page rather than the panel: the cursor is on the page, and a
 * mode switch should not cost a 400px round trip and a re-acquisition of the target.
 *
 * BOTH MODES ARE BUILT. The `built` flag stays: it is what let the dock show an honest gap
 * while others were unimplemented, and the next mode after these will want it again. An
 * offer the tool cannot honour is worse than a visible gap.
 *
 * THERE WERE FOUR. Draw was removed on 2026-10-13, and Measure merged into Pick the same day:
 * a Shift-click measures, so it needs no mode of its own. Both are still `CaptureMode`s on
 * the wire (types/packet.ts) — a measurement is still sent as `mode: 'measure'`, stored
 * packets carry draw entries, and everything that READS either stays. What changed is only
 * what can be ARMED: an arm for `'measure'` or `'draw'` from an older sender is not a mode.
 *
 * THE DOCK EXISTS ONLY FOR MARKING. It used to survive a disarm as a dimmed single puck, on the
 * theory that a tool a designer cannot find reads as crashed — and live testing showed the
 * other side of that: the puck (and once, stale pressed state) floating over a page
 * during a DevTools recording, when nothing on the page was armed at all. The overlay host is
 * shared chrome — toasts and capture reports mount it too — so the dock's visibility cannot
 * ride the host's existence. `dockVisible` is the rule: the dock is on screen IFF a picker mode
 * is armed on this page. The way back after a disarm is the panel's mode row, which is docked
 * open the whole session.
 */

export type Mode = 'pick' | 'region'

export const UNBUILT_TITLE = 'Not built yet.'

/**
 * THE VISIBILITY RULE, pure so a Node test can pin it: armed IFF visible. Capture chrome
 * (toasts, capture reports) mounting the shared host must never bring the dock with it,
 * and a disarm hides the dock even while that chrome stays up.
 */
export function dockVisible(armed: Mode | null): boolean {
  return armed !== null
}

const MODES: Array<{ mode: Mode; glyph: string; label: string; built: boolean }> = [
  { mode: 'pick', glyph: '◈', label: 'Pick', built: true },
  { mode: 'region', glyph: '⬚', label: 'Region', built: true },
]

/** What the dock offers, in order. Exported so a Node test can pin the offer itself. */
export const DOCK_MODES: readonly Mode[] = MODES.map((entry) => entry.mode)

/**
 * A mode this build can arm. The arm message crosses a process boundary, and the sender may
 * be older than the page it reaches — a panel that still offers a mode this build dropped.
 */
export function isMode(value: unknown): value is Mode {
  return (DOCK_MODES as readonly unknown[]).includes(value)
}

export interface DockHandle {
  node: HTMLElement
  setArmed(mode: Mode | null): void
  focusArmed(): void
}

export interface DockInit {
  onArm(mode: Mode): void
  onDisarm(): void
}

export function createModeDock(init: DockInit): DockHandle {
  const node = el('div', 'dock surface')
  node.setAttribute('role', 'radiogroup')
  node.setAttribute('aria-label', 'Varic capture mode')
  let armed: Mode | null = null

  const render = (): void => {
    clear(node)
    // Hidden, not merely emptied: `hidden` is what a later "why is this on screen" reads,
    // and the surface's own padding/backdrop would otherwise float as an empty pill.
    node.hidden = !dockVisible(armed)
    if (armed === null) return
    for (const entry of MODES) {
      const btn = button('dock__btn', '', () => {
        if (!entry.built) return
        init.onArm(entry.mode)
      })
      btn.append(el('span', undefined, entry.glyph), el('span', undefined, entry.label))
      btn.setAttribute('role', 'radio')
      btn.setAttribute('aria-checked', String(armed === entry.mode))
      btn.dataset.mode = entry.mode
      if (!entry.built) {
        btn.disabled = true
        btn.title = UNBUILT_TITLE
      }
      node.append(btn)
    }
    const close = button('dock__close', '✕', init.onDisarm)
    close.setAttribute('aria-label', 'Disarm — leave the page alone')
    node.append(close)
  }

  render()
  return {
    node,
    setArmed(mode) {
      armed = mode
      render()
    },
    focusArmed() {
      node.querySelector<HTMLElement>(`[data-mode="${armed ?? 'pick'}"]`)?.focus()
    },
  }
}
