// What the setup checklist draws, decided without a DOM. The server writes every sentence on
// a step (`devtools/readiness.py`); this leaf decides the rest: the ring, whether the rail
// item shows at all, which step is open, and which control sits beside it.
//
// React-free with type-only imports, so the node runner executes the real thing.

import type { BoxRow, Readiness, ReadinessStep, StepAction } from '../../../services/devtoolsService/boxesApi'
import type { Workspace } from '../../../services/devtoolsService/projectTypes'
import type { Tab } from '../tabs'

/** The query flag "Setup repo" sets on a cloud project. The page reads it once and removes it. */
export const CHECKLIST_PARAM = 'checklist'

export type BoxStatus = 'none' | 'connecting' | 'online' | 'offline'

/** 'none' covers a box nobody has connected yet: it exists, but it has never been a box.
 *  'connecting' is one that has just enrolled and has no channel yet — not news, not offline. */
export function boxStatus(r: Readiness | null): BoxStatus {
  if (!r?.box || r.box.last_seen_at === null) return 'none'
  if (r.box.online) return 'online'
  return r.box.connecting ? 'connecting' : 'offline'
}

export interface RingView {
  done: number
  total: number
  offline: boolean
  failed: boolean
  /** 0–1: how much of the ring is drawn. Offline draws all of it, in amber. */
  progress: number
  center: 'count' | 'check' | 'warning'
  label: string
  /** The accessible name and the tooltip — one sentence for both. */
  name: string
}

export function ringView(r: Readiness): RingView {
  const offline = boxStatus(r) === 'offline'
  const failed = r.steps.some(s => s.state === 'failed')
  const done = r.done_count
  const allDone = done === r.total
  return {
    done,
    total: r.total,
    offline,
    failed,
    progress: offline ? 1 : done / r.total,
    center: offline ? 'warning' : allDone ? 'check' : 'count',
    label: offline ? 'Worker offline' : allDone ? 'All set' : 'Get started',
    name: offline
      ? 'Worker offline: answers can’t see the code. Open the setup checklist.'
      : `Setup checklist: ${done} of ${r.total} done${failed ? '. One step needs attention.' : ''}`,
  }
}

/** A dismissed checklist stays gone — unless the box drops, which is news worth the rail. */
/** A project on this computer has no checklist: what agents need is set up on the Agents page. */
export function railItemVisible(r: Readiness | null, dismissed: boolean): boolean {
  return r !== null && !isLocal(r) && (!dismissed || boxStatus(r) === 'offline')
}

/** Opens by itself ONCE per project — the first visit that still needs something — and never
 *  over Your box, the page that already says what the box is doing. */
export function opensOnArrival(
  r: Readiness | null,
  { dismissed, opened, tab }: { dismissed: boolean; opened: boolean; tab: Tab | null },
): boolean {
  return r !== null && !opened && tab !== 'runner' && railItemVisible(r, dismissed) && !r.complete
}

/** "Setup repo" opens the checklist until setup is done; after that, How to run. */
export function setupRepoOpensChecklist(r: Readiness | null): boolean {
  return r !== null && r.steps.find(s => s.key === 'setup')?.state !== 'done'
}

/** An offline box is not a done step, whatever the ring counts: "Needs attention · 4 of 4 done"
 *  said two things at once (real-box e2e #4). */
export function panelSubtitle(r: Readiness): string {
  if (boxStatus(r) === 'offline') return `Worker offline · ${r.done_count - 1} of ${r.total} done`
  return `${r.done_count} of ${r.total} done`
}

export interface StepView extends ReadinessStep {
  current: boolean
  showBody: boolean
}

/** Something that has gone wrong stays open, whatever else is going on. */
function sticky(s: ReadinessStep): boolean {
  return s.state === 'offline' || s.state === 'failed'
}

function hasBody(s: ReadinessStep): boolean {
  return Boolean(s.reason || s.action)
}

/** The CURRENT step is the first one waiting on a press; only it, and anything sticky, opens.
 *  A step with words and no press (a rulebook that is turned off) is current only when no
 *  step offers one: it used to open in front of setup's own Start, which then had no button. */
