import { NO_RECEIVER } from './buildAction'

/**
 * MV3 injects a manifest content script only into pages loaded AFTER the extension was
 * installed or reloaded. Every tab already open is therefore inert, which during development
 * is EVERY tab, every time you press reload — and the symptom is indistinguishable from the
 * feature being broken. Telling the designer to reload the page is not a fix, it is a rule
 * they have to remember, and they will hit it on their first attempt.
 *
 * `activeTab` grants host access to the tab the toolbar click was for, so the panel can put
 * the script there itself. That is what `scripting` is for and the only thing it is used for.
 */
export const CONTENT_BUNDLE = 'content/contentScript.js'

/** Inject the content script if the tab has none. Returns '' when the tab is ready. */
export async function ensureContentScript(tabId: number): Promise<string> {
  try {
    // Cheap liveness probe: a tab that answers already has the script, and injecting twice
    // would register a second listener and double every reply.
    await chrome.tabs.sendMessage(tabId, { kind: 'ping' })
    return ''
  } catch {
    // No receiver — inject and re-probe. A failure here is genuinely unfixable from the
    // panel (a chrome:// page, the Web Store, a PDF), so it ends in the actionable line.
    try {
      await chrome.scripting.executeScript({ target: { tabId }, files: [CONTENT_BUNDLE] })
      await chrome.tabs.sendMessage(tabId, { kind: 'ping' })
      return ''
    } catch {
      return NO_RECEIVER
    }
  }
}
