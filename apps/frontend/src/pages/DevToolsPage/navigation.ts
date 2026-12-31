// URL-derived navigation for the DevTools shell: which workstream or capability the
// ?stream / ?tab params select, plus the setters that move between them.

import { useEffect } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { WORKSPACE_ONLY_TABS, TEAM_ONLY_TABS, tabsFor, workspaceHref } from './tabs'
import { isAppBackendHost } from '../../utils/runnerStatus'
import type { Tab } from './tabs'

/**
 * `?tab=settings&section=credentials` REDIRECTS to Integrations, and does not 404.
 *
 * R294's negative space: the credential consolidation moved both secrets, and every
 * bookmark, support reply and shipped desktop build that already names the old address is
 * a path someone follows to FIX a credential.
 *
 * LOAD-BEARING as of Step 6a, which is when the pane itself was deleted and `credentials`
 * left the `Section` union. `resolveSection` now falls through to its DEFAULT for an
 * unknown name, so without this the old address does not 404 and does not warn — it opens
 * **Worker**, a plausible wrong pane with no credential on it. Gated by
 * apps/frontend/test/legacy_credentials_redirect.test.mjs, which had to be written for it:
 * nothing was holding this before.
 *
 * Pure, and returns null when there is nothing to do, so the effect below can be a
 * no-op on every other navigation in the app.
 */
function legacyCredentialsRedirect(params: URLSearchParams): URLSearchParams | null {
  if (params.get('tab') !== 'settings' || params.get('section') !== 'credentials') return null
  const next = new URLSearchParams(params)
  next.set('tab', 'integrations')
  next.set('section', 'github')
  return next
}

/**
 * `?tab=models` and `?tab=settings&section=server` REDIRECT to My model, and do not 404.
 *
 * Same shape and same reason as `legacyCredentialsRedirect` above. "Your server" was a Settings
 * section, then the Models tab; both left. Every AI account, My model included, lives in ONE
 * place: Settings › AI providers (a project's own: its Settings › AI, section `providers` too),
 * opened on My model (`open=endpoint`). A project address keeps its project.
 *
 * Gated by apps/frontend/test/models_tab_route.test.mjs.
 */
const MY_MODEL = { tab: 'settings', section: 'providers', open: 'endpoint' }
/** The workspace's My model card: where a project on the workspace's AI finds its server. */
const WORKSPACE_MY_MODEL = `/devtools?${new URLSearchParams(MY_MODEL)}`

function modelsTabRedirect(params: URLSearchParams): URLSearchParams | null {
  const old = params.get('tab') === 'models' || (params.get('tab') === 'settings' && params.get('section') === 'server')
  if (!old) return null
  const next = new URLSearchParams(params)
  for (const [k, v] of Object.entries(MY_MODEL)) next.set(k, v)
  return next
}

/** `?tab=integrations&section=claude` REDIRECTS to Settings → AI providers: every model account
 *  (Claude's subscription or key included) lives there now, and nowhere else. */
function claudeAccountRedirect(params: URLSearchParams): URLSearchParams | null {
  if (params.get('tab') !== 'integrations' || params.get('section') !== 'claude') return null
  const next = new URLSearchParams(params)
  next.set('tab', 'settings')
  next.set('section', 'providers')
  return next
}

/**
 * `?tab=rulebook` REDIRECTS to its Settings section, and does not 404.
 *
 * Same shape and same reason as `modelsTabRedirect` above: Rulebook is a Settings section,
 * not a `Tab`, so the address would otherwise fall back to Chat — a plausible wrong page,
 * and no warning anywhere. Bookmarks and support replies spell it.
 *
 * Gated by apps/frontend/test/rulebook_in_settings.test.mjs.
 */
function rulebookTabRedirect(params: URLSearchParams): URLSearchParams | null {
  if (params.get('tab') !== 'rulebook') return null
  const next = new URLSearchParams(params)
  next.set('tab', 'settings')
  next.set('section', 'rulebook')
  return next
}

