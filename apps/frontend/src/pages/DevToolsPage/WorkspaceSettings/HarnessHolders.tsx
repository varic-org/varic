// Settings › Harness on the desktop app: the same two lines as AI providers. "Everyone in <ws>"
// is the team's default, chosen here among the built-ins and the team's own harnesses -- made,
// changed and saved on the Varic server through the shell (`teamStore`, `teamService.saveHarness`)
// and judged against what the team holds; "Only me · this computer" is MY
// harness for this workspace, kept here and never sent. Work here with no harness of its own runs
// on mine while it can run, else the team's (`harness/resolve.workspace_default`); "In use" marks
// the one that runs. Mine is chosen with the one harness picker (`HarnessSection`), scoped to what
// I can run here: my keys and sign-ins, my server's passing models, and what the team holds.
import { useCallback, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Flex, Modal, Text } from '@varic/ui'
import { devtoolsService } from '../../../services'
import type { HeldHarness, MyHarness } from '../../../services/devtoolsService'
import { extractError } from '../../../utils/apiError'
import { teamService } from '../../../services/teamService'
import { ConfirmDialog } from '../../../components/ConfirmDialog'
import { HolderBadge } from '../../../components/ConnectProvider/HolderBadge'
import { HOLDER_LINE, LINE_BUTTON } from '../../../components/ConnectProvider/holderParts'
import type { Who } from '../../../components/ConnectProvider/holderParts'
import HarnessSection from '../Harness/HarnessSection'
import type { HarnessStore } from '../Harness/harnessStore'

function Value({ held, inUse }: { held: HeldHarness | null; inUse: boolean }) {
  if (!held) return <Text color="fg.muted" fontSize="13.5px">Not set up</Text>
  return <Text truncate>{held.name}
    {!held.runnable && <Text as="span" color="danger.solid">{' · can’t run here now'}</Text>}
    {inUse && <Box as="span" ml="8px" fontSize="12px" fontWeight={600} color="accent.solid">In use</Box>}</Text>
}

/** What the team holds, and the hosted workspace it was read for: a change names that one. */
interface TeamHeld { providers: string[]; ws: number | null }

async function teamHeld(): Promise<TeamHeld> {
  const [keys, server] = await Promise.all([teamService.keys(), teamService.server()])
  if (!keys.data || keys.at) throw new Error(keys.error || 'Back online to change the team’s harness.')
  const providers = keys.data.keys.map(k => k.provider).filter(p => p !== 'subscription')
  return { providers: [...new Set([...providers, ...(server.data?.connected ? ['endpoint'] : [])])], ws: keys.workspace }
}

/** The team's harnesses for the one picker: the built-ins and models as this computer lists them,
 *  the team's own read from -- and written to -- the Varic server, on hosted workspace `ws`. */
function teamStore(workspaceId: number, ws: number | null): HarnessStore {
  return {
    list: async () => {
      const [here, team] = await Promise.all([devtoolsService.listHarnesses(null, workspaceId), teamService.harnesses()])
      return { ...here, harnesses: [...here.harnesses.filter(h => h.is_builtin), ...team] }
    },
    create: data => teamService.createHarness(ws, data),
    update: (id, data) => teamService.updateHarness(ws, id, data),
    remove: id => teamService.deleteHarness(ws, id),
  }
}

