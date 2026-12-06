// The mode roster and the model catalog — the two derivations the composer, the
// blank screen and the send path all read from. Two hooks rather than one so
// index.tsx keeps calling them from their original slots (the roster's
// self-disarm effect ran BEFORE the catalog fetch, and still does).
//
// Bodies are the pre-split code, unchanged.

import { useEffect, useMemo, useState } from 'react'
import { devtoolsService } from '../../../services'
import { connectedProvidersFrom, rowFor, validPick } from '../../../components/ModelPicker'
import { toCatalogModels } from '../../../components/modelCatalog'
import { chatRuntimes } from '../../../components/runnableRuntimes'
import { useConnectProvider } from '../../../components/ConnectProvider'
import { heldProviders, teamServerHeld } from '../../../components/ConnectProvider/held'
import { hasTeamBridge } from '../../../services/teamService'
import { chatModes, isGeneralChat } from './modes'
import type { ChatState } from './chatState'
import type { ChatMode, MicProps } from './types'
import { withTeam, withTeamServer } from '../../../utils/keyLookup'
import type { KeySource } from '../../../utils/keyLookup'
import { useCloudEpoch } from '../../../hooks/useCloudEpoch'

// `sources` null: not answered yet, so a pick is not judged against it. `linked`: the server
// names the team's workspace -- in the desktop app, its backend holds the team's pass.
interface KeySources { sources: Record<string, KeySource> | null; ws: string; linked: boolean }
const NO_SOURCES: KeySources = { sources: null, ws: '', linked: false }

interface ModeRosterArgs {
  selectedModel: string
  chatDefaultModel: string | undefined
  catalog: ChatState['catalog']
  streamId: MicProps['streamId']
  mode: ChatMode | null
  setMode: ChatState['setMode']
}

function useModeRoster({
  selectedModel, chatDefaultModel, catalog, streamId, mode, setMode,
}: ModeRosterArgs) {
  // The model this chat will ACTUALLY send on — an explicit pick when there is one,
  // otherwise the server-resolved project default. undefined = unknown (the catalog hasn't
  // loaded, or a BYO row), which chatModes treats as armable.
  const sendingRow = useMemo(() => {
    const id = selectedModel || chatDefaultModel
    return id ? rowFor(catalog, id) : undefined
  }, [selectedModel, chatDefaultModel, catalog])

  // WHICH CHAT THIS IS, decided once here and handed to every surface that scopes itself
  // (the roster below, the blank screen, the composer's "+" menu, the working strip). A
  // second `streamId == null` in a view is how half the pane would come to think it was
  // somewhere else.
  const isGeneral = isGeneralChat(streamId)

  // THE roster, derived once and handed to every surface that renders it (the composer's
  // chips, the empty state's buttons) and to the disarm effect below. It used to be
  // computed here for the disarm and again inside Composer for the chips, which already
  // disagreed: this copy passed modelName '' and produced a reason naming no model. One
  // derivation, so "can Review run here" has exactly one answer.
  const modeChips = useMemo(() => chatModes({
    isGeneral,
    modelName: sendingRow?.name ?? '', modelRuntime: sendingRow?.runtime ?? '',
  }), [isGeneral, sendingRow])

  // A sticky mode that stopped being armable DISARMS itself. The roster moves under the
  // user — leaving a stream for General empties it — and a chip that survived that would
  // ride the next send into a pre-stream 400 for a condition the UI could already see.
  // Written against the roster rather than against a mode name, so a future conditional
  // mode is covered by construction.
  useEffect(() => {
    if (!mode) return
    if (!modeChips.some(c => c.mode === mode && c.armable)) setMode(null)
  }, [mode, modeChips])

  // Handed out as well as used here. It is "the model this send runs on", and the
  // attachment tray needs the SAME answer the mode roster is derived from — a second
  // `catalog.find(selectedModel || chatDefaultModel)` two files away is exactly how the
  // roster and the chips came to disagree before this memo existed.
  return { modeChips, sendingRow, isGeneral }
}

interface ChatModelsArgs {
  projectId: number | null
  // A workspace chat (no project): the workspace's keys say which vendors it can pay for.
  workspaceId: number | null
  setCatalog: ChatState['setCatalog']
  setChatDefaultModel: ChatState['setChatDefaultModel']
  setConnectedProviders: ChatState['setConnectedProviders']
  selectedModel: string
  setSelectedModel: ChatState['setSelectedModel']
  /** Set a pick aside that cannot run here now, and the one set aside (`chatState`). */
  dropPick: ChatState['dropPick']
  droppedModel: ChatState['droppedModel']
  catalog: ChatState['catalog']
  connectedProviders: ChatState['connectedProviders']
  /** What a send naming no model runs on here (`chat_default_model`). */
  chatDefaultModel?: string
}

