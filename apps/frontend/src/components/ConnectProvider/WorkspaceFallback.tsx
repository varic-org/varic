// The one line under a project's AI choice naming what the workspace's AI is: each provider the
// workspace holds and whose it is, read as Settings › AI providers reads them. A local project
// looks at mine first, then the team's; a cloud one at the team's alone.
import { useNavigate } from 'react-router-dom'
import { Button, Flex, Text } from '@varic/ui'
import { isHeld } from './target'
import type { Holder } from './holderParts'
import { PROVIDERS } from '../../providers/registry'

/** `holders`: the workspace's lines as the cards beside it read them (`useWorkspaceHolders`), so
 *  the two never disagree. `link` false: those lines are on the same surface (the connect
 *  dialog), so no way out to them. */
export function WorkspaceFallback({ isLocal, holders, link = true }: { isLocal: boolean; holders: Holder[]; link?: boolean }) {
  const navigate = useNavigate()
  const mine = holders.find(h => h.who === 'mine')
  const team = holders.find(h => h.who === 'team')
  if (!holders.length || holders.some(h => !h.target.ready && !h.unknown)) return null
  const named = PROVIDERS.flatMap(p => {
    const own = !!mine && isLocal && isHeld(mine.target.held(p.id))
    const theirs = !!team && !team.unknown && isHeld(team.target.held(p.id))
    return own ? [`${p.label} (Only me)`] : theirs ? [`${p.label} (Everyone)`] : []
  })
  return <Flex align="center" gap="4px" wrap="wrap" maxW="760px">
    <Text fontSize="12.5px" color="fg.muted">{named.length
      ? `When this project has no key of its own, it uses the workspace’s: ${named.join(', ')}.`
      : 'The workspace has no AI connected yet.'}</Text>
    {link && <Button variant="ghost" size="sm" h="24px" fontSize="12.5px" onClick={() => navigate('/devtools?tab=settings&section=providers')}>
      Change in AI providers ›</Button>}
  </Flex>
}
