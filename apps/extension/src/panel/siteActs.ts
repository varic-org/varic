/**
 * Every control that acts on the SITE, behind one delegated handler.
 *
 * SPLIT OUT OF panel.ts at the domain seam, the same move `buildPress.ts` made and for the
 * same reason: panel.ts is the wiring file and sits against the 500-line ceiling
 * (`infra/scripts/check_file_size.py`), and this handler was the next thing on the
 * open-debt list to move out of it. Nothing
 * about the behaviour changed in the split; the deps below are the narrow slice of panel.ts
 * this handler already touched.
 *
 * WHY ONE HANDLER FOR FOUR HOSTS. Every control here is created by a repaint — the branch
 * picker was once bound by id and died the day its card began being rewritten — so binding
 * happens on the containers, which outlive every repaint. And one handler is what stops the
 * two Connect affordances (the header line and the Build button) becoming two behaviours,
 * which is the guarantee `siteNotice.CONNECT` exists to make.
 *
 * THE CHAIN IS ORDERED, AND THE ORDER IS THE CONTRACT. Each picker returns `null` for an act
 * that is not its own, so the first module that recognises the string answers it. The project
 * picker sits between the branch picker and the site lookup because it CLAIMS `'connect'`,
 * which the site lookup used to answer by opening a browser tab — that behaviour now belongs
 * to `project:new` and nothing else.
 */
export interface SiteActsDeps {
  /** Returns the line to show, or `null` when the act belongs to somebody else. */
  branchPick: { act(kind: string): Promise<string | null> }
  projectPick: { act(kind: string): Promise<string | null> }
  /** The last in the chain, so it returns a line and never `null`. */
  site: { act(kind: string): Promise<string> }
  view: { status(line: string, tone?: 'bad'): void; el(id: string): HTMLElement }
  /** Clearing the marks is the panel's own path, shared with the footer's control. */
  clearMarks(): Promise<void>
}

/** The slots a `data-site-act` control can be painted into. */
export const SITE_ACT_HOSTS = ['dest', 'project', 'sheet', 'psheet'] as const

export function wireSiteActs(deps: SiteActsDeps): void {
  const onSiteAct = (event: Event): void => {
    const button = (event.target as Element).closest('button[data-site-act]')
    if (button === null) return
    const act = button.getAttribute('data-site-act') ?? ''
    void (async () => {
      // The marks are the panel's, not the site lookup's — clearing them is the same path the
      // footer's own control takes, so it stays with the panel rather than being duplicated
      // over there.
      if (act === 'clear') {
        await deps.clearMarks()
        return
      }
      const line =
        (await deps.branchPick.act(act)) ??
        (await deps.projectPick.act(act)) ??
        (await deps.site.act(act))
      if (line !== '') deps.view.status(line)
    })()
  }
  for (const id of SITE_ACT_HOSTS) deps.view.el(id).addEventListener('click', onSiteAct)
}
