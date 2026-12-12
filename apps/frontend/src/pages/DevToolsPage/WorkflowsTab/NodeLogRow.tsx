import { useId, useState } from 'react'
import { Box, Button, Flex, Link, Text } from '@varic/ui'
import { useCanvasPalette } from './workflowCanvas'
import type { LogLine } from './nodeLogRows'
import type { ReasonLine } from './sourceReasons'

const NUMS = { fontVariantNumeric: 'tabular-nums' } as const

/** One trace event as one row — `[+62.0s | kind | message | end]` — or the `pass 2 of N`
 *  hairline between passes. Error rows are not colour-only: a 2 px danger rail and the `!`
 *  in the message (LogRow's treatment); every other row keeps a transparent rail so nothing
 *  shifts. The words come from nodeLogRows.ts, where they are tested. */
export function NodeLogRow({ line }: { line: LogLine }) {
  const pal = useCanvasPalette()
  const [open, setOpen] = useState(false)
  const listId = useId()
  if ('pass' in line) {
    const rule = { content: '""', flex: 1, h: '1px', bg: pal.rowBorder }
    return (
      <Flex align="center" gap="10px" color={pal.muted} fontSize="11px" my="5px" _before={rule} _after={rule}>{line.pass}</Flex>
    )
  }
  const danger = line.tone === 'danger'
  const kindColor = danger ? pal.dangerText : line.tone === 'warning' ? pal.warnText : pal.muted
  const msgColor = danger ? pal.dangerText : line.tone === 'warning' ? pal.warnText : pal.text
  const reasons = line.reasons ?? []
  return (
    <>
    <Box display="grid" gridTemplateColumns="7ch 8ch 1fr auto" columnGap="10px" alignItems="baseline"
      py="1px" pl="4px" ml="-6px" borderLeft="2px solid" borderColor={danger ? pal.dangerText : 'transparent'}>
      <Text as="span" color={pal.muted} textAlign="right" css={NUMS}>{line.t}</Text>
      <Text as="span" color={kindColor} overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap" title={line.kind}>{line.kind}</Text>
      <Text as="span" color={msgColor} fontWeight={line.tone === 'strong' ? 600 : 400} whiteSpace="pre-wrap" wordBreak="break-word">{line.message}</Text>
      {reasons.length ? (
        <Button variant="plain" size="sm" h="auto" minH="0" px="0" color={pal.warnText} fontSize="inherit"
          whiteSpace="nowrap" css={NUMS} onClick={() => setOpen(o => !o)}
          aria-expanded={open} aria-controls={open ? listId : undefined}>
          {line.end}
        </Button>
      ) : (
        <Text as="span" color={pal.muted} textAlign="right" whiteSpace="nowrap" css={NUMS}>{line.end}</Text>
      )}
    </Box>
    {open && (
      <Box id={listId} pl="calc(15ch + 20px)" pb="2px">
        {reasons.map((r, i) => <ReasonText key={i} r={r} color={pal.warnText} />)}
      </Box>
    )}
    </>
  )
}

/** One source a step could not ask, in the warning tone; "Integrations" opens its row. */
function ReasonText({ r, color }: { r: ReasonLine; color: string }) {
  return (
    <Text color={color} whiteSpace="pre-wrap" wordBreak="break-word">
      {r.before}
      {r.href ? <Link href={r.href} color={color} textDecoration="underline">{r.link}</Link> : r.link}
      {r.after}
    </Text>
  )
}