export function stepViews(r: Readiness): StepView[] {
  const waiting = (s: ReadinessStep) => hasBody(s) && !sticky(s) && s.state !== 'done'
  const press = r.steps.findIndex(s => waiting(s) && Boolean(s.action))
  const cur = press >= 0 ? press : r.steps.findIndex(waiting)
  return r.steps.map((s, i) => ({
    ...s,
    current: i === cur,
    showBody: hasBody(s) && (i === cur || sticky(s)),
  }))
}

export const ACTION_LABEL: Record<StepAction, string> = {
  start_setup: 'Start setup',
  queue_setup: 'Open setup',
  retry_rulebook: 'Try again',
  scan_rulebook: 'Scan the repo',
  retry_setup: 'Try again',
}

/** A first setup starts on How to run, where the mode chooser asks how (owner, 2026-09-28):
 *  the checklist never starts one behind it. Try again is not a first time, so it still runs. */
export function setupActionOpensTab(step: ReadinessStep): boolean {
  return step.action === 'start_setup' || step.action === 'queue_setup'
}

/** One solid button on the panel at a time: a failed rulebook's Try again outranks setup. */
export function actionVariant(step: ReadinessStep, steps: ReadinessStep[]): 'solid' | 'outline' {
  if (step.action === 'queue_setup') return 'outline'
  if (step.action === 'start_setup' && steps.some(s => s.key === 'rulebook' && s.state === 'failed')) return 'outline'
  return 'solid'
}

export type Trail =
  | { kind: 'go'; tab: Tab; section?: string; label: string }
  | { kind: 'change' }
  | { kind: 'cancel' }
  | null

/** Where a credentials step that is not done is fixed, read off its own words. */
function fixedIn(s: ReadinessStep): 'model' | 'models' | 'providers' {
  const text = `${s.title} ${s.detail} ${s.reason}`
  if (/your server/i.test(s.title)) return 'models'
  if (/→ My model/.test(text) && !/Settings → AI providers|Integrations/.test(text)) return 'models'
  if (/No AI chosen|Settings → AI(?! providers| → My model)|Workspace settings → Model/.test(text)) return 'model'
  return 'providers'
}

export function trailFor(s: ReadinessStep): Trail {
  // Not done, the step is titled with its act ("Connect OpenAI"), and the button says it too,
  // to where the fix is: the AI is chosen and every model account connected in the project's
  // Settings → AI, and its own server is tested there, under My model.
  if (s.key === 'credentials') {
    const label = s.state === 'done' ? 'Manage' : s.title
    if (s.state !== 'done' && fixedIn(s) === 'model') return { kind: 'go', tab: 'settings', section: 'providers', label }
    if (s.state !== 'done' && fixedIn(s) === 'models') return { kind: 'go', tab: 'models', label }
    return { kind: 'go', tab: 'settings', section: 'providers', label }
  }
  if (s.key === 'box') return { kind: 'change' }
  if (s.key === 'repo') return null
  if (s.key === 'rulebook') return s.state === 'done' ? { kind: 'go', tab: 'settings', section: 'rulebook', label: 'View' } : null
  if (s.state === 'done') return { kind: 'go', tab: 'setup', label: 'How to run' }
  if (s.state === 'running') return { kind: 'go', tab: 'setup', label: 'Watch' }
  if (s.state === 'queued') return { kind: 'cancel' }
  // "Reply on How to run to carry on" needs a way there: a question, a pause, a wall.
  if (s.state === 'waiting' || (s.state === 'blocked' && !s.action)) return { kind: 'go', tab: 'setup', label: 'Open' }
  return null
}

/** What a LOCAL project's AI still needs before setup can start, in the credentials step's
 *  own words ("Connect OpenAI", "Test your server", "Choose this project’s AI") — never
 *  "Connect Claude" unless Claude is what it runs on. Null when nothing is missing, or when it
 *  cannot be told (no readiness yet, or a cloud project). `server`: the fix is under My model. */
export interface ModelGate { title: string; line: string; server: boolean; model?: boolean }

export function modelMissing(r: Readiness | null): ModelGate | null {
  if (r === null || !isLocal(r)) return null
  const step = r.steps.find(s => s.key === 'credentials' && s.state !== 'done')
  // No AI chosen: the server's own sentence (NO_AI), the one every surface refuses with.
  if (step && fixedIn(step) === 'model') return { title: step.title, line: step.reason || step.detail, server: false, model: true }
  if (step) return { title: step.title, line: `${step.title} first. Setup runs on this project’s AI.`,
    server: fixedIn(step) === 'models', model: false }
  // The AI is ready but setup is blocked with nothing to connect: the setup step's own
  // sentence, and no button.
  const setup = r.steps.find(s => s.key === 'setup' && s.state === 'blocked' && !s.action && s.reason)
  return setup ? { title: '', line: setup.reason, server: false } : null
}

