import { useEffect, useRef, useState } from 'react'
import { Box, Button, Flex, Popover, ProgressRing, Separator, Text } from '@varic/ui'
import { TriangleAlert } from '@varic/ui/icons'
import type { ChatContext } from '../../../services/devtoolsService/chatTypes'
import { compressBlock, fmtK, ringAriaLabel, ringLabel, ringPct, ringState, stateLine } from './contextMeter'
import type { RingState } from './contextMeter'
import type { useChatContext } from './useChatContext'

const OPEN_MS = 150
const CLOSE_MS = 200

const warm = (s: RingState) => s === 'near' || s === 'full'

function stateRow(ctx: ChatContext, state: RingState) {
  const line = stateLine(ctx, state)
  if (!line) return null
  return <Flex align="center" gap="6px" mt="6px" fontSize="12px" color="warning.solid">
    <TriangleAlert size={12} aria-hidden="true" /><Text as="span">{line}</Text>
  </Flex>
}

function reading(ctx: ChatContext, state: RingState) {
  if (state === 'pending') return <Text fontSize="12px" color="fg.muted" mt="6px">Compressed · updates after next reply</Text>
  if (state === 'unknown' || !ctx.window) return <>
    <Text fontFamily="mono" fontSize="16px" fontWeight={650} color="fg.default" mt="6px">{fmtK(ctx.used)} used</Text>
    <Text fontSize="12px" color="fg.muted" mt="2px">Window unknown</Text>
  </>
  const pct = ringPct(ctx)
  return <>
    <Text role="meter" aria-valuemin={0} aria-valuemax={ctx.window!} aria-valuenow={ctx.used}
      aria-valuetext={`${fmtK(ctx.used)} of ${fmtK(ctx.window!)}, ${pct}%`}
      fontFamily="mono" fontSize="16px" fontWeight={650} color="fg.default" mt="6px">
      {fmtK(ctx.used)} / {fmtK(ctx.window!)}
    </Text>
    <Text fontSize="12px" color="fg.muted" mt="2px">
      Compresses at {fmtK(ctx.threshold)} · {fmtK(Math.max(0, ctx.threshold - ctx.used))} left
    </Text>
  </>
}

interface ContextRingProps {
  view: ReturnType<typeof useChatContext>
  streaming: boolean
}

/** The composer's context meter: a ring and its share, and on open the numbers and Compress now. */
export function ContextRing({ view, streaming }: ContextRingProps) {
  const { context: ctx, modelName, real, action, compress, compressing, compressError } = view
  const [open, setOpen] = useState(false)
  const [byHover, setByHover] = useState(false)
  const timer = useRef<ReturnType<typeof setTimeout>>()
  useEffect(() => () => clearTimeout(timer.current), [])
  const state = ringState(ctx, action)
  if (!ctx || state === 'hidden') return null

  const later = (fn: () => void, ms: number) => { clearTimeout(timer.current); timer.current = setTimeout(fn, ms) }
  const hoverIn = () => later(() => { if (!open) { setByHover(true); setOpen(true) } }, open ? 0 : OPEN_MS)
  const hoverOut = () => later(() => { if (byHover) setOpen(false) }, CLOSE_MS)
  const label = ringLabel(ctx, state)
  const tone = warm(state) ? 'warning.solid' : 'accent.solid'
  const blocked = real ? compressBlock(real, streaming) : 'Wait for the reply to finish'
  const off = !!blocked || compressing
  const header = state === 'pending' || state === 'unknown' ? '' : label

  return (
    <Popover open={open} onOpenChange={e => { setOpen(e.open); if (!e.open) setByHover(false) }}
      autoFocus={!byHover} positioning={{ placement: 'top-end' }}>
      <Popover.Trigger asChild>
        <Button variant="plain" h="24px" minH="24px" minW="0" px="6px" gap="5px" borderRadius="6px"
          display="inline-flex" alignItems="center" _hover={{ bg: 'bg.hover' }}
          aria-label={ringAriaLabel(ctx, state)} aria-haspopup="dialog" aria-expanded={open}
          onClick={() => setByHover(false)} onPointerEnter={hoverIn} onPointerLeave={hoverOut}>
          {state !== 'unknown' && (
            <ProgressRing value={state === 'full' ? 1 : ctx.window ? ctx.used / ctx.window : 0} color={tone}
              dashed={state === 'pending'}
              notch={ctx.window && state !== 'pending' ? Math.min(1, ctx.threshold / ctx.window) : undefined} />
          )}
          {label && (
            <Text as="span" fontFamily="mono" fontSize="11px" color={warm(state) ? 'warning.solid' : 'fg.muted'}
              fontWeight={warm(state) ? 650 : undefined}>{label}</Text>
          )}
        </Button>
      </Popover.Trigger>
      <Popover.Content p="12px" width="260px" onPointerEnter={() => clearTimeout(timer.current)} onPointerLeave={hoverOut}>
        <Flex justify="space-between" align="center">
          <Text fontSize="11px" color="fg.muted">Context</Text>
          {header && <Text fontFamily="mono" fontSize="11px" color={warm(state) ? 'warning.solid' : 'fg.muted'}>{header}</Text>}
        </Flex>
        {reading(ctx, state)}
        {stateRow(ctx, state)}
        <Flex gap="6px" mt="6px" fontSize="12px" minW="0">
          <Text as="span" color="fg.muted" flexShrink={0}>Model</Text>
          <Text as="span" fontFamily="mono" color="fg.default" truncate>{modelName}</Text>
        </Flex>
        <Separator borderColor="border.subtle" my="10px" />
        <Button variant="outline" size="sm" w="100%" aria-disabled={off || undefined} aria-busy={compressing || undefined}
          cursor={off ? 'not-allowed' : 'pointer'}
          onClick={() => { if (!off) compress().then(ok => { if (ok) setOpen(false) }) }}>
          {compressing ? 'Compressing…' : 'Compress now'}
        </Button>
        {blocked && <Text fontSize="12px" color="fg.muted" mt="6px">{blocked}</Text>}
        {compressError && !compressing && <Text fontSize="12px" color="danger.solid" mt="6px">{compressError}</Text>}
      </Popover.Content>
    </Popover>
  )
}

/** One line under the mode row once the picker moves off the conversation's model. */
export function ContextNote({ note }: { note: ReturnType<typeof useChatContext>['note'] }) {
  if (!note) return null
  const color = note.tone === 'warning' ? 'warning.solid' : 'fg.muted'
  return (
    <Flex role="status" justify="flex-end" align="center" gap="6px" mt="-4px" mb="8px" color={color}>
      {note.tone === 'warning' && <Box as="span" display="inline-flex" aria-hidden="true"><TriangleAlert size={12} /></Box>}
      <Text fontSize="12px" lineHeight="1.4" color={color}>{note.text}</Text>
    </Flex>
  )
}
