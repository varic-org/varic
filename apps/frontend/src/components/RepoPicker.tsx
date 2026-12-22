// The repository list every surface picks from: the create wizard, project Settings and an
// agent's repos. Native radios, so grouping and arrow keys come from the platform.
import { useId, useState } from 'react'
import { Box, Flex, Input, Radio, Text, VendorMark } from '@varic/ui'
import type { CodeHostId, CodeHostRepo } from '../services/codeHostTypes'
import { repoRows } from '../utils/repoRows'

const HOST_NAME: Record<CodeHostId, string> = { github: 'GitHub' }

export interface RepoPickerProps {
  host: CodeHostId
  repos: CodeHostRepo[]
  value: string
  onChange: (fullName: string) => void
  /** The project picking, so its own repository is not shown as used by another. */
  self?: string
  disabled?: boolean
  label?: string
}

export function RepoPicker({ host, repos, value, onChange, self, disabled, label = 'Repository' }: RepoPickerProps) {
  const [q, setQ] = useState('')
  const name = useId()
  const rows = repoRows(repos, q, self)
  return (
    <Flex direction="column" gap="8px" w="100%">
      <Input size="sm" value={q} placeholder="Search repositories" aria-label="Search repositories"
        disabled={disabled} onChange={e => setQ(e.target.value)} />
      <Box role="radiogroup" aria-label={label} border="1px solid" borderColor="border.default"
        borderRadius="8px" maxH="260px" overflowY="auto">
        {rows.map((r, i) => (
          <Radio key={r.value} name={name} value={r.value} checked={r.value === value} disabled={disabled}
            onChange={() => onChange(r.value)} alignItems="center" gap="10px" px="12px" py="8px"
            borderTop={i ? '1px solid' : undefined} borderTopColor="border.subtle"
            bg={r.value === value ? 'bg.hover' : undefined} _hover={{ bg: 'bg.hover' }}>
            <Flex align="center" gap="10px" flex="1" minW="0">
              <VendorMark id={host} size={18} tone="default" />
              <Text textStyle="bodySmall" fontFamily="mono" flex="1" minW="0" truncate>
                {r.label}<Box as="span" srOnly> on {HOST_NAME[host]}</Box>
              </Text>
              {r.note && <Text textStyle="caption" color="fg.muted" flexShrink="0">{r.note}</Text>}
            </Flex>
          </Radio>
        ))}
        {!rows.length && <Text textStyle="caption" color="fg.muted" px="12px" py="10px">No repository matches.</Text>}
      </Box>
    </Flex>
  )
}
