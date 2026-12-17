import { useEffect, useState } from 'react'
import { Box, Text, Tooltip } from '@varic/ui'
import { serverChip, type ServerVersion, type ShellServer } from '../utils/serverLabel'
import { isCloudWindowHost } from '../utils/runnerStatus'
import { versionService } from '../services/versionService'
import { useServerVersion } from '../hooks/useServerVersion'

// Which Varic server the desktop app talks to, and that server's version, always in sight in the
// title bar. Quiet on purpose: no border, no fill. Absent on the web and on a shell older than
// this page (no `server` on the bridge).
//
// The screens the app shows from the server itself (Settings, Skills — its cloud view) have no
// bridge: there the server is the page's own origin and the version its own /api/version/.
// In the app the version follows the shell's re-checks (a deploy while the app is open shows).
export function ServerChip() {
  const [server, setServer] = useState<ShellServer | null>(null)
  const [hosted, setHosted] = useState<ServerVersion | null>(null)
  const shell = useServerVersion()

  useEffect(() => {
    let live = true
    if (!window.varic && isCloudWindowHost()) {
      setServer({ origin: window.location.origin, host: window.location.host })
      versionService.get()
        .then((v) => { if (live) setHosted(v) })
        .catch(() => { if (live) setHosted({ offline: true }) })
      return () => { live = false }
    }
    window.varic?.server?.()
      .then((s) => { if (live) setServer(s) })
      .catch(() => {})
    return () => { live = false }
  }, [])

  if (!server) return null
  const version = window.varic ? shell : hosted
  const chip = serverChip(server, version)
  return (
    <Tooltip label={server.origin}>
      <Box
        as="span"
        role="status"
        // Focusable so the tooltip's full origin is reachable from the keyboard; the label
        // carries the origin for a screen reader.
        tabIndex={0}
        aria-label={chip.label}
        _focusVisible={{ outline: '2px solid', outlineColor: 'accent.solid', outlineOffset: '1px' }}
        display="flex"
        alignItems="center"
        gap="4px"
        px="8px"
        py="4px"
        borderRadius="6px"
        fontSize="12px"
        color="fg.muted"
        whiteSpace="nowrap"
      >
        <Text as="span" fontSize="12px" color="fg.muted" maxW="180px" overflow="hidden" textOverflow="ellipsis">{chip.text}</Text>
        {chip.version && (
          <Text as="span" fontSize="12px" fontFamily={chip.offline ? undefined : 'mono'} color={chip.offline ? 'warning.solid' : 'fg.muted'}>
            · {chip.version}
          </Text>
        )}
      </Box>
    </Tooltip>
  )
}
