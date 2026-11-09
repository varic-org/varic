import type { CropLoadResult } from '../types/messages'

/**
 * The screenshots in the change list, and the bigger look at one.
 *
 * WHY THIS IS NOT JUST AN `<img src>`. The bytes are not in the row and cannot be — one
 * 1600px WebP crop is 60–300KB of base64, and the row travels over a message hop on every
 * draft change. So the list renders an empty `<img>` per mark and this fills it from the
 * worker's shelf, once, for the marks actually on screen.
 *
 * A CROP THAT IS GONE SAYS SO. The shelf has a budget, and a mark whose picture could not be
 * kept can no longer be ASKED about — a question is a choice between pictures — so it becomes
 * something reported in the pull request instead. That is a real outcome and the designer is
 * told, rather than left looking at an empty square wondering whether it is still loading.
 */
const CACHE = new Map<string, string>()

/**
 * Which mark's screenshot is expanded, if any.
 *
 * MODULE STATE, not DOM state, because the DOM is not durable here. The list is replaced
 * wholesale on every redraw — and a redraw is triggered by the page broadcasting a draft
 * change AND by the panel window taking focus. That second one made the first click on a
 * thumbnail appear to do nothing at all: the click focused the panel, focus redrew the list,
 * and the accordion the click had just opened was destroyed in the same gesture. The second
 * click worked because the panel was already focused. Remembering the choice outside the DOM
 * fixes that case and every other redraw with it.
 */
const open = new Set<string>()

/** The tab this panel is looking at — the same resolution tabAction uses for every ask. */
async function panelTabId(): Promise<number | undefined> {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true })
    return tab?.id
  } catch {
    return undefined
  }
}

async function dataUrlFor(assetId: string, tabId: number | undefined): Promise<string | null> {
  const hit = CACHE.get(assetId)
  if (hit !== undefined) return hit
  try {
    const reply = await chrome.runtime.sendMessage<unknown, CropLoadResult>({
      kind: 'crop-load',
      asset_id: assetId,
      tab_id: tabId,
    })
    if (typeof reply?.data_base64 !== 'string' || reply.data_base64 === '') return null
    const url = `data:${reply.media_type ?? 'image/webp'};base64,${reply.data_base64}`
    CACHE.set(assetId, url)
    return url
  } catch {
    return null
  }
}

/** Fill every thumbnail the list just drew. */
export async function paintShots(root: HTMLElement, onMissing: (n: number) => void): Promise<void> {
  const buttons = Array.from(root.querySelectorAll('button.shot'))
  // Resolved ONCE for the whole paint: the crops all belong to the tab the list came from,
  // and re-querying per row would let focus move underneath a half-painted list.
  let missing = 0
  // CACHED FIRST, SYNCHRONOUSLY. The list is replaced wholesale on every draft change, and
  // an await before the first paint means the new buttons sit empty for a turn — long enough
  // to be what the designer sees, and if another redraw lands in that gap the fill targets
  // nodes already detached from the document. Anything already in the cache goes in now.
  const pending: Element[] = []
  for (const button of buttons) {
    const assetId = button.getAttribute('data-shot') ?? ''
    const img = button.querySelector('img')
    if (assetId === '' || img === null) continue
    const cached = CACHE.get(assetId)
    if (cached !== undefined) (img as HTMLImageElement).src = cached
    else pending.push(button)
  }
  reopen(root)
  if (pending.length === 0) return

  const tabId = await panelTabId()
  for (const button of pending) {
    const assetId = button.getAttribute('data-shot') ?? ''
    const img = button.querySelector('img')
    if (assetId === '' || img === null) continue
    const url = await dataUrlFor(assetId, tabId)
    // The list may have been redrawn while this was in flight; writing to a detached node
    // is silent and leaves the visible button empty for ever.
    if (!button.isConnected) continue
    if (url === null) {
      // Not a spinner and not a broken image: the picture is genuinely not there.
      button.classList.add('lost')
      // Says what is actually missing: the PREVIEW, not the screenshot. The bytes that
      // reach the build are the content script's, not this shelf copy — and nothing is
      // "asked about" any more (`answer_questions` is deliberately not in CAPABILITIES).
      button.setAttribute('title', 'No preview kept for this mark — its screenshot still goes with the build')
      missing++
      continue
    }
    ;(img as HTMLImageElement).src = url
  }
  reopen(root)
  if (missing > 0) onMissing(missing)
}

