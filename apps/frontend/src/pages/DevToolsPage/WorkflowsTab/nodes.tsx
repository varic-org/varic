import { useRef, useState, useEffect, useContext } from 'react'
import { Handle, Position, useConnection, NodeToolbar } from '@xyflow/react'
import type { NodeProps } from '@xyflow/react'
import { Box, Flex, Text } from '../../../design-system'
import { Plus, Copy, Trash2 } from '@varic/ui/icons'
import type { StageNodeT } from './workflowCanvas'
import { TYPE_WORD, useCanvasPalette, MONO, nodeOutcomes } from './workflowCanvas'
import { AddCtx, RunStatusCtx } from './context'

function StageNode({ id, data, selected }: NodeProps<StageNodeT>) {
  const pal = useCanvasPalette()
  const st = pal.typeStyle[data.kind] ?? { head: pal.chipBg, text: pal.text, bb: pal.border }
  const { add, hasOut, dup, del, readOnly } = useContext(AddCtx)
  const runStatus = useContext(RunStatusCtx)
  const rs = runStatus[id]
  const rsColor = rs ? (pal.runStatusColor[rs] ?? pal.muted) : null
  const outcomes = nodeOutcomes(data)
  const multi = outcomes.length > 0
  // While a connection is being dragged, the WHOLE node becomes the drop target and
  // lights up — a 7px dot is not something you can aim at, and aiming at it was the
  // only way to connect two steps by hand. The handle stays a left-edge dot the rest
  // of the time so existing edges keep their geometry.
  const conn = useConnection()
  const dropping = conn.inProgress && conn.fromNode?.id !== id
  const [hovered, setHovered] = useState(false)
  // The toolbar sits ABOVE the node and the ＋ sat to its RIGHT — both outside the
  // node's own box, so crossing the gap fired mouseleave and the control vanished
  // before it could be clicked. A short grace period bridges that gap; hovering the
  // toolbar itself cancels it.
  const closing = useRef<number | null>(null)
  const enter = () => { if (closing.current) clearTimeout(closing.current); setHovered(true) }
  const leave = () => { closing.current = window.setTimeout(() => setHovered(false), 160) }
  useEffect(() => () => { if (closing.current) clearTimeout(closing.current) }, [])
  // A decision node's per-outcome ＋ lives INSIDE the card, so hover-revealing it is
  // safe: there is no gap to cross. It stays on show for an unwired outcome, which is
  // the only exit that outcome has.
  const plusShown = (handle?: string) => (hovered || !hasOut(id, handle) ? 1 : 0)
  const tool = (label: string, Icon: typeof Plus, onClick: () => void, danger = false) => (
    <Flex as="button" className="nodrag nopan" title={label} aria-label={label} onClick={e => { e.stopPropagation(); onClick() }}
      w="26px" h="24px" align="center" justify="center" cursor="pointer" bg="transparent"
      color={danger ? pal.dangerText : pal.muted2} _hover={{ bg: pal.hover, color: danger ? pal.dangerText : pal.text }}>
      <Icon size={13} />
    </Flex>
  )
  const targetStyle = dropping
    ? { position: 'absolute' as const, inset: 0, width: '100%', height: '100%', borderRadius: 9,
        transform: 'none', border: 'none', background: 'transparent', opacity: 0, zIndex: 3 }
    : { background: pal.handle, width: 7, height: 7 }
  const oColor = (i: number) => data.kind === 'launch_run' ? (i === 0 ? pal.successText : pal.dangerText)
    : pal.outcomeColor(i)
  const oLabel = (o: string) => (o === 'failure' ? '✗' : o)
  return (
    <Box position="relative" opacity={rs === 'skipped' ? 0.5 : 1} onMouseEnter={enter} onMouseLeave={leave}>
      {/* Actions live in a toolbar above the card rather than as controls floating off
          its edge — see the grace-period note above for why the floating ＋ could not
          be clicked once it was hover-gated. */}
      {/* View-only canvas: no toolbar at all — absent beats disabled. */}
      <NodeToolbar isVisible={!readOnly && (hovered || !!selected)} position={Position.Top} offset={6} align="end">
        <Flex className="nodrag nopan" onMouseEnter={enter} onMouseLeave={leave}
          bg={pal.surface} border={`1px solid ${pal.border}`} borderRadius="7px" overflow="hidden"
          boxShadow="0 2px 10px #1c202422">
          {tool('Add a step after this one', Plus, () => {
            const r = document.querySelector(`.react-flow__node[data-id="${id}"]`)?.getBoundingClientRect()
            add(id, { x: (r?.right ?? 0) - 8, y: (r?.top ?? 0) + 8 })
          })}
          {data.kind !== 'loop' && data.kind !== 'loop_end'
            && tool('Duplicate — a parallel copy with the same inputs and outputs', Copy, () => dup(id))}
          {tool('Delete this step', Trash2, () => del(id), true)}
        </Flex>
      </NodeToolbar>
      {rsColor && (
        <Box position="absolute" top="-6px" right="-6px" zIndex={2} w="12px" h="12px" borderRadius="50%"
          bg={rsColor} border={`2px solid ${pal.surface}`} boxShadow="0 1px 3px #0003" title={rs.replace('_', ' ')} />
      )}
      {/* A link that will not resolve costs a whole run to discover otherwise: the binding
          fails the node, and by then the steps before it have already called a model. */}
      {!rsColor && data.problems?.length && (
        <Flex position="absolute" top="-7px" left="-7px" zIndex={2} w="15px" h="15px" borderRadius="50%"
          align="center" justify="center" fontSize="10px" fontWeight={800}
          bg={pal.warnBg} color={pal.warnText} border={`1px solid ${pal.warnBorder}`}
          title={data.problems.join('\n')}>!</Flex>
      )}
      <Box minW="130px" maxW="180px" bg={pal.surface} borderRadius="9px" overflow="hidden"
        border={`1px solid ${dropping || selected ? pal.accent : (rsColor ?? st.border ?? pal.border)}`}
        boxShadow={dropping ? `0 0 0 3px ${pal.accent}55`
          : selected ? `0 0 0 3px ${pal.accent}22`
          : (rsColor ? `0 0 0 3px ${rsColor}33` : '0 1px 2px #1c20240a, 0 3px 9px #1c20240d')}>
        <Handle type="target" position={Position.Left} style={targetStyle} />
        <Box px="9px" pt="4px" pb="6px" bg={st.head} color={st.text} borderBottom={`1px solid ${st.bb}`}>
          <Box fontFamily={MONO} fontSize="8px" fontWeight={800} letterSpacing="0.09em"
            opacity={0.7} lineHeight="1.2" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">
            {TYPE_WORD[data.kind] ?? data.kind}
          </Box>
          <Flex align="center" gap="6px" mt="1px" fontFamily={MONO} fontSize="10.5px" fontWeight={600}>
            <Box w="13px" textAlign="center" fontSize="11px">{data.ic}</Box>
            <Box overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">{data.label}</Box>
          </Flex>
        </Box>

        {multi ? (
          <Box py="1px">
            {outcomes.map((o, i) => (
              <Flex key={o} position="relative" align="center" justify="space-between" gap="6px" px="9px" py="4px"
                borderTop={i ? `1px solid ${pal.rowBorder}` : undefined}>
                <Flex align="center" gap="6px" minW="0">
                  <Box w="7px" h="7px" borderRadius="50%" bg={oColor(i)} flexShrink={0} />
                  <Text fontSize="10px" fontFamily={MONO} color={o === 'failure' ? pal.dangerText : pal.text} overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">{oLabel(o)}</Text>
                </Flex>
                {!readOnly && (
                  <Flex as="button" aria-label={`Add a step on ${o}`} className="nodrag nopan" w="15px" h="15px" borderRadius="50%" bg={pal.accent} color={pal.onAccent} fontSize="10px"
                    opacity={plusShown(o)} transition="opacity .12s" pointerEvents={plusShown(o) ? 'auto' : 'none'}
                    align="center" justify="center" cursor="pointer" flexShrink={0} _hover={{ bg: pal.accentHover }} title={`Add another step for "${o}"`}
                    onClick={e => { e.stopPropagation(); add(id, { x: e.clientX, y: e.clientY }, o) }}>+</Flex>
                )}
                <Handle type="source" id={o} position={Position.Right} style={{ background: oColor(i), width: 7, height: 7, top: '50%', right: -4 }} />
              </Flex>
            ))}
          </Box>
        ) : (
          <>
            {data.sub && (
              <Box p="4px 7px 6px">
                <Box p="3px 6px" bg={pal.chipBg} borderRadius="5px" fontSize="9px" color={pal.muted2} fontFamily={MONO}
                  overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">{data.sub}</Box>
              </Box>
            )}
            <Handle type="source" position={Position.Right} style={{ background: pal.handle, width: 7, height: 7 }} />
          </>
        )}
      </Box>
      {/* A dead end keeps its ＋ on show — it is the only exit, there is no edge beside
          it to crowd, and it never needed hovering to reach. Fan-out from a step that
          already feeds something is the toolbar's Add button. */}
      {!readOnly && !multi && !hasOut(id) && (
        <Flex as="button" aria-label="Add a next step" className="nodrag nopan" position="absolute" top="50%" right="-26px" transform="translateY(-50%)"
          w="18px" h="18px" borderRadius="50%" bg={pal.accent} color={pal.onAccent} fontSize="12px" align="center" justify="center"
          cursor="pointer" boxShadow={`0 1px 5px ${pal.accent}66`} _hover={{ bg: pal.accentHover }} title="Add a next step"
          onClick={e => { e.stopPropagation(); add(id, { x: e.clientX, y: e.clientY }) }}>+</Flex>
      )}
    </Box>
  )
}

// shaded "runs once per row" band drawn behind each loop's body (For-each → End-loop)
function LoopBand({ data }: NodeProps) {
  const pal = useCanvasPalette()
  const d = data as { w: number; h: number; empty?: boolean }
  return (
    <Box w={`${d.w}px`} h={`${d.h}px`} borderRadius="14px" border={`1.5px dashed ${pal.purpleFaint}`} bg={pal.bandBg} pointerEvents="none" position="relative">
      <Box position="absolute" top="-9px" left="50%" transform="translateX(-50%)" px="8px" py="1px" borderRadius="8px" bg={pal.bandLabelBg} border={`1px solid ${pal.bandLabelBorder}`}
        fontSize="9px" fontWeight={800} letterSpacing="0.04em" textTransform="uppercase" color={pal.purpleText} whiteSpace="nowrap">↻ once per row</Box>
      {d.empty && <Flex align="center" justify="center" h="100%" fontSize="9.5px" color={pal.purpleMid} fontWeight={600}>add per-row steps with ＋</Flex>}
    </Box>
  )
}

const nodeTypes = { stage: StageNode, loopband: LoopBand }

export { LoopBand, StageNode, nodeTypes }
