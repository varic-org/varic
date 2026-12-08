import { useEffect, useMemo, useState } from 'react'
import { Box, Flex, Text } from '@varic/ui'
import { dockSegments, liveAnnouncement, liveNow } from './setupLive'
import type { DockSegment } from './setupLive'
import type { SetupLiveStatus } from '../../../services/devtoolsService/setupTypes'

// The dock's line while a run works or waits (R733): what it is doing, from the box's latest
// snapshot, ticking on between snapshots. One line; what does not fit is dropped from the right.
// The clock is hidden from assistive tech, which hears a state change, a new step or a new
// question instead.

const COLOR: Record<DockSegment['tone'], string> = {
  default: 'fg.default', muted: 'fg.muted', danger: 'danger.solid', warning: 'warning.solid',
}

export function SetupStatusLine({ snap }: { snap: SetupLiveStatus }) {
  const receivedAt = useMemo(() => Date.now(), [snap])
  const [now, setNow] = useState(receivedAt)
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(id)
  }, [])
  const segments = dockSegments(liveNow(snap, receivedAt, Math.max(now, receivedAt)))
  return (
    <>
      <Flex as="span" flex="1" minW={0} overflow="hidden" whiteSpace="nowrap" align="baseline" fontSize="12px">
        {segments.map((s, i) => (
          <Text as="span" key={s.key} flexShrink={0} fontSize="12px" aria-hidden={s.ticking ? true : undefined}>
            {i > 0 && <Text as="span" fontSize="12px" color="fg.muted">{s.sep}</Text>}
            <Text as="span" fontSize="12px" color={COLOR[s.tone]} title={s.title}
              fontWeight={s.tone === 'default' ? 600 : undefined} fontFamily={s.mono ? 'mono' : undefined}>
              {s.text}
            </Text>
          </Text>
        ))}
      </Flex>
      <Box as="span" role="status" aria-live="polite" position="absolute" w="1px" h="1px" overflow="hidden"
        clip="rect(0 0 0 0)" whiteSpace="nowrap">
        {liveAnnouncement(snap)}
      </Box>
    </>
  )
}
