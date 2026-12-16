// Cloud projects in the desktop app: ONE list with the local ones, and a cloud project opens
// in the SAME window — the shell swaps the window's content to the hosted site and swaps back
// when that site reaches its own projects route (apps/desktop). Import-free: what the bridge
// answered → what the list draws, the hosted paths the page asks for, the one sentence to
// show when a swap did not happen, what a card's menu offers, and a change to a cloud project.
//
// Run: npm test -w apps/frontend  (test/cloud_projects.test.mjs)

/** The hosted paths `openCloud` is called with. The shell swaps back on the hosted projects
 *  route, and must NOT for `CLOUD_NEW_PATH`: that one is the create wizard. */
export const CLOUD_NEW_PATH = '/devtools/projects?new=1'
export const cloudProjectPath = (id: number): string => `/devtools?project_id=${id}`
/** Where a project's credentials are kept: its Integrations, on the server it lives on. */
export const cloudCredentialsPath = (id: number): string => `${cloudProjectPath(id)}&tab=integrations&section=github`

/** The look the local page is in, handed to the hosted page so the swap does not change it:
 *  `vt` = light | dark, `vp` = the palette (`data-palette`). Read and stripped before first
 *  paint by `index.html`; a value it does not know is ignored there. */
export interface Look { theme?: string | null; palette?: string | null }

export function withLook(path: string, look: Look): string {
  const [rest, hash = ''] = path.split('#')
  const add = [look.theme ? `vt=${encodeURIComponent(look.theme)}` : '', look.palette ? `vp=${encodeURIComponent(look.palette)}` : '']
    .filter(Boolean).join('&')
  if (!add) return path
  return `${rest}${rest.includes('?') ? '&' : '?'}${add}${hash && `#${hash}`}`
}

/** The look of THIS page, off <html>: next-themes' class and the shell's palette attribute. */
export function currentLook(root: { classList: { contains: (c: string) => boolean }; getAttribute: (n: string) => string | null }): Look {
  return { theme: root.classList.contains('dark') ? 'dark' : 'light', palette: root.getAttribute('data-palette') }
}

/** The class `index.html` puts on <html> for the wizard-only state (see globals.css). */
export const WIZARD_ONLY_CLASS = 'varic-wizard-only'

const UNREACHABLE = 'Cloud projects could not be loaded.'
const OPEN_FAILED = 'The cloud project could not be opened.'

interface Row { id: number; execution_mode?: string }

/** What the shell answers: the hosted server's own `GET /api/devtools/projects/` rows. */
export interface CloudAnswer<P extends Row> {
  signedIn: boolean
  projects: P[]
  error?: string
}

/** `none`: this host has no cloud door (the web, a browser on the app's backend). `loading`
 *  draws nothing, so the local list never waits on the server. There is no "signed out": the
 *  app is only ever open signed in, and a session that ended is the shell's sign-in page. */
export type CloudList<P extends Row> =
  | { kind: 'none' }
  | { kind: 'loading' }
  | { kind: 'unreachable'; text: string }
  | { kind: 'ready'; projects: P[] }

/** What a settled read draws. An `error` outranks the rest: the server could not be asked, so
 *  "no projects" would be a guess. Not signed in draws nothing — the shell is already putting
 *  its sign-in page over this one. */
export function cloudListState<P extends Row>(answer: CloudAnswer<P> | null | undefined): CloudList<P> {
  if (!answer || answer.error) return { kind: 'unreachable', text: answer?.error || UNREACHABLE }
  if (!answer.signedIn) return { kind: 'loading' }
  return { kind: 'ready', projects: Array.isArray(answer.projects) ? answer.projects : [] }
}

/** Skeleton while nothing real can be drawn and a source is still answering. Cards always win
 *  over skeletons, a settled empty answer wins over nothing, and an error is never a skeleton.
 *  `loading` is the local list's FIRST read only: a refetch keeps the cards on screen. */
export function listPending(loading: boolean, cloud: { kind: CloudList<Row>['kind'] }, cardCount: number, error: string | null): boolean {
  return !error && (loading || (cloud.kind === 'loading' && cardCount === 0))
}

export interface ProjectCardEntry<P extends Row> {
  /** `local:<id>` | `cloud:<id>` — hosted ids and local ids both count from 1, so the two
   *  are never one id space. */
  key: string
  cloud: boolean
  project: P
}

/** Local projects, then cloud ones, each in its server's order — the order the app always
 *  listed them in. Every hosted row is tagged Cloud here: it is reached through the server. A
 *  hosted row of a project that runs on some desktop is left out: it opens nowhere from here
 *  (the hosted side only says so, and this desktop does not have it). */
export function mergeProjectCards<P extends Row>(
  local: P[], cloud: CloudList<P>,
): ProjectCardEntry<P>[] {
  const hosted = cloud.kind === 'ready' ? cloud.projects.filter(p => p.execution_mode !== 'local') : []
  return [
    ...local.map(project => ({ key: `local:${project.id}`, cloud: false, project })),
    ...hosted.map(project => ({ key: `cloud:${project.id}`, cloud: true, project: { ...project, execution_mode: 'cloud' } })),
  ]
}

