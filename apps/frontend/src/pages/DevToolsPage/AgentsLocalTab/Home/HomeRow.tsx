// One of your agents on Home: a round face for what starts it, its name, the line that matters now,
// its last 7 days, and its status. The face and a chip take the status's colour when it works or needs you.
import { useId } from 'react'
import { Badge, Box, Button, Flex, Text, VendorMark } from '@varic/ui'
import { ChevronRight, MessageSquare } from '@varic/ui/icons'
import type { TriggerKind } from '../../../../services/agentsTriggerTypes'
import { DayBars } from '../Activity/HealthStrip'
import type { HomeState, week } from '../homeRows'
import { KIND_ICON } from '../Inspector/triggerKinds'

export type Face = TriggerKind | 'github' | 'chat'

export interface HomeRowData {
  name: string
  /** What starts it, as its glyph; `app`: the logo beside its line. */
  face: Face
  app?: 'slack' | 'teams' | 'github'
  /** What it is for, when Varic made it for one job. */
  label?: string
  line: string
  state: HomeState
  /** Said in a chip: it works, waits or needs you. */
  chip?: string
  /** When its last run ended. */
  time: string
  week?: ReturnType<typeof week>
}

const GLYPH: Record<Face, typeof MessageSquare> = { ...KIND_ICON, chat: MessageSquare }
const CALM = { bg: 'accent.subtle', color: 'accent.solid' }
const FACE: Partial<Record<HomeState, typeof CALM>> = {
  attention: { bg: 'warning.solid', color: 'bg.canvas' }, failed: { bg: 'danger.solid', color: 'bg.canvas' }, working: { bg: 'button.solid', color: 'button.fg' },
}
const CHIP: Partial<Record<HomeState, { dot: string; borderColor: string; bg?: string }>> = {
  attention: { dot: 'warning.solid', borderColor: 'warning.solid/40', bg: 'warning.subtle' },
  failed: { dot: 'danger.solid', borderColor: 'danger.solid/30', bg: 'danger.subtle' },
  working: { dot: 'accent.solid', borderColor: 'accent.solid/30' },
}

/** Its status in words: the chip's, else how its last run ended. */
const statusOf = (row: HomeRowData) =>
  row.chip ?? (row.state === 'done' ? `Done ${row.time}` : row.state === 'stopped' ? `Stopped · ${row.time}` : 'No runs yet')

function Status({ row }: { row: HomeRowData }) {
  if (row.chip) {
    const { dot, ...skin } = CHIP[row.state] ?? { dot: 'fg.muted', borderColor: 'border.default' }
    return <Flex align="center" gap="6px" h="26px" px="11px" borderWidth="1px" borderRadius="full" fontSize="13px" fontWeight={600} {...skin}>
      <Box aria-hidden w="8px" h="8px" borderRadius={row.state === 'failed' ? '2px' : 'full'} bg={dot} />{row.chip}</Flex>
  }
  if (row.state === 'idle') return <Text fontSize="14px" color="fg.muted">{statusOf(row)}</Text>
  return <Box textAlign={{ base: 'left', md: 'right' }} lineHeight="1.4">
    <Text fontSize="14px" fontWeight={600} color="fg.muted">{row.state === 'done' ? 'Done' : 'Stopped'}</Text>
    <Text fontSize="13px" color="fg.muted">{row.time}</Text></Box>
}

export function HomeRow({ row, tall, onOpen }: { row: HomeRowData; tall: boolean; onOpen: () => void }) {
  const Glyph = GLYPH[row.face]
  const plain = !row.chip
  const about = useId(), days = useId()
  // Named short (its name and status); the line under it and its 7 days are its description.
  return <Button variant="ghost" onClick={onOpen} aria-label={`${row.name} · ${statusOf(row)}`} aria-describedby={row.week ? `${about} ${days}` : about}
    w="100%" h="auto" minH={tall ? '80px' : '58px'} gap="16px" justifyContent="flex-start" pl="16px" pr="20px" py="8px"
    borderWidth="0" borderRadius="0" textAlign="left" fontWeight="normal" whiteSpace="normal" _focusVisible={{ outlineOffset: '-2px' }}>
    <Flex aria-hidden align="center" justify="center" w="44px" h="44px" flexShrink={0} borderRadius="full" {...(FACE[row.state] ?? CALM)}><Glyph size={20} /></Flex>
    <Flex flex="1" minW="0" align="center" wrap="wrap" columnGap="16px" rowGap="6px">
      <Box flex="1 1 180px" minW="0">
        <Flex align="center" gap="8px" minW="0">
          <Text fontSize="17px" fontWeight={600} lineHeight="1.4" truncate>{row.name}</Text>
          {row.label && <Badge size="sm">{row.label}</Badge>}
        </Flex>
        <Flex id={about} align="center" gap="6px" minW="0">
          {plain && row.app && <VendorMark id={row.app} size={16} tone="brand" />}
          <Text fontSize="14px" color={plain ? 'fg.muted' : undefined} truncate>{row.line}</Text>
        </Flex>
      </Box>
      <Flex align="center" wrap="wrap" columnGap="16px" rowGap="6px" maxW="100%" flexShrink={0} whiteSpace="nowrap">
        {row.week && <Flex id={days} align="center" gap="8px" title={row.week.tip}>
          <DayBars days={row.week.days} h={24} w={6} />
          <Text w="42px" fontSize="14px" fontWeight={600} fontVariantNumeric="tabular-nums">{row.week.pct}</Text></Flex>}
        {/* One width, so the bars line up down the list. */}
        <Flex minW={{ base: '0', md: '136px' }} justify="flex-end"><Status row={row} /></Flex>
      </Flex>
    </Flex>
    <Box color="fg.muted" flexShrink={0}><ChevronRight size={18} aria-hidden /></Box>
  </Button>
}
