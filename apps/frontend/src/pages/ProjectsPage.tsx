import { useState, useEffect, useCallback } from 'react'
import type { ReactNode } from 'react'
import { useNavigate, useLocation } from 'react-router-dom'
import { Box, Flex, Grid, Text, Heading, Button } from '@varic/ui'
import PageShellSimple from '../design-system/components/PageShellSimple'
import { WarningBox, WarningLive } from '../components/WarningBox'
import { devtoolsService } from '../services/devtoolsService'
import type { Project } from '../services/devtoolsService'
import { githubService } from '../services/githubService'
import { connectionService } from '../services/connectionService'
import type { EndpointIn } from '../services/endpointTypes'
import { isLocalDesktopRunner } from '../utils/runnerStatus'
import { agentsAsked, agentsUpFront } from '../utils/cloudProjects'
import type { AgentsChoice, Removal } from '../utils/cloudProjects'
import { NEW_PROJECT, openProjectUrl } from '../utils/deepLink'
import { credentialCaveatState, githubCaveat, mergeCaveats, shellCaveat } from '../utils/routeCaveat'
import { extractError } from '../utils/apiError'
import { GITHUB_REASONS } from '../utils/githubReturn'
import { storeCreateExtras } from './ProjectsPage/createExtras'
import type { AiScope } from './ProjectsPage/ProjectModal/aiScope'
import { ProjectCard } from './ProjectsPage/ProjectCard'
import { ProjectModal } from './ProjectsPage/ProjectModal'
import { DeleteProjectModal } from './ProjectsPage/DeleteProjectModal'
import { SkeletonCard } from './ProjectsPage/SkeletonCard'
import { EmptyState } from './ProjectsPage/EmptyState'
import { SLACK_REASONS } from '../utils/slackReturn'

export { ProjectCard }

// Reason codes minted by the Slack OAuth callback live in utils/slackReturn.ts (shared with the
// Integrations tab, where the install now returns). Module scope keeps the effect's deps empty.
// The same, for the GitHub App callback, is `GITHUB_REASONS` in utils/githubReturn.ts — shared
// with the page a desktop-started flow reads its refusal on.

// A new project's variables, vendor keys and server are written after the create, to the
// project or — "Use this AI for the whole workspace" — to the workspace: `createExtras.ts`.

