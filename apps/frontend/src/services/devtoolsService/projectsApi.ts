import api from '../axios'
import type { ModelAccessOptions } from './credentialTypes'
import type { Harness, HarnessInput } from './harnessTypes'
import type { AppEnvStatus, CredentialStatus, HarnessList, KnowledgeEntry, NamingPreview, Project, ReasoningBankStats, RulebookOut, SiteOrigin } from './projectTypes'

const credentialStatus = (r: { data: unknown }) => r.data as CredentialStatus

export const projectsApi = {
  listProjects: (): Promise<Project[]> =>
    api.get('/api/devtools/projects/').then(r => r.data as Project[]),
  createProject: (name: string, githubRepo: string, anthropicKey?: string, rulebookEnabled?: boolean, executionMode?: string, appEnv?: Record<string, string>, providerKeys?: Record<string, string>, harnessId?: string, setupEnabled?: boolean, modelAccess?: string): Promise<Project> => {
    const body: any = { name, github_repo: githubRepo }
    // The project's own Anthropic connection (R291). GitHub is never sent: it is the
    // workspace's (R617), saved through the workspace's connection route.
    if (anthropicKey) body.anthropic_key = anthropicKey
    // The chosen harness IS the vendor choice; '' means infer, as before.
    if (harnessId) body.harness_id = harnessId
    // Non-Anthropic provider API keys ({openai: 'sk-…'}). Anthropic is NOT one of these:
    // it is an identity and has its own field above — one credential, one place.
    if (providerKeys && Object.keys(providerKeys).length > 0) body.provider_keys = providerKeys
    if (rulebookEnabled !== undefined) body.rulebook_enabled = rulebookEnabled
    // Sent beside rulebook_enabled, and read by whichever plane knows the field. A plane
    // that does not simply ignores it — it is a create-time preference, never a gate.
    if (setupEnabled !== undefined) body.setup_enabled = setupEnabled
    if (executionMode) body.execution_mode = executionMode
    // How it pays for Claude. Unsent, the server keeps what the plane always implied.
    if (modelAccess) body.model_access = modelAccess
    if (appEnv && Object.keys(appEnv).length > 0) body.app_env = appEnv
    return api.post('/api/devtools/projects/', body).then(r => r.data as Project)
  },
  updateProject: (id: number, name: string, githubRepo: string): Promise<Project> =>
    api.patch(`/api/devtools/projects/${id}/`, { name, github_repo: githubRepo }).then(r => r.data as Project),
  // Switch how the project pays for Claude. A 409 carries the sentence saying why not.
  setModelAccess: (id: number, value: 'api_key' | 'subscription'): Promise<Project> =>
    api.patch(`/api/devtools/projects/${id}/`, { model_access: value }).then(r => r.data as Project),
  // Whether a subscription may be chosen, asked before a project exists (the create form).
  getModelAccessOptions: (executionMode: string): Promise<ModelAccessOptions> =>
    api.get('/api/devtools/model-access/options/', { params: { execution_mode: executionMode } })
      .then(r => r.data as ModelAccessOptions),
  // The decision model the router and auto-approvals ask: '' (automatic), 'jev', 'gpt-6-luna' or
  // 'llm:<provider>/<model>'. A 400 carries the sentence saying what is wrong.
  setDecisionModel: (id: number, value: string): Promise<Project> =>
    api.patch(`/api/devtools/projects/${id}/`, { decision_model: value }).then(r => r.data as Project),
  setAISource: (id: number, value: 'workspace' | 'own'): Promise<Project> =>
    api.patch(`/api/devtools/projects/${id}/`, { ai_source: value }).then(r => r.data as Project),
  setRulebookEnabled: (id: number, enabled: boolean): Promise<Project> =>
    api.patch(`/api/devtools/projects/${id}/`, { rulebook_enabled: enabled }).then(r => r.data as Project),
  // ── Knowledge (product intent, §2.4) ───────────────────────────────────────
  // Per-project path — the cloud contract (devtools/api/__init__.py list/create/patch/
  // reorder/delete), which also matches every other per-project resource here
  // (rulebook, reasoningbank).
  // Mutations return the row, but this client ignores every mutation body and
  // refetches — one response shape to keep in sync instead of five.
  getKnowledge: (projectId: number): Promise<KnowledgeEntry[]> =>
    api.get(`/api/devtools/projects/${projectId}/knowledge/`).then(r => r.data as KnowledgeEntry[]),
  // 400 on entry #31 (cap) and on >300 chars — the caller surfaces `detail`
  // verbatim, never a generic toast.
  createKnowledgeEntry: (projectId: number, text: string): Promise<void> =>
    api.post(`/api/devtools/projects/${projectId}/knowledge/`, { text }).then(() => undefined),
  updateKnowledgeEntry: (projectId: number, entryId: number, text: string): Promise<void> =>
    api.patch(`/api/devtools/projects/${projectId}/knowledge/${entryId}/`, { text })
      .then(() => undefined),
  // Retire, not destroy: a run that injected this entry keeps a resolvable id, so
  // its "Context used" line can still name it. DELETE exists server-side; the UI
  // deliberately doesn't use it.
  retireKnowledgeEntry: (projectId: number, entryId: number): Promise<void> =>
    api.patch(`/api/devtools/projects/${projectId}/knowledge/${entryId}/`, { status: 'retired' })
      .then(() => undefined),
  // Full ordered id list — the server rewrites `position` to the array index.
  reorderKnowledge: (projectId: number, ids: number[]): Promise<void> =>
    api.post(`/api/devtools/projects/${projectId}/knowledge/reorder/`, { ids })
      .then(() => undefined),
  // ── Chrome-extension site origins (§2.1) ──────────────────────────────────
  // Claim rejects are the whole UX here and none of them is generic: 400 for a
  // loopback/private name, 409 for an origin some workspace already holds. The
  // caller surfaces `detail` verbatim — the server's sentence is the only one that
  // knows which of the two happened.
  getSiteOrigins: (projectId: number): Promise<SiteOrigin[]> =>
    api.get(`/api/devtools/projects/${projectId}/site-origins/`).then(r => r.data as SiteOrigin[]),
  claimSiteOrigin: (projectId: number, origin: string, defaultBranch?: string): Promise<SiteOrigin> =>
    api.post(`/api/devtools/projects/${projectId}/site-origins/`, { origin, default_branch: defaultBranch ?? '' })
      .then(r => r.data as SiteOrigin),
  // Frees the origin for any workspace to claim again — the only recovery path there is.
  releaseSiteOrigin: (originId: number): Promise<void> =>
    api.delete(`/api/devtools/site-origins/${originId}/`).then(() => undefined),
  getRulebook: (projectId: number): Promise<RulebookOut> =>
    api.get(`/api/devtools/projects/${projectId}/rulebook/`).then(r => r.data as RulebookOut),
  rescanRulebook: (projectId: number): Promise<RulebookOut> =>
    api.post(`/api/devtools/projects/${projectId}/rulebook/rescan/`, {}).then(r => r.data as RulebookOut),
  updateUserRulebook: (projectId: number, userMd: string): Promise<RulebookOut> =>
    api.patch(`/api/devtools/projects/${projectId}/rulebook/user/`, { user_md: userMd }).then(r => r.data as RulebookOut),
  getProject: (id: number): Promise<Project> =>
    api.get(`/api/devtools/projects/${id}/`).then(r => r.data as Project),
  updateIntelligenceLevel: (id: number, level: string): Promise<Project> =>
    api.patch(`/api/devtools/projects/${id}/`, { intelligence_level: level }).then(r => r.data as Project),
  // project_id: used to append the models this project's own connected server serves. NULL is legal and means "before any project exists" —
  // the Create Project form needs the built-ins and there is no server whose rows
  // the overlay would be.
  // workspace_id, with no project: the rows the WORKSPACE's own server serves (its AI Chat).
  listHarnesses: (projectId: number | null, workspaceId: number | null = null): Promise<HarnessList> =>
    api.get('/api/devtools/harnesses/', {
      // No projectId at CREATE time — the built-ins offered are the same whichever
      // project asks, and the alternative is a hardcoded copy of the list here.
      params: projectId != null ? { project_id: projectId } : workspaceId != null ? { workspace_id: workspaceId } : {},
    }).then(r => r.data as HarnessList),
  createHarness: (projectId: number | null, data: HarnessInput): Promise<Harness> =>
    api.post('/api/devtools/harnesses/', data, { params: projectId == null ? {} : { project_id: projectId } }).then(r => r.data as Harness),
  updateHarness: (projectId: number | null, id: string, data: HarnessInput): Promise<Harness> =>
    api.put(`/api/devtools/harnesses/${id}/`, data, { params: projectId == null ? {} : { project_id: projectId } }).then(r => r.data as Harness),
  // 400 = builtin, 409 = still assigned to a project — surface `detail` to the user.
  deleteHarness: (projectId: number | null, id: string): Promise<void> =>
    api.delete(`/api/devtools/harnesses/${id}/`, { params: projectId == null ? {} : { project_id: projectId } }).then(() => undefined),
  updateProjectHarness: (projectId: number, harnessId: string): Promise<Project> =>
    api.patch(`/api/devtools/projects/${projectId}/`, { harness_id: harnessId }).then(r => r.data as Project),
  updateDeliveryMode: (id: number, mode: string): Promise<Project> =>
    api.patch(`/api/devtools/projects/${id}/`, { delivery_mode: mode }).then(r => r.data as Project),
  updateReviewIdentity: (id: number, identity: string): Promise<Project> =>
    api.patch(`/api/devtools/projects/${id}/`, { review_identity: identity }).then(r => r.data as Project),
  // UX preview: the per-project route hints (extraction boots the repo — cage-only).
  // ── Settings › Naming (FB-5 Phase 3 D7) ───────────────────────────────────
  // Both templates in one PATCH: the pane saves them together and '' is a real value
  // (clear back to varic's built-in default — the reset gesture), so neither may be
  // omitted. A refused template comes back 422 as {detail, field} — the field names
  // which of the two inputs to put the message under, and the caller renders the
  // server's sentence verbatim: only the server knows which refusal fired.
  updateNamingTemplates: (id: number, branchTemplate: string, prTitleTemplate: string): Promise<Project> =>
    api.patch(`/api/devtools/projects/${id}/`, { branch_template: branchTemplate, pr_title_template: prTitleTemplate })
      .then(r => r.data as Project),
  // The dry-run behind the live preview — the SAME renderer that mints the real branch,
  // on whichever plane owns this project. An invalid template is not an error status
  // here (the pane shows the message while the user keeps typing); the 422 belongs to
  // the save. `signal` aborts the in-flight request on the next keystroke: an
  // out-of-order response painting a stale name costs the preview the only thing it
  // has, which is being trustworthy.
  previewNaming: (id: number, branchTemplate: string, prTitleTemplate: string, signal?: AbortSignal): Promise<NamingPreview> =>
    api.post(`/api/devtools/projects/${id}/naming/preview/`,
      { branch_template: branchTemplate, pr_title_template: prTitleTemplate }, { signal })
      .then(r => r.data as NamingPreview),
  updateReasoningBankMode: (id: number, mode: string): Promise<Project> =>
    api.patch(`/api/devtools/projects/${id}/reasoningbank-mode/`, { mode }).then(r => r.data as Project),
  getReasoningBankStats: (id: number): Promise<ReasoningBankStats> =>
    api.get(`/api/devtools/projects/${id}/reasoningbank/stats/`).then(r => r.data as ReasoningBankStats),
  /** `agents`: what its agents do — required (else 409 naming them) when it has any. */
  deleteProject: (id: number, agents?: 'delete' | 'detach'): Promise<void> =>
    api.delete(`/api/devtools/projects/${id}/`, { params: agents ? { agents } : {} }).then(() => undefined),
  getCredentialStatus: (projectId: number): Promise<CredentialStatus> =>
    api.get(`/api/devtools/projects/${projectId}/credentials/`).then(credentialStatus),
  putCredentials: (
    projectId: number,
    // provider_keys is PARTIAL per provider server-side: a non-blank value sets that
    // provider's key, a blank one clears it, an absent one is left alone — so one
    // vendor can be added without resending the others.
    data: {
      // R292/R291: REVOKE a credential, by integration id ('github' / 'anthropic'). A
      // whole revocation — the backend deletes the connection rows holding it, which since
      // Step 6b is the only place it lives. Sending a blank secret does NOT do this: every
      // writer is guarded on non-blank, which is why before `clear` existed no endpoint on
      // either plane could remove these at all.
      clear?: string[]
      // The project's own Anthropic CONNECTION. GitHub is the workspace's (R617): this route
      // refuses a token for it.
      anthropic_key?: string
      // The Claude subscription token. Storing one does not switch the project to it.
      claude_oauth_token?: string
      github_repo?: string
      provider_keys?: Record<string, string>
      // Local only: which Claude credential runs use when both are held.
      claude_auth?: 'subscription' | 'key'
    },
  ): Promise<CredentialStatus> =>
    api.put(`/api/devtools/projects/${projectId}/credentials/`, data).then(credentialStatus),
  /** AI providers → Check now: one unbilled vendor call; the answer lands in `provider_checks`. */
  checkCredential: (projectId: number, vendor: string): Promise<CredentialStatus> =>
    api.post(`/api/devtools/projects/${projectId}/credentials/check/`, { vendor }).then(credentialStatus),
  revalidateCredentials: (projectId: number): Promise<CredentialStatus> =>
    api.post(`/api/devtools/projects/${projectId}/credentials/revalidate/`, {}).then(credentialStatus),
  // Per-project app-env. GET returns KEY NAMES only (values never leave the box).
  // PUT is a server-side MERGE/UPSERT: `env` keys are added/overwritten, `remove` keys are
  // deleted, every other stored key is left untouched — so the client changes ONE var
  // without ever reading back a stored value. A bad key rejects the write (422, name in
  // `detail`).
  getAppEnv: (projectId: number): Promise<AppEnvStatus> =>
    api.get(`/api/devtools/projects/${projectId}/app-env/`).then(r => r.data as AppEnvStatus),
  updateAppEnv: (
    projectId: number,
    env: Record<string, string>,
    remove?: string[],
  ): Promise<AppEnvStatus> =>
    api.put(`/api/devtools/projects/${projectId}/app-env/`, { env, remove: remove ?? [] })
      .then(r => r.data as AppEnvStatus),
  removeAppEnvKey: (projectId: number, key: string): Promise<AppEnvStatus> =>
    api.put(`/api/devtools/projects/${projectId}/app-env/`, { env: {}, remove: [key] })
      .then(r => r.data as AppEnvStatus),
}
