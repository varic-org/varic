// When this computer's page asks a person working alone to bring their team: a full page at first
// launch, then popups further and further apart, and a banner between them. Import-free and pure.

/** What this computer remembers (the shell's config.json, `teamNudge`). Times are epoch ms. */
export interface NudgeState {
  /** The first-launch page was answered. */
  first?: number
  /** Popups closed so far, and when the last one was. */
  shown?: number
  closed?: number
  /** "Later" on the banner. */
  later?: number
  never?: boolean
  /** In a Cloud workspace once, on any server: never asked again. */
  joined?: boolean
}

const HOUR = 3_600_000
/** The wait before each popup, from the last one's close (the first's: from the first launch). */
export const POPUP_HOURS = [24, 48, 5 * 24, 7 * 24, 10 * 24]
/** The banner first comes this long after the first-launch page was answered. */
export const BANNER_AFTER_HOURS = 3 / 60
export const BANNER_LATER_HOURS = 7 * 24

const over = (s: NudgeState) => !!s.never || !!s.joined

export const welcomeDue = (s: NudgeState): boolean => !s.first && !over(s)

const started = (s: NudgeState): s is NudgeState & { first: number } => !!s.first && !over(s)

/** The popup due now, or null. */
export function popupDue(s: NudgeState, now: number): number | null {
  const n = s.shown ?? 0
  if (!started(s) || n >= POPUP_HOURS.length) return null
  return now >= (s.closed ?? s.first) + POPUP_HOURS[n] * HOUR ? n : null
}

/** When the banner is next to show, or null when it never is. */
export const bannerAt = (s: NudgeState): number | null =>
  !started(s) ? null : s.later ? s.later + BANNER_LATER_HOURS * HOUR : s.first + BANNER_AFTER_HOURS * HOUR

export function bannerDue(s: NudgeState, now: number): boolean {
  const at = bannerAt(s)
  return at !== null && now >= at
}