/** Put every expanded row back after a redraw, dropping any whose mark has gone. */
function reopen(root: HTMLElement): void {
  for (const entryId of [...open]) {
    const panel = root.querySelector(`.shotPanel[data-panel="${CSS.escape(entryId)}"]`)
    if (panel === null) {
      // The mark was deleted. Forget it rather than keeping a selection pointing at nothing.
      open.delete(entryId)
      continue
    }
    fillPanelImage(panel)
    panel.removeAttribute('hidden')
    root
      .querySelector(`button.disc[data-disc="${CSS.escape(entryId)}"]`)
      ?.setAttribute('aria-expanded', 'true')
  }
}

/** A panel's picture, if it has one and the bytes are already in hand. */
function fillPanelImage(panel: Element): void {
  const img = panel.querySelector('img[data-shot-img]')
  if (img === null) return
  const url = CACHE.get(img.getAttribute('data-shot-img') ?? '')
  if (url !== undefined) (img as HTMLImageElement).src = url
}

/**
 * Show or hide one mark's screenshot, in place.
 *
 * AN ACCORDION RATHER THAN A MODAL. The question a designer is answering is "is that the
 * thing I meant", and they answer it by comparing the picture against the row's own words —
 * the size, the note, the route. A modal covers exactly those words. It also has to be
 * dismissed before anything else can be done, which for a panel that is 318px wide and
 * permanently docked is a lot of ceremony for a glance.
 *
 * Only one is open at a time. Two expanded crops in a 318px column means neither is legible
 * and the list stops being a list.
 */
/**
 * Show or hide one mark's details, in place.
 *
 * KEYED BY THE MARK, not by its picture. A row can expand to a list of declarations, a
 * screenshot, or both — a mark that changes padding and margin has two lines and no picture,
 * and it needs the same drawer as one that has a crop and nothing else.
 *
 * AN ACCORDION RATHER THAN A MODAL. The question is "is that what I meant", and it is
 * answered by comparing the detail against the row's own words. A modal covers exactly those
 * words, and has to be dismissed before anything else can happen — a lot of ceremony for a
 * glance in a 318px column.
 *
 * One open at a time: two expanded rows in that width means neither is legible.
 */
/**
 * Show or hide one mark's details, in place.
 *
 * KEYED BY THE MARK, not by its picture. A row expands to a list of declarations, a
 * screenshot, or both — a mark that changed padding and margin has two lines and no picture,
 * and needs the same drawer as one with a crop and nothing else.
 *
 * SEVERAL AT ONCE. It closed the others at first, on the reasoning that two expanded crops
 * in a 318px column means neither is legible. That was the wrong trade: comparing two marks
 * is a thing designers actually do, and closing one to open another makes it impossible.
 * Anyone who wants a shorter list can collapse what they are done with.
 */
export function toggleShot(root: HTMLElement, entryId: string): void {
  const panel = root.querySelector(`.shotPanel[data-panel="${CSS.escape(entryId)}"]`)
  if (panel === null) return
  const chevron = root.querySelector(`button.disc[data-disc="${CSS.escape(entryId)}"]`)
  if (open.has(entryId)) {
    open.delete(entryId)
    panel.setAttribute('hidden', '')
    chevron?.setAttribute('aria-expanded', 'false')
    return
  }
  open.add(entryId)
  fillPanelImage(panel)
  panel.removeAttribute('hidden')
  chevron?.setAttribute('aria-expanded', 'true')
}
