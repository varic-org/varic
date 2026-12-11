import { useCallback, useEffect, useState } from 'react'
import { Badge, Box, Flex, Heading, Link, Text } from '@varic/ui'
import { SettingsCard } from './TeamsPane'
import { InfoRow } from './InfoRow'
import { PasswordCard } from './PasswordCard'
import type { MeOut, Workspace } from '../../../services/devtoolsService'
import { versionService } from '../../../services/versionService'
import { isPlainBrowserHost } from '../../../utils/plainBrowser'

const WORKSPACE_STATUS_LABEL: Record<string, string> = {
  active: 'Joined',
  invited: 'Invited',
  requested: 'Requested',
}

function AccountPane({ me, email, workspaces }: { me: MeOut | null; email: string; workspaces: Workspace[] }) {
  const [serverVersion, setServerVersion] = useState<string | null>(null)
  const loadServerVersion = useCallback(() => {
    versionService.get()
      .then(r => setServerVersion(r.version))
      // Silent: the row says "—" rather than turning a label into an error.
      .catch(() => setServerVersion(null))
  }, [])
  useEffect(() => { loadServerVersion() }, [loadServerVersion])
  const inBrowser = isPlainBrowserHost()

  return (
    <Box>
      <Heading level={2} mb="4px">Account</Heading>
      <Text textStyle="bodySmall" color="fg.muted" mb="20px">
        The address you sign in with, every workspace it touches, and the server it lives on.
      </Text>

      <SettingsCard title="Sign-in">
        <InfoRow label="Email" value={email || '—'} mono divider={false} />
        {/* Only shown when there is something to DO. A verified address needs no
            commentary, and a badge saying "Verified" on the one state that is normal
            is noise the reader has to parse before ignoring. */}
        {me && !me.email_verified && (
          <Box pt="12px" borderTop="1px solid" borderColor="border.subtle" mt="10px">
            <Flex align="center" justify="space-between" gap="12px" wrap="wrap">
              <Text textStyle="caption" color="fg.muted">
                This address hasn't been confirmed yet.
              </Text>
              <Link href="/verify-email" textStyle="caption" color="accent.solid" fontWeight={600}>
                Confirm it
              </Link>
            </Flex>
          </Box>
        )}
      </SettingsCard>

      {me?.has_usable_password && <PasswordCard />}

      <SettingsCard title={`Workspaces · ${workspaces.length}`}>
        {workspaces.length === 0 ? (
          <Text textStyle="bodySmall" color="fg.muted">
            This account isn't in a workspace yet.
          </Text>
        ) : (
          <Box role="list" aria-label="Workspaces">
          {workspaces.map(w => (
            <Flex
              key={w.id}
              role="listitem"
              aria-current={w.is_active || undefined}
              justify="space-between"
              align="center"
              gap="12px"
              py="10px"
              borderBottom="1px solid"
              borderColor="border.subtle"
              _first={{ pt: '0' }}
              _last={{ pb: '0', borderBottom: 'none' }}
            >
              <Box minW="0">
                <Text
                  textStyle="bodySmall"
                  overflow="hidden"
                  textOverflow="ellipsis"
                  whiteSpace="nowrap"
                >
                  {w.name}
                </Text>
                <Text textStyle="caption" color="fg.muted">{w.slug}</Text>
              </Box>
              <Flex align="center" gap="8px" flexShrink={0}>
                {w.is_active && <Badge tone="accent" variant="subtle">Current</Badge>}
                {w.status !== 'active' && (
                  <Badge tone="warning" variant="subtle">
                    {WORKSPACE_STATUS_LABEL[w.status] ?? w.status}
                  </Badge>
                )}
              </Flex>
            </Flex>
          ))}
          </Box>
        )}
      </SettingsCard>

      <SettingsCard title="Server">
        <InfoRow label="Server version" value={serverVersion ? `v${serverVersion}` : '—'} mono divider={!inBrowser} />
        {inBrowser && (
          <InfoRow
            label="Desktop app"
            value={<Link href="/download" color="accent.solid" fontWeight={600}>Get the app for this server</Link>}
            divider={false}
          />
        )}
      </SettingsCard>
    </Box>
  )
}

export { AccountPane }
