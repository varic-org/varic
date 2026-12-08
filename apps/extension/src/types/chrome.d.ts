// Minimal hand-written ambient declarations for the slice of the MV3 API this extension
// uses.
//
// WHY NOT @types/chrome: the root `npm run typecheck` runs `tsc -p apps/extension` with the
// ROOT node_modules only — CI never runs `npm ci --prefix apps/extension`. A dependency on
// a @types package there would make the root typecheck fail on a clean checkout, which is
// the "silently unchecked" trap this wiring exists to close. Widen this file when a new API
// is used; do not reach for the DefinitelyTyped package.

interface ChromeStorageArea {
  get(keys: string | string[] | null): Promise<Record<string, unknown>>
  set(items: Record<string, unknown>): Promise<void>
  remove(keys: string | string[]): Promise<void>
}

// `session` alone carries setAccessLevel — the local/sync areas are page-readable by
// nothing and have no such switch.
interface ChromeSessionStorageArea extends ChromeStorageArea {
  setAccessLevel(options: {
    // The real chrome.storage.AccessLevel enum. Spelled wrong once as
    // 'TRUSTED_CONTEXTS_ONLY', which typechecked clean against these hand-written types and
    // was rejected by Chrome at runtime every worker start — the hazard of hand-writing an
    // API surface: only the values named here are ever checked against anything.
    accessLevel: 'TRUSTED_CONTEXTS' | 'TRUSTED_AND_UNTRUSTED_CONTEXTS'
  }): Promise<void>
}

/** A long-lived connection. The only reliable "the panel closed" signal there is. */
interface ChromePort {
  name: string
  disconnect(): void
  onDisconnect: ChromeEvent<(port: ChromePort) => void>
}

interface ChromePermissions {
  contains(perms: { permissions?: string[]; origins?: string[] }): Promise<boolean>
}

interface ChromeMessageSender {
  id?: string
  origin?: string
  url?: string
  tab?: { id?: number; url?: string }
}

interface ChromeEvent<L extends (...args: never[]) => unknown> {
  addListener(listener: L): void
  removeListener(listener: L): void
}

declare const chrome: {
  runtime: {
    id: string
    getURL(path: string): string
    /** The installed manifest. `update_url` is present when Chrome installed it from the
     *  Web Store (which then keeps it updated), absent for Load unpacked. */
    getManifest(): { version: string; update_url?: string }
    sendMessage<T = unknown, R = unknown>(message: T): Promise<R>
    onMessage: ChromeEvent<
      (
        message: unknown,
        sender: ChromeMessageSender,
        sendResponse: (response: unknown) => void,
      ) => boolean | undefined
    >
    onInstalled: ChromeEvent<(details: { reason: string }) => void>
    connect(info: { name: string }): ChromePort
    onConnect: ChromeEvent<(port: ChromePort) => void>
    lastError?: { message: string }
  }
  storage: {
    local: ChromeStorageArea
    session: ChromeSessionStorageArea
    /** Read-only: what an organisation set through Chrome policy (`managed_schema.json`).
     *  `get` REJECTS on a browser or profile with no managed storage — callers catch. */
    managed: Pick<ChromeStorageArea, 'get'>
  }
  permissions: ChromePermissions
  /**
   * Chrome 114+. The panel is DISABLED globally at worker start and enabled per tab on the
   * toolbar click, so a session belongs to the tab it was opened on.
   *
   * `setOptions` without a `tabId` sets the global default; with one it overrides that tab
   * only. That asymmetry is the whole mechanism — and it is exactly the kind of thing these
   * hand-written types cannot check, so it is written down here instead.
   */
  sidePanel: {
    setPanelBehavior(behavior: { openPanelOnActionClick: boolean }): Promise<void>
    setOptions(options: { tabId?: number; path?: string; enabled: boolean }): Promise<void>
    /** Must be called in the same turn as a user gesture, or Chrome rejects it. */
    open(options: { tabId?: number; windowId?: number }): Promise<void>
  }
  action: {
    onClicked: ChromeEvent<(tab: { id?: number; url?: string }) => void>
  }
  scripting: {
    /** Inject a bundle into a tab. Needs the `scripting` permission plus host access —
     *  `activeTab` grants the latter for the tab the toolbar click was for. Used in exactly
     *  one place: putting the content script into a tab that predates the extension. */
    executeScript(injection: { target: { tabId: number }; files: string[] }): Promise<unknown[]>
  }
  tabs: {
    query(info: { active?: boolean; currentWindow?: boolean }): Promise<
      Array<{ id?: number; url?: string; title?: string }>
    >
    sendMessage<T = unknown, R = unknown>(tabId: number, message: T): Promise<R>
    /** Opens the login tab for the session→token exchange. */
    create(props: { url: string; active?: boolean }): Promise<{ id?: number }>
    /**
     * Navigate a tab. With no `tabId` it is the active tab of the current window.
     *
     * NEEDS NO PERMISSION — sending a tab somewhere is not reading where it has been, which
     * is what `tabs` would buy and what this extension refuses to ask for. Used by the one
     * control that takes a designer back to the site their marks came from.
     */
    update(props: { url: string }): Promise<{ id?: number } | undefined>
    // Rejects (rather than resolving null) when activeTab has not been granted for this tab,
    // when the tab is a chrome:// page, or when the frame is not renderable. Every caller
    // treats a rejection as "no bitmap, here is the reason", never as an empty image.
    captureVisibleTab(options: { format: 'png' | 'jpeg'; quality?: number }): Promise<string>
    onRemoved: ChromeEvent<(tabId: number, info: { windowId: number; isWindowClosing: boolean }) => void>
    /** `change.url` is present ONLY when the URL actually changed, which is what makes it
     *  usable as the "did we leave the site" signal without diffing every status tick. */
    onUpdated: ChromeEvent<
      (tabId: number, change: { url?: string; status?: string }, tab: { id?: number }) => void
    >
    /**
     * The designer switched tabs. Carries a tab id and NOTHING ELSE — no url, no title — so
     * it needs no permission, which is exactly why the panel uses it: it says "you are
     * looking at something else now", and the page it lands on answers with its own origin.
     */
    onActivated: ChromeEvent<(info: { tabId: number; windowId: number }) => void>
  }
}
