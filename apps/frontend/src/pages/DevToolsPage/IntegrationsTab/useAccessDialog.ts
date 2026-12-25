// The "Who can use this" dialog's state: what the server says, the team to choose from, the
// draft, and the save. `AccessDialog` only draws what this returns.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { toaster } from '@varic/ui'
import { devtoolsService } from '../../../services'
import { agentsLocalService } from '../../../services/agentsLocalService'
import { connectionService } from '../../../services/connectionService'
import type { Connection, ConnectionAccess } from '../../../services/connectionTypes'
import { extractError } from '../../../utils/apiError'
import { isFixedUserHost } from '../../../utils/runnerStatus'
import { COPY, agentItems, bodyOf, changed, draftOf, peopleRows, stillPickable, summaryLine } from './access'
import { statusOf } from '../../../utils/apiError'
import { sayGone } from './rowGone'
import type { AgentCandidate, Candidate, Choice, Draft } from './access'

interface Args {
  row: Connection
  workspaceId: number | null
  onClose: () => void
  onChanged: () => void
}

export function useAccessDialog({ row, workspaceId, onClose, onChanged }: Args) {
  const [access, setAccess] = useState<ConnectionAccess | null>(null)
  const [roster, setRoster] = useState<Candidate[] | null>(null)
  const [canInvite, setCanInvite] = useState(false)
  const [teamFailed, setTeamFailed] = useState(false)
  const [agents, setAgents] = useState<AgentCandidate[] | null>(null)
  const [agentsFailed, setAgentsFailed] = useState(false)
  const [meId, setMeId] = useState<number | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [query, setQuery] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  // Read through a ref so a parent re-render never re-reads the dialog and drops the draft.
  const out = useRef({ onClose, onChanged })
  out.current = { onClose, onChanged }

  // The row is gone, or no longer this person's to decide: say so, close, and let the page
  // show it as it now is.
  const gone = useCallback(() => {
    sayGone(row.name, () => out.current.onChanged())
    out.current.onClose()
  }, [row.name])
  /** Whether `e` said the row is not there, handled here when it did. */
  const lost = useCallback((e: unknown) => {
    const is = statusOf(e) === 404
    if (is) gone()
    return is
  }, [gone])

  const loadTeam = useCallback(() => {
    if (workspaceId === null) { setTeamFailed(true); return }
    setTeamFailed(false)
    devtoolsService.workspaceRoster(workspaceId).then(
      (r) => { setRoster(r.members); setCanInvite(r.is_admin && !isFixedUserHost()) },
      () => setTeamFailed(true),
    )
  }, [workspaceId])

  const loadAgents = useCallback(() => {
    setAgentsFailed(false)
    agentsLocalService.listAgents(workspaceId).then(setAgents, () => setAgentsFailed(true))
  }, [workspaceId])

  /** Read who can use it. `keep`: after a refused save, leave the draft and the error alone. */
  const load = useCallback((keep = false) => {
    setLoadFailed(false)
    Promise.all([connectionService.access(row.id), devtoolsService.me().catch(() => null)]).then(
      ([got, me]) => {
        if (!got.can_manage_access) { gone(); return }
        const id = me?.id ?? null
        setMeId(id)
        setAccess(got)
        if (!keep) setDraft(draftOf(got, id))
      },
      (e) => { if (!lost(e) && !keep) setLoadFailed(true) },
    )
  }, [row.id, gone, lost])

  useEffect(() => { load(); loadTeam(); loadAgents() }, [load, loadTeam, loadAgents])
  // Someone who left since the dialog opened is no longer ticked.
  useEffect(() => {
    if (!access) return
    setDraft(d => {
      if (!d) return d
      const ticked = stillPickable(access, roster, meId, d.ticked)
      return ticked === d.ticked ? d : { ...d, ticked }
    })
  }, [access, roster, meId])

  const people = useMemo(
    () => (access && draft ? peopleRows(access, roster, meId, draft.ticked, query) : null),
    [access, roster, meId, draft, query],
  )
  // The count ignores the search: it says who can use it, not who is on screen.
  const summary = useMemo(
    () => (access && draft
      ? summaryLine(draft.choice, peopleRows(access, roster, meId, draft.ticked).rows, draft.agents.length) : ''),
    [access, roster, meId, draft],
  )
  const agentList = useMemo(
    () => (access && draft ? agentItems(access, agents, draft.agents) : []),
    [access, agents, draft],
  )

  const edit = (next: Draft) => { setDraft(next); setError('') }
  const choose = (choice: Choice) => { if (draft) edit({ ...draft, choice }) }
  const toggle = (userId: number, on: boolean) => {
    if (!draft) return
    const rest = draft.ticked.filter(id => id !== userId)
    edit({ ...draft, ticked: on ? [...rest, userId] : rest })
  }
  const pickAgents = (ids: number[]) => { if (draft) edit({ ...draft, agents: ids }) }

  const save = () => {
    if (!access || !draft || saving) return
    setSaving(true)
    setError('')
    connectionService.setAccess(row.id, bodyOf(draft, access)).then(
      (saved) => {
        const said = saved.access === 'everyone' ? COPY.savedEveryone(row.name)
          : saved.agents.length ? COPY.savedChosenAgents(row.name) : COPY.savedChosen(row.name)
        toaster.create({ description: said })
        out.current.onChanged()
        out.current.onClose()
      },
      (e) => {
        if (lost(e)) return
        setError(extractError(e, COPY.saveFailed(row.name)))
        // Someone may have left since the dialog opened: show the list as it is now.
        load(true)
        loadTeam()
        loadAgents()
      },
    ).finally(() => setSaving(false))
  }

  return {
    access, draft, people, summary, query, setQuery, saving, error, loadFailed, teamFailed, canInvite,
    agentList, agentsLoading: agents === null && !agentsFailed, agentsFailed, pickAgents, retryAgents: loadAgents,
    teamLoaded: roster !== null,
    dirty: Boolean(access && draft && changed(access, draft, meId)),
    /** Limiting it for the first time: say what stops using it. */
    warns: Boolean(access && draft && access.access === 'everyone' && draft.choice === 'restricted'),
    choose, toggle, save, retry: () => load(), retryTeam: loadTeam,
  }
}
