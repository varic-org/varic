import type { ShotFormat, ViewportShot } from '../types/messages'

/**
 * The privileged half of the pixel path. `chrome.tabs.captureVisibleTab` exists only here —
 * it is not on the content script's API surface at any permission level, which is why the
 * shot is a message rather than a function call.
 *
 * THE PERMISSION IS `activeTab`, NOT `tabs`. `activeTab` is granted by the user's own gesture
 * on the toolbar action, applies to that one tab, and expires; `tabs` is standing read access
 * to every tab in the browser, forever. Our flow always begins with the designer clicking the
 * action, so `activeTab` is exactly the grant the interaction already earns. It is also why a
 * failure here is ORDINARY rather than exceptional: the grant lapses on navigation, and the
 * honest answer to that is a stated reason, not a thrown error.
 */
export async function captureViewport(format: ShotFormat = 'png'): Promise<ViewportShot> {
  try {
    const dataUrl = await chrome.tabs.captureVisibleTab({ format })
    if (typeof dataUrl !== 'string' || dataUrl.length === 0) {
      return { ok: false, error: 'the browser returned an empty screenshot' }
    }
    return { ok: true, data_url: dataUrl, taken_at: Date.now() }
  } catch (err) {
    // The common cases, in order of frequency: activeTab has lapsed because the tab navigated
    // since the last toolbar click; the tab is a chrome:// or Web Store page no extension may
    // read; the window is minimised. All three are facts to show a human.
    return { ok: false, error: String(err) }
  }
}
