import { type ReactNode, useCallback, useEffect, useState } from 'react'
import { Flex, Code, Button, PageShell as UIPageShell, useColorMode } from '@varic/ui'
import { colors, Logo } from '../design-system'
import { authClient } from '../auth/authClient'
import { client } from '../glance/opsClient'
import type { BoxFleet } from '@varic/shared'

/** "server v1.5.2 · boxes v1.5.2", or "server v1.5.2 · 3 boxes on another version" in the
 *  warning colour: the count is the server's verdict (`versions_differ`), its versions the title.
 *  Read once per page; the server's release comes from /api/version/ so it shows without boxes. */
function Versions() {
  const [server, setServer] = useState('')
  const [fleet, setFleet] = useState<BoxFleet | null>(null)
  const load = useCallback(() => {
    authClient.version()
      .then((v) => setServer(v.version))
      .catch(() => setServer(''))
    client.boxes()
      .then(setFleet)
      .catch(() => setFleet(null))
  }, [])
  useEffect(() => { load() }, [load])
  if (!server) return null
  const differ = fleet?.versions_differ ?? 0
  if (fleet && differ > 0) {
    const off = fleet.boxes.filter((b) => b.observed_at !== null && b.version_state !== 'match')
    const title = [...new Set(off.map((b) => (b.version_state === 'unknown' ? 'unknown' : `v${b.agent_version}`)))].sort().join(', ')
    return (
      <Code textStyle="codeSmall" color={colors.warn} title={title}>
        server v{server} · {differ} {differ === 1 ? 'box' : 'boxes'} on another version
      </Code>
    )
  }
  const versions = [...new Set(fleet?.boxes.map((b) => b.agent_version).filter(Boolean) ?? [])].sort()
  return (
    <Code textStyle="codeSmall" color={colors.muted}>
      server v{server}{versions.length > 0 && ` · boxes ${versions.map((v) => `v${v}`).join(', ')}`}
    </Code>
  )
}

function Nav() {
  const { colorMode, toggleColorMode } = useColorMode()
  return (
    <Flex
      as="header"
      h="56px"
      align="center"
      justify="space-between"
      px="28px"
      bg={colors.headerBg}
      borderBottom="1px solid"
      borderColor={colors.border}
      flexShrink={0}
    >
      <Flex align="center" gap="10px">
        <Logo height={20} fallbackMode="dark" />
        <Code textStyle="codeSmall" color={colors.muted}>control</Code>
        <Versions />
      </Flex>
      <Button
        variant="link"
        onClick={toggleColorMode}
        color={colors.muted}
        aria-label="toggle theme"
      >
        <Code textStyle="codeSmall" color="inherit">{(colorMode ?? 'dark') === 'dark' ? '☀' : '☾'}</Code>
      </Button>
    </Flex>
  )
}

export default function PageShell({ children }: { children: ReactNode }) {
  return (
    <UIPageShell nav={<Nav />} bg={colors.bg} contentMaxW="1200px">
      {children}
    </UIPageShell>
  )
}
