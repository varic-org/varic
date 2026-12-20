// The one copy of what is shown now: the header remounts on every page, so nothing lives in it.
// Nothing shows without the shell's `saveTeamNudge`: a page that cannot remember would ask forever
// (this page's address changes every launch, so its own storage does not last).
import { useEffect, useState } from 'react'
import type { TeamList } from '../WorkspaceSwitcher/teamGroup'
import { bannerAt, bannerDue, popupDue, welcomeDue } from './schedule'
import type { NudgeState } from './schedule'

/** How long the first-launch page waits for the server to say whether there is a team already. */
const TEAM_WAIT_MS = 1500
/** A shorter absence is a file picker or a glance elsewhere, not a return. */
const AWAY_MS = 60_000

let state: NudgeState | null | undefined  // undefined: not read yet; null: cannot be kept here
let team: TeamList | undefined
let waited = false
/** Signed in to a server before: remembered here, so known while that server does not answer. */
let hadTeam = false
let popup: number | null = null
let begun = false
let leftAt = 0
const answering = new Set<object>()
const watchers = new Set<() => void>()
const changed = () => watchers.forEach(w => w())
let alarm: number | undefined
/** Draws again when the banner comes due, with the app left open. */
function setAlarm() {
  window.clearTimeout(alarm)
  const at = state ? bannerAt(state) : null
  if (at !== null && at > Date.now()) alarm = window.setTimeout(changed, at - Date.now())
}

/** Alone: in no workspace of a server, or never signed in to one. */
const alone = () => !!team && !team.invited && (team.state === 'in' ? !team.unread && team.workspaces.length === 0 : !team.ever)

function save(next: NudgeState) {
  state = { ...state, ...next }
  window.varic?.saveTeamNudge?.(state)?.catch(() => {})
  setAlarm()
  changed()
}

const inTheWay = () => {
  const el = document.activeElement as HTMLInputElement | null
  const typing = !!el && (el.value || (el.isContentEditable && el.textContent))
  return answering.size > 0 || !!typing || !!document.querySelector('[role="dialog"][data-state="open"]')
}

/** Only as the app opens or the person comes back to it. */
function offer() {
  if (!state || !alone() || popup !== null || !window.location.pathname.startsWith('/devtools') || inTheWay()) return
  popup = popupDue(state, Date.now())
  changed()
}

function begin() {
  if (begun) return
  begun = true
  const bridge = window.varic
  if (!bridge?.saveTeamNudge || !bridge.teamWorkspaces) { state = null; return }
  const readTeam = (then?: () => void) => {
    bridge.teamWorkspaces?.().then(t => {
      team = t
      if (!alone()) popup = null
      if (!state?.joined && (t.invited || t.workspaces.some(w => !w.invited))) save({ joined: true })
      else changed()
      then?.()
    }).catch(() => {})
  }
  bridge.getConfig().then(c => { state = c?.teamNudge ?? {}; hadTeam = !!c?.hadTeam }, () => { state = null }).then(() => {
    setAlarm()
    changed()
    if (state) readTeam(offer)
  })
  bridge.onCloudChanged?.(() => readTeam())
  setTimeout(() => { waited = true; changed() }, TEAM_WAIT_MS)
  window.addEventListener('blur', () => { leftAt = Date.now() })
  window.addEventListener('focus', () => {
    const away = leftAt && Date.now() - leftAt >= AWAY_MS
    leftAt = 0
    if (away) offer()
    changed()
  })
}

export interface Nudges {
  /** undefined: not known yet, so neither it nor the app is drawn. */
  welcome: boolean | undefined
  banner: boolean
  popup: number | null
  /** Known to have no team: the empty chat offers one, whatever was said to the rest. */
  alone: boolean
}

function now(): Nudges {
  if (state === undefined) return { welcome: undefined, banner: false, popup: null, alone: false }
  if (!state) return { welcome: false, banner: false, popup: null, alone: false }
  const first = welcomeDue(state)
  return {
    welcome: !first ? false : team ? alone() : waited ? !hadTeam : undefined,
    banner: popup === null && alone() && bannerDue(state, Date.now()),
    popup,
    alone: alone() && !state.joined,
  }
}

export function useNudges(): Nudges {
  const [, draw] = useState(0)
  useEffect(() => {
    const again = () => draw(n => n + 1)
    watchers.add(again)
    begin()
    again()
    return () => { watchers.delete(again) }
  }, [])
  return now()
}

export const welcomeAnswered = () => save({ first: Date.now() })
export const bannerLater = () => save({ later: Date.now() })
export const neverAgain = () => { popup = null; save({ never: true }) }
export const popupClosed = () => {
  popup = null
  save({ shown: (state?.shown ?? 0) + 1, closed: Date.now() })
}

/** A chat turn began or ended (`turn`: its buffer): no popup over one. */
export const answerStarted = (turn: object) => { answering.add(turn) }
export const answerEnded = (turn: object) => { answering.delete(turn) }
