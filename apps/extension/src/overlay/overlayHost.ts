import { CSS_TEXT } from './overlayStyles'

/**
 * The overlay's root, in a page whose CSS and JS we do not control.
 *
 * Four decisions, all §1, all load-bearing:
 *
 * 1. Appended to `documentElement`, NOT `body`. SPA frameworks replace `body`, and a
 *    transformed or `filter`ed body ancestor turns `position: fixed` into
 *    containing-block-relative — the most common way an overlay silently mis-positions.
 * 2. CLOSED shadow root. Not for secrecy (nothing secret is in the DOM; the token never
 *    reaches the content script and `bundleGuard` enforces that at build time) but so a host
 *    page's own "remove injected nodes" script cannot walk in through `.shadowRoot`.
 * 3. One constructable stylesheet via `adoptedStyleSheets`. No `<style>` tag to be swept up,
 *    no fetch for a CSP to block.
 * 4. A collision-safe tag name. `customElements.define` THROWS on a name already defined,
 *    and that exception takes the whole overlay down before it renders anything.
 */

export const BASE_TAG = 'varic-pointer'

export type LayerName =
  | 'hit'
  | 'highlight'
  | 'select'
  | 'measure'
  | 'loupe'
  | 'chrome'
  | 'popover'
  | 'toast'

const LAYERS: LayerName[] = [
  'hit',
  'highlight',
  'select',
  // Its own layer, above the selection: the hover highlight clears ITS layer on every move,
  // and a measurement drawn there would be wiped by the next pointermove.
  'measure',
  'loupe',
  'chrome',
  'popover',
  'toast',
]

export interface OverlayHost {
  readonly tagName: string
  /** The custom element itself. Every event raised inside the CLOSED shadow root is
   * retargeted to it, which is the only way a document-level listener can tell "this came
   * from our overlay" — `composedPath()` deliberately does not expose closed internals. */
  readonly element: HTMLElement
  readonly layers: Record<LayerName, HTMLDivElement>
  readonly root: ShadowRoot
  /**
   * Is anything of ours on screen? The screenshot path asks before every shot: with nothing
   * painted there is nothing to curtain, so a DevTools capture over a bare page costs no blink.
   */
  painted(): boolean
  /** Announce to a screen reader. One node, polite, so a moving cursor cannot machine-gun it. */
  announce(message: string): void
  destroy(): void
}

/**
 * Does any layer hold something that paints? The hit layer never does — it is a transparent
 * sheet that takes the pointer — and a `hidden` child (the dock while nothing is armed) does
 * not either. Structural, so a Node test can pin it without a DOM.
 */
export function anyPainted(layers: Record<string, { children: ArrayLike<object> }>): boolean {
  return Object.entries(layers).some(
    ([name, layer]) =>
      name !== 'hit' && Array.from(layer.children).some((child) => (child as { hidden?: boolean }).hidden !== true),
  )
}

function pickTagName(registry: CustomElementRegistry): string {
  if (registry.get(BASE_TAG) === undefined) return BASE_TAG
  for (let attempt = 0; attempt < 8; attempt++) {
    const suffix = Math.floor(Math.random() * 0xffffffff).toString(16).padStart(8, '0')
    const candidate = `${BASE_TAG}-${suffix}`
    if (registry.get(candidate) === undefined) return candidate
  }
  throw new Error('varic: could not find a free custom element name')
}

function makeSheet(): CSSStyleSheet | null {
  try {
    const sheet = new CSSStyleSheet()
    sheet.replaceSync(CSS_TEXT)
    return sheet
  } catch {
    return null
  }
}

export function createOverlayHost(doc: Document = document): OverlayHost {
  // `customElements` IS NULL IN A CONTENT SCRIPT'S ISOLATED WORLD in Chrome. Reading it
  // unguarded threw `Cannot read properties of null (reading 'get')` on every page, so the
  // overlay could never mount — the whole capture ladder was unreachable and every unit
  // test passed, because `fakeDom` supplies a registry and Node has no isolated worlds.
  //
  // Defining the element was never load-bearing anyway: `attachShadow` is allowed on ANY
  // element whose tag is a valid custom element name (one with a hyphen), defined or not.
  // So the registry is used only when it exists, and only to keep the tag unique.
  // NOTE the null check, not just `typeof`: the isolated world sets this to NULL, and
  // `typeof null === 'object'`, so an undefined-only guard would sail straight past it.
  const registry: CustomElementRegistry | null =
    typeof customElements === 'undefined'
      ? null
      : ((customElements as CustomElementRegistry | null) ?? null)
  const tagName = registry === null ? BASE_TAG : pickTagName(registry)
  if (registry !== null && registry.get(tagName) === undefined) {
    registry.define(tagName, class extends HTMLElement {})
  }
  const host = doc.createElement(tagName)
  const root = host.attachShadow({ mode: 'closed' })

  const sheet = makeSheet()
  if (sheet !== null) {
    root.adoptedStyleSheets = [sheet]
  } else {
    // Constructable stylesheets have been supported since Chrome 73 and the manifest floors
    // at 116, so this branch should be dead. It exists because the alternative to a fallback
    // is an overlay that renders as unstyled boxes over a customer's page.
    const style = doc.createElement('style')
    style.textContent = CSS_TEXT
    root.appendChild(style)
  }

  const layers = {} as Record<LayerName, HTMLDivElement>
  for (const name of LAYERS) {
    const layer = doc.createElement('div')
    layer.className = 'layer'
    layer.dataset.layer = name
    // Geometry is decorative; a screen reader gets the §10.4 live readout.
    if (name !== 'chrome' && name !== 'popover' && name !== 'toast') {
      layer.setAttribute('aria-hidden', 'true')
    }
    root.appendChild(layer)
    layers[name] = layer
  }

  const live = doc.createElement('div')
  live.className = 'sr'
  live.setAttribute('role', 'status')
  live.setAttribute('aria-live', 'polite')
  root.appendChild(live)

  doc.documentElement.appendChild(host)

  let announceTimer = 0
  return {
    tagName,
    element: host,
    layers,
    root,
    painted: () => anyPainted(layers),
    announce(message) {
      window.clearTimeout(announceTimer)
      announceTimer = window.setTimeout(() => {
        live.textContent = message
      }, 400)
    },
    destroy() {
      window.clearTimeout(announceTimer)
      host.remove()
    },
  }
}
