// Settings › About's two admin groups (R797 §8, §9): "Public IPs (give these to IT to allowlist)"
// and "Private network allowlist". Read-only. What each state means lives in networkState.ts.
import type { ReactNode } from 'react'
import { Box, Button, Code, Flex, Link, Skeleton, Text, Tooltip } from '@varic/ui'
import { CopyValue } from '../../../components/CopyValue'
import { PRIVATE_TOOLS_DOCS } from '../../../utils/docs'
import {
  NONE_SET, NO_WORKER, SET_HERE, exceptText, listMismatches, splitConfigLine, workerRows, workersLabel, type NetworkState,
} from './networkState'

export function Group({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <Box as="section" aria-labelledby={id}>
      <Text id={id} tabIndex={-1} textStyle="label" color="fg.muted" mb="8px" _focus={{ outline: 'none' }}>{title}</Text>
      {children}
    </Box>
  )
}

/** InfoRow's look, with room for a Copy button and its fallback under the row. */
function Row({ label, tip, value, copy, copyLabel }: { label: string; tip?: string; value: ReactNode; copy?: string; copyLabel?: string }) {
  const name = <Text textStyle="bodySmall" color="fg.muted" minW="0" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">{label}</Text>
  const line = (button: ReactNode, fallback: ReactNode) => (
    <Box py="10px" borderBottom="1px solid" borderColor="border.subtle" _first={{ pt: '0' }} _last={{ borderBottom: 'none' }}>
      <Flex justify="space-between" align="center" gap="16px">
        {tip ? <Tooltip label={tip}>{name}</Tooltip> : name}
        <Flex align="center" gap="8px" minW="0" flexShrink={0}>{value}{button}</Flex>
      </Flex>
      {fallback}
    </Box>
  )
  if (!copy) return line(null, null)
  return <CopyValue value={copy} words={{ label: `Copy ${copyLabel ?? label}`, field: copyLabel ?? label, copied: `${copyLabel ?? label} copied.` }}>{line}</CopyValue>
}

const ip = (value: string) => <Code textStyle="codeSmall" color="fg.default">{value}</Code>

/** "Not set", and the one line to add where. */
function NotSet({ label, tip, configLine }: { label: string; tip?: string; configLine: string }) {
  const { line, where } = splitConfigLine(configLine)
  return <Row label={label} tip={tip} copy={line} copyLabel={`${label} config line`} value={
    <Flex direction="column" align="flex-end" minW="0">
      <Text textStyle="bodySmall" color="fg.muted">Not set</Text>
      <Text textStyle="caption" color="fg.muted"><Code textStyle="codeSmall">{line}</Code>{where && ` in ${where}`}</Text>
    </Flex>
  } />
}

export function ServerNetworkView({ state, onRetry }: { state: NetworkState; onRetry: () => void }) {
  if (state.kind === 'hidden') return null
  if (state.kind === 'loading') {
    return <Flex direction="column" gap="8px" aria-busy="true"><Skeleton w="220px" h="14px" /><Skeleton w="180px" h="12px" /><Skeleton w="200px" h="12px" /></Flex>
  }
  if (state.kind === 'error') {
    return (
      <Group id="about-network" title="Public IPs and private network">
        <Flex align="center" gap="12px">
          <Text textStyle="bodySmall" color="danger.solid">{state.message}</Text>
          <Button variant="outline" size="sm" onClick={onRetry}>Try again</Button>
        </Flex>
      </Group>
    )
  }
  const { allowlist, app_server: app, workers } = state.data
  return (
    <>
      <Group id="about-public-ips" title="Public IPs (give these to IT to allowlist)">
        {app.ip ? <Row label="App server" value={ip(app.ip)} copy={app.ip} copyLabel="App server IP" />
          : <NotSet label="App server" configLine={app.config_line} />}
        {workerRows(workers).map(row => {
          const label = workersLabel(row.names)
          return row.ip
            ? <Row key={row.ip} label={label} tip={row.names.join(', ')} value={ip(row.ip)} copy={row.ip} copyLabel={`${label} IP`} />
            : <NotSet key="unset" label={label} tip={row.names.join(', ')} configLine={row.config_line} />
        })}
        {workers.length === 0 && <Text textStyle="caption" color="fg.muted" mt="4px">{NO_WORKER}</Text>}
      </Group>

      <Group id="about-allowlist" title="Private network allowlist">
        {listMismatches(workers).map(warning => (
          <Text key={warning} role="status" textStyle="bodySmall" color="warning.solid" mb="6px">{warning}</Text>
        ))}
        {allowlist.set && allowlist.entries.length > 0 ? <>
          {allowlist.entries.map(e => (
            <Flex key={e.cidr} align="baseline" gap="8px" wrap="wrap" py="6px">
              {ip(e.cidr)}
              {e.except.length > 0 && <Text textStyle="caption" color="fg.muted">{exceptText(e.except)}</Text>}
            </Flex>
          ))}
          <Text textStyle="caption" color="fg.muted" mt="4px">{SET_HERE}</Text>
        </> : <>
          <Text textStyle="bodySmall" color="fg.muted">{NONE_SET}</Text>
          <Text textStyle="caption" color="fg.muted" mt="4px">
            To allow some, add <Code textStyle="codeSmall">{allowlist.config_key}=</Code> to each server's config.{' '}
            <Link href={PRIVATE_TOOLS_DOCS} target="_blank" rel="noreferrer" color="accent.solid">Reach tools behind your VPN</Link>
          </Text>
        </>}
      </Group>
    </>
  )
}
