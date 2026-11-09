import { Flex, Text } from '@varic/ui'
import type { SourcesUsed } from './sourcesConsulted'
import { NO_SOURCES_LINE, sourcesHeader, sourcesRows } from './sourcesConsulted'
import type { TraceEvent } from './types'
import { TurnTrace } from './TurnTrace'

// The "Sources consulted" account under an answer (R410).
//
// NOT A SECOND TRACE. It is `TurnTrace` with a caller-named header — the `headerLabel`
// slot that already exists for the setup run — so the chevron slot, the caption, the
// 2px rail and the bullet rows are literally the same components the turn trace uses.
// A parallel implementation would drift the moment either one is restyled.
//
// NO RUNTIME IS PASSED, deliberately. `runtime` gates the trace's honesty chrome (filled
// bullets and the codex footnote), and these rows are not the dialect's steps —
// they are the runtime's own names. Unknown chrome claims nothing, which is correct here:
// hollow bullets, no footnote, and no chevron on a row that carries no detail.
export function SourcesNotice({ sources }: { sources: SourcesUsed }) {
  const rows = sourcesRows(sources)
  if (rows.length === 0) {
    // A sentence, not an empty list. NOTHING TO SAY means no source answered AND none was
    // withheld or dropped — a turn that withheld a tool has something to show even when it
    // consulted nothing. px/py match the trace header's own hit area so this
    // line sits on the same baseline grid as the header it replaces.
    return (
      <Text textStyle="caption" color="fg.muted" px="6px" py="3px" mt="8px">
        {NO_SOURCES_LINE}
      </Text>
    )
  }
  // A withheld tool and a dropped server are FAILED rows — the danger mark plus their own
  // words, because the trace's default failed wording ('— didn't finish') is about a step
  // that broke, and a tool withheld on purpose did not break.
  const events: TraceEvent[] = rows.map(row => ({
    t: 'step',
    label: row.label,
    state: row.failed ? 'failed' : 'done',
    ...(row.suffix ? { stateSuffix: row.suffix } : {}),
  }))
  return (
    <Flex justify="flex-start" mt="8px">
      <TurnTrace events={events} phase="done" headerLabel={sourcesHeader(rows)} />
    </Flex>
  )
}
