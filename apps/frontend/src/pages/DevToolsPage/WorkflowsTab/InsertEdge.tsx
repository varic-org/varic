import { useState, useContext } from 'react'
import { BaseEdge, EdgeLabelRenderer, getBezierPath } from '@xyflow/react'
import type { EdgeProps } from '@xyflow/react'
import { Box, Flex } from '../../../design-system'
import { useCanvasPalette } from './workflowCanvas'
import { backEdgePath } from './workflowGeometry'
import { AddCtx, InsertCtx } from './context'

function InsertEdge({ id, source, target, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, label, markerEnd, selected, sourceHandleId }: EdgeProps) {
  const pal = useCanvasPalette()
  // BEZIER, not smooth-step. Orthogonal routing sends every edge down the same
  // corridors, so two edges arriving at one step overlap into what reads as a single
  // doubled link. A curve leaves and arrives at its own angle, so converging edges stay
  // countable.
  const backwards = targetX < sourceX - 24
  const [path, labelX, labelY] = backwards
    ? backEdgePath(sourceX, sourceY, targetX, targetY)
    : getBezierPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition })
  const onInsert = useContext(InsertCtx)
  const { readOnly } = useContext(AddCtx)
  const [hovered, setHovered] = useState(false)
  // the ✗ failure path renders visually distinct: dashed + danger colored
  const isFail = sourceHandleId === 'failure' || label === 'failure'
  const lit = selected || hovered
  return (
    <g onMouseEnter={() => setHovered(true)} onMouseLeave={() => setHovered(false)}>
      {/* interactionWidth: the drawn line is 1.5px — this is the part you can hit */}
      <BaseEdge id={id} path={path} markerEnd={markerEnd} interactionWidth={22}
        style={{ stroke: lit ? pal.accent : isFail ? pal.dangerText : pal.handle, strokeWidth: lit ? 2.5 : 1.5, strokeDasharray: isFail ? '6 4' : undefined }} />
      <EdgeLabelRenderer>
        <Box position="absolute" pointerEvents="all" className="nodrag nopan"
          transform={`translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`}>
          <Flex align="center" gap="4px">
            {/* label is display-only — a branch's name is owned by the classify node's outcomes */}
            {label && <Box as="span" px="6px" py="1px" borderRadius="10px" fontSize="9px" fontWeight={800} bg={isFail ? pal.dangerBg : pal.chipBg2} color={isFail ? pal.dangerText : pal.muted2} border={`1px solid ${isFail ? pal.dangerBorder : pal.border}`}>{isFail ? '✗ on failure' : String(label)}</Box>}
            {/* View-only canvas: the insert affordance is ABSENT (the label chip stays). */}
            {!readOnly && (
              <Flex w="18px" h="18px" borderRadius="50%" fontSize="12px" align="center" justify="center" cursor="pointer"
                bg={lit ? pal.accent : pal.surface} color={lit ? pal.onAccent : pal.muted2}
                border={`1px solid ${lit ? pal.accent : pal.border}`} transition="background .12s, color .12s, transform .12s"
                boxShadow={lit ? `0 2px 6px ${pal.accent}55` : '0 1px 2px #1c202414'} _hover={{ transform: 'scale(1.12)' }}
                title="Insert a step here"
                onClick={e => { e.stopPropagation(); onInsert({ id, source, target, label: label as string | undefined }, { x: e.clientX, y: e.clientY }) }}>+</Flex>
            )}
          </Flex>
        </Box>
      </EdgeLabelRenderer>
    </g>
  )
}

const edgeTypes = { insertable: InsertEdge }

export { InsertEdge, edgeTypes }
