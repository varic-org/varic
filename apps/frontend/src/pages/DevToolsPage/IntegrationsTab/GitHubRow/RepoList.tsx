// The repositories Varic can reach, each with the projects using it or its one fix.
import { useState } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import type { CodeHost } from '../../../../services/codeHostTypes'
import { REPOS_SHOWN, TONE_COLOR, repoLine } from './rowState'

export interface RepoListProps {
  host: CodeHost
  busy: boolean
  onInstall: () => void
  onCheck: () => void
}

const linkProps = { variant: 'link', size: 'sm', h: 'auto', p: '0', fontSize: '12px', verticalAlign: 'baseline' } as const

export function RepoList({ host, busy, onInstall, onCheck }: RepoListProps) {
  const admin = host.can_manage
  const [all, setAll] = useState(false)
  const many = host.repos.length > REPOS_SHOWN
  // Problems first, so a capped list never hides the repository that needs a fix.
  const ordered = [...host.repos.filter(r => r.problem), ...host.repos.filter(r => !r.problem)]
  const shown = all || !many ? ordered : ordered.slice(0, REPOS_SHOWN)
  return (
    // Its own surface, so the row's hover fill stays on the row and never washes the list.
    <Box mt="12px" border="1px solid" borderColor="border.subtle" borderRadius="8px" overflow="hidden" bg="bg.surface">
      <Text textStyle="caption" fontWeight="600" color="fg.muted" px="12px" py="8px" bg="bg.subtle">
        Repositories Varic can reach
      </Text>
      {/* The full list scrolls inside a fixed height instead of stretching the page. */}
      <Box maxH={all ? '320px' : undefined} overflowY={all ? 'auto' : undefined}>
      {shown.map(r => {
        const line = repoLine(r, host.via, admin)
        return (
          <Flex key={r.full_name} align="center" gap="10px" px="12px" py="8px" borderTop="1px solid" borderTopColor="border.subtle">
            <Text textStyle="bodySmall" fontFamily="mono" flex="1" minW="0" truncate>{r.full_name}</Text>
            <Text textStyle="caption" color={TONE_COLOR[line.tone]} flexShrink="0">{line.status}</Text>
            {line.fix && (
              <Button variant="outline" size="sm" disabled={busy} onClick={onInstall}>{line.fixLabel}</Button>
            )}
          </Flex>
        )
      })}
      </Box>
      {many && (
        <Box px="12px" py="6px" borderTop="1px solid" borderTopColor="border.subtle">
          <Button {...linkProps} aria-expanded={all} onClick={() => setAll(!all)}>
            {all ? 'Show fewer' : `Show all ${host.repos.length} repositories`}
          </Button>
        </Box>
      )}
      {host.repos_error && (
        <Text textStyle="caption" color="warning.solid" px="12px" py="8px" borderTop="1px solid" borderTopColor="border.subtle">
          {host.repos_error}
        </Text>
      )}
      <Text textStyle="caption" color="fg.muted" px="12px" py="8px" borderTop="1px solid" borderTopColor="border.subtle">
        {host.via === 'token'
          ? <>A token sees only the repositories it was given. To add one, edit the token on GitHub, then{' '}
            <Button {...linkProps} disabled={busy} onClick={onCheck}>Check now</Button>.</>
          : <>Projects pick from this list.{admin && <> Missing one?{' '}
            <Button {...linkProps} disabled={busy} onClick={onInstall}>Add repositories</Button></>}</>}
      </Text>
    </Box>
  )
}
