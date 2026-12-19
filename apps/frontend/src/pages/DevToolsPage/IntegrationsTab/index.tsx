// Integrations — THE one surface for the workspace's connections (R291, R294, R562). Connected
// once, they serve every project in it and its project-less agents and chats. Opened for a
// project, it lists the workspace's rows and any the project still holds of its own.
//
// THREE GROUPS, A DOOR EACH, NO CATALOG OF ITS OWN. Every connected row sits under the
// thing that USES it — Used by varic / Sources / Databases — decided by `groups.ts`, never
// by hand. Used by varic is two fixed slots (GitHub, Slack); model accounts live in Settings → AI providers:
// exactly one each, and each slot is its own door. Databases has one add button; Sources has
// that button and a LINK beside it (`groups.ts`): the by-address form, and Browse — the list
// of servers the engine's registry serves, each opening the same form pre-filled — only
// what can be used belongs here, so a card exists exactly when a preset file does.
//
// THE CONSTRAINT ON EVERY WORD HERE IS BREVITY. A previous version explained itself in
// paragraphs and was rejected for it. Reasoning lives in comments like this one; the
// screen says the facts.
import { PROVIDER_INTEGRATIONS } from '../../../providers/registry'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Box, Button, Text, toaster } from '@varic/ui'
import { connectionService } from '../../../services/connectionService'
import type { ConnectionScope } from '../../../services/connectionService'
import { useActiveWorkspaceId } from '../../../hooks/useActiveWorkspaceId'
import { isAppBackendHost } from '../../../utils/runnerStatus'
import { slackReturnSentence } from '../../../utils/slackReturn'
import type { Connection } from '../../../services/connectionTypes'
import { devtoolsService } from '../../../services'
import type { CredentialStatus } from '../../../services/devtoolsService'
import { fetchIntegrationsCatalog } from '../../../services/integrationsCatalog'
import type { IntegrationsCatalog } from '../../../services/integrationsCatalogTypes'
import { CATALOG_BY_ID, DATABASE_DOOR, IDENTITY_SLOTS, cardOf, engineList, focusedSlot } from './catalog'
import type { CatalogEntry, IdentitySlotDef } from './catalog'
import { actsCaveat } from './conflictCopy'
import {
  CLEARABLE, checkPath, findConflict, legacyFor, orphanKeyNote, projectKeySlot, recordState,
  savedNote, soleSolidButton, stampsOf, statusLabel,
} from './credentialState'
import type { CheckDoor } from './credentialState'
import { WriteRefused, failureText, writeByAddress, writeConnection } from './install'
import { listRows } from './rows'
import { useSignInConnect, useSignInLanding } from './useSignIn'
import { AddDialog } from './AddDialog'
import type { Door } from './AddDialog'
import { BrowseDialog } from './BrowseDialog'
import { ConflictCard } from './ConflictCard'
import { ConnectionGroups } from './ConnectionGroups'
import { groupOf } from './groups'
import type { Group } from './groups'
import { useConnectionActions } from './useConnectionActions'
import { PageSkeleton } from '../PageSkeleton'

interface IntegrationsTabProps {
  /** null: the workspace's Integrations (the active workspace). */
  projectId: number | null
  /** A LOCAL desktop project. REQUIRED — it decides which Anthropic credential exists at
   *  all, and a defaulted-false would offer a cloud API key on a machine that runs on a
   *  subscription. */
  isLocal: boolean
  /** `?section=` deep link. `credentials` is the retired Settings section: it lands here,
   *  focused on GitHub, rather than 404ing on a screen that no longer exists. */
  initialSection?: string
  /** Opens on the issue trackers, at the one these words name (an agent's tracker need). */
  tracker?: string
  /** What the workspace's page calls its scope; the workspace's name when absent. */
  scopeName?: string
}

