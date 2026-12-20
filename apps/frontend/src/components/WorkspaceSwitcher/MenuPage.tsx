import { useCallback, useLayoutEffect, useState } from 'react'
import { Box } from '@varic/ui'
import WorkspaceSwitcher from './index'
import type { MenuOver } from './index'

/** The desktop's workspace menu over a team page (apps/desktop/lib/workspacemenu.js): this
 *  computer's own page, see-through, with nothing on it but the menu. */
export const MENU_PAGE_PATH = '/workspace-menu'

export default function MenuPage() {
  const [at, setAt] = useState<MenuOver['at']>(null)
  // Before paint: the shell speaks as soon as the page has rendered, and a page colour would hide
  // what is under it.
  useLayoutEffect(() => {
    for (const el of [document.documentElement, document.body]) el.style.setProperty('background', 'transparent', 'important')
    return window.varic?.onWorkspaceMenu?.(setAt)
  }, [])
  const onDone = useCallback((path?: string) => {
    setAt(null)
    void window.varic?.workspaceMenuDone?.(path)
  }, [])
  return (
    <Box minH="100vh">
      <WorkspaceSwitcher over={{ at, onDone }} onSwitched={() => onDone('/devtools')} onCreateWorkspace={() => {}} onJoinWorkspace={() => {}} />
    </Box>
  )
}
