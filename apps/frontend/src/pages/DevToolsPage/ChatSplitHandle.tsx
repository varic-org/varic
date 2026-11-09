import { useCallback, useRef, useState } from 'react'
import { Box } from '@varic/ui'
import { clampSplit, maxFor, KEY_STEP, SPLIT_MIN } from './useChatSplitWidth'

// FB-21: the chat|preview divider. The existing 1px border.default seam BECOMES the
// handle — nothing new appears at rest. The affordance is the cursor plus a colour change
// on that 1px line; the line's WIDTH never changes, because a hover that thickened it
// would reflow the preview by 2px on every mouseover.
//
// Pointer handling mirrors DebugPage/DebugDrawer.tsx (the house pattern) with two additions:
// setPointerCapture is not optional here because the neighbour is a sandboxed iframe that
// swallows the first pointermove crossing into it, and userSelect:'none' on the body because
// this drag passes over a text-heavy chat thread.
export function ChatSplitHandle({ width, containerW, containerRef, onWidth, onCommit, onReset, chatPanelId }: {
  width: number
  containerW: number
  containerRef: React.RefObject<HTMLDivElement | null>
  onWidth: (px: number) => void
  // Persist point. Split from onWidth because onWidth runs once per pointermove and writing
  // localStorage on that path is 60–120 synchronous setItem calls a second; this fires at rest.
  onCommit: () => void
  onReset: () => void
  chatPanelId: string
}) {
  const [dragging, setDragging] = useState(false)
  const draggingRef = useRef(false)

  const onPointerDown = useCallback((e: React.PointerEvent) => {
    e.preventDefault()
    draggingRef.current = true
    setDragging(true)
    e.currentTarget.setPointerCapture(e.pointerId)
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
  }, [])

  // Live every frame — no ghost line, no commit-on-release. The preview reflowing IS the feedback.
  const onPointerMove = useCallback((e: React.PointerEvent) => {
    if (!draggingRef.current) return
    const left = containerRef.current?.getBoundingClientRect().left ?? 0
    onWidth(clampSplit(e.clientX - left, containerW))
  }, [containerRef, onWidth, containerW])

  // Shared end-of-drag cleanup, wired to pointerup / pointercancel / lostpointercapture so a
  // lost pointerup can't leave the body cursor stuck or draggingRef pinned true. It is also the
  // ONE persist point for a drag — the guard above means a stray event never writes storage,
  // and a cancelled drag still persists whatever width the pointer left the rail at, which is
  // the width on screen.
  const endDrag = useCallback(() => {
    if (!draggingRef.current) return
    draggingRef.current = false
    setDragging(false)
    document.body.style.cursor = ''
    document.body.style.userSelect = ''
    onCommit()
  }, [onCommit])

  const onPointerUp = useCallback((e: React.PointerEvent) => {
    if (!draggingRef.current) return
    e.currentTarget.releasePointerCapture(e.pointerId)
    endDrag()
  }, [endDrag])

  const onKeyDown = useCallback((e: React.KeyboardEvent) => {
    switch (e.key) {
      case 'ArrowLeft':
        onWidth(clampSplit(width - KEY_STEP, containerW))
        break
      case 'ArrowRight':
        onWidth(clampSplit(width + KEY_STEP, containerW))
        break
      case 'Home':
        onWidth(SPLIT_MIN)
        break
      case 'End':
        onWidth(maxFor(containerW))
        break
      default:
        return
    }
    // A key press is a complete gesture — there is no pointerup coming, so it persists here.
    // Safe in the same tick: setWidth writes the hook's ref synchronously before commit reads it.
    onCommit()
    e.preventDefault()
  }, [onWidth, onCommit, width, containerW])

  return (
    <Box
      role="separator"
      aria-orientation="vertical"
      aria-label="Resize chat panel"
      aria-valuenow={width}
      aria-valuemin={SPLIT_MIN}
      aria-valuemax={maxFor(containerW)}
      aria-valuetext={`${width} pixels`}
      aria-controls={chatPanelId}
      tabIndex={0}
      title="Drag to resize · double-click to reset"
      w="9px" flexShrink={0} alignSelf="stretch" display="flex" justifyContent="center"
      cursor="col-resize" userSelect="none" touchAction="none"
      bg={dragging ? 'bg.hover' : 'transparent'}
      transition="background 0.12s"
      _hover={{ bg: 'bg.hover', '& > div': { bg: 'fg.muted' } }}
      _focusVisible={{ outline: '2px solid', outlineColor: 'focusRing', outlineOffset: '-2px', '& > div': { bg: 'fg.muted' } }}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={endDrag}
      onLostPointerCapture={endDrag}
      // Included though only drag was asked for: once the rail is resizable there is no
      // other route back to the blessed default.
      onDoubleClick={onReset}
      onKeyDown={onKeyDown}
    >
      <Box w="1px" alignSelf="stretch" bg={dragging ? 'accent.solid' : 'border.default'} transition="background 0.12s" />
    </Box>
  )
}