export function HarnessHolders({ workspaceId, workspace, onConnectTeam }: {
  workspaceId: number
  workspace: string
  /** AI providers, connecting for everyone: the team holds nothing to run a harness on. */
  onConnectTeam?: () => void
}) {
  const [state, setState] = useState<MyHarness | null>(null)
  const [choosing, setChoosing] = useState<Who | null>(null)
  const [removing, setRemoving] = useState<Who | null>(null)
  const [team, setTeam] = useState<TeamHeld | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const load = useCallback(() => devtoolsService.getMyHarness(workspaceId).then(setState)
    .catch(e => setError(extractError(e, 'Couldn’t read the harness choices here.'))), [workspaceId])
  useEffect(() => { void load() }, [load])

  // The team's lines act on the hosted workspace the team was read for, so read it first.
  const asTeam = (then: (t: TeamHeld) => void) => {
    setError('')
    teamHeld().then(t => { setTeam(t); then(t) }).catch(e => setError(extractError(e, 'Couldn’t read what your team holds.')))
  }
  const open = (who: Who) => (who === 'team' ? asTeam(() => setChoosing('team')) : setChoosing('mine'))
  const ask = (who: Who) => (who === 'team' ? asTeam(() => setRemoving('team')) : setRemoving('mine'))
  const remove = () => {
    setBusy(true); setError('')
    const act = removing === 'team' ? teamService.clearHarness(team?.ws ?? null).then(() => devtoolsService.getMyHarness(workspaceId))
      : devtoolsService.clearMyHarness(workspaceId)
    act.then(s => { setState(s); setRemoving(null) })
      .catch(e => setError(extractError(e, 'That didn’t change. Try again.'))).finally(() => setBusy(false))
  }
  // Not set up: Choose. Set: Change, and Remove behind a confirm.
  const acts = (who: Who, held: HeldHarness | null) => held ? <>
    <Button variant="ghost" {...LINE_BUTTON} onClick={() => open(who)}>Change</Button>
    <Button variant="ghost" {...LINE_BUTTON} color="danger.solid" disabled={busy} onClick={() => ask(who)}>Remove</Button>
  </> : <Button variant="outline" {...LINE_BUTTON} onClick={() => open(who)}>Choose</Button>
  const line = (who: Who, held: HeldHarness | null, acts: ReactNode, first: boolean) =>
    <Flex key={who} role="listitem" {...HOLDER_LINE} borderTopWidth={first ? 0 : '1px'}>
      <HolderBadge who={who} workspace={workspace} />
      <Box flex="1" minW="0"><Value held={held} inUse={state?.in_use === who} /></Box>
      <Flex flexShrink={0} gap="2px" justify="flex-end" align="center">{acts}</Flex>
    </Flex>
  const mine = state?.mine ?? null
  const store = useMemo(() => teamStore(workspaceId, team?.ws ?? null), [workspaceId, team?.ws])

  return (
    <Flex direction="column" gap="12px" maxW="1000px">
      <Text fontSize="13.5px" lineHeight="1.5" color="fg.muted" maxW="640px">
        <Text as="strong" fontWeight={600} color="fg.default">Everyone in {workspace}</Text>: the team’s default, for its chats,
        agents and projects. <Text as="strong" fontWeight={600} color="fg.default">Only me</Text>: yours, only on this computer.
        When yours can run, it is used here; a project’s own harness wins over both.
      </Text>
      <Box as="section" aria-label="Harness" borderWidth="1px" borderColor="border.default" borderRadius="14px" px="16px" py="4px" role="list">
        {line('team', state?.team ?? null, acts('team', state?.team ?? null), true)}
        {line('mine', mine, acts('mine', mine), false)}
      </Box>
      {error && !removing && <Text role="alert" fontSize="12.5px" color="danger.solid">{error}</Text>}
      {choosing && <Modal open size="4xl" aria-label={choosing === 'team' ? 'The team’s harness' : 'Your harness on this computer'}
        onOpenChange={o => { if (!o) setChoosing(null) }}>
        <Modal.Header><Flex align="center" gap="10px" wrap="wrap"><Modal.Title>{choosing === 'team' ? 'The team’s harness' : 'Your harness'}</Modal.Title>
          <HolderBadge who={choosing} workspace={workspace} /></Flex></Modal.Header>
        <Modal.Body>
          {choosing === 'team' && team
            ? <HarnessSection projectId={null} workspaceId={workspaceId} savedHarnessId={state?.team?.id ?? null}
              team={{ providers: team.providers, workspace }} store={store}
              assign={id => teamService.saveHarness(team.ws, id)}
              onOpenProviders={onConnectTeam && (() => { setChoosing(null); onConnectTeam() })}
              onAssigned={() => { setChoosing(null); void load() }} />
            : <HarnessSection projectId={null} workspaceId={workspaceId} savedHarnessId={mine?.id ?? null}
              assign={id => devtoolsService.setMyHarness(workspaceId, id)}
              onAssigned={() => { setChoosing(null); void load() }} />}
        </Modal.Body>
        <Modal.Footer><Button variant="outline" onClick={() => setChoosing(null)}>Cancel</Button></Modal.Footer>
      </Modal>}
      {removing && <ConfirmDialog badge={<HolderBadge who={removing} workspace={workspace} />} action="Remove" busy={busy} error={error}
        {...(removing === 'team'
          ? { title: 'Remove the team’s harness?', consequence: 'Everyone’s work with no harness of its own will use the built-in for what’s connected.' }
          : { title: 'Remove your harness on this computer?', consequence: 'Runs here will use the team’s default instead.' })}
        onConfirm={remove} onCancel={() => { setRemoving(null); setError('') }} />}
    </Flex>
  )
}