/** `embedded`: drawn as the workspace shell's Projects tab, inside its page chrome. */
export default function ProjectsPage({ embedded = false }: { embedded?: boolean }) {
  const navigate = useNavigate()
  // A deep link that arrived without a project is waiting in this page's URL — creating
  // the project it was asking for resumes it, exactly like picking an existing one.
  const { pathname, search, state } = useLocation()
  const [projects, setProjects] = useState<Project[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [modalOpen, setModalOpen] = useState(false)
  // The project being edited. A STABLE object for as long as it is: the panel resets its fields
  // whenever this changes, and a re-render during a slow save must not wipe a typed name.
  const [editing, setEditing] = useState<{ id: number; name: string; github_repo: string } | null>(null)
  const [removing, setRemoving] = useState<Project | null>(null)
  // The delete that is in flight. Its answer belongs to IT: the dialog can be closed and
  // opened on another project before the server replies.
  const [busy, setBusy] = useState<typeof removing>(null)
  // The server's ask when the project has agents: delete them with it, or keep them.
  const [agentsAsk, setAgentsAsk] = useState<Removal | null>(null)
  // A CHANNEL OF ITS OWN, and not `error`, because it describes a create that WORKED.
  // The grid and the empty state are both gated on `!error`, so routing a durability
  // caveat there rendered a page holding one red sentence and nothing else — the
  // user's other projects included — for the one create that most needed explaining.
  const [caveat, setCaveat] = useState<string | null>(null)

  // `loading` is the first read only: a refetch after create, delete or rename keeps the
  // cards on screen instead of flashing the skeleton.
  const fetchProjects = useCallback(() => {
    devtoolsService.listProjects()
      .then(data => { setProjects(data); setError(null); setLoading(false) })
      .catch(() => { setError('Failed to load projects'); setLoading(false) })
  }, [])
  const retry = () => { setError(null); setLoading(true); fetchProjects() }

  useEffect(() => { fetchProjects() }, [fetchProjects])
  // The workspace changed under the page (the desktop shell says so): read again, in place.
  useEffect(() => {
    const quiet = () => { devtoolsService.listProjects().then(setProjects).catch(() => {}) }
    return window.varic?.onCloudChanged?.(quiet)
  }, [])

  const renameProject = (id: number, name: string, repo: string) => devtoolsService.updateProject(id, name, repo)
    .then(() => { fetchProjects(); return '' }, e => extractError(e, 'Failed to update project'))
  const deleteProject = (id: number, agents?: AgentsChoice): Promise<Removal> => devtoolsService.deleteProject(id, agents)
    .then(() => {
      // Desktop shell only (bridge absent on web): the shell stops that project's runner.
      // Fire-and-forget — a bridge failure must never break the delete UX.
      window.varic?.projectDeleted?.(id)?.catch(() => {})
      fetchProjects()
      return { sentence: '', agents: null }
    }, e => agentsAsked(e) ?? { sentence: 'Failed to delete project', agents: null })

  // One toast line, several producers (the OAuth returns, the build link below); whichever set
  // it, it clears itself after 8s.
  const [notice, setNotice] = useState<string | null>(null)
  useEffect(() => {
    if (!notice) return
    const t = setTimeout(() => setNotice(null), 8000)
    return () => clearTimeout(t)
  }, [notice])

  // "Add to Slack" OAuth lands here with ?slack=connected|error[&reason=<code>] —
  // toast + clear it. The reason codes are the callback's own guard names: "please try
  // again" was the only thing this ever said, and for the two failures a retry cannot
  // fix (a stale workspace binding, connecting a project you don't own) it sent people
  // round the same loop forever.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const s = params.get('slack')
    if (!s) return
    const reason = params.get('reason') || ''
    setNotice(s === 'connected'
      ? '✓ Slack connected. Invite @varic to a channel, then mention it there.'
      : SLACK_REASONS[reason] || 'Slack didn’t finish connecting — please try again.')
    const url = new URL(window.location.href)
    url.searchParams.delete('slack')
    url.searchParams.delete('reason')
    window.history.replaceState({}, '', url.toString())
  }, [])

  // "Connect GitHub" lands here the same way, with ?github=connected|pending|error[&reason=].
  // PENDING GETS ITS OWN SENTENCE and is not folded into either of the others: the user did
  // everything right and still cannot push, and an "✓ connected" toast over that state is the
  // wizard's lie moved to the list (plan §8 R-1).
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const g = params.get('github')
    if (!g) return
    // A POPUP, not this tab. On web `Connect GitHub` opens the consent screen in a named
    // window (`hooks/githubConsent.ts`) so the create wizard survives; the callback lands
    // HERE, inside that popup, same-origin. Its whole job is done — the surface that started
    // the flow is polling in the opener and reads the grant from the server — so it closes
    // itself rather than leaving a second copy of the app open beside the half-filled form.
    if (window.opener && window.opener !== window) { window.close(); return }
    const reason = params.get('reason') || ''
    setNotice(g === 'connected'
      ? '✓ GitHub connected — pick a repository for a project in its Integrations tab.'
      // NOT "we'll pick it up automatically": nothing pushes an approval to us. What is true
      // is that every read of the grant re-asks GitHub, so the row and its Check again button
      // are where an approval actually surfaces.
      : g === 'pending'
        ? 'GitHub is waiting for an admin to approve Varic for that organisation. Open a project’s Integrations tab and press Check again once they have.'
        : GITHUB_REASONS[reason] || 'GitHub didn’t finish connecting — please try again.')
    const url = new URL(window.location.href)
    url.searchParams.delete('github')
    url.searchParams.delete('reason')
    // The callback echoes the project the flow started from. Dropped rather than navigated
    // to: this page is where the wizard lives, and yanking someone into a project mid-create
    // would throw away the form they were filling in.
    url.searchParams.delete('project_id')
    window.history.replaceState({}, '', url.toString())
  }, [])

  const handleModalSubmit = (name: string, githubRepo: string, githubToken?: string, anthropicKey?: string, rulebookEnabled?: boolean, harnessId?: string, oauthToken?: string, folderPath?: string, appEnv?: Record<string, string>, providerKeys?: Record<string, string>, githubConnectId?: string, setupEnabled?: boolean, modelAccess?: string, myModel?: EndpointIn, aiScope: AiScope = 'project', workspaceId?: number) => {
    // Desktop: the project folder is ALREADY chosen + validated in the modal (5e);
    // add-project just creates with `folderPath` (no dialog). Failures are RETURNED so
    // the modal renders them INLINE — they no longer leak to this page. The local
    // binding survives only to narrow the bridge type for the call below.
    const bridge = window.varic
    if (editing) {
      return renameProject(editing.id, name, githubRepo).then((sentence) => {
        if (sentence) return { ok: false, error: sentence }
        handleCloseModal()
        return { ok: true }
      })
    }
    // The workspace's AI (R616): Claude's key and plan skip the shell's create and are written
    // with the other keys below; a sign-in parked in the shell goes to the workspace by id. Every
    // write goes to the workspace THE PROJECT WAS CREATED IN — named to the shell, which creates
    // it there; on the web, the create's own answer.
    const toWorkspace = aiScope === 'workspace'
    if (isLocalDesktopRunner() && bridge) {
      const sent = modelAccess ? { model_access: modelAccess, anthropic_key: toWorkspace ? undefined : anthropicKey } : {}
      const home = toWorkspace ? workspaceId : undefined
      return bridge
        .addProject({
          name, harness_id: harnessId, oauth_token: toWorkspace ? undefined : oauthToken, folderPath, app_env: appEnv,
          provider_keys: toWorkspace ? undefined : providerKeys, rulebook_enabled: rulebookEnabled, setup_enabled: setupEnabled,
          workspace_id: home, ...sent,
        })
        .then(async (res) => {
          if (res.canceled) return { ok: false }
          if (!res.ok) return { ok: false, error: res.error || 'Failed to create project' }
          // The app's backend keeps a project's variables and vendor keys itself, and the
          // shell's create channel carries neither: they are stored here, over the API,
          // once there is a project to store them on.
          const unsaved = res.project ? await storeCreateExtras(res.project.id, {
            appEnv, providerKeys, myModel,
            ...(toWorkspace ? { anthropicKey, oauthToken, harnessId, claudeLost: res.warning_kind === 'credential' } : {}),
          }, aiScope, home ?? null) : null
          const left = mergeCaveats(
            shellCaveat(res.warning, res.warning_kind, !!(oauthToken || sent.anthropic_key)), unsaved)
          setModalOpen(false)
          fetchProjects()
          // A create that worked with something left unsaved. An annotation on a success, so it never
          // short-circuits — the create that carries a caveat still lands the user in
          // the project they just made, exactly like every other one.
          if (left) setCaveat(left.parts.join(' '))
          // …and it RIDES THE NAVIGATION, because setting the state above and routing
          // away in the same commit unmounts this page before the box below can paint:
          // rendered here, the caveat is only ever seen on the `!res.project` path.
          // DevToolsPage reads it off location.state and clears the entry.
          if (res.project) navigate(openProjectUrl(res.project.id, search), { state: credentialCaveatState(left) })
          return { ok: true }
        })
        .catch(() => ({ ok: false, error: 'Failed to create project' }))
    }

    return devtoolsService.createProject(
      name, githubRepo, toWorkspace ? undefined : anthropicKey, rulebookEnabled, appEnv,
      toWorkspace ? undefined : providerKeys, harnessId, setupEnabled, modelAccess,
    )
      .then((project) => {
        setModalOpen(false)
        // "My model", on this plane: the same post-create write the desktop path makes — and the
        // keys too, when their home is the workspace rather than the create body.
        const served = storeCreateExtras(project.id, {
          myModel, ...(toWorkspace ? { providerKeys, anthropicKey, harnessId } : {}),
        }, aiScope, project.workspace_id ?? null)
        // GITHUB IS THE WORKSPACE'S (R617), so the wizard's GitHub is saved through the
        // workspace's own routes once the project names its workspace — never in the create
        // body. A pasted token becomes the workspace's connection; a GitHub connect becomes
        // the workspace's grant (`useGrant`), and `linkRepo` then checks the picked repo is one
        // it covers. A failure rides the navigation as a caveat: the create itself worked.
        const github = githubToken
          ? connectionService.create({
            project_id: project.id, integration: 'github', name: 'GitHub', secrets: { token: githubToken },
          })
          : githubRepo && githubConnectId
            ? githubService.useGrant(githubConnectId, project.id).then(() => githubService.linkRepo(project.id, githubRepo))
            : null
        const linked = github
          ? github.then(() => null).catch(e => githubCaveat(
            'GitHub wasn’t connected: '
            + extractError(e, 'the workspace’s GitHub could not be saved.')
            + ' Open Integrations to connect GitHub or paste a token.',
          ))
          : Promise.resolve(null)
        return Promise.all([linked, served]).then(([caveat, unsaved]) => {
          // F3: auto-open the freshly created project so the user lands in its
          // board — no invisible "now select it" step.
          navigate(openProjectUrl(project.id, search), { state: credentialCaveatState(mergeCaveats(caveat, unsaved)) })
          return { ok: true }
        })
      })
      .catch(e => ({ ok: false, error: extractError(e, 'Failed to create project') }))
  }

  const handleOpenCreateModal = () => {
    setEditing(null)
    // The caveat belongs to the create that produced it. `error` was never cleared
    // anywhere in this file and outlived its cause; this channel does not inherit that.
    setCaveat(null)
    setModalOpen(true)
  }

  // "Add a project" elsewhere lands here with the window asked for: opened once, then forgotten.
  const asked = (state as Partial<typeof NEW_PROJECT> | null)?.newProject === true
  useEffect(() => {
    if (!asked) return
    setModalOpen(true)
    navigate(pathname + search, { replace: true, state: null })
  }, [asked, navigate, pathname, search])

  const openEdit = (project: Project) => {
    setEditing({ id: project.id, name: project.name, github_repo: project.github_repo })
    setModalOpen(true)
  }

  const handleCloseModal = () => {
    setModalOpen(false)
    setEditing(null)
  }

  const handleDeleteConfirm = (agents?: AgentsChoice) => {
    if (!removing) return
    const asked = removing
    setBusy(asked)
    void deleteProject(asked.id, agents).then(({ sentence, agents: ask }) => {
      setBusy(now => (now === asked ? null : now))
      if (ask) return setAgentsAsk({ sentence, agents: ask })
      // A delete that failed keeps its dialog and says so on the page.
      if (sentence) return setError(sentence)
      setRemoving(now => (now === asked ? null : now))
    })
  }

  const Frame = embedded ? EmbeddedFrame : PageShellSimple
  return (
    <Frame>
      {notice && (
        <Box position="fixed" top="16px" left="50%" transform="translateX(-50%)" zIndex={1000}
          bg="bg.surface" border="1px solid" borderColor="border.default" borderRadius="10px"
          px="16px" py="10px" boxShadow="lg" maxW="90vw">
          <Text fontSize="13px" color="fg.default">{notice}</Text>
        </Box>
      )}
      {/* Page sub-header — the global chrome (varic logo, nav links, Debug, theme,
          version, logout) now lives in the shared Nav above, same as inside a project. */}
      <Flex bg="bg.surface" borderBottom="1px solid" borderColor="border.default" px="28px" py="16px" justify="space-between" align="center" flexShrink={0}>
        <Box>
          <Heading level={2} fontSize="22px">Projects</Heading>
          <Text textStyle="caption" color="fg.muted">Code your agents and chats work on.</Text>
        </Box>
        {projects.length > 0 && <Button onClick={handleOpenCreateModal}>+ New project</Button>}
      </Flex>

      <ProjectModal
        isOpen={modalOpen}
        onClose={handleCloseModal}
        onSubmit={handleModalSubmit}
        initialValues={editing ?? undefined}
      />

      {/* Scrollable listing — PageShellSimple is a fixed-height, overflow-hidden shell,
          so the project grid needs its own scroll container. */}
      <Box flex="1" minHeight="0" overflowY="auto" bg="bg.canvas" layerStyle="ground" px="28px" py="16px">
        {error && (
          <Flex align="center" gap="8px">
            <Text textStyle="bodySmall" color="danger.solid">{error}</Text>
            <Button variant="link" onClick={retry}>Try again</Button>
          </Flex>
        )}
        {/* POLITE, not assertive, and the region is mounted with the page rather than
            with the caveat.

            Politeness: this annotates a create that WORKED. Nothing here is
            time-sensitive and there is nothing to do about it now — the credential is
            live, only next boot is at risk — so it does not meet the bar for an
            assertive interrupt, and the create it annotates ends in a route change
            whose own announcement an interrupt would talk over. (The box's old
            default was `alert`; it was the only caller taking that default.)

            Mounting: `role` has to be in the accessibility tree BEFORE the words
            arrive, so the region sits outside the `{caveat && …}`. Margin stays on the
            inner Box — an empty region must add no space. */}
        <WarningLive announce="status">
          {caveat && (
            <Box mb="16px">
              <WarningBox title="Created — one thing didn’t save to disk" body={caveat} />
            </Box>
          )}
        </WarningLive>
        {loading && !error && (
          <Grid role="status" aria-busy="true" aria-label="Loading projects"
            gridTemplateColumns="repeat(auto-fill, minmax(280px, 1fr))" gap="20px">
            {[0, 1, 2].map(i => <SkeletonCard key={i} index={i} />)}
          </Grid>
        )}
        {!loading && !error && projects.length === 0 && (
          <EmptyState onNewProject={handleOpenCreateModal} />
        )}
        {!loading && !error && projects.length > 0 && (
          <Grid gridTemplateColumns="repeat(auto-fill, minmax(280px, 1fr))" gap="20px">
            {projects.map(project => (
              <ProjectCard
                key={project.id}
                project={project}
                onEdit={openEdit}
                onDelete={() => { setAgentsAsk(agentsUpFront(project)); setRemoving(project) }}
              />
            ))}
          </Grid>
        )}

        <DeleteProjectModal
          target={removing && { name: removing.name }}
          deleting={busy !== null && busy === removing}
          agents={agentsAsk}
          onCancel={() => { setRemoving(null); setAgentsAsk(null) }}
          onConfirm={handleDeleteConfirm}
        />
      </Box>
    </Frame>
  )
}

function EmbeddedFrame({ children }: { children: ReactNode }) {
  return <Flex direction="column" flex="1" minHeight="0">{children}</Flex>
}