function useChatModels({
  projectId, workspaceId, setCatalog, setChatDefaultModel, setConnectedProviders,
  selectedModel, setSelectedModel, dropPick, droppedModel, catalog, connectedProviders, chatDefaultModel,
}: ChatModelsArgs) {
  // The runtimes this project's chat runs, as its server last said. Per project, so it is
  // cleared with the default below: undefined = not answered yet.
  const [servedRuntimes, setServedRuntimes] = useState<string[] | undefined>()
  // The runtimes whose chat turn APPLIES the effort the picker arms (`chat_effort_runtimes`).
  // undefined = a server that does not say: every ladder is drawn, as before.
  const [chatEffortRuntimes, setChatEffortRuntimes] = useState<string[] | undefined>()
  // The project chose no AI (`ai_chosen: false`): "Project default" is refused with NO_AI,
  // while a model picked by name still runs. false until the server says so.
  const [noAI, setNoAI] = useState(false)
  // Where each provider's key comes from (`key_sources`), for the team-key note.
  const [keySources, setKeySources] = useState<KeySources>(NO_SOURCES)
  // The scope the roster above and `connectedProviders` were last asked for (and reset for).
  // This pane outlives a scope switch and the resets below land a render later, so for one
  // render the new scope's pick sits beside the old scope's answers: nothing is judged on those.
  const here = `${projectId}:${workspaceId}`
  const [askedFor, setAskedFor] = useState('')
  const answersHere = askedFor === here
  // Can the team key be spent from here right now (the desktop's team pass)? Asked only when a
  // provider's key is the team's.
  const [teamOnline, setTeamOnline] = useState(true)
  const spendsTeam = Object.values(keySources.sources ?? {}).includes('team')
  // Same local workspace id, another hosted workspace's rows: read again on a change (R622).
  const epoch = useCloudEpoch()
  // A connect from the composer landed (any line, the team's too): everything below reads again.
  const [connected, setConnected] = useState(0)
  useEffect(() => {
    if (!spendsTeam) return
    let live = true
    devtoolsService.thisComputer()
      .then(s => { if (live) setTeamOnline(s.team.online) }, () => { if (live) setTeamOnline(true) })
    return () => { live = false }
  }, [spendsTeam, projectId, workspaceId, epoch])
  // The model catalog (provider / runtime / capabilities per row) powers the
  // picker's two panes. Rows go through the ONE shared adapter — a per-surface
  // projection here is how chat's Fable 5 lost its Reasoning ladder while the
  // harness kept it. Fail-soft: on error the composer keeps the "Project default" row
  // and names no model of its own.
  useEffect(() => {
    // The resolved default is PER PROJECT, so it is cleared on switch and a stale
    // reply is dropped: showing the previous project's model name while this one's
    // answer is in flight would name the wrong model, which is the whole bug. The
    // catalog is not cleared — its rows are the same box-wide list either way.
    let active = true
    setChatDefaultModel(undefined)
    setServedRuntimes(undefined)
    setChatEffortRuntimes(undefined)
    setNoAI(false)
    setKeySources(NO_SOURCES)
    setAskedFor(here)
    Promise.all([devtoolsService.listHarnesses(projectId, workspaceId), teamServerHeld(projectId)])
      .then(([d, teamServer]) => {
        if (!active) return
        setCatalog(toCatalogModels(d.models ?? []))
        setChatDefaultModel(d.chat_default_model)
        setServedRuntimes(d.chat_runtimes)
        setChatEffortRuntimes(d.chat_effort_runtimes)
        setNoAI(d.ai_chosen === false)
        setKeySources({ sources: withTeamServer(d.key_sources ?? {}, teamServer), ws: d.team_workspace?.name ?? '', linked: !!d.team_workspace })
      })
      .catch(() => { if (active) setKeySources({ sources: {}, ws: '', linked: true }) })
    return () => { active = false }
  }, [projectId, workspaceId, epoch, connected])

  // Which providers this project holds credentials for — the composer's picker
  // disables unconnected providers' models with the reason instead of letting a
  // pick fail at send time. Three answers: null while the read is in flight (the
  // picker waits, so no row flashes enabled and is then disabled), the list once it
  // lands — empty when nothing is connected, and every row is then disabled with its
  // reason — and undefined when the read FAILED (don't filter: never wrongly disable
  // a connected provider on a fetch hiccup). Reset on project switch + cancel the
  // stale response, so a slow reply from the previous project can never leave this
  // one filtered by the wrong project's connections.
  useEffect(() => {
    let active = true
    setConnectedProviders(null)
    heldProviders(projectId, workspaceId)
      .then(s => { if (active) setConnectedProviders(s) })
      .catch(() => { if (active) setConnectedProviders(undefined) })
    return () => { active = false }
  }, [projectId, workspaceId, epoch, connected])

  // A pick is re-checked against what THIS project runs whenever that is answered again —
  // a project switch, a key removed, a conversation opened whose model has since lost its
  // connection. One that cannot run falls back to the project default instead of sitting
  // selected and disabled. Judged on the server's own roster (`servedRuntimes`), which is
  // undefined until it answers, so nothing is dropped on a read still in flight -- nor, in the
  // desktop app, while its backend holds no team pass yet (just started: the app hands it over
  // and the lists read again), when what the team's keys cover is not known. The dropped pick is
  // set aside (`dropPick`), not lost.
  const teamUnknown = hasTeamBridge() && keySources.sources !== null && !keySources.linked
  useEffect(() => {
    if (teamUnknown || !answersHere) return
    const sendable = withTeam(connectedProviders, keySources.sources) // the team's key counts here
    const valid = validPick(selectedModel, catalog, { connectedProviders: sendable, runnableRuntimes: servedRuntimes })
    if (valid !== selectedModel) dropPick(selectedModel)
  }, [selectedModel, catalog, connectedProviders, servedRuntimes, keySources, teamUnknown, answersHere])

  // A WORKSPACE chat has no "default" row: a new chat -- or one saved with no model -- opens on
  // the model this computer's harness resolves to (mine, else the team's: `chat_default_model`)
  // as an explicit pick, so a later Harness change leaves it alone. Only a model that can run
  // here; with none, the picker shows its own "connect an AI".
  //
  // Ahead of it, in any chat: a pick set aside because it could not run comes back once it can
  // (its provider connected again, the team's pass arrived) -- judged only on answers that have
  // landed, so it is not put back to be dropped again.
  useEffect(() => {
    // Only once whose keys pay is answered: before, "can it run" cannot be told.
    if (selectedModel || keySources.sources === null || !answersHere) return
    const sendable = withTeam(connectedProviders, keySources.sources)
    const runs = (model: string) => validPick(model, catalog, { connectedProviders: sendable, runnableRuntimes: servedRuntimes }) === model
    if (droppedModel && sendable && servedRuntimes && catalog.length && runs(droppedModel)) setSelectedModel(droppedModel)
    // A pick set aside waits for what is connected to answer before the harness's model takes its place.
    else if (droppedModel && sendable === null) return
    else if (projectId === null && chatDefaultModel && runs(chatDefaultModel)) setSelectedModel(chatDefaultModel)
  }, [projectId, selectedModel, droppedModel, chatDefaultModel, catalog, connectedProviders, servedRuntimes, keySources, answersHere])

  // Which rows the picker may offer: the runtimes THE SERVER says this project's chat
  // runs (`chat_runtimes` on the list above), so the picker cannot offer a model the send
  // would refuse, nor grey out one it would run. It was a list kept here per plane, and a
  // local project was offered ChatGPT, Gemini and its own server while its server refused
  // all three (`test/chat_plane_roster.test.mjs`).
  const chatRunnableRuntimes = useMemo(() => chatRuntimes(servedRuntimes), [servedRuntimes])

  // Connecting a provider straight from the composer's model picker. The refreshed
  // status lands back in connectedProviders, so the model you just paid to unlock is
  // pickable in the composer you are already typing in.
  const connectProvider = useConnectProvider({
    projectId,
    workspaceId,
    onConnected: s => setConnectedProviders(connectedProvidersFrom(s)),
    onProviders: projectId === null ? setConnectedProviders : undefined,
    onChanged: () => setConnected(n => n + 1),
  })

  return { chatRunnableRuntimes, chatEffortRuntimes, noAI, connectProvider, keySources, teamOnline }
}

export { useModeRoster, useChatModels }
