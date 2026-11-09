// Where an agent runs — the first fact about it. A cloud agent lives on the Varic server and runs
// on the workspace's boxes; one on this computer is the person's own and runs here. Asked first
// when an agent is made (only the desktop app can offer both), a chip after its title with one
// line under it, a tag on its row, and fixed once made.
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Badge, Box, Button, Flex, Grid, HelpPopover, Text } from '@varic/ui'
import type { BadgeTone } from '@varic/ui'
import { Cloud, Laptop } from '@varic/ui/icons'
import { boxesApi } from '../../../services/devtoolsService/boxesApi'

export type Runs = 'cloud' | 'computer'

export const RUNS = {
  cloud: { Icon: Cloud, choice: 'Run in the cloud', fact: 'Runs in the cloud', short: 'Cloud',
    hint: (ws: string) => `On ${ws || 'your workspace'}’s worker · your team can see and use it`,
    empty: 'None yet. A cloud agent runs on the workspace’s workers, for the whole team.' },
  computer: { Icon: Laptop, choice: 'Run on this computer', fact: 'Runs on this computer', short: 'This computer',
    hint: () => 'Only you · uses this computer’s keys · works offline',
    empty: 'None yet. An agent here is yours alone and runs with this computer’s keys.' },
} as const

export const FIXED_HELP = 'Where an agent runs is set when it’s made and can’t be changed. To move one, make a new agent there.'
export const NO_BOX = 'No worker yet — add one in Workers'
export const BOXES_PATH = '/devtools?tab=runner'

/** The two answers, big, the cloud first; nothing preselected. Only the desktop app asks. */
export function RunsChoice({ workspace, onPick, onCancel }: { workspace: string; onPick: (r: Runs) => void; onCancel: () => void }) {
  return <Box borderWidth="1px" borderColor="border.default" borderRadius="14px" p="18px" bg="bg.subtle" role="group" aria-label="Where does this agent run?">
    <Text fontWeight={600} fontSize="16px" mb="12px">Where does this agent run?</Text>
    <Grid templateColumns={{ base: '1fr', md: '1fr 1fr' }} gap="12px">
      {(['cloud', 'computer'] as const).map(r => {
        const { Icon, choice, hint } = RUNS[r]
        return <Button key={r} variant="outline" h="auto" p="18px" display="flex" flexDirection="column" alignItems="flex-start" gap="8px"
          whiteSpace="normal" textAlign="left" borderRadius="12px" bg="bg.canvas" onClick={() => onPick(r)}>
          <Flex align="center" justify="center" w="40px" h="40px" borderRadius="10px" bg="accent.subtle" color="accent.solid"><Icon size={22} aria-hidden /></Flex>
          <Text fontSize="16px" fontWeight={600}>{choice}</Text>
          <Text fontSize="13px" fontWeight="normal" color="fg.muted">{hint(workspace)}</Text>
        </Button>
      })}
    </Grid>
    <Text fontSize="12.5px" color="fg.muted" mt="10px">{FIXED_HELP}</Text>
    <Flex justify="flex-end" mt="6px"><Button size="sm" variant="ghost" onClick={onCancel}>Cancel</Button></Flex>
  </Box>
}

/** A workspace agent in the cloud with no box to run on: true once the boxes say so. */
function useNoBox(workspaceId: number | null): boolean {
  const [none, setNone] = useState(false)
  useEffect(() => {
    if (workspaceId === null) return
    let live = true
    boxesApi.listBoxes(workspaceId).then(b => { if (live) setNone(!b.length) }).catch(() => {})
    return () => { live = false }
  }, [workspaceId])
  return none
}

const TONE: Record<Runs, BadgeTone> = { computer: 'accent', cloud: 'info' }

/** The chip after a header's title: where the agent runs, fixed once made — said by its help. */
export function RunsBadge({ runs }: { runs: Runs }) {
  const { Icon, fact } = RUNS[runs]
  return <Flex as="span" align="center" gap="6px" flexShrink={0}>
    <Badge tone={TONE[runs]} size="md" display="inline-flex" alignItems="center" gap="6px" whiteSpace="nowrap" aria-label={fact}>
      <Icon size={14} aria-hidden />{fact}</Badge>
    <HelpPopover label="Where it runs"><Text fontSize="13px" lineHeight="1.5">{FIXED_HELP}</Text></HelpPopover>
  </Flex>
}

/** The muted line under a header's title: what running there means. `workspaceId`: a cloud agent
 *  with no project, which needs a workspace box -- with none, the way to add one. */
export function RunsDetail({ runs, workspace, workspaceId = null }: { runs: Runs; workspace: string; workspaceId?: number | null }) {
  const navigate = useNavigate()
  const noBox = useNoBox(runs === 'cloud' ? workspaceId : null)
  return <Flex align="center" gap="8px" wrap="wrap">
    <Text fontSize="12.5px" color="fg.muted">{RUNS[runs].hint(workspace)}</Text>
    {noBox && <Button variant="link" size="sm" fontSize="12.5px" color="warning.solid" onClick={() => navigate(BOXES_PATH)}>{NO_BOX}</Button>}
  </Flex>
}

/** The small badge on a list row. */
export function RunsTag({ runs }: { runs: Runs }) {
  const { Icon, short, fact } = RUNS[runs]
  return <Flex as="span" display="inline-flex" align="center" gap="3px" flexShrink={0} px="5px" borderRadius="4px" bg="bg.hover"
    color="fg.muted" fontSize="11px" fontWeight={500} lineHeight="18px" aria-label={fact} title={fact}><Icon size={11} aria-hidden />{short}</Flex>
}
