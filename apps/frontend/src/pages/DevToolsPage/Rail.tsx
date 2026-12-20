import type { ReactNode } from 'react'
import { Box } from '@varic/ui'
import { RailButton, RailItem } from './RailButton'
import { BackIcon } from './tabIcons'
import { RAIL_FOOTER, TEAM_ONLY_TABS, railFor } from './tabs'
import { isAppBackendHost } from '../../utils/runnerStatus'
import type { Tab } from './tabs'

// The icon rail. Which rail is chosen by whether a project is open: the workspace's (Projects,
// AI Chat, Agents, Skills, Integrations · Models, Boxes, Settings) or the project's (‹ Workspace,
// Workstreams, AI Chat, Workflows · Settings). Each renders top group · spacer · divider ·
// footer, the footer being the RAIL_FOOTER tabs in rail order.
//
// In a ROOM no rail item is lit, and that is right: a room is not a capability.
export function Rail({ projectId, active, onSelect, onLeaveProject, onboardingRail, boxDot }: {
  projectId: number | null
  /** The lit tab, or null in a room. */
  active: Tab | null
  onSelect: (t: Tab) => void
  onLeaveProject: () => void
  onboardingRail: ReactNode
  boxDot: { color: string; description: string } | undefined
}) {
  const tabs = railFor(projectId).filter(t => !(isAppBackendHost() && TEAM_ONLY_TABS.includes(t)))
  return (
    <Box
      as="nav"
      aria-label={projectId === null ? 'Workspace' : 'Project'}
      width="80px"
      bg="bg.surface"
      layerStyle="ground"
      borderRight="1px solid"
      borderColor="border.default"
      flexShrink={0}
      display="flex"
      flexDirection="column"
      alignItems="center"
      pt="16px"
      pb="8px"
      gap="4px"
      position="relative"
      zIndex={2}
    >
      {projectId !== null && <RailItem icon={BackIcon} label="Workspace" active={false} onClick={onLeaveProject} />}
      {onboardingRail}
      {tabs.filter(t => !RAIL_FOOTER.includes(t)).map(t => (
        <RailButton key={t} tab={t} active={active === t} onSelect={onSelect} />
      ))}
      <Box flex="1" />
      <Box w="44px" h="1px" bg="border.subtle" my="4px" flexShrink={0} />
      {tabs.filter(t => RAIL_FOOTER.includes(t)).map(t => (
        <RailButton key={t} tab={t} active={active === t} onSelect={onSelect}
          dot={t === 'runner' ? boxDot : undefined} />
      ))}
    </Box>
  )
}
