// A proposed setup, in the inspector's own words, and its Apply. A newer draft dims this one.
import { useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Flex, Input, Text } from '@varic/ui'
import { Check, TriangleAlert } from '@varic/ui/icons'
import { onBox } from '../../../../services/agentsLocalService'
import { LABEL } from '../Inspector/parts'
import { CopyButton } from '../CopyButton'
import { webhookReach } from '../WebhookFields'
import type { CardRow } from './cardRows'

interface DraftCardProps {
  name: string
  rows: CardRow[]
  /** The agent's triggers are read: until then Apply could make one twice. */
  ready: boolean
  problems: string[]
  /** Something it needs is not connected yet. */
  unmet: boolean
  replaced: boolean
  applied: boolean
  applying: boolean
  error: string
  /** The person typed instructions of their own: Apply asks before replacing them. Asked at the
   *  click, since typing in the form does not draw this card again. */
  typed: () => boolean
  /** Picks the channel of its Slack triggers that have none. */
  channels?: ReactNode
  /** It has triggers, which wait for Save and start. */
  starts: boolean
  /** The new webhooks' URLs, shown once. */
  hooks: string[]
  onApply: (keepInstructions: boolean) => void
}

export function DraftCard({ name, rows, ready, problems, unmet, replaced, applied, applying, error, typed, channels, starts, hooks, onApply }: DraftCardProps) {
  const [asking, setAsking] = useState(false)
  const apply = (keep: boolean) => { setAsking(false); onApply(keep) }
  return <Box borderWidth="1px" borderColor="border.default" borderRadius="12px" p="14px" bg="bg.canvas" opacity={replaced ? 0.6 : 1}>
    <Text {...LABEL}>Proposed setup</Text>
    <Text mt="4px" fontSize="16px" fontWeight={600}>{name}</Text>
    {replaced && <Text fontSize="12px" color="fg.muted">Replaced by a newer draft</Text>}
    <Box as="dl" mt="10px">
      {rows.map(r => <Box key={r.label} py="6px" borderTopWidth="1px" borderColor="border.subtle">
        <Text as="dt" fontSize="12px" color="fg.muted">{r.label}</Text>
        <Text as="dd" fontSize="13.5px" lineHeight="1.45" overflowWrap="anywhere">{r.value}</Text>
        {r.changes?.map(c => <Text key={c} as="dd" fontSize="12.5px" color="fg.muted" overflowWrap="anywhere">{c}</Text>)}
        {r.opens?.map(c => <Flex key={c} as="dd" align="baseline" gap="6px" mt="4px" px="8px" py="3px" borderRadius="6px" bg="warning.subtle" color="warning.solid"
          fontSize="12.5px" fontWeight={600} overflowWrap="anywhere"><Box as="span" flexShrink={0} alignSelf="center"><TriangleAlert size={13} aria-label="Gives it more room" /></Box>{c}</Flex>)}
      </Box>)}
    </Box>
    {problems.length > 0 && <Box as="ul" mt="8px" pl="18px" fontSize="12.5px" color="warning.solid">
      {problems.map(p => <li key={p}>{p}</li>)}</Box>}
    {!replaced && <>
      {unmet && !applied && <Text mt="10px" fontSize="12.5px" color="fg.muted">You can apply now and connect later. It won’t run until then.</Text>}
      {channels && <Box mt="12px">
        {applied && <Text mb="6px" fontSize="12.5px" color="warning.solid">Pick a channel to add its Slack trigger.</Text>}
        {channels}
      </Box>}
      {asking ? <Box mt="12px" p="10px" borderRadius="8px" bg="bg.subtle">
        <Text fontSize="13px" fontWeight={500}>Replace what you wrote?</Text>
        <Flex gap="8px" mt="8px">
          <Button size="sm" onClick={() => apply(false)}>Replace</Button>
          <Button size="sm" variant="ghost" onClick={() => apply(true)}>Keep mine</Button>
        </Flex>
      </Box>
        : <Button mt="12px" w="100%" h="36px" disabled={applied || applying || !ready} onClick={() => typed() ? setAsking(true) : apply(false)}>
          {applied ? <><Check size={14} />Applied</> : applying ? 'Applying…' : ready ? 'Apply to form' : 'Reading its triggers…'}</Button>}
      {applied && <Text mt="8px" fontSize="12.5px" color="fg.muted">Name, instructions and settings are filled in — check them on the left.{starts && ' Its triggers stay off until Save and start.'} Keep chatting to change anything.</Text>}
      {hooks.map(url => <Box key={url} mt="10px">
        <Text fontSize="12.5px" fontWeight={500}>Webhook URL</Text>
        <Flex gap="6px" mt="4px"><Input readOnly value={url} fontFamily="mono" fontSize="12px" aria-label="Webhook URL" /><CopyButton text={url} variant="outline" /></Flex>
        <Text fontSize="12px" color="warning.solid" mt="4px">Shown once — copy it now. Anyone with it can start this agent.</Text>
        <Text fontSize="12px" color="fg.muted" mt="4px">POST a JSON body to it. {webhookReach(onBox())}</Text>
      </Box>)}
      {error && <Text role="alert" mt="8px" fontSize="12.5px" color="danger.solid">{error}</Text>}
    </>}
  </Box>
}
