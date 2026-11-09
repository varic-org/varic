// Workspace settings › About, on the desktop app's own page: this app's version, the server it
// talks to and that server's version, the way to another server, and the servers used on this
// computer — Switch back to one, or Forget it (hidden from the list; its data stays). What a
// switch or a forget means is the shell's (apps/desktop/lib/server.js); this only asks.
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Box, Button, Code, Flex, Skeleton, Text, Tooltip, toaster } from '@varic/ui'
import { useAppVersion } from '../../../hooks/useAppVersion'
import { InfoRow } from '../../SettingsPage/InfoRow'
import { forgettable, lastUsed, serverLabel, type ServerVersion, type ShellServer, type ShellServerRow } from '../../../utils/serverLabel'

const LOCKED = "Your organisation manages this app's server."
const FAILED = "That didn't work. Try again."

function Group({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <Box as="section" aria-labelledby={id}>
      <Text id={id} tabIndex={-1} textStyle="label" color="fg.muted" mb="8px" _focus={{ outline: 'none' }}>{title}</Text>
      {children}
    </Box>
  )
}

function versionValue(v: ServerVersion | null): ReactNode {
  if (!v) return <Skeleton w="60px" h="12px" />
  if ('offline' in v) return <Text as="span" textStyle="bodySmall" color="warning.solid">offline</Text>
  return v.version ? `v${v.version}` : '—'
}

export function AboutApp() {
  const appVersion = useAppVersion()
  const hasServer = !!window.varic?.server
  const [server, setServer] = useState<ShellServer | null>(null)
  const [version, setVersion] = useState<ServerVersion | null>(null)
  const [rows, setRows] = useState<ShellServerRow[]>([])
  const [busy, setBusy] = useState<string | null>(null)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [focusNext, setFocusNext] = useState<string | null>(null)
  const change = useRef<HTMLButtonElement>(null)
  const switches = useRef<Record<string, HTMLButtonElement | null>>({})

  const readRows = () => window.varic?.servers?.().then(setRows).catch(() => {})
  useEffect(() => {
    let live = true
    window.varic?.server?.().then((s) => { if (live) setServer(s) }).catch(() => {})
    window.varic?.serverVersion?.().then((v) => { if (live) setVersion(v) }).catch(() => {})
    window.varic?.servers?.().then((r) => { if (live) setRows(r) }).catch(() => {})
    return () => { live = false }
  }, [])
  // A forgotten row's focus goes to the next row's Switch, or to Change server… — never to body.
  useEffect(() => {
    if (focusNext === null) return
    ;(switches.current[focusNext] ?? change.current ?? document.getElementById('about-server'))?.focus()
    setFocusNext(null)
  }, [focusNext, rows])

  const locked = !!server?.locked
  const others = rows.filter(r => !r.current)

  async function act(key: string, origin: string, work: () => Promise<{ ok: boolean; canceled?: boolean; error?: string } | undefined>) {
    setBusy(key)
    setErrors(e => ({ ...e, [origin]: '' }))
    try {
      const res = await work()
      if (res && !res.ok && !res.canceled && res.error) setErrors(e => ({ ...e, [origin]: res.error! }))
      return res
    } catch {
      setErrors(e => ({ ...e, [origin]: FAILED }))
      return undefined
    } finally {
      setBusy(null)
    }
  }
  const forget = async (row: ShellServerRow) => {
    const res = await act(`forget:${row.origin}`, row.origin, () => window.varic!.forgetServer!(row.origin))
    if (!res?.ok) return
    const at = others.findIndex(r => r.origin === row.origin)
    const left = others.filter(r => r.origin !== row.origin)
    setRows(rs => rs.filter(r => r.origin !== row.origin))
    setFocusNext(left[Math.min(at, left.length - 1)]?.origin ?? '')
    toaster.create({ description: `${serverLabel(row)} is hidden. Its data stays on this computer.`, type: 'info' })
    readRows()
  }

  return (
    <Flex direction="column" gap="28px" maxW="640px">
      <Group id="about-app" title="This app">
        <InfoRow label="Version" value={appVersion ? `v${appVersion}` : '—'} mono divider={false} />
      </Group>

      {hasServer && <Group id="about-server" title="Server">
        {!server ? <Flex direction="column" gap="8px" aria-busy="true"><Skeleton w="180px" h="14px" /><Skeleton w="180px" h="12px" /></Flex> : <>
          <Flex justify="space-between" align="flex-start" gap="16px">
            <Box minW="0">
              <Text textStyle="body" fontWeight={600} overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">{serverLabel(server)}</Text>
              <Tooltip label={server.origin}>
                <Code textStyle="codeSmall" color="fg.muted" display="block" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">{server.origin}</Code>
              </Tooltip>
              {locked && <Text textStyle="caption" color="fg.muted" mt="4px">{LOCKED}</Text>}
            </Box>
            {!locked && window.varic?.chooseServer && (
              <Button ref={change} variant="outline" size="sm" flexShrink={0} loading={busy === 'change'} disabled={!!busy && busy !== 'change'}
                onClick={() => act('change', server.origin, () => window.varic!.chooseServer!())}>
                Change server…
              </Button>
            )}
          </Flex>
          {errors[server.origin] && <Text textStyle="caption" color="danger.solid" mt="4px">{errors[server.origin]}</Text>}
          <Box mt="12px"><InfoRow label="Server version" value={versionValue(version)} mono={!!version && 'version' in version && !!version.version} divider={false} /></Box>
        </>}
      </Group>}

      {hasServer && others.length > 0 && <Group id="about-servers" title="Used on this computer">
        {others.map(row => {
          const name = serverLabel(row)
          const when = lastUsed(row.at)
          return (
            <Box key={row.origin} py="10px" borderBottom="1px solid" borderColor="border.subtle" _last={{ borderBottom: 'none' }}>
              <Flex align="center" gap="12px">
                <Tooltip label={row.origin}>
                  <Text textStyle="bodySmall" flex="1" minW="0" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">{name}</Text>
                </Tooltip>
                {when && <Text textStyle="caption" color="fg.muted" flexShrink={0}>{when}</Text>}
                {!locked && window.varic?.switchServer && (
                  <Button ref={(el: HTMLButtonElement | null) => { switches.current[row.origin] = el }} variant="ghost" size="sm" aria-label={`Switch to ${name}`}
                    loading={busy === `switch:${row.origin}`} disabled={!!busy && busy !== `switch:${row.origin}`}
                    onClick={() => act(`switch:${row.origin}`, row.origin, () => window.varic!.switchServer!(row.origin))}>
                    Switch
                  </Button>
                )}
                {forgettable(row, window.varic, locked) && (
                  <Button variant="ghost" size="sm" color="fg.muted" aria-label={`Forget ${name}`}
                    loading={busy === `forget:${row.origin}`} disabled={!!busy && busy !== `forget:${row.origin}`}
                    onClick={() => forget(row)}>
                    Forget
                  </Button>
                )}
              </Flex>
              {errors[row.origin] && <Text textStyle="caption" color="danger.solid" mt="4px">{errors[row.origin]}</Text>}
            </Box>
          )
        })}
      </Group>}
    </Flex>
  )
}