type Opener = (path: string) => Promise<{ ok: boolean; error?: string }>

/** Swap to the hosted side at `path`. Resolves '' when it did, else the one sentence to show. */
export async function openCloud(open: Opener, path: string): Promise<string> {
  try {
    const res = await open(path)
    return res.ok ? '' : res.error || OPEN_FAILED
  } catch {
    return OPEN_FAILED
  }
}

/** The hosted projects route asked to open the create wizard (`?new=1`). Only inside the
 *  desktop app's window: there the hosted list is never shown, so the wizard is the page. */
export function isCloudCreateAsk(search: string, cloudWindowHost: boolean): boolean {
  return cloudWindowHost && new URLSearchParams(search).get('new') === '1'
}

export type CardAction = 'open' | 'edit' | 'credentials' | 'delete'

/** A project card's ⋮ menu, in order. A cloud card is a local one with Open in front: it is
 *  edited and deleted where it lives. `owner` false is a project shared WITH this user, which
 *  only its owner changes. `webLocal` is a local project seen from the web, where Delete is
 *  all that can be served. `canWrite` false is a shell with no channel for changing a cloud
 *  project (the page updates without the shell). */
export function projectMenu(card: { cloud: boolean; owner: boolean; webLocal: boolean; canWrite: boolean }): CardAction[] {
  if (card.cloud) {
    if (!card.owner) return ['open']
    return card.canWrite ? ['open', 'edit', 'credentials', 'delete'] : ['open', 'credentials']
  }
  if (!card.owner) return []
  return card.webLocal ? ['delete'] : ['edit', 'credentials', 'delete']
}

/** A change to a cloud project. The shell builds the hosted request from it (apps/desktop
 *  lib/cloudwrite.js); the page names an action and an id, never a path. */
export type CloudChange = { action: 'rename'; id: number; name: string } | { action: 'delete'; id: number; agents?: AgentsChoice }
  | { action: 'activate'; id: number }
  | { action: 'chat-sync'; workspace_id: number; body: unknown } | { action: 'chat-delete'; workspace_id: number; cloud_id: string }
  | { action: 'chat-share'; cloud_id: string; shared: boolean } | { action: 'chat-copy'; cloud_id: string }
  // The team's keys, model server and default harness (apps/desktop/lib/cloudkeys.js), on the active workspace.
  // `workspace_id`: the hosted workspace whose rows the page drew; the shell refuses any other.
  | ({ workspace_id: number } & (
    | { action: 'team-key-save'; provider: string; key: string } | { action: 'team-key-remove'; provider: string }
    | { action: 'team-key-check'; provider: string }
    | { action: 'team-server-test'; base_url: string; token: string; model: string; stored: boolean }
    | { action: 'team-server-save'; base_url: string; token: string; model: string; check_run_id: string }
    | { action: 'team-server-remove' } | { action: 'team-server-stop'; run_id: string }
    | { action: 'team-harness-save'; harness_id: string } | { action: 'team-harness-clear' }
    // A team harness of that workspace: made, changed, deleted (any member). Needs shell contract 22.
    | ({ action: 'team-harness-create' } & TeamHarnessFields) | ({ action: 'team-harness-update'; harness_id: string } & TeamHarnessFields)
    | { action: 'team-harness-delete'; harness_id: string }
    // The workspace's naming (Branches & PRs): saved (admins) or dry-run. Needs shell contract 23.
    | ({ action: 'team-naming-save' } & TeamNamingFields)
    | { action: 'team-naming-preview'; branch_template: string; pr_title_template: string; commit_template: string }))

/** Every naming field a save sends: the shell checks each one's shape. */
export interface TeamNamingFields {
  branch_template: string
  pr_title_template: string
  commit_template: string
  require_issue_key: boolean
  issue_key_pattern: string
  issue_key_required_in: string[]
  issue_tracker: string
  issue_tracker_scope: string
  agents_create_issues: boolean
}

/** What a team harness is made of, every field sent: the shell checks each one's shape. */
export interface TeamHarnessFields {
  name: string
  description: string
  worker_model: string
  review_model: string
  worker_effort: string
  review_effort: string
  premap_enabled: boolean
  arch_review_enabled: boolean
  agent_models: Record<string, string>
}

/** What a deleted project's agents do: go with it, or stay in the workspace with no project. */
export type AgentsChoice = 'delete' | 'detach'

/** `agents` true: the server refused because the project has agents, and asks which. */
type Writer = (change: CloudChange) => Promise<{ ok: boolean; error?: string; agents?: boolean }>

/** A delete's answer: '' when it was made, else the sentence; `agents` non-null when the server
 *  asks what to do with the project's agents first (their names, when it gave them). */
export interface Removal { sentence: string; agents: string[] | null }

const WRITE_FAILED = 'The cloud project could not be changed.'