/** A local project's checklist has the folder where a cloud one has the box. */
export function isLocal(r: Readiness): boolean {
  return r.steps.some(s => s.key === 'repo')
}

/** The all-set sentence names the steps this plane has. */
export function allSetLine(r: Readiness): string {
  const ai = r.steps.find(s => s.key === 'credentials')?.title || 'The AI'
  return isLocal(r)
    ? `${ai} ${ai.includes(' and ') ? 'are' : 'is'} ready, the folder is ready, the rulebook is ready and setup is done. This checklist leaves the rail when you close it.`
    : 'Your worker is connected, the rulebook is ready and setup is done. This checklist leaves the rail when you close it; your worker’s status stays under Your worker.'
}

/** The chat strip's second half: what still answers while the box is away. */
export function otherSourcesLine(names: string[]): string {
  if (names.length === 0) return ''
  if (names.length === 1) return `${names[0]} still works.`
  return `${names[0]} and your other sources still work.`
}

/** Same words as the server's "last seen" (`readiness._ago`), so the picker and the step agree. */
export function seenAgo(iso: string, now: number): string {
  const m = Math.floor(Math.max(0, now - Date.parse(iso)) / 60000)
  if (m < 1) return 'just now'
  if (m < 60) return `${m} min ago`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h} hr ago`
  const d = Math.floor(h / 24)
  return `${d} day${d === 1 ? '' : 's'} ago`
}

/** The picker's second line for one box. */
export function boxLine(b: Pick<BoxRow, 'os' | 'online' | 'last_seen_at'>, now: number): string {
  if (!b.last_seen_at) return 'Not connected yet'
  const os = b.os || 'Linux'
  return b.online ? `${os} · online` : `${os} · offline · ${seenAgo(b.last_seen_at, now)}`
}

/** The picker's confirm, the same move Settings › Box starts: copy first, switch on landing.
 *  Null when there is nothing to confirm — the box it is already on, or no box to move from. */
export function moveConfirm(
  projectName: string,
  currentId: number | null,
  b: Pick<BoxRow, 'id' | 'name' | 'online' | 'last_seen_at'>,
): { title: string; body: string } | null {
  if (currentId === null || b.id === currentId) return null
  const offline = b.last_seen_at && !b.online ? ' It is offline: the move starts when it connects.' : ''
  return {
    title: `Move ${projectName} to ${b.name}?`,
    body: `The code is copied first; chat switches when it lands.${offline}`,
  }
}

/** Picking the box it is on while a move is pending takes the move back — asked first, never a
 *  silent no-op (real-box e2e #4). Null when nothing is moving or it is another box. */
export function stayConfirm(
  currentId: number | null,
  movingTo: string | null,
  b: Pick<BoxRow, 'id' | 'name'>,
): { title: string; body: string; action: string } | null {
  if (movingTo === null || b.id !== currentId) return null
  return {
    title: `Stay on ${b.name}?`,
    body: `This cancels the move to ${movingTo}. The project keeps running on ${b.name}.`,
    action: `Stay on ${b.name}`,
  }
}

/** A move copies before it switches; until then the box step says where it is going. */
export function boxStepDuringMove(s: ReadinessStep, movingTo: string | null): ReadinessStep {
  if (s.key !== 'box' || movingTo === null) return s
  return { ...s, state: 'running', detail: `Moving to ${movingTo}…` }
}

/** The box a move is offered onto first: an online one before any offline one. */
export function preferredBox<T extends Pick<BoxRow, 'online'>>(boxes: T[]): T | null {
  return boxes.find(b => b.online) ?? boxes[0] ?? null
}

/** Boxes are where everyone's work runs: any active member picks the default among them. */
export function canManageBoxes(
  workspaces: Pick<Workspace, 'id' | 'status'>[],
  workspaceId: number | null,
): boolean {
  return workspaces.some(w => w.id === workspaceId && w.status === 'active')
}

/** Adding, re-issuing an install command for and removing a box are an admin's (R538): an
 *  enrolled machine is handed the team's GitHub token with its work. */
export function canAdminBoxes(
  workspaces: Pick<Workspace, 'id' | 'status' | 'role'>[],
  workspaceId: number | null,
): boolean {
  return workspaces.some(w => w.id === workspaceId && w.status === 'active' && (w.role === 'owner' || w.role === 'admin'))
}

/** The Boxes page's "+ Add a box": an admin, on a cloud workspace. The desktop's own workspace
 *  (it lists "This computer") runs there, and a server cannot reach this computer's address. */
export function canAddBox(boxes: Pick<BoxRow, 'this_computer'>[] | null, admin: boolean): boolean {
  return admin && boxes !== null && !boxes.some(b => b.this_computer)
}

/** A row's presses on the Boxes page. A box that never connected gets its install command
 *  again, and is never the default until it connects. Default: any member; the rest: an admin. */
export function boxRowActions(
  b: Pick<BoxRow, 'this_computer' | 'enrolled' | 'is_default'>, canManage: boolean, admin: boolean,
): ('install' | 'default' | 'remove')[] {
  if (b.this_computer) return []
  const actions: ('install' | 'default' | 'remove')[] = []
  if (!b.enrolled && admin) actions.push('install')
  if (b.enrolled && !b.is_default && canManage) actions.push('default')
  if (admin) actions.push('remove')
  return actions
}

export type BoxAdminAction = { kind: 'default' | 'remove'; box: BoxRow }

/** The picker's admin rows: make any online box the workspace default (new projects land there),
 *  and remove a box that has connected before and is offline now. The project's own box is never
 *  removed from here: move the project off it first. */
export function boxAdminActions(
  boxes: BoxRow[], currentId: number | null, canManage: boolean, admin: boolean,
): BoxAdminAction[] {
  const actions: BoxAdminAction[] = canManage
    ? boxes.filter(b => b.online && !b.is_default).map(box => ({ kind: 'default', box }))
    : []
  if (!admin) return actions
  for (const b of boxes) {
    if (b.id !== currentId && !b.online && b.last_seen_at) actions.push({ kind: 'remove', box: b })
  }
  return actions
}

/** Settings › Box › Reinstall: the box’s own install command, run again on the same server. Admins
 *  only (only they can mint one), and only on a box that has connected before: a box that never
 *  has is connected from the checklist. Loudest when it is offline or on another minor. */
export function reinstallOffer(
  box: (Pick<BoxRow, 'online' | 'enrolled'> & VersionFields) | null,
  admin: boolean,
): { prominent: boolean; lead: string } | null {
  if (!admin || !box?.enrolled) return null
  const lead = versionNotice(box, true)?.text ?? (box.online ? '' : 'Worker offline? Reinstall it.')
  return { prominent: !box.online || box.version_state === 'incompatible', lead }
}

type VersionFields = Pick<BoxRow, 'agent_version' | 'server_version' | 'version_state' | 'this_computer'>

const SEMVER = /^(\d+)\.(\d+)(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$/

/** A box on another patch of its server's minor is ahead of it: a release beats its own
 *  pre-release. Two pre-releases of one patch read as behind. */
function aheadOf(box: string, server: string): boolean {
  const [a, b] = [box, server].map(v => SEMVER.exec(v.trim()))
  if (!a || !b) return false
  const [pa, pb] = [Number(a[3] ?? 0), Number(b[3] ?? 0)]
  return pa !== pb ? pa > pb : !a[4] && !!b[4]
}

/** The Boxes page's and Settings › Box's line under a box on another release than its server.
 *  Null when it matches, has not said, or is "This computer". `strong`: another minor or major. */
export function versionNotice(
  b: Pick<BoxRow, 'online' | 'enrolled'> & VersionFields,
  admin: boolean,
): { strong: boolean; text: string; reinstall: boolean } | null {
  if (b.this_computer || !b.enrolled) return null
  if (b.version_state !== 'differs' && b.version_state !== 'incompatible') return null
  const strong = b.version_state === 'incompatible'
  const said = `This worker ${b.online ? 'runs' : 'last reported'} v${b.agent_version}; the server is v${b.server_version}.`
  const then = !admin
    ? (strong ? 'It may not work until a workspace admin reinstalls it.' : 'Ask a workspace admin to reinstall it.')
    : strong ? 'It may not work until you reinstall it.'
    : aheadOf(b.agent_version, b.server_version) ? 'Reinstall to match the server.' : 'Reinstall to update.'
  return { strong, text: `${said} ${then}`, reinstall: admin }
}

/** The strip under the header on every page while a workspace worker runs another release
 *  than its server: a server update (`varic update`) does not reach its workers, and a notice
 *  only in Settings › Worker went unread. Null when every worker matches (or never connected).
 *  `key` changes when the server or the set of workers behind does, so "Later" lasts until then. */
export function workersBehindBanner(
  boxes: (Pick<BoxRow, 'id' | 'name' | 'online' | 'enrolled'> & VersionFields)[],
  admin: boolean,
): { strong: boolean; text: string; action: string | null; key: string } | null {
  const off = boxes.filter(b => versionNotice(b, admin) !== null)
  if (!off.length) return null
  const server = off[0].server_version
  const strong = off.some(b => b.version_state === 'incompatible')
  const who = off.length === 1 ? `Worker ${off[0].name} runs v${off[0].agent_version}` : `${off.length} workers run another release`
  const tail = admin ? 'Reinstall to update.' : 'Ask a workspace admin to reinstall.'
  const risk = !strong ? '' : off.length === 1 ? ' Work on it may fail until then.' : ' Work on them may fail until then.'
  return {
    strong,
    text: `This server is now v${server}. ${who}. ${tail}${risk}`,
    action: admin ? 'Open Workers' : null,
    key: `${server}:${off.map(b => `${b.id}@${b.agent_version}`).sort().join(',')}`,
  }
}

/** The version a box's caption names: `vX`, `version unknown`, or '' for a box that never
 *  connected and for "This computer". */
export function versionLabel(b: Pick<BoxRow, 'agent_version' | 'version_state' | 'last_seen_at' | 'this_computer'>): string {
  if (b.this_computer || !b.last_seen_at) return ''
  return b.version_state === 'unknown' ? 'version unknown' : `v${b.agent_version}`
}

export function reinstallIntro(name: string): string {
  return `Run this on ${name} to reinstall or upgrade varic there. It keeps this worker and its projects.`
}

/** The command has been run: enrolling turns the box's token over, so a box that was online all
 *  along is not "connected" until it re-enrolls. A brand-new box starts with no token at all. */
export function enrolledSince(row: Pick<BoxRow, 'online' | 'token_prefix'>, before: Pick<BoxRow, 'token_prefix'>): boolean {
  return row.online && row.token_prefix !== before.token_prefix
}

export function removeConfirm(b: Pick<BoxRow, 'name'>): { title: string; body: string } {
  return {
    title: `Remove ${b.name}?`,
    body: `${b.name} leaves this workspace for good, and anything still waiting for it is cancelled. To use that server again, add it as a new worker.`,
  }
}

/** Removing a box takes it out of the workspace, not off its server: the dialog says how. */
export function removedNotice(b: Pick<BoxRow, 'name'>): { title: string; body: string; caption: string } {
  return {
    title: `${b.name} removed`,
    body: 'Its agent and files are still on that server. To take them off, run this there:',
    caption: 'Removes the agent, its services, and the project clones, chats and logs on that server.',
  }
}

/** Shown when the server could not be asked for its own address: the box's command, no download. */
export const UNINSTALL_FALLBACK = 'sudo varic-box uninstall'

export function dismissedKey(projectId: number): string {
  return `varic.checklist.dismissed.${projectId}`
}

/** Set the first time the checklist opens by itself, so it never does again for that project. */
export function openedKey(projectId: number): string {
  return `varic.checklist.opened.${projectId}`
}

/** A refusal pressing again cannot change (409: a project still lives on the box, the move is
 * already copying). The confirm keeps only Cancel, instead of offering the same press again. */
export function isRefusal(e: unknown): boolean {
  return (e as { response?: { status?: number } } | null)?.response?.status === 409
}

/** The copy landed (or failed): the switch is server-side already, so the checklist must re-read
 * readiness BEFORE it stops showing "Moving to …" — or it falls back to the old box until the
 * next idle poll, up to 30s later (real-box e2e #3, B4). */
export function moveEnded(movingTo: string | null, state: string): boolean {
  return movingTo !== null && state !== 'cloning'
}
