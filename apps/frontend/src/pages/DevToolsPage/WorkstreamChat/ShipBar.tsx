import { Button, Flex, Link, Text } from '@varic/ui'
import { CircleCheck, Rocket } from '@varic/ui/icons'
import type { StreamBuild } from '../../../services/devtoolsService/streamTypes'
import type { shipBar } from './steps'

interface ShipProps {
  build: StreamBuild
  bar: ReturnType<typeof shipBar>
  branch: string
}

interface ShipButtonProps extends ShipProps {
  /** Why Ship cannot start now ('' = it can). */
  wait: string
  onShip: () => void
}

/** Ships the steps made since the last ship; in the workstream's header once there is one to
 *  ship. Its hint says where they go. */
export function ShipButton({ build, bar, branch, wait, onShip }: ShipButtonProps) {
  if (bar.done || !(bar.steps > 0 || bar.busy === 'ship')) return null
  const count = `${bar.steps} ${build.shipped ? 'new ' : ''}${bar.steps === 1 ? 'step' : 'steps'}`
  const where = build.ships === 'pr' ? `Opens a pull request from ${branch} with ${count}` : `Puts ${count} on branch ${branch}`
  return <Button size="sm" h="28px" minH="28px" loading={bar.busy === 'ship'} loadingText="Shipping…" disabled={!!wait}
    title={wait || where} aria-label={`Ship. ${wait || where}`} onClick={onShip}><Rocket size={13} />Ship</Button>
}

interface ShipBarProps extends ShipProps {
  /** Why the revert or ship just asked for was turned away. */
  refused: string
}

/** Where the last ship went, a revert under way, and why the last revert or ship failed. Shown
 *  once there is something to say. */
export function ShipBar({ build, bar, branch, refused }: ShipBarProps) {
  const { shipped } = build
  const error = refused || bar.error
  const done = bar.done && !bar.busy && !!shipped
  const row = done || bar.busy === 'revert'
  if (!row && !error) return null
  const pr = build.ships === 'pr'
  return <Flex direction="column" gap="4px" flexShrink={0} mx="32px" mb="10px" p="8px 12px" borderWidth="1px" borderRadius="10px"
    borderColor={done ? 'success.solid/40' : 'border.default'} bg={done ? 'success.subtle' : 'bg.subtle'}>
    {row && <Flex align="center" gap="10px" fontSize="13px" minH="32px">
      {bar.busy === 'revert' ? <Text flex="1" color="fg.muted" role="status">Reverting a step…</Text>
        : shipped && <>
          <Flex as="span" color="success.solid"><CircleCheck size={15} /></Flex>
          <Text flex="1" role="status">{pr && shipped.pr_url
            ? <>Shipped · <Link href={shipped.pr_url} target="_blank" rel="noreferrer" color="accent.solid" fontWeight={600}
              aria-label="Pull request, opens in your browser">pull request</Link> ({shipped.sha.slice(0, 7)})</>
            : <>Shipped to <Text as="span" fontFamily="mono" color="fg.default">{branch}</Text> ({shipped.sha.slice(0, 7)})</>}</Text>
        </>}
    </Flex>}
    {error && <Text role="alert" fontSize="13px" color="danger.solid">{error}</Text>}
  </Flex>
}
