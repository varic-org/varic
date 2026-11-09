import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'

export interface DebugDrawerCtx {
  open: boolean
  collapsed: boolean
  height: number
  toggle(): void
  close(): void
  setCollapsed(v: boolean): void
  setHeight(px: number): void
}

const LS_KEY = 'varic.debugDrawer'
const COLLAPSED_H = 36
const MIN_H = 120
const DEFAULTS = { open: false, collapsed: false, height: 300 }

function clampHeight(px: number): number {
  if (typeof window === 'undefined') return px
  const maxH = 0.8 * window.innerHeight
  return Math.min(Math.max(px, MIN_H), maxH)
}

function restore(): { open: boolean; collapsed: boolean; height: number } {
  if (typeof window === 'undefined') return DEFAULTS
  try {
    const raw = window.localStorage.getItem(LS_KEY)
    if (!raw) return DEFAULTS
    const p = JSON.parse(raw)
    return {
      open: !!p.open,
      collapsed: !!p.collapsed,
      height: clampHeight(typeof p.height === 'number' ? p.height : DEFAULTS.height),
    }
  } catch {
    return DEFAULTS
  }
}

const DebugDrawerContext = createContext<DebugDrawerCtx | null>(null)

export function useDebugDrawer(): DebugDrawerCtx {
  const ctx = useContext(DebugDrawerContext)
  if (!ctx) throw new Error('useDebugDrawer must be used within DebugDrawerProvider')
  return ctx
}

export function DebugDrawerProvider({ children }: { children: ReactNode }) {
  const initial = useMemo(restore, [])
  const [open, setOpen] = useState(initial.open)
  const [collapsed, setCollapsedState] = useState(initial.collapsed)
  const [height, setHeightState] = useState(initial.height)

  // Persist on every change.
  useEffect(() => {
    try {
      window.localStorage.setItem(LS_KEY, JSON.stringify({ open, collapsed, height }))
    } catch {
      // ignore quota / disabled storage
    }
  }, [open, collapsed, height])

  // Reflect live drawer height onto document.body so #root can offset content.
  useEffect(() => {
    if (typeof document === 'undefined') return
    const body = document.body
    if (open) {
      body.style.setProperty('--debug-drawer-h', `${collapsed ? COLLAPSED_H : height}px`)
    } else {
      body.style.removeProperty('--debug-drawer-h')
    }
    return () => {
      body.style.removeProperty('--debug-drawer-h')
    }
  }, [open, collapsed, height])

  // Re-clamp on window resize so the drawer never exceeds 80vh.
  useEffect(() => {
    if (typeof window === 'undefined') return
    const onResize = () => setHeightState((h) => clampHeight(h))
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])

  const toggle = useCallback(() => {
    if (!open) {
      setOpen(true)
      setCollapsedState(false)
    } else if (collapsed) {
      setCollapsedState(false)
    } else {
      setOpen(false)
    }
  }, [open, collapsed])

  const close = useCallback(() => setOpen(false), [])
  const setCollapsed = useCallback((v: boolean) => setCollapsedState(v), [])
  const setHeight = useCallback((px: number) => setHeightState(clampHeight(px)), [])

  const value = useMemo<DebugDrawerCtx>(
    () => ({ open, collapsed, height, toggle, close, setCollapsed, setHeight }),
    [open, collapsed, height, toggle, close, setCollapsed, setHeight],
  )

  return <DebugDrawerContext.Provider value={value}>{children}</DebugDrawerContext.Provider>
}