export default function IntegrationsTab({ projectId: project, isLocal, initialSection, tracker, scopeName }: IntegrationsTabProps) {
  const workspaceId = useActiveWorkspaceId()
  const scope = useMemo<ConnectionScope | null>(
    () => (project !== null ? project : workspaceId != null ? { workspaceId } : null),
    [project, workspaceId],
  )
  // Only for the calls that still name a project: its credentials, and the local plane's routes.
  const projectId = project ?? undefined
  const here = projectId === undefined ? 'This workspace' : 'This project'
  const [conns, setConns] = useState<Connection[]>([])
  const [status, setStatus] = useState<CredentialStatus | null>(null)
  const [openSlot, setOpenSlot] = useState<string | null>(null)
  const [checking, setChecking] = useState<string | null>(null)
  const [busySlot, setBusySlot] = useState<string | null>(null)
  const [slotError, setSlotError] = useState<Record<string, string>>({})
  const [conflictBusy, setConflictBusy] = useState(false)
  const [conflictError, setConflictError] = useState('')
  // The Sources and Data doors, and a row's Replace: what the add dialog is open for. A
  // slot's own door is `openSlot` above, whose write is `save` rather than `install`.
  const [door, setDoor] = useState<Door | null>(null)
  // Sources' second door, never open with `door`. `at`: the preset whose token form it opens on.
  const [browse, setBrowse] = useState<{ at?: string; tracker?: string } | null>(null)
  useEffect(() => { if (tracker !== undefined) setBrowse({ tracker }) }, [tracker])
  const [doorBusy, setDoorBusy] = useState(false)
  const [doorError, setDoorError] = useState('')
  const [doorNote, setDoorNote] = useState('') // a long save's one line (MongoDB's one-time download)
  // The connection list failed to load. NOT the same as an empty project, and drawing it
  // as one is what invited a user to add a duplicate of a row that is already there.
  const [loadError, setLoadError] = useState(false)
  // The list has answered at least once. Until then no group may say "None yet".
  const [loaded, setLoaded] = useState(false)
  // Only for the `acts` caveat. `acts` names the acting ROW, and a project posting as
  // varic-bot spends an identity that has no row — so the screen has to know which of the
  // two states it is in before it claims anything is acting.
  const [reviewIdentity, setReviewIdentity] = useState<string | null>(null)
  // Only for the scope line at the top of the list. Falls back to "this project" rather than
  // to an empty string: a sentence reading "Everything here belongs to ." is worse than a
  // generic one, and an unreadable project is not licence to name it wrongly.
  const [projectName, setProjectName] = useState('this project')
  // WHERE THIS PROJECT'S RUNS HAPPEN — `Project.execution_mode`, `''` until read. Not what
  // the `isLocal` prop answers: that one also demands the Electron bridge, because the
  // credential it governs is a subscription sign-in only the shell can perform. It decides
  // which doors render (`doorsFor`) and whether a localhost address warns (`addressWarning`).
  const [executionMode, setExecutionMode] = useState('')
  // WHAT THE EXECUTING PLANE RUNS — its database engines and hosted servers (`engineList`), null
  // until it answers. ONE fetch for the tab: every database row's label, mark and "Not supported"
  // and the Engine select read it. A failure leaves it null: rows are taken at their word.
  const [catalog, setCatalog] = useState<IntegrationsCatalog | null>(null)
  const engines = engineList(catalog)
  useEffect(() => {
    if (!scope) return
    let live = true
    fetchIntegrationsCatalog(scope).then(c => { if (live) setCatalog(c) }).catch(() => {})
    return () => { live = false }
  }, [scope])
  const now = Date.now()
  const focus = focusedSlot(initialSection)

  const load = useCallback(() => {
    if (!scope) return
    listRows(scope, workspaceId, cs => { setConns(cs); setLoadError(false); setLoaded(true) })
      .catch(() => { setConns([]); setLoadError(true); setLoaded(true) })
    if (projectId === undefined) {
      // The workspace's page: no project credentials, and its rows are dialled from this backend.
      if (scopeName) setProjectName(scopeName)
      else devtoolsService.listWorkspaces()
        .then(ws => setProjectName(ws.find(w => w.id === workspaceId)?.name || 'this workspace'))
        .catch(() => setProjectName('this workspace'))
      setExecutionMode(isAppBackendHost() ? 'local' : 'cloud')
      return
    }
    devtoolsService.getCredentialStatus(projectId)
      .then(setStatus)
      .catch(() => setStatus(null))
    devtoolsService.getProject(projectId)
      .then(pr => {
        setReviewIdentity(pr.review_identity ?? 'account')
        setProjectName(pr.name || 'this project')
        setExecutionMode(pr.execution_mode ?? '')
      })
      // An unreadable project is not licence to invent an identity: null means "we do not
      // know", and the caveat stays off rather than being asserted on a guess.
      .catch(() => setReviewIdentity(null))
  }, [scope, projectId, workspaceId, scopeName])
  useEffect(() => { load() }, [load])

  const conflict = useMemo(() => findConflict(conns), [conns])
  // SERVED, not re-derived. `acts` is computed by `credentials_core.preference_key`
  // itself on both planes; this screen only reads it. It used to work the order out for
  // itself and got it wrong exactly as the Python side once did — see connectionTypes.ts.
  const rowOf = useCallback(
    (key: string) => conns.find(c => c.integration === key && c.acts) ?? null,
    [conns],
  )

  // The row follows the option being spent and opens that choice. Null until the status
  // says which: the row keeps its old shape.
  // An OpenAI or Gemini key lives on the PROJECT (`projectKeySlot`): such a slot draws no
  // row at all, so a row an older build left behind can never read as a saved key.
  const keySlot = (def: IdentitySlotDef) => projectKeySlot(def.key, status, rowOf(def.key))
  const slotRow = (def: IdentitySlotDef) => (keySlot(def) ? null : rowOf(def.key))
  const slots = IDENTITY_SLOTS.map(def => ({
    def,
    row: slotRow(def),
    state: recordState(slotRow(def), legacyFor(def.key, status, isLocal)),
    note: orphanKeyNote(keySlot(def)),
    formOpen: openSlot === def.key,
    // ONE answer, read by both the menu item and the handler. Computed apart they drift into
    // a `Check now` that is offered and then returns early — which is how the local Claude
    // row came to have no reachable check at all.
    door: checkPath(slotRow(def), {
      key: def.key, isLocal,
      // A token the backend keeps itself (`subscription_set`) has no probe behind
      // `revalidate/`: offering the check there is a button that can only 404.
      credentialSet: Boolean(legacyFor(def.key, status, isLocal)?.set) && !status?.subscription_set,
    }),
  }))
  const solid = soleSolidButton(
    slots.map(s => ({ id: s.def.key, state: s.state, formOpen: s.formOpen })),
    conflict !== null,
  )

  // Every row under the group that uses it — except the row a slot already draws, and a
  // conflict's loser, which the card above draws. A SECOND row of a slot's integration (a
  // Slack install for another workspace) is not hidden: it renders after the slots, where
  // it can be removed.
  const groups = useMemo(() => {
    const drawn = new Set<number | undefined>([
      ...IDENTITY_SLOTS.map(d => conns.find(c => c.integration === d.key && c.acts)?.id),
      findConflict(conns)?.loser.id,
    ])
    const out: Record<Group, Connection[]> = { varic: [], sources: [], data: [] }
    for (const c of conns) if (!drawn.has(c.id) && !PROVIDER_INTEGRATIONS.has(c.integration)) out[groupOf(c)].push(c)
    return out
  }, [conns])

  // WHAT JUST HAPPENED, in one sentence, raised as a toast in the corner (`@varic/ui`).
  // It was a line above the groups until that proved wrong: a sentence at the top of a
  // page reads as a fact about the page, outlives the thing it described, and
  // pushes the list down exactly when the eye is on the row that changed. No state here —
  // the design system owns the queue, the placement and the live region.
  const notify = (text: string) => { if (text) toaster.create({ description: text }) }
  // "Add to Slack" lands back here with ?slack=connected|error[&reason=]: say which, once.
  useEffect(() => {
    const said = slackReturnSentence(window.location.search)
    if (!said) return
    toaster.create({ description: said })
    const url = new URL(window.location.href)
    url.searchParams.delete('slack'); url.searchParams.delete('reason')
    window.history.replaceState({}, '', url.toString())
  }, [])
  const setError = (key: string, text: string) => setSlotError(e => ({ ...e, [key]: text }))
  const announceRow = (name: string, row: Connection) => {
    const { error, validatedAt } = stampsOf(row)
    notify(`${name}: ${statusLabel(recordState(row), { error, validatedAt, now: Date.now() })}`)
  }

  const check = async (def: IdentitySlotDef, door: CheckDoor) => {
    const row = rowOf(def.key)
    if (door === 'none') return
    setChecking(def.key); setError(def.key, '');
    try {
      if (door === 'project' && projectId !== undefined) {
        // The R234 probe: it asks Anthropic and stamps what it hears. We re-read rather than
        // patch a row from the response — the verdict lands on the row server-side (and on
        // `unknown` lands nowhere), so the list is the only honest account of what changed.
        await devtoolsService.revalidateCredentials(projectId)
        load()
        return
      }
      const updated = await connectionService.validate(row!.id, projectId)
      setConns(cs => cs.map(c => (c.id === updated.id ? updated : c)))
      announceRow(def.name, updated)
    } catch {
      setError(def.key, `Couldn't ask ${def.vendor} just now — try again.`)
    } finally {
      setChecking(null)
    }
  }

  // The row an older build wrote for a project-key slot: deleted once the key is where runs
  // read it, or with it. Best effort — a leftover row is inert, never a reason to fail.
  const dropOrphan = (orphan: Connection | null) => (
    orphan ? connectionService.remove(orphan.id, projectId).catch(() => undefined) : Promise.resolve()
  )

  const save = async (def: IdentitySlotDef, values: Record<string, string>) => {
    setBusySlot(def.key); setError(def.key, '');
    const row = rowOf(def.key)
    const held = keySlot(def)
    try {
      if (held && projectId !== undefined) {
        const key = String(values.api_key ?? '').trim()
        if (!key) throw new WriteRefused('API key is required. Paste it and save again.')
        await devtoolsService.putCredentials(projectId, { provider_keys: { [held.vendor]: key } })
        await dropOrphan(held.orphan)
        setOpenSlot(null)
        notify(`${def.name} saved. ${savedNote('stored')}`)
        return
      }
      const { saved, checked } = await writeConnection(
        scope!, CATALOG_BY_ID[def.key], row?.name ?? def.defaultName, values, row,
      )
      setOpenSlot(null)
      const final = checked ?? saved
      setConns(cs => (cs.some(c => c.id === final.id) ? cs.map(c => (c.id === final.id ? final : c)) : [...cs, final]))
      if (checked) announceRow(def.name, checked)
      else notify(`${def.name} saved. ${savedNote(recordState(saved))}`)
    } catch (e) {
      setError(def.key, failureText(e))
    } finally {
      setBusySlot(null)
      load()
    }
  }

  /**
   * REVOKE — one call, because there is one record.
   *
   * GitHub and Claude go through `clear` (both planes 422 any other name); an OpenAI or
   * Gemini key is the project's `provider_keys` entry, dropped by a blank value; every
   * other slot is a plain row, removed the way every row is.
   */
  const removeIdentity = async (def: IdentitySlotDef) => {
    const row = rowOf(def.key)
    const held = keySlot(def)
    if (!CLEARABLE.has(def.key) && !row && !held) return
    setBusySlot(def.key); setError(def.key, '');
    try {
      if (held && projectId !== undefined) {
        // A blank value is the endpoint's own "drop this vendor", on both planes.
        await devtoolsService.putCredentials(projectId, { provider_keys: { [held.vendor]: '' } })
        await dropOrphan(held.orphan)
      } else if (CLEARABLE.has(def.key) && projectId !== undefined) {
        await devtoolsService.putCredentials(projectId, { clear: [def.key] })
      } else await connectionService.remove(row!.id, projectId)
      notify(`${def.name} removed. ${here} has no ${def.vendor} credential.`)
    } catch {
      setError(def.key, 'Could not remove it. The credential is unchanged — try again.')
    } finally {
      setBusySlot(null)
      load()
    }
  }

  const resolve = async (winnerId: number) => {
    if (!conflict) return
    setConflictBusy(true); setConflictError('');
    const kept = winnerId === conflict.winner.id ? conflict.winner : conflict.loser
    try {
      await connectionService.resolveConflict(conflict.loser.id, winnerId, projectId)
      notify(`${kept.name} is now ${here.toLowerCase()}'s only ${conflict.integration} credential.`)
    } catch {
      setConflictError('Could not apply that choice. Both credentials are untouched — try again.')
    } finally {
      setConflictBusy(false)
      load()
    }
  }

  // ── connections ────────────────────────────────────────────────────────────────

  const openDoor = (d: Door) => { setDoorError(''); setDoor(d) }

  const install = async (entry: CatalogEntry, name: string, values: Record<string, string>) => {
    setDoorBusy(true); setDoorError('');
    try {
      const { saved, checked } = await writeConnection(
        scope!, entry, name, values, door?.kind === 'form' ? door.row : null, setDoorNote,
      )
      setDoor(null)
      if (checked) announceRow(name, checked)
      else notify(`${saved.name} saved. ${savedNote(recordState(saved))}`)
    } catch (e) {
      setDoorError(failureText(e))
    } finally {
      setDoorBusy(false)
      load()
    }
  }

  /**
   * Save a server this project gave the ADDRESS of.
   *
   * A different write from `install`: there is no card, no vendor fields and nothing to ask a
   * vendor about, so it lands as `stored` and reads *"Saved — no check for this one"* — the
   * honest sentence, already written. Release 2's check is a real handshake; a token-shaped
   * fake now would be a wrong mental model to unwind on rows customers had already saved.
   */
  const installByAddress = async (name: string, url: string, headers: string, preset = '') => {
    setDoorBusy(true); setDoorError('');
    try {
      const saved = await writeByAddress(scope!, name, url, headers, preset)
      setDoor(null); setBrowse(null)
      // The form closes on save, so the server's plain-http note (R797 §5) rides the notice.
      notify([`${saved.name} saved. ${savedNote(recordState(saved))}`, saved.note].filter(Boolean).join(' '))
    } catch (e) {
      setDoorError(failureText(e))
    } finally {
      setDoorBusy(false)
      load()
    }
  }

  const { startedId, connect: connectSignIn } = useSignInConnect(scope, {
    setBusy: setDoorBusy, setError: setDoorError, load, close: () => { setDoor(null); setBrowse(null) },
  })
  useSignInLanding(conns, loaded, catalog?.presets ?? null)

  const { busyConn, checkingConn, checkConn, setConnEnabled, removeConn } = useConnectionActions({
    projectId, setConns, notify, announceRow, load,
  })

  const conflictVendor = IDENTITY_SLOTS.find(s => s.key === conflict?.integration)?.vendor
    ?? conflict?.integration ?? ''

  // A slot's door and the group doors share ONE dialog. A slot's form writes through `save`
  // (its error lands under the row as well as in the dialog); everything else through
  // `install`.
  const slotDef = IDENTITY_SLOTS.find(s => s.key === openSlot) ?? null
  const dialogDoor: Door | null = slotDef
    ? { kind: 'form', entry: CATALOG_BY_ID[slotDef.key], row: slotRow(slotDef) }
    : door
  if (!scope) return <PageSkeleton />

  return (
    <Box h="100%" overflowY="auto" px="32px" py="24px">
      <Box maxW="720px">

        {loadError && (
          <Box mb="16px">
            <Text textStyle="bodySmall" color="danger.solid" lineHeight="1.5">
              Couldn&rsquo;t load {here.toLowerCase()}&rsquo;s connections. Nothing below is complete
              until it does.
            </Text>
            <Button variant="outline" size="sm" mt="8px" onClick={() => load()}>Try again</Button>
          </Box>
        )}

        {conflict && (
          <ConflictCard
            winner={conflict.winner}
            loser={conflict.loser}
            vendor={conflictVendor}
            actsCaveat={actsCaveat(conflict.integration, reviewIdentity)}
            busy={conflictBusy}
            error={conflictError}
            onResolve={resolve}
          />
        )}

        <ConnectionGroups
          projectName={projectName}
          rows={groups}
          loaded={loaded}
          unavailable={loadError}
          identity={{
            slots,
            solid,
            focused: focus,
            checkingKey: checking,
            busyKey: busySlot,
            errors: slotError,
            unavailable: loadError,
            isLocal,
            projectId,
            slackScope: project !== null ? { project_id: project } : { workspace_id: workspaceId! },
            section: initialSection,
            onChanged: load,
            caveat: actsCaveat('github', reviewIdentity),
            now,
            onOpenForm: (key) => { setOpenSlot(key); setError(key, '') },
            onCloseForm: () => setOpenSlot(null),
            onSave: (def, values) => { void save(def, values) },
            onCheck: (def, door) => { void check(def, door) },
            onRemove: (def) => { void removeIdentity(def) },
          }}
          list={{
            engines,
            presets: catalog?.presets ?? null,
            trackers: catalog?.trackers ?? null,
            checkingId: checkingConn,
            busyId: busyConn,
            now,
            onCheck: (c) => { void checkConn(c) },
            onEdit: (c) => {
              const entry = cardOf(c.integration, c.public_config, engines)
              if (entry) openDoor({ kind: 'form', entry, row: c })
            },
            onRemove: (c) => { void removeConn(c) },
            onSetEnabled: (c, enabled) => { void setConnEnabled(c, enabled) },
            startedId,
            onChanged: load,
            onUseToken: (c) => {
              const preset = c.public_config.preset
              if (typeof preset === 'string' && preset) { setDoorError(''); setBrowse({ at: preset }) }
              else openDoor({ kind: 'form', entry: cardOf(c.integration, c.public_config, engines)!, row: c })
            },
          }}
          executionMode={executionMode}
          onAddSource={() => openDoor({ kind: 'address' })}
          onBrowseSources={() => { setDoorError(''); setBrowse({}) }}
          onAddDatabase={() => openDoor({ kind: 'form', entry: DATABASE_DOOR, row: null })}
        />
      </Box>

      <AddDialog
        door={dialogDoor}
        engines={engines}
        onClose={() => { setDoor(null); setOpenSlot(null) }}
        busy={slotDef ? busySlot === slotDef.key : doorBusy}
        error={slotDef ? (slotError[slotDef.key] ?? '') : doorError} note={slotDef ? '' : doorNote}
        onInstall={(entry, name, values) => {
          if (slotDef) void save(slotDef, values)
          else void install(entry, name, values)
        }}
        onInstallByAddress={(name, url, headers) => { void installByAddress(name, url, headers) }}
        onConnectByAddress={(name, url) => { void connectSignIn({ name, url }) }}
        runsOnThisMachine={executionMode === 'local'}
      />
      <BrowseDialog
        open={!!browse}
        scope={scope}
        rows={conns}
        busy={doorBusy}
        error={doorError}
        runsOnThisMachine={executionMode === 'local'}
        onClose={() => setBrowse(null)}
        onInstallByAddress={(name, url, headers, preset) => { void installByAddress(name, url, headers, preset) }}
        onConnect={(p) => { void connectSignIn({ preset_id: p.id }) }}
        startAt={browse?.at} tracker={browse?.tracker}
      />
    </Box>
  )
}