/**
 * A project address naming a WORKSPACE tab REDIRECTS to the workspace, and does not open an
 * empty project pane.
 *
 * Same shape and same reason as the redirects above: Agents, Skills, Integrations and Boxes
 * (`runner`) left the project rail when they became the workspace's. Every bookmark, Slack reply and extension link
 * that spells `?project_id=N&tab=agents` names a tab the project no longer has, which would
 * otherwise fall back to the project's chat — a plausible wrong page, and no warning anywhere.
 *
 * `section` rides along (it is the tab's own axis: `integrations&section=github`); everything
 * else is the project's and is dropped with it.
 *
 * Which tabs: `WORKSPACE_ONLY_TABS` (tabs.ts), the workspace rail less what a project address
 * names.
 *
 * Gated by apps/frontend/test/workspace_shell.test.mjs.
 */

function workspaceTabRedirect(params: URLSearchParams): URLSearchParams | null {
  const tab = params.get('tab')
  if (!params.get('project_id') || !tab) return null
  const section = params.get('section')
  if (!(WORKSPACE_ONLY_TABS as string[]).includes(tab)) return null
  const next = new URLSearchParams({ tab })
  if (section) next.set('section', section)
  return next
}

/** `?tab=team&section=privacy` REDIRECTS to the workspace's Settings, where Privacy lives. A project
 *  is dropped: its own Settings have no Privacy. */
function privacyRedirect(params: URLSearchParams): URLSearchParams | null {
  if (params.get('tab') !== 'team' || params.get('section') !== 'privacy') return null
  return new URLSearchParams({ tab: 'settings', section: 'privacy' })
}

/** A personal workspace has no Workers or Teams & account page: their addresses open the Settings
 *  section that answers the same question. */
function personalTabRedirect(params: URLSearchParams, personal: boolean): URLSearchParams | null {
  const tab = params.get('tab')
  if (!personal || !(TEAM_ONLY_TABS as (string | null)[]).includes(tab)) return null
  return new URLSearchParams({ tab: 'settings', section: tab === 'runner' ? 'computer' : 'general' })
}

/**
 * A URL param naming a ROW BY ID — the id, or null. One rule for every such param on this
 * page, because there was one and it was applied to `run` only.
 *
 * `parseInt` ALONE IS NOT A PARSE. `?project_id=abc` answered NaN, and NaN is not null: the
 * "no project picked" bounce in DevToolsPage tests `=== null` and never fired, `projectId ?? 0`
 * does not catch NaN either, and the tabs spent the session issuing `…/projects/NaN/…`
 * requests that 422 — the pane parked on its error state permanently.
 *
 * Zero goes too. No row in either plane has id 0, so `?project_id=0` is a request for nowhere
 * that looks like a request for somewhere; the shell's `?? 0` fallback made that spelling
 * reachable by accident, which is exactly what it must not be.
 *
 * A value that cannot name a row must be ABSENT, not a number-shaped thing that reads as one.
 */
function idParam(raw: string | null): number | null {
  if (raw === null || !/^\d+$/.test(raw)) return null
  const n = parseInt(raw, 10)
  return n > 0 ? n : null
}

