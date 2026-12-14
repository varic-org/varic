import type { ReactNode } from 'react'
import { Box } from '../primitives'

export interface PageShellProps {
  /** The app's own header. Both apps have one; neither has the same one. */
  nav?: ReactNode
  children: ReactNode
  bg?: string
  layerStyle?: string
  /**
   * Set it and the body becomes a scrolling, centred column at that width (the
   * control panel). Leave it off and children render raw inside the fixed,
   * overflow-hidden shell, so the page owns its own scrolling (the frontend — its
   * rooms scroll internal panes, never the page). `clip`, not `hidden`: a hidden box can
   * still be scrolled by focus or scrollIntoView, which slid the whole window up.
   */
  contentMaxW?: string
}

export function PageShell({ nav, children, bg = 'var(--color-bg)', layerStyle, contentMaxW }: PageShellProps) {
  return (
    <Box h="100vh" bg={bg} layerStyle={layerStyle} display="flex" flexDirection="column" overflow="clip">
      {nav}
      {contentMaxW ? (
        <Box flex="1" overflow="auto">
          <Box maxW={contentMaxW} mx="auto" px="28px" py="20px">
            {children}
          </Box>
        </Box>
      ) : (
        children
      )}
    </Box>
  )
}
