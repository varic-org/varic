import { useCallback, useEffect, useRef, useState } from 'react'
import { Box, Button, Flex, Input, SegmentedControl, Text } from '@varic/ui'
import { EmptyState } from '../../../design-system/components/EmptyState'
import { SettingsCard } from './TeamsPane'
import { PaneSkeleton } from './PaneSkeleton'
import { OutsideGridRow, OutsidePersonRow } from './OutsidePersonRow'
import { devtoolsService } from '../../../services'
import type { OutsideLinkedFilter, OutsidePerson, WorkspaceMember, WorkspaceRoster } from '../../../services/devtoolsService'
import { extractError } from '../../../utils/apiError'
import { emptyCopy, linkCandidates, personName } from '../../../utils/outsidePeople'

const FILTERS: { value: OutsideLinkedFilter; label: string }[] = [
  { value: '', label: 'All' },
  { value: 'no', label: 'No account' },
  { value: 'yes', label: 'Linked' },
]

const HEAD = { role: 'columnheader', textStyle: 'caption', color: 'fg.muted' } as const

/**
 * Outside people — everyone who asked an agent from Slack, Teams, GitHub or a webhook, and
 * which member (if any) their runs count under. A tab of Teams, shown to admins only.
 * Filtering is the server's; every link or unlink refetches the list.
 */
export function OutsidePeoplePane({ workspaceId, roster }: { workspaceId: number; roster: WorkspaceRoster }) {
  const [query, setQuery] = useState('')
  const [q, setQ] = useState('')
  const [linked, setLinked] = useState<OutsideLinkedFilter>('')
  const [people, setPeople] = useState<OutsidePerson[] | null>(null)
  const [fetching, setFetching] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState('')
  const [focusAfter, setFocusAfter] = useState<number | null>(null)
  const seq = useRef(0)
  const searchRef = useRef<HTMLInputElement>(null)
  const actionRefs = useRef(new Map<number, HTMLButtonElement>())

  useEffect(() => {
    const t = setTimeout(() => setQ(query.trim()), 250)
    return () => clearTimeout(t)
  }, [query])

  const load = useCallback(() => {
    const mine = ++seq.current
    setFetching(true)
    return devtoolsService.outsidePeople(workspaceId, { q, linked })
      .then(list => { if (mine === seq.current) { setPeople(list); setLoadError(null) } })
      .catch(err => { if (mine === seq.current) setLoadError(extractError(err)) })
      .finally(() => { if (mine === seq.current) setFetching(false) })
  }, [workspaceId, q, linked])

  useEffect(() => { void load() }, [load])

  useEffect(() => {
    if (focusAfter === null || fetching) return
    const el = actionRefs.current.get(focusAfter)
    if (el) el.focus()
    else searchRef.current?.focus()
    setFocusAfter(null)
  }, [focusAfter, fetching, people])

  const act = (key: string, p: OutsidePerson, run: () => Promise<unknown>, done: string, failed: string) => {
    setBusy(key)
    setError(null)
    setStatus('')
    run()
      .then(() => { setStatus(done); setFocusAfter(p.id); return load() })
      .catch(err => setError(extractError(err) || failed))
      .finally(() => setBusy(null))
  }

  const onLink = (p: OutsidePerson, m: WorkspaceMember) => {
    const name = personName(p)
    act(`link:${p.id}`, p, () => devtoolsService.linkOutsidePerson(workspaceId, p.id, m.user_id),
      `Linked ${name} to ${m.username}.`, `Couldn't link ${name}. Try again.`)
  }

  const onUnlink = (p: OutsidePerson) => {
    const name = personName(p)
    act(`unlink:${p.id}`, p, () => devtoolsService.unlinkOutsidePerson(workspaceId, p.id),
      `Unlinked ${name}.`, `Couldn't unlink ${name}. Try again.`)
  }

  const onSearch = (value: string) => { setQuery(value); setStatus('') }

  if (people === null && !loadError) return <PaneSkeleton />

  const nothingAtAll = people !== null && people.length === 0 && !q && !query && linked === ''
  const empty = emptyCopy(q, linked)

  return (
    <Box>
      <Text textStyle="bodySmall" color="fg.muted" mb="16px">
        People who asked an agent from Slack, Teams, GitHub or a webhook. Link someone to a
        member so their runs count under that member.
      </Text>

      {!nothingAtAll && (
        <Flex gap="12px" mb="12px" wrap="wrap" align="center">
          <Input
            ref={searchRef}
            value={query}
            onChange={e => onSearch(e.target.value)}
            placeholder="Search by name or email…"
            aria-label="Search outside people"
            flex="1"
            maxW="320px"
            fontSize="12px"
            px="9px"
            py="6px"
            h="32px"
            borderRadius="7px"
            bg="bg.canvas"
          />
          <SegmentedControl
            size="sm"
            semantics="radio"
            aria-label="Show"
            value={linked}
            onChange={v => { setLinked(v as OutsideLinkedFilter); setStatus('') }}
            items={FILTERS}
          />
        </Flex>
      )}

      <Text role="status" textStyle="caption" color="fg.muted" mb={status ? '8px' : '0'}>{status}</Text>
      {error && <Text role="alert" textStyle="bodySmall" color="danger.solid" mb="12px">{error}</Text>}

      <Box opacity={fetching && people !== null ? 0.6 : 1}>
        <SettingsCard>
          {loadError ? (
            <Box>
              <Text role="alert" textStyle="bodySmall" color="danger.solid" mb="12px">{loadError}</Text>
              <Button variant="outline" size="sm" onClick={() => { void load() }}>Try again</Button>
            </Box>
          ) : people!.length === 0 ? (
            <EmptyState compact title={empty.title} description={empty.description} />
          ) : (
            <Box role="table" aria-label="Outside people" aria-busy={fetching || undefined}>
              <OutsideGridRow header>
                <Text {...HEAD}>Person</Text>
                <Text {...HEAD}>Varic member</Text>
                <Text {...HEAD} textAlign="right">Runs (30d)</Text>
                <Text {...HEAD}>Last seen</Text>
                <Box role="columnheader" aria-label="Actions" />
              </OutsideGridRow>
              {people!.map(p => (
                <OutsidePersonRow
                  key={p.id}
                  person={p}
                  candidates={linkCandidates(roster.members, p.email)}
                  busy={busy}
                  onLink={onLink}
                  onUnlink={onUnlink}
                  actionRef={el => {
                    if (el) actionRefs.current.set(p.id, el)
                    else actionRefs.current.delete(p.id)
                  }}
                />
              ))}
            </Box>
          )}
        </SettingsCard>
      </Box>
    </Box>
  )
}
