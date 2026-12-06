// A new project's variables, vendor keys and "My model" server, written through the API once
// there is a project to write them for — and, when the wizard said the AI is the workspace's
// (`ProjectModal/aiScope.ts`, R616), the keys and server written to the WORKSPACE instead, the
// project left on "Use workspace AI". Not a service: it makes no call of its own.
//
// Run: npm test -w apps/frontend  (test/create_ai_scope.test.mjs)
import { devtoolsService } from '../../services/devtoolsService'
import type { Workspace } from '../../services/devtoolsService'
import { endpointService } from '../../services/endpointService'
import type { EndpointIn } from '../../services/endpointTypes'
import { extractError } from '../../utils/apiError'
import { extrasCaveat, mergeCaveats, myModelCaveat, workspaceAiCaveat, workspaceScopeCaveat } from '../../utils/routeCaveat'
import type { CreateCaveat } from '../../utils/routeCaveat'
import type { AiScope } from './ProjectModal/aiScope'

export interface CreateExtras {
  appEnv?: Record<string, string>
  providerKeys?: Record<string, string>
  myModel?: EndpointIn
  /** Claude's key or plan token — here only when its home is the workspace. On the project it
   *  rides the create itself (the body on cloud, the shell's slot on this computer). */
  anthropicKey?: string
  oauthToken?: string
  /** The chosen AI: the workspace's default too, when it has none yet. */
  harnessId?: string
  /** Claude's sign-in the SHELL was to keep for the workspace did not land there (its
   *  `warning_kind: 'credential'`): the workspace holds no Claude, so its AI is not chosen. */
  claudeLost?: boolean
}

interface Landed { keysLost: boolean; caveat: CreateCaveat | null }

const some = (o?: Record<string, string>) => !!o && Object.keys(o).length > 0
/** Resolves to the rejection, or null when the write landed. */
const lost = (p: Promise<unknown> | null): Promise<unknown> => (p ?? Promise.resolve()).then(() => null, (e: unknown) => e)
const said = (e: unknown) => extractError(e, 'it was refused.')

/** The project's own keys and server — today's home, and where a workspace refusal lands. */
function onProject(projectId: number, x: CreateExtras): Promise<Landed> {
  const claude: Record<string, string> = {}
  if (x.anthropicKey) claude.anthropic_key = x.anthropicKey
  if (x.oauthToken) claude.claude_oauth_token = x.oauthToken
  const keys = Promise.all([
    some(x.providerKeys) ? devtoolsService.putCredentials(projectId, { provider_keys: x.providerKeys }) : null,
    Object.keys(claude).length ? devtoolsService.putCredentials(projectId, claude) : null,
  ])
  return Promise.all([lost(keys), lost(x.myModel ? endpointService.save(projectId, x.myModel) : null)])
    .then(([keysLost, server]) => ({
      keysLost: keysLost !== null,
      caveat: server !== null ? myModelCaveat(extractError(server, 'the server could not be reached.')) : null,
    }))
}

/** The workspace's keys and server (`/workspaces/{id}/ai-keys/`, `/workspaces/{id}/endpoint/` —
 *  on this computer, the keys kept just for you). The keys go in ONE write that lands whole or
 *  not at all, so they never race each other on the workspace's row; the server is its own
 *  write. Only what the workspace refused falls back to the project, said with its reason. */
