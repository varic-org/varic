import { Box, Flex } from '../../../design-system'
import { Input } from '@varic/ui'
import type { Preset } from './workflowCanvas'
import { PRESETS, GROUP_INTEGRATION, useCanvasPalette } from './workflowCanvas'

// ─── palette popup ────────────────────────────────────────────────────────────
/** A default whose steps can be copied in. `steps` is what the row shows, so the reader
 *  knows how much is about to arrive before they click. */
interface StampSource { id: number; name: string; steps: number }

function Palette({ x, y, q, onQ, onPick, onStamp, stamps, live }: { x: number; y: number; q: string; onQ: (v: string) => void; onPick: (k: string) => void; onStamp?: (id: number) => void; stamps?: StampSource[]; live: Set<string> }) {
  const pal = useCanvasPalette()
  const groups: Record<string, [string, Preset][]> = {}
  Object.entries(PRESETS).forEach(([k, p]) => { (groups[p.g] = groups[p.g] || []).push([k, p]) })
  const ql = q.toLowerCase()
  // "soon" once the registry has loaded and this group's integration isn't in it
  const isSoon = (g: string) => { const intg = GROUP_INTEGRATION[g]; return live.size > 0 && intg !== undefined && !live.has(intg) }
  return (
    // Named, because it is a menu: it had no accessible name at all, so a screen reader
    // announced an unlabelled group of clickable rows — and nothing could address it.
    <Box role="listbox" aria-label="Step palette"
      position="fixed" left={`${x}px`} top={`${y}px`} zIndex={60} w="256px" maxH="340px" bg={pal.surface}
      border={`1px solid ${pal.border}`} borderRadius="12px" boxShadow="0 10px 34px #1c202430" overflow="hidden"
      display="flex" flexDirection="column" onClick={e => e.stopPropagation()}>
      <Box p="9px" borderBottom={`1px solid ${pal.border}`}>
        <Input autoFocus value={q} onChange={e => onQ(e.target.value)} placeholder="Search steps…" fontSize="12.5px" />
      </Box>
      <Box overflowY="auto">
        {/* DEFAULTS FIRST, because "copy the steps of a thing that already works" is a
            better answer than "assemble six steps" for anyone who has not built one
            before — and it is the section this feature exists for.

            THE WORDING IS "ADD ITS STEPS", NEVER "INHERIT". The user is choosing a COPY:
            it does not follow its source when that source changes, and a label implying a
            live link would be a promise this does not keep. */}
        {Boolean(stamps?.length) && onStamp && (
          <Box>
            <Flex align="center" gap="6px" px="13px" pt="8px" pb="3px">
              <Box fontSize="10px" letterSpacing="0.05em" textTransform="uppercase" color={pal.muted} fontWeight={800}>
                Defaults — add their steps
              </Box>
            </Flex>
            {(stamps ?? []).filter(d => d.name.toLowerCase().includes(ql)).map(d => (
              <Flex key={d.id} role="option" aria-label={`Add its steps: ${d.name}`} align="center" gap="10px"
                px="13px" py="7px" fontSize="12.5px" cursor="pointer" _hover={{ bg: pal.hover }}
                onClick={() => onStamp(d.id)}>
                <Flex w="23px" h="23px" borderRadius="7px" align="center" justify="center" fontSize="12px" flexShrink={0} bg={pal.tint('agent')}>⧉</Flex>
                <Box>{d.name}<Box as="span" display="block" color={pal.muted} fontSize="10px">
                  {d.steps} step{d.steps === 1 ? '' : 's'} · copies its steps in, drops its trigger
                </Box></Box>
              </Flex>
            ))}
          </Box>
        )}
        {Object.entries(groups).map(([g, items]) => {
          const visible = items.filter(([, p]) => `${p.label} ${p.sub ?? ''}`.toLowerCase().includes(ql))
          if (!visible.length) return null
          const soon = isSoon(g)
          return (
            <Box key={g}>
              <Flex align="center" gap="6px" px="13px" pt="8px" pb="3px">
                <Box fontSize="10px" letterSpacing="0.05em" textTransform="uppercase" color={pal.muted} fontWeight={800}>{g}</Box>
                {soon && <Box as="span" px="5px" py="0" borderRadius="8px" fontSize="8.5px" fontWeight={800} textTransform="uppercase" letterSpacing="0.04em" bg={pal.warnBg} color={pal.warnText} border={`1px solid ${pal.warnBorder}`}>soon</Box>}
              </Flex>
              {visible.map(([k, p]) => (
                <Flex key={k} role="option" aria-label={p.label} align="center" gap="10px" px="13px" py="7px" fontSize="12.5px" cursor="pointer" opacity={soon ? 0.55 : 1} _hover={{ bg: pal.hover }} onClick={() => onPick(k)}
                  title={soon ? 'Not executable yet — it will be skipped at run time' : undefined}>
                  <Flex w="23px" h="23px" borderRadius="7px" align="center" justify="center" fontSize="12px" flexShrink={0} bg={pal.tint(p.t)}>{p.ic}</Flex>
                  <Box>{p.label}{p.sub && <Box as="span" display="block" color={pal.muted} fontSize="10px">{p.sub}</Box>}</Box>
                </Flex>
              ))}
            </Box>
          )
        })}
      </Box>
    </Box>
  )
}

export { Palette }
export type { StampSource }
