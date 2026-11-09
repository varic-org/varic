import { buildOnActiveTab } from './buildAction'
import { listDraft } from './tabAction'
import { stillUnconnected } from './siteNotice'
import type { BuildOutcome } from './buildAction'
import type { DraftView } from './tabAction'
import type { PanelView } from './panelView'
import type { SiteState } from './siteNotice'

/**
 * The Build press, end to end — split out of panel.ts, which is the wiring file and sits
 * against the 500-line ceiling. Nothing here changed in the split: this is the same flow,
 * behind a deps object because the press touches almost everything the panel owns (the auth
 * gate, the site lookup, the sessions, the DevTools recording) and each of those has its own
 * home. The interfaces below are the narrow structural slice each collaborator actually
 * lends to this press — panel.ts passes its real objects.
 */
export interface BuildPressDeps {
  view: PanelView
  auth: { signedIn(): boolean; toggle(): Promise<void> }
  site: {
    state(): SiteState
    recheck(): Promise<SiteState>
    act(action: string): Promise<string>
    markUnconnected(): void
  }
  sessions: { sent(buildId: string): Promise<void> }
  devMode: { sent(): Promise<string> }
  paintDraft(draft: DraftView): Promise<void>
  refreshList(): Promise<void>
  /** Injectable for the same reason tabAction mocks are: the wire has its own tests. */
  build?(): Promise<BuildOutcome>
}

export function wireBuildPress(button: HTMLButtonElement, deps: BuildPressDeps): void {
  const { view, auth, site, sessions, devMode } = deps
  const build = deps.build ?? buildOnActiveTab
  button.addEventListener('click', () => {
    void (async () => {
      // Build with an empty list used to send nothing and say nothing — the exact moment a
      // designer most needs to be told. The button is disabled at zero, so this is the
      // belt-and-braces case (a stale count, a tab switched underneath).
      const current = await listDraft()
      if (current.rows.length === 0) {
        view.status('Nothing marked yet — pick something on the page, then press Add change.', 'bad')
        void deps.paintDraft(current)
        return
      }
      // SIGN IN FIRST, and then stop. The build is left primed rather than fired: a pull
      // request opening by itself minutes after somebody walked away from a login screen is
      // not what they asked for when they pressed this.
      if (!auth.signedIn()) {
        await auth.toggle()
        if (!auth.signedIn()) return
        view.status('Signed in — press Build to send your changes.')
        await deps.refreshList()
        return
      }
      // AN UNCONNECTED SITE RE-CHECKS BEFORE IT REFUSES, and that is why its Build button is
      // live at all. The press that sent the designer to Settings is often the press before
      // this one, and making them find a different button after they have claimed the origin
      // is the tax the whole "never a dead button" rule exists to remove.
      if (site.state().kind === 'unconnected') {
        const now = await site.recheck()
        if (now.kind === 'unconnected') {
          await site.act('connect')
          view.status(stillUnconnected(now.host), 'bad')
          return
        }
      }
      // THE SPINNER IS THE FIX FOR THE THING THAT STARTED THIS. Pressing Build used to change
      // nothing on screen until the reply came back, so a second press was possible and looked
      // identical to the first — "I click the build and I click the build, but I don't see
      // anything happening".
      view.build(current.rows.length, false, 'sending')
      view.footer({ kind: 'clear', enabled: false })
      view.status('Building…')
      try {
        const outcome = await build()
        // A 404 FROM THE BUILD IS THE SITE ANSWERING, and it outranks whatever the lookup
        // thought: `checking` and `unknown` both let the press through on purpose, so this is
        // the only place a slow or failed lookup can still be corrected. Without it the
        // server's raw refusal was the whole feedback and the connect card never appeared.
        if (outcome.error === 'http_404') site.markUnconnected()
        // A BUILD ID IS THE ONLY THING THAT SEALS THE SESSION. A refusal leaves the draft alive
        // and the button pressable — the marks are still the designer's, and pressing Build
        // again under the same idempotency key is exactly what a retry should do.
        // AND IT ENDS THE DEVTOOLS RECORDING. The page still carries the tweaks and so does the
        // PR, so capturing again would re-report `16 -> 24` on top of one that already has it.
        if (outcome.buildId !== '') await sessions.sent(outcome.buildId)
        view.status(outcome.line + (outcome.buildId === '' ? '' : await devMode.sent()))
      } finally {
        // In `finally`: a disabled Build button with a stuck "Building…" is a dead end, and a
        // docked panel cannot be closed and reopened to escape one the way a popup could.
        await deps.refreshList()
      }
    })()
  })
}
