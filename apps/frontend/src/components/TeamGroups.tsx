import type { ReactNode } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import type { TeamState } from '../utils/teamRows'

const LINE = { px: '10px', fontSize: '12.5px', color: 'fg.muted' } as const

/** One group of a mixed page: its title, where it lives, and its rows -- or why there are none. */
export function Group({ title, icon, hint, state, empty, children }: {
  title?: string; icon?: ReactNode; hint?: string; state?: TeamState<unknown, unknown>; empty?: string; children?: ReactNode
}) {
  return (
    <Flex direction="column" gap="4px">
      {title && <Flex as="h3" align="center" gap="6px" p="6px 10px 0" fontSize="11px" fontWeight={600} letterSpacing="0.07em" textTransform="uppercase"
        color="fg.subtle">{icon}{title}</Flex>}
      {hint && <Text {...LINE} mb="4px">{hint}</Text>}
      {state?.kind === 'loading' && <Text {...LINE}>Loading…</Text>}
      {state?.kind === 'unavailable' && <Box role="status"><Text {...LINE}>{state.text}</Text>
        {state.reason && <Text {...LINE} color="fg.subtle">{state.reason}</Text>}</Box>}
      {(!state || state.kind === 'ready') && (children || (empty && <Text {...LINE}>{empty}</Text>))}
    </Flex>
  )
}

/** The hosted page inside the app's window: "just me" rows are the app's own, one step away.
 *  A full navigation, so the shell sees it and hands the window back. */
export function MineLink({ path }: { path: string }) {
  return (
    <Button variant="ghost" w="100%" justifyContent="space-between" onClick={() => window.location.assign(path)}>
      <Text>On this computer</Text><Text aria-hidden="true">›</Text>
    </Button>
  )
}
