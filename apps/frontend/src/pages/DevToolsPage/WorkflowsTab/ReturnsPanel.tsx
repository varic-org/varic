import { useState } from 'react'
import { Box, Flex } from '../../../design-system'
import type { Skill } from '../../../services/skillService'
import type { CanvasPalette } from './workflowCanvas'
import { useCanvasPalette, MONO } from './workflowCanvas'
import type { RefOpt } from './workflowShapes'
import { shapeOf, type ShapeField } from './workflowShapes'
import { fieldLabel, help, sectionHead } from './inspectorMeta'

/** What this step hands on — a sub-block of the Skills section, since the shape IS the
 *  ticked skills' declaration (what reaches the step is `feedersLine`, shown under Runs).
 *
 *  The shape is already declared and already ENFORCED (R158) — it decides whether a step
 *  is a reviewer, it goes into the prompt as a contract, and it is what lets the next step
 *  repeat. None of that was visible, so nobody configuring a step could tell which fields
 *  a later one is allowed to read.
 *
 *  Deliberately NOT shown: `{{ item.file }}`. A repeated step receives its item as the
 *  whole input, not under an `item` binding — the design mock promised a token the engine
 *  does not have, and printing it here would send people to write instructions that
 *  silently resolve to nothing.
 */
function ReturnsPanel({ skills, cfgSkills, nodeId, pal }: {
  skills: Skill[]; cfgSkills?: string; nodeId: string; pal: CanvasPalette
}) {
  const { container, item, extras, scalars } = shapeOf(skills, cfgSkills)
  const chip = (text: string, strong = false) => (
    <Box key={text} as="span" px="6px" py="2px" borderRadius="5px" fontFamily={MONO} fontSize="10.5px"
      bg={strong ? pal.chipBg2 : pal.chipBg} color={strong ? pal.text : pal.muted2}
      border={`1px solid ${strong ? pal.border : 'transparent'}`} fontWeight={strong ? 700 : 500}>{text}</Box>
  )
  const named = (f: ShapeField) => (f.type ? `${f.name} : ${f.type}` : f.name)
  const top = [...scalars.map(named), ...extras.map(f => `${f.name}[]${f.type ? ` : ${f.type}` : ''}`)]
  return (
    <Box mt="14px" pl="10px" borderLeft={`2px solid ${pal.border}`}>
      {/* The label is a DIRECT child of this Box and the chips are inside it too — no
          header wrapper. The contracts gate resolves both the innermost div holding
          "RETURNS" and the label's parent to this element. */}
      {fieldLabel(pal, 'RETURNS', '6px', 600)}
      {container || top.length || item.length ? (
        <>
          {/* Top level and per-item are SEPARATE rows on purpose. `left_out[]:text` sits
              BESIDE `groups`, not inside each group — flattening the two into one row is
              the same misreading that made a shape declare the wrong thing once already
              (R161), and a panel that repeats it is worse than no panel. */}
          <Flex gap="5px" wrap="wrap">
            {container && chip(`${container}[]`, true)}
            {top.map(t => chip(t, true))}
          </Flex>
          {container && item.length > 0 && (
            <Flex gap="5px" wrap="wrap" mt="6px" pl="10px" borderLeft={`2px solid ${pal.border}`}>
              <Box as="span" fontSize="10.5px" color={pal.muted} alignSelf="center" mr="1px">each {container}:</Box>
              {item.map(f => chip(named(f)))}
            </Flex>
          )}
          {help(pal, <>
            A later step reads these as <Box as="span" fontFamily={MONO}>{`{{ ${nodeId}.${container || scalars[0]?.name || extras[0]?.name || 'field'} }}`}</Box>
            {container ? <> — or set its <b>Runs</b> to <i>once per {container}</i> and each one arrives whole.</> : '.'}
          </>)}
        </>
      ) : (
        help(pal, <>
          This step returns free text — no skill here declares a shape, so nothing
          downstream can address a field or repeat over it. Give it a skill that declares one.
        </>, '0')
      )}
    </Box>
  )
}

/** What reaches a step: every predecessor by name. A fan-in arrives as ONE bundle keyed
 *  by step (R155) — the canvas shows the lines arriving; only this says they arrive together. */
const feedersLine = (feeders: string[]) => feeders.length > 1
  ? <>Receives <b>all of</b> {feeders.slice(0, -1).join(', ')} and {feeders[feeders.length - 1]} — one bundle, keyed by step.</>
  : feeders.length === 1
    ? <>Receives what <b>{feeders[0]}</b> hands on.</>
    : <>Nothing feeds this step yet — it runs on the trigger's payload.</>

// small "insert a value from an earlier step" picker shown next to a field
function RefMenu({ refs, onPick }: { refs: RefOpt[]; onPick: (token: string) => void }) {
  const pal = useCanvasPalette()
  const [open, setOpen] = useState(false)
  if (!refs.length) return null
  return (
    <Box position="relative" display="inline-block">
      <Box as="button" onClick={() => setOpen(o => !o)} fontSize="10px" fontWeight={700} color={pal.accent} cursor="pointer" bg="none" border="none" px="0">{'{ } insert'}</Box>
      {open && (
        <Box position="absolute" right="0" top="18px" zIndex={20} w="220px" maxH="200px" overflow="auto" bg={pal.surface} border={`1px solid ${pal.border}`} borderRadius="9px" boxShadow="0 8px 24px #1c202426">
          {refs.map(r => (
            <Box key={r.token} as="button" onClick={() => { onPick(r.token); setOpen(false) }} display="block" w="100%" textAlign="left" bg="none" border="none" cursor="pointer" px="11px" py="7px" fontSize="11.5px" color={pal.text} _hover={{ bg: pal.hover }}>{r.label}</Box>
          ))}
        </Box>
      )}
    </Box>
  )
}

// field label with a reference picker on the right
const labelWithRef = (pal: CanvasPalette, t: string, refs: RefOpt[], onPick: (token: string) => void) =>
  sectionHead(pal, t, <RefMenu refs={refs} onPick={onPick} />)

export { RefMenu, ReturnsPanel, feedersLine, labelWithRef }
