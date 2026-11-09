// Settings › AI providers: THE one place the workspace's AI accounts live. One card per provider
// (`ProviderList` holders mode), each with two lines visible with no click: "Everyone in
// <workspace>" — the team's, on the Varic server, typed here in the desktop app and carried there
// by the shell — and "Only me", this computer's. My model is one of the cards. On the web there
// is only the team's line; the "Only me" ones live in the desktop app.
import { Box, Button, Flex, Skeleton, Text } from '@varic/ui'
import { TriangleAlert } from '@varic/ui/icons'
import { ProviderList } from '../../../components/ConnectProvider'
import { isHeld } from '../../../components/ConnectProvider/target'
import { hhmm, useWorkspaceHolders } from '../../../components/ConnectProvider/holders'
import { PROVIDERS } from '../../../providers/registry'

const BANNER = { role: 'status', align: 'center', gap: '10px', px: '14px', py: '10px', borderRadius: '10px', borderWidth: '1px',
  fontSize: '13px' } as const

export function WorkspaceProviders({ workspaceId, workspaceName, app, open, teamOnly, onShowAll, mineElsewhere = !app }: {
  workspaceId: number
  workspaceName: string
  /** The desktop app's own page: both holders. Else (the web) the team's alone. */
  app: boolean
  /** The card opened on its models (`?open=endpoint`). */
  open?: string
  /** Connecting for everyone (sent from Harness): each card's team line alone, so Connect is the team's. */
  teamOnly?: boolean
  onShowAll?: () => void
  /** The plain web: say that Only-me keys live in the desktop app. */
  mineElsewhere?: boolean
}) {
  const { holders, ws, named, local, team } = useWorkspaceHolders(workspaceId, app, workspaceName)
  const everyone = `Everyone in ${ws}`
  const ready = holders.every(h => h.target.ready || h.unknown)
  const none = ready && !!local && !local.error && PROVIDERS.every(p => holders.every(h => !isHeld(h.target.held(p.id))))

  return (
    <Flex direction="column" gap="12px" maxW="1000px">
      {!named ? <Skeleton h="40px" maxW="640px" mb="8px" borderRadius="8px" /> : <Text fontSize="13.5px" lineHeight="1.5" color="fg.muted" maxW="640px" mb="8px">
        <Text as="strong" fontWeight={600} color="fg.default">{everyone}</Text>: one key the whole team and its cloud agents use,
        billed to {ws}. <Text as="strong" fontWeight={600} color="fg.default">Only me</Text>: used only by you, only on this computer.
        When both exist, yours is used on this computer.
      </Text>}
      {mineElsewhere && <Text role="note" fontSize="12.5px" color="fg.muted">Only-me keys and sign-ins live in the Varic desktop app.</Text>}
      {team?.offline && (team.at
        ? <Flex {...BANNER} borderColor="border.default" bg="bg.subtle" color="fg.muted">
          You’re offline. Team keys show as last seen at {hhmm(team.at)} and can’t be changed until you’re back.</Flex>
        : <Flex {...BANNER} borderColor="border.default" bg="bg.subtle" color="fg.muted">
          <Box flex="1">Couldn’t read the team’s keys. {team.offline}</Box>
          <Button size="sm" variant="ghost" onClick={() => void team.reload()}>Try again</Button></Flex>)}
      {none && <Flex {...BANNER} borderColor="warning.solid/30" bg="warning.subtle" color="warning.solid">
        <TriangleAlert size={14} />Nothing connected yet. AI Chat and agents can’t run until you connect one provider.</Flex>}
      {teamOnly && team && <Flex {...BANNER} borderColor="accent.solid/30" bg="accent.subtle">
        <Box flex="1">Pick a provider and connect it for {everyone}.</Box>
        {onShowAll && <Button size="sm" variant="ghost" onClick={onShowAll}>Show Only me too</Button>}</Flex>}
      <ProviderList scope={{ workspaceId }} holders={{ list: teamOnly && team ? holders.filter(h => h.who === 'team') : holders, workspace: ws }} open={open} />
    </Flex>
  )
}
