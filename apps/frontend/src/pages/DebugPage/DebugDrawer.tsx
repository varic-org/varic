import { useCallback, useRef, useState } from 'react'
import { Box, Flex, Text, Button, Checkbox } from '@varic/ui'
import { useDebugDrawer } from '../../design-system/components/DebugDrawerContext'
import DebugBody from './DebugBody'

const COLLAPSED_H = 36
const MIN_H = 120
const KEY_STEP = 24

function clampHeight(px: number): number {
  if (typeof window === 'undefined') return px
  return Math.min(Math.max(px, MIN_H), 0.8 * window.innerHeight)
}

// Bottom-docked, non-blocking DevTools-style drawer. No backdrop/scrim — clicks
// outside hit the app. Renders null when closed; DebugBody (the log engine) stays
// mounted while open so the live tail keeps buffering even when collapsed.
export default function DebugDrawer() {
  const { open, collapsed, height, close, setCollapsed, setHeight } = useDebugDrawer()
  const bridge = typeof window !== 'undefined' ? window.varic : undefined

  const [debugOn, setDebugOn] = useState(false)
  const [debugPending, setDebugPending] = useState(false)
  const searchRef = useRef<HTMLInputElement>(null)
  const draggingRef = useRef(false)

  const handleToggleDebug = useCallback((checked: boolean) => {
    setDebugOn(checked)
    setDebugPending(true)
    bridge?.setDebug?.(checked).catch(() => {})
  }, [bridge])

  const handleRestart = useCallback(() => {
    bridge?.restart?.().then(() => {
      setDebugPending(false)
      bridge.getConfig?.().then((c) => setDebugOn(!!c?.debug)).catch(() => {})
    }).catch(() => {})
  }, [bridge])

  const onResizePointerDown = useCallback((e: React.PointerEvent) => {
    e.preventDefault()
    draggingRef.current = true
    e.currentTarget.setPointerCapture(e.pointerId)
    document.body.style.cursor = 'row-resize'
  }, [])

  const onResizePointerMove = useCallback((e: React.PointerEvent) => {
    if (!draggingRef.current) return
    setHeight(clampHeight(window.innerHeight - e.clientY))
  }, [setHeight])

  // Shared end-of-drag cleanup, also wired to pointercancel / lostpointercapture
  // so a lost pointerup can't leave the cursor stuck or draggingRef pinned true.
  const endResize = useCallback(() => {
    if (!draggingRef.current) return
    draggingRef.current = false
    document.body.style.cursor = ''
  }, [])

  const onResizePointerUp = useCallback((e: React.PointerEvent) => {
    if (!draggingRef.current) return
    e.currentTarget.releasePointerCapture(e.pointerId)
    endResize()
  }, [endResize])

  const onResizeKeyDown = useCallback((e: React.KeyboardEvent) => {
    if (e.key === 'ArrowUp') {
      e.preventDefault()
      setHeight(clampHeight(height + KEY_STEP))
    } else if (e.key === 'ArrowDown') {
      e.preventDefault()
      setHeight(clampHeight(height - KEY_STEP))
    }
  }, [height, setHeight])

  // Esc within the chrome: expanded → collapse, collapsed → close. The search
  // input swallows Esc (clears itself) before it reaches here.
  const onChromeKeyDown = useCallback((e: React.KeyboardEvent) => {
    if (e.key !== 'Escape') return
    e.stopPropagation()
    if (collapsed) close()
    else setCollapsed(true)
  }, [collapsed, close, setCollapsed])

  // Desktop-only: without the Electron bridge the checkbox/restart are inert. A
  // persisted open:true in a plain browser must not render an unusable drawer.
  if (!open || !bridge) return null

  return (
    <Flex
      position="fixed"
      bottom={0}
      left={0}
      right={0}
      direction="column"
      bg="bg.surface"
      borderTop="1px solid"
      borderColor="border.default"
      boxShadow="0 -4px 16px rgba(0,0,0,0.18)"
      zIndex="debugDrawer"
      h={collapsed ? `${COLLAPSED_H}px` : `${height}px`}
      maxH="80vh"
      minH={`${MIN_H}px`}
      onKeyDown={onChromeKeyDown}
    >
      {/* 1. Resize handle */}
      {!collapsed && (
        <Box
          role="separator"
          aria-orientation="horizontal"
          aria-label="Resize debug panel"
          tabIndex={0}
          h="6px"
          flexShrink={0}
          cursor="row-resize"
          bg="transparent"
          _hover={{ bg: 'border.default' }}
          _focusVisible={{ bg: 'accent.solid', outline: 'none' }}
          onPointerDown={onResizePointerDown}
          onPointerMove={onResizePointerMove}
          onPointerUp={onResizePointerUp}
          onPointerCancel={endResize}
          onLostPointerCapture={endResize}
          onKeyDown={onResizeKeyDown}
        />
      )}

      {/* 2. Title bar */}
      <Flex
        h={`${COLLAPSED_H}px`}
        flexShrink={0}
        bg="bg.muted"
        px="16px"
        align="center"
        justify="space-between"
        cursor={collapsed ? 'pointer' : 'default'}
        onClick={collapsed ? () => setCollapsed(false) : undefined}
      >
        <Flex align="center" gap="16px">
          <Text textStyle="body" fontSize="13px" fontWeight={600} color="fg.default">Debug · Logs</Text>
          <Box onClick={(e) => e.stopPropagation()}>
            <Checkbox
              checked={debugOn}
              onChange={handleToggleDebug}
              aria-label="Debug mode"
              label="Debug mode"
            />
          </Box>
        </Flex>
        <Flex align="center" gap="4px" onClick={(e) => e.stopPropagation()}>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setCollapsed(!collapsed)}
            aria-label={collapsed ? 'Expand debug panel' : 'Collapse debug panel'}
            aria-expanded={!collapsed}
            title={collapsed ? 'Expand' : 'Collapse'}
          >
            {collapsed ? '▴' : '▾'}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={close}
            aria-label="Close debug panel"
            title="Close"
          >
            ✕
          </Button>
        </Flex>
      </Flex>

      {/* 3. Restart row — only when a debug-mode change is pending */}
      {!collapsed && debugPending && (
        <Flex
          flexShrink={0}
          bg="bg.muted"
          px="16px"
          py="6px"
          align="center"
          gap="12px"
          borderTop="1px solid"
          borderColor="border.default"
        >
          <Text textStyle="caption" color="warning.solid">Takes effect after restart</Text>
          <Button variant="solid" size="sm" onClick={handleRestart} aria-label="Restart services" title="Restart services">
            Restart services
          </Button>
        </Flex>
      )}

      {/* 4-7. Body (status strip + controls + terminal + footer). Stays mounted
          while open so subscriptions persist; only hidden when collapsed. */}
      <Flex direction="column" flex="1" minH={0} display={collapsed ? 'none' : 'flex'}>
        <DebugBody onDebugConfig={setDebugOn} searchRef={searchRef} />
      </Flex>
    </Flex>
  )
}