function useDevToolsNav() {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const projectId = idParam(searchParams.get('project_id'))
  // The project list has its own route (utils/deepLink.ts carries a pick's ask on it); it is
  // the workspace shell's Projects tab whatever its query says.
  const onProjectList = useLocation().pathname.replace(/\/+$/, '') === '/devtools/projects'

  // Navigation: ?stream=<id> → a workstream; anything else → a capability. NO PARAMS is AI Chat,
  // in a project and in a workspace alike, so a landing never has to read anything first.
  // ?conv=<id> additionally opens that conversation (consumed once).
  const streamParam = searchParams.get('stream')
  const rawTab = searchParams.get('tab')
  // `tabsFor`, not the rail: a tab is reachable when it has a panel, not when it has a rail
  // icon (`setup` has an address and no icon). Which panels exist depends on whether a
  // project is open — workspace and project each have their own.
  const capabilityTab: Tab = onProjectList ? 'projects'
    : tabsFor(projectId).includes(rawTab as Tab) ? (rawTab as Tab)
    : 'chat'
  const inRoom = streamParam !== null
  // Not in a room ⇒ in a capability, always: an unreadable or absent ?tab falls back to
  // 'chat' above rather than to nothing.
  const inCapability = !inRoom
  const selectedStream = idParam(streamParam)
  // ?run=<id> deep-links to one workflow RUN inside the Workflows capability. It is what
  // the Chrome extension's `See the build ↗` opens: the run detail was React state reached
  // by clicking, so a build had no address at all. `idParam` because a `?run=abc` must open
  // the Workflows tab, never a request for run NaN — this was the ONE param that got that
  // right, and the rule now lives one place up rather than here.
  const runParam = idParam(searchParams.get('run'))
  // ONE effect, added here rather than in the page, because the address has to be fixed
  // before anything reads it — a component that rendered the old pair first would paint
  // the retired section for a frame.
  useEffect(() => {
    const redirect = legacyCredentialsRedirect(searchParams)
      ?? modelsTabRedirect(searchParams)
      ?? claudeAccountRedirect(searchParams)
      ?? rulebookTabRedirect(searchParams)
      ?? workspaceTabRedirect(searchParams)
      ?? personalTabRedirect(searchParams, isAppBackendHost())
      ?? privacyRedirect(searchParams)
    if (redirect) setSearchParams(redirect, { replace: true })
  }, [searchParams, setSearchParams])

  const selectStream = (id: number) => setSearchParams(p => { const n = new URLSearchParams(p); n.set('stream', String(id)); n.delete('tab'); n.delete('conv'); return n }, { replace: true })
  // `section` deep-links inside a capability (Settings' section rail). It is dropped on
  // every plain capability switch so a stale one can't follow the user to the next tab.
  // `run` is dropped alongside `section` and for the same reason: a deep link consumed on
  // arrival must not follow the user to the next tab and re-open a run they navigated away
  // from.
  // In the workspace a capability is an ADDRESS (the project list has its own route), so it
  // navigates; in a project it rewrites the query, keeping project_id — except a workspace
  // tab on the project rail (Teams & account), which goes to the workspace's page.
  // `models` is My model in AI providers now: asked for by name (the checklist),
  // it goes straight there rather than through the address redirect.
  const selectCapability = (t: Tab, section?: string) => t === 'models'
    ? (projectId === null ? navigate(WORKSPACE_MY_MODEL, { replace: true })
      : setSearchParams(p => { const n = capabilityParams(p, 'settings', MY_MODEL.section); n.set('open', MY_MODEL.open); return n }, { replace: true }))
    : projectId === null || WORKSPACE_ONLY_TABS.includes(t)
      ? navigate(workspaceHref(t, section), { replace: true })
      : setSearchParams(p => capabilityParams(p, t, section), { replace: true })
  // Leave the open workstream for the Workstreams tab.
  const goHome = () => setSearchParams(p => { const n = new URLSearchParams(p); n.set('tab', 'streams'); n.delete('stream'); n.delete('conv'); return n }, { replace: true })
  const leaveProject = () => navigate(workspaceHref('projects'))

  return {
    navigate, searchParams, setSearchParams, projectId, streamParam, capabilityTab,
    inRoom, inCapability, selectedStream, runParam,
    selectStream, selectCapability, goHome, leaveProject,
  }
}

/** The params that open capability `t` (and `section` inside it) from `p`. */
function capabilityParams(p: URLSearchParams, t: Tab, section?: string): URLSearchParams {
  const n = new URLSearchParams(p)
  n.set('tab', t); n.delete('stream'); n.delete('run'); n.delete('origin'); n.delete('open')
  if (section) n.set('section', section); else n.delete('section')
  return n
}

/** Opens where the scope's model is chosen — a project's Settings → AI, or Workspace settings →
 *  Model — from any surface that refuses with "No AI chosen". */
function useOpenModel(): () => void {
  const [, setSearchParams] = useSearchParams()
  return () => setSearchParams(p => capabilityParams(p, 'settings', p.get('project_id') ? 'providers' : 'model'), { replace: true })
}

export {
  useDevToolsNav, useOpenModel, claudeAccountRedirect, legacyCredentialsRedirect,
  modelsTabRedirect, rulebookTabRedirect, personalTabRedirect, privacyRedirect, workspaceTabRedirect, WORKSPACE_MY_MODEL,
}