function onWorkspace(ws: Workspace, projectId: number, x: CreateExtras): Promise<Landed> {
  const keys: Record<string, string> = { ...x.providerKeys }
  if (x.anthropicKey) keys.anthropic = x.anthropicKey
  if (x.oauthToken) keys.subscription = x.oauthToken
  return Promise.all([
    lost(some(keys) ? devtoolsService.saveWorkspaceKeys(ws.id, keys) : null),
    lost(x.myModel ? endpointService.save({ workspaceId: ws.id }, x.myModel) : null),
  ]).then(([keysRefused, serverRefused]) => {
    if (keysRefused !== null || serverRefused !== null) {
      const back: CreateExtras = {
        ...(keysRefused !== null ? { providerKeys: x.providerKeys, anthropicKey: x.anthropicKey, oauthToken: x.oauthToken } : {}),
        ...(serverRefused !== null ? { myModel: x.myModel } : {}),
      }
      const why = [keysRefused, serverRefused].filter(e => e !== null).map(said).join(' ')
      return onProject(projectId, back).then(l => ({ ...l, caveat: mergeCaveats(workspaceScopeCaveat(why), l.caveat) }))
    }
    // The AI chosen here is the workspace's too, where it had none and holds what it runs on; a
    // team's standing choice stays.
    const chosen = x.harnessId && !ws.harness_id && !x.claudeLost ? devtoolsService.setDefaultHarness(ws.id, x.harnessId) : null
    return lost(chosen).then(async e => {
      if (e === null) return { keysLost: false, caveat: null }
      // Refused (the Varic server never takes one person's own harness as the team's): when the
      // connect above already chose the team's on what was connected, nothing is missing.
      const now = await devtoolsService.listWorkspaces().then(all => all.find(w => w.id === ws.id), () => undefined)
      if (now?.harness_id) return { keysLost: false, caveat: null }
      // Else (a provider no connect picks a model for) the team's is made on the same roles.
      const unset = await lost(teamHarness(ws.id, x.harnessId!, e).then(id => devtoolsService.setDefaultHarness(ws.id, id)))
      return { keysLost: false, caveat: unset === null ? null : workspaceAiCaveat(said(unset)) }
    })
  })
}

/** The workspace's TEAM harness on the roles of the person's own `harnessId`: one already on
 *  those models, else made. Rejects with `refusal` when the harness is not theirs to share. */
async function teamHarness(workspaceId: number, harnessId: string, refusal: unknown): Promise<string> {
  const { harnesses } = await devtoolsService.listHarnesses(null, workspaceId)
  const mine = harnesses.find(h => h.id === harnessId && !h.is_builtin && !h.team)
  if (!mine) throw refusal
  const ours = harnesses.find(h => h.team && h.worker_model === mine.worker_model && h.review_model === mine.review_model)
  if (ours) return ours.id
  const made = await devtoolsService.createHarness(null, {
    workspace_id: workspaceId, name: mine.name, description: mine.description,
    worker_model: mine.worker_model, review_model: mine.review_model,
    worker_effort: mine.worker_effort ?? '', review_effort: mine.review_effort ?? '',
    premap_enabled: mine.premap_enabled, arch_review_enabled: mine.arch_review_enabled, agent_models: mine.agent_models,
  })
  return made.id
}

/** Resolves the caveat to show when any write did not land (the project itself was created), else
 *  null. `homeId`: the workspace THE PROJECT WAS CREATED IN (the create's own answer, or the id
 *  the create named), so the AI never lands in a workspace the project is not in; null for the
 *  project, or a workspace scope with nowhere to write, which is said. The server's save stands
 *  on the wizard's finished Test server run (`check_run_id`, R553); a run that was reaped (a day
 *  old) or no longer matches is refused (409/422) with the server's own sentence. */
export function storeCreateExtras(
  projectId: number, x: CreateExtras, scope: AiScope = 'project', homeId: number | null = null,
): Promise<CreateCaveat | null> {
  const env = some(x.appEnv) ? devtoolsService.updateAppEnv(projectId, x.appEnv!, []) : null
  const home: Promise<Workspace | null> = scope === 'workspace' && homeId
    ? devtoolsService.listWorkspaces().then(all => all.find(w => w.id === homeId && w.status === 'active') ?? null, () => null)
    : Promise.resolve(null)
  const ai = home.then(ws => ws
    ? onWorkspace(ws, projectId, x)
    : onProject(projectId, x).then(l => (scope === 'workspace'
      ? { ...l, caveat: mergeCaveats(workspaceScopeCaveat('no workspace is active.'), l.caveat) }
      : l)))
  return Promise.all([lost(env), ai]).then(([envLost, landed]) =>
    mergeCaveats(extrasCaveat(envLost !== null, landed.keysLost), landed.caveat))
}
