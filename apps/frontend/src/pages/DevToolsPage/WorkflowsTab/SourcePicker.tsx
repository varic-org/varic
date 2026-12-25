// The agent node's Sources field: three modes, and in the third a MULTI-SELECT of the
// project's by-address connections. What it decides lives in sourcesMode.ts; this file
// only renders it. The copy never names the protocol (test/mcp_word.test.mjs).
//
// THE MODES STAY RADIOS, AND THAT IS NOT A HALF-MEASURE. "Use every source" is not "every
// source ticked today": a connection added next month is included by the first and excluded
// by the second. Collapsing the two into one control would make the difference invisible at
// the moment it matters, which is months later, in a run nobody is watching.
//
// A LIST BECAME A SELECT. A column of checkboxes shows everything at once and costs the panel
// its whole height to do it; the select shows what is CHOSEN on its trigger and the rest one
// press away, and it is the same control, with the same keyboard, as every other choice on
// the screen. The filter box the long list grew is gone with it — a select jumps to a row as
// you type its name.

import { useId, useMemo } from 'react'
import { Box, Flex, MultiSelect, Radio, Skeleton, Text } from '@varic/ui'
import type { Connection as Conn } from '../../../services/connectionService'
import type { CanvasPalette } from './workflowCanvas'
import { help, noteBox, sec, sectionHead } from './inspectorMeta'
import { heldHelp } from './limited'
import { countMeta, sourceRows } from './sourcesMode'
import type { ConnectionsStatus, SourceRow, SourcesMode } from './sourcesMode'

const MODES: [SourcesMode, string, string][] = [
  ['off', "Don't use sources", 'Works from its input and the tools ticked above.'],
  ['all', 'Use every source', 'Offered every source this project has turned on, except its SQL databases; it decides which to ask.'],
  ['selected', 'Use only these', 'Offered just the sources you tick.'],
]

// The radio label's left edge: the native input plus the primitive's 8px gap.
const INDENT = '21px'

const SOURCES_NOTE = 'A source declares its own tools when the step runs, so the run names every tool it actually called. Turning a source off in Integrations stops every step using it, ticked or not.'
const EMPTY_NOTE = 'No sources yet — add one under Sources in Integrations and it appears here.'
const FAILED_NOTE = "Couldn't load this project's connections — reload the page to try again."

function SourcePicker({ pal, mode, ids, connections, status, onMode, onIds }: {
  pal: CanvasPalette
  mode: SourcesMode
  ids: number[]
  connections: Conn[]
  status: ConnectionsStatus
  onMode: (m: SourcesMode) => void
  onIds: (ids: number[]) => void
}) {
  const rows = useMemo(() => sourceRows(connections, ids), [connections, ids])
  const meta = countMeta(mode, status, rows, ids)
  // "Use only these" with nothing ticked: Apply is refused (Inspector), and the reason is
  // said HERE whatever the fetch is doing — inside the list it vanished on exactly the
  // branches (no rows, failed, loading) where a reader most needs it.
  const empty = mode === 'selected' && ids.length === 0
  const hintId = useId()
  const heldId = useId()
  // A ticked source this person may not use holds the step as it is: no mode drops it.
  const held = mode === 'selected' ? rows.filter(r => r.closed).map(r => r.name) : []

  // The ids are numbers on the node and strings in the control — converted at this one
  // seam, so nothing downstream has to know the control's shape.
  const items = rows.map((r: SourceRow) => ({
    value: String(r.id),
    label: r.name,
    subtext: (
      <Text as="span" fontSize="12px" color={r.tone === 'warn' ? pal.warnText : pal.muted2}>
        {r.line2}
      </Text>
    ),
    dimmed: r.off || r.closed,
    disabled: r.closed,
    locked: r.closed,
  }))

  const list = (
    <Box pl={INDENT} mt="8px">
      <MultiSelect
        items={items}
        value={ids.map(String)}
        onValueChange={vs => onIds(vs.map(Number))}
        placeholder="Choose sources"
        aria-label="Sources this step may ask"
        size="sm"
        invalid={empty}
      />
    </Box>
  )

  const skeleton = (
    <Box pl={INDENT} mt="8px" aria-busy="true">
      {[0, 1, 2].map(i => (
        <Box key={i} mb="8px"><Skeleton height="13px" w="55%" mb="4px" /><Skeleton height="12px" w="35%" /></Box>
      ))}
    </Box>
  )

  const body = status === 'loading' ? skeleton
    : status === 'failed' ? (
      <Box mt="8px" fontSize="12px" borderRadius="8px" p="9px 11px" bg={pal.warnBg} color={pal.warnText}
        border={`1px solid ${pal.warnBorder}`}>{FAILED_NOTE}</Box>
    )
    : rows.length === 0 ? <Box mt="8px">{noteBox(pal, EMPTY_NOTE)}</Box>
    : (
      <>
        {mode === 'selected' && list}
        {help(pal, SOURCES_NOTE)}
      </>
    )

  return (
    <Box {...sec(pal)}>
      {sectionHead(pal, 'Sources', meta && <Box as="span" fontSize="11px" color={pal.muted2} aria-live="polite">{meta}</Box>)}
      <Flex direction="column" gap="8px" role="radiogroup" aria-label="Sources this step may ask"
        aria-describedby={held.length > 0 ? heldId : undefined}>
        {MODES.map(([m, title, desc]) => (
          <Radio key={m} name="agent-sources-mode" value={m} checked={mode === m} disabled={held.length > 0 && m !== mode} onChange={() => onMode(m)}
            label={
              <Box>
                <Text fontSize="13px" color={pal.text}>{title}</Text>
                <Text fontSize="12px" color={pal.muted2} lineHeight="1.45">{desc}</Text>
              </Box>
            } />
        ))}
      </Flex>
      {mode !== 'off' && body}
      {held.length > 0 && <Box id={heldId}>{help(pal, heldHelp(held))}</Box>}
      {empty && (
        <Text id={hintId} fontSize="11.5px" color={pal.dangerText} mt="4px" pl={INDENT}>
          Tick at least one source, or choose Use every source.
        </Text>
      )}
    </Box>
  )
}

export { SourcePicker }