async function sendCloud(write: Writer | undefined, change: CloudChange): Promise<Removal> {
  if (!write) return { sentence: WRITE_FAILED, agents: null }
  try {
    const res = await write(change)
    return res.ok ? { sentence: '', agents: null } : { sentence: res.error || WRITE_FAILED, agents: res.agents ? [] : null }
  } catch {
    return { sentence: WRITE_FAILED, agents: null }
  }
}

/** Make `change` on the hosted server. Resolves '' when it was made, else the one sentence to
 *  show: the server's own refusal, or the shell's for offline and signed out. */
export async function writeCloud(write: Writer | undefined, change: CloudChange): Promise<string> {
  return (await sendCloud(write, change)).sentence
}

/** The card's line naming the project's agents (R576), or '' with none or from a server
 *  that does not list them. */
export function agentsLine(project: { card_agents?: string[] }): string {
  return project.card_agents?.length ? `Agents: ${project.card_agents.join(', ')}` : ''
}

/** The delete dialog's agents question, asked up front off the list row (`ProjectOut.agents`),
 *  so Delete is one dialog. Null with none, or from a server that does not list them: its 409
 *  still asks (`agentsAsked`). */
export function agentsUpFront(project: { name: string; agents?: string[] }): Removal | null {
  if (!project.agents?.length) return null
  return {
    sentence: `"${project.name}" has agents. Delete them with it, or keep them in the workspace without a project.`,
    agents: project.agents,
  }
}

/** A local delete the server refused (409) because the project has agents: the ask, else null. */
export function agentsAsked(e: unknown): Removal | null {
  const res = (e as { response?: { status?: number; data?: { detail?: string; agents?: { name: string }[] } } })?.response
  const agents = res?.data?.agents
  if (res?.status !== 409 || !Array.isArray(agents)) return null
  return { sentence: res.data?.detail ?? '', agents: agents.map(a => a.name) }
}

/** Where the project being deleted lives, which is what the dialog has to be true about:
 *  `local` — on this app's own backend; `webLocal` — on someone's computer, seen from the web,
 *  where Delete removes the varic.ai registration and not the project; `cloud` — on the hosted
 *  server, deleted there from the desktop app's list. */
export type DeleteKind = 'local' | 'webLocal' | 'cloud'

/** `webLocal`: the host's answer for this project (a local one, seen from the web). A hosted
 *  row in the app's list is never that. */
export function deleteKind(card: { cloud: boolean }, webLocal: boolean): DeleteKind {
  if (card.cloud) return 'cloud'
  return webLocal ? 'webLocal' : 'local'
}

/** What the Edit panel opens with. A cloud project's id is the HOSTED server's, so the panel
 *  is told (`hosted`) and offered the name alone: its repository is changed on that server. */
export function editValues<P extends Row & { name: string; github_repo: string }>(card: ProjectCardEntry<P>) {
  const { id, name, github_repo } = card.project
  return { id, name, github_repo: card.cloud ? '' : github_repo, hosted: card.cloud }
}

/** The two servers a card's project can live on, as the page reaches each. A local write
 *  resolves '' when it was made, else the sentence to show; `reload` reads that server's list. */
export interface ProjectDoors {
  local: {
    rename: (id: number, name: string, repo: string) => Promise<string>
    remove: (id: number, agents?: AgentsChoice) => Promise<Removal>
    reload: () => void
  }
  cloud: { write: Writer | undefined; reload: () => void }
}

type CardRef = { cloud: boolean; project: Row }

// THE ONE PLACE A CARD'S CHANGE PICKS ITS SERVER. Local ids and hosted ids both count from 1,
// so an id handed to the wrong door changes a DIFFERENT project. A cloud card goes to the
// shell and nowhere else, a local one to this page's own backend and nowhere else.
//
// The hosted list is read again WHATEVER was answered: a change that reached the server and
// timed out on the way back was made, and a card that stays says otherwise.
async function change(card: CardRef, doors: ProjectDoors, cloud: CloudChange, local: () => Promise<string>): Promise<string> {
  if (card.cloud) {
    const sentence = await writeCloud(doors.cloud.write, cloud)
    doors.cloud.reload()
    return sentence
  }
  const sentence = await local()
  if (!sentence) doors.local.reload()
  return sentence
}

/** Delete the card's project where it lives, its agents as `agents` says (asked first when
 *  it has some). Same routing as `change`: a cloud card's list is read again whatever happened. */
export async function removeProject(card: CardRef, doors: ProjectDoors, agents?: AgentsChoice): Promise<Removal> {
  const { id } = card.project
  if (card.cloud) {
    const out = await sendCloud(doors.cloud.write, { action: 'delete', id, ...(agents && { agents }) })
    doors.cloud.reload()
    return out
  }
  const out = await doors.local.remove(id, agents)
  if (!out.sentence) doors.local.reload()
  return out
}

/** Save the Edit panel where the card's project lives: a cloud project its name, a local one
 *  its name and repository. Resolves '' when it was saved, else the sentence. */
export function renameProject(card: CardRef, name: string, repo: string, doors: ProjectDoors): Promise<string> {
  const { id } = card.project
  return change(card, doors, { action: 'rename', id, name }, () => doors.local.rename(id, name, repo))
}
