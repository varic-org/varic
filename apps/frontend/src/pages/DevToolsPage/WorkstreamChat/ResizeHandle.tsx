import { useCallback, useRef, useState } from 'react'
import { Box } from '@varic/ui'

/** A side panel's width, dragged between `min` and `max` and kept on this computer under `key`. */
export function usePanelWidth(key: string, initial: number, min: number, max: number) {
  const clamp = useCallback((px: number) => Math.round(Math.min(max, Math.max(min, px))), [min, max])
  const [width, setWidth] = useState(() => {
    try { const kept = Number(localStorage.getItem(key)); return kept ? clamp(kept) : initial } catch { return initial }
  })
  const keep = useCallback((px: number) => { try { localStorage.setItem(key, String(px)) } catch { /* private mode: not kept */ } }, [key])
  // Never wider than the window can give with the chat still usable beside it.
  const fits = Math.max(min, Math.min(width, window.innerWidth - 520))
  return { width: fits, set: (px: number) => setWidth(clamp(px)), keep, reset: () => { setWidth(initial); keep(initial) }, min, max }
}

interface ResizeHandleProps {
  /** Which edge of its panel the handle is on: the panel grows toward the other side. */
  edge: 'left' | 'right'
  panel: ReturnType<typeof usePanelWidth>
  label: string
}

/** The seam between a side panel and the chat, dragged to resize the panel; arrow keys step it and
 *  a double click puts it back. The line never thickens, so nothing reflows on hover. */
export function ResizeHandle({ edge, panel, label }: ResizeHandleProps) {
  const [dragging, setDragging] = useState(false)
  const from = useRef<{ x: number; width: number } | null>(null)
  const width = useRef(panel.width)
  width.current = panel.width
  const end = () => {
    if (!from.current) return
    from.current = null
    setDragging(false)
    document.body.style.cursor = ''
    document.body.style.userSelect = ''
    panel.keep(width.current)
  }
  const step = (by: number) => { const next = Math.min(panel.max, Math.max(panel.min, panel.width + by)); panel.set(next); panel.keep(next) }
  return <Box role="separator" aria-orientation="vertical" aria-label={label} aria-valuenow={panel.width} aria-valuemin={panel.min} aria-valuemax={panel.max}
    tabIndex={0} title="Drag to resize · double-click to reset" position="relative" w="1px" flexShrink={0} cursor="col-resize"
    bg={dragging ? 'accent.solid' : 'border.default'} _hover={{ bg: 'accent.solid' }} _focusVisible={{ bg: 'accent.solid', outline: 'none' }}
    _before={{ content: '""', position: 'absolute', top: 0, bottom: 0, left: '-4px', right: '-4px' }}
    onPointerDown={e => {
      e.preventDefault()
      from.current = { x: e.clientX, width: panel.width }
      setDragging(true)
      e.currentTarget.setPointerCapture(e.pointerId)
      document.body.style.cursor = 'col-resize'
      document.body.style.userSelect = 'none'
    }}
    onPointerMove={e => { if (from.current) panel.set(from.current.width + (edge === 'right' ? 1 : -1) * (e.clientX - from.current.x)) }}
    onPointerUp={end} onPointerCancel={end} onLostPointerCapture={end} onDoubleClick={panel.reset}
    onKeyDown={e => {
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
      e.preventDefault()
      step((e.key === 'ArrowRight' ? 16 : -16) * (edge === 'right' ? 1 : -1))
    }} />
}
