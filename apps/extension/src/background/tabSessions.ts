/**
 * One session per tab, owned by the worker.
 *
 * WHY THE WORKER OWNS IT. The draft used to be a `let` in the content script, which made it
 * per-tab by accident and destroyed it on every navigation. Moving it here fixes both, and a
 * third thing that matters more: the tab id comes from `sender.tab.id`, which Chrome fills
 * in. A page cannot claim to be a tab it is not, so per-tab isolation is a property of the
 * browser rather than of anyone trusting the content script.
 *
 * WHY chrome.storage.session AND NOT A Map. An MV3 service worker is killed whenever Chrome
 * feels like it. A module-level Map would lose every open session at a moment nobody can
 * predict or reproduce. `session` survives the worker, dies with the browser, and never
 * touches disk — which is also the answer for a designer's crops of a logged-in admin
 * screen, and the reason `local` was not chosen.
 *
 * ACCESS LEVEL. `serviceWorker.ts` pins this area to TRUSTED_CONTEXTS at startup, so the
 * content script cannot read it directly even if someone imported this module into the wrong
 * bundle — and `bundleGuard.js` fails the build if anyone tries.
 */
import { sessionsKey } from '../tabSessionStore'
import { forgetCrops } from './cropShelf'

const DRAFT_PREFIX = 'varic_draft_'
const OPEN_TABS_KEY = 'varic_open_tabs'

function draftKey(tabId: number): string {
  return `${DRAFT_PREFIX}${tabId}`
}

export async function saveDraft(tabId: number, stored: unknown): Promise<void> {
  await chrome.storage.session.set({ [draftKey(tabId)]: stored })
}

export async function loadDraft(tabId: number): Promise<unknown> {
  const got = await chrome.storage.session.get(draftKey(tabId))
  return got[draftKey(tabId)] ?? null
}

export async function clearDraft(tabId: number): Promise<void> {
  await chrome.storage.session.remove(draftKey(tabId))
}

/**
 * The branch the designer picked, BEFORE there is a draft to hang it on.
 *
 * IT NEEDS ITS OWN KEY, and that is the whole point. The choice used to live only on the
 * draft's site pointer, and `persist()` returns early when no draft is open — so picking a
 * branch and then walking to the page you meant to mark up lost the choice at the
 * navigation, silently, back to the project default. That ordering is the natural one for a
 * designer who wants their marks to land on a release branch, and it is the case R209 says
 * must survive ("moving around inside the same origin keeps it").
 *
 * SAME LIFETIME AS THE DRAFT, which is why it is dropped by `forgetTab` alongside it: a
 * cross-origin navigation discards the choice, exactly as R209 requires. It is spent when a
 * build is accepted — the content script writes '' at that moment — because the design is
 * per-build rather than remembered-per-domain.
 *
 * `null` means NOBODY HAS ANSWERED THE QUESTION ON THIS TAB (or the answer belonged to an
 * origin this tab has left), and is not the same as '',
 * which means a choice was made and then spent. The content script needs to tell them apart
 * to know whether an older draft's own site pointer is still worth reading.
 */
const BRANCH_PREFIX = 'varic_branch_'

function branchKey(tabId: number): string {
  return `${BRANCH_PREFIX}${tabId}`
}

export async function saveBranch(tabId: number, branch: string, origin: string): Promise<void> {
  await chrome.storage.session.set({ [branchKey(tabId)]: { branch, origin } })
}

/**
 * THE CHOICE CARRIES ITS OWN ORIGIN, and that is the whole reason this stores a pair.
 *
 * It first stored a bare string, and the origin check was left to `draft-load`, which derives
 * the origin it compares from the STORED DRAFT. With no draft there is no origin to compare,
 * so the guard was simply false and the branch was handed straight to the next site: pick
 * `release/2.1` on shop.example before making any mark (the ordinary pre-mark state — nothing
 * but this key is written), navigate that tab to docs.other.example, mark up, Build, and the
 * packet went out `branch_source: 'user_selected'` on a branch belonging to another project.
 * `branch_for` ranks that above the new project's default, and the panel's cross-origin
 * refusal cannot fire because the draft is new and its `marks_origin` IS the new origin.
 *
 * R209: "A branch chosen for one site can never ride a build made on another. Leaving the
 * origin discards the choice." Self-describing is the only shape that keeps that true without
 * depending on a draft that may not exist.
 *
 * IT CLEARS RATHER THAN IGNORING. R209 says the choice is DISCARDED on leaving the origin, so
 * a lingering value that revives on navigating back would be a different rule than the one
 * written down. Returning `null` after the drop keeps the tri-state honest: no answer here.
 */
export async function loadBranch(tabId: number, origin: string): Promise<string | null> {
  const got = await chrome.storage.session.get(branchKey(tabId))
  const value = got[branchKey(tabId)] as { branch?: unknown; origin?: unknown } | undefined
  if (typeof value?.branch !== 'string' || typeof value.origin !== 'string') return null
  if (value.origin !== origin) {
    await clearBranch(tabId)
    return null
  }
  return value.branch
}

export async function clearBranch(tabId: number): Promise<void> {
  await chrome.storage.session.remove(branchKey(tabId))
}

/**
 * Tabs the designer has actually opened the panel on.
 *
 * The side panel is enabled PER TAB rather than globally, so this is what remembers which
 * ones asked for it. Kept as a plain array in one key instead of a key per tab: the set is
 * read on every action click and every tab close, and one read beats a `getAll` and a scan.
 */
export async function openTabs(): Promise<number[]> {
  const got = await chrome.storage.session.get(OPEN_TABS_KEY)
  const value = got[OPEN_TABS_KEY]
  return Array.isArray(value) ? value.filter((id): id is number => typeof id === 'number') : []
}

export async function markOpen(tabId: number): Promise<void> {
  const tabs = await openTabs()
  if (!tabs.includes(tabId)) {
    await chrome.storage.session.set({ [OPEN_TABS_KEY]: [...tabs, tabId] })
  }
}

export async function isOpen(tabId: number): Promise<boolean> {
  return (await openTabs()).includes(tabId)
}

/**
 * Everything belonging to one tab, dropped together.
 *
 * Called on tab close and on a cross-origin navigation. It takes the tab id and nothing
 * else on purpose — a teardown that took a predicate would eventually be handed one that
 * matched more than the caller meant, and this is the operation that destroys a designer's
 * unsent work.
 */
export async function forgetTab(tabId: number): Promise<void> {
  const tabs = await openTabs()
  await chrome.storage.session.set({ [OPEN_TABS_KEY]: tabs.filter((id) => id !== tabId) })
  await clearDraft(tabId)
  // The branch goes with the marks it was chosen for. Leaving it behind would arm the next
  // origin's first build with a branch picked for a site the designer has left.
  await clearBranch(tabId)
  await chrome.storage.session.remove(sessionsKey(tabId))
  await forgetCrops(tabId)
}
