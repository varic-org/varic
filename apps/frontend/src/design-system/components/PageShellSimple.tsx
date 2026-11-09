import { type ReactNode } from 'react'
import { PageShell } from '@varic/ui'
import { colors } from '..'
import Nav from './Nav'

// The chrome is @varic/ui's <PageShell>; what stays app-side is this app's <Nav>
// (project switcher, workspace, debug drawer) and the un-contained body — rooms here
// scroll their own panes, so no maxW wrapper.
export default function PageShellSimple({ children }: { children: ReactNode }) {
  return <PageShell nav={<Nav />} bg={colors.bg} layerStyle="ground">{children}</PageShell>
}
