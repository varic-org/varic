import { Box, Button, Flex, Text } from '@varic/ui'
import { Copy } from '@varic/ui/icons'
import { PulseDot, StepLink } from './BoxPicker'
import type { PendingServer } from './useAddServer'

/** One command to paste on a server, and its Copy: install here, uninstall after a removal. */
export function CommandLine({ command, placeholder, copied, onCopy, copyLabel }: {
  /** Null while it is being fetched: the placeholder shows and Copy is off. */
  command: string | null
  placeholder: string
  copied: boolean
  onCopy: () => void
  copyLabel: string
}) {
  return (
    <Flex align="stretch" border="1px solid" borderColor="border.default" borderRadius="md"
      bg="bg.subtle" overflow="hidden" mb="8px">
      <Box as="code" flex="1" fontFamily="mono" fontSize="11px" lineHeight="1.4" px="12px" py="10px"
        wordBreak="break-all" color={command ? 'fg.default' : 'fg.muted'}>
        {command ?? placeholder}
      </Box>
      <Button size="sm" variant="ghost" onClick={onCopy} disabled={!command} aria-label={copyLabel}
        borderRadius="0" border="0" borderLeft="1px solid" borderColor="border.default" h="auto"
        bg="bg.surface" gap="6px" _hover={{ bg: 'bg.hover' }}>
        <Copy size={14} />{copied ? 'Copied' : 'Copy'}
      </Button>
    </Flex>
  )
}

// The single-use install command, its Copy and "Get a new command": the same block in the
// "Add a new server" dialog and inline under the checklist's "Connect a server".
export function InstallCommand({ pending, onCopy, onNewCommand }: {
  pending: PendingServer | null
  onCopy: () => void
  onNewCommand: () => void
}) {
  const install = pending?.install
  if (pending?.error) return <Text role="alert" fontSize="13px" color="danger.solid" mb="16px">{pending.error}</Text>
  return (
    <>
      <CommandLine command={install?.install_command ?? null} placeholder="Getting a command…"
        copied={!!pending?.copied} onCopy={onCopy} copyLabel="Copy install command" />
      <Text fontSize="12px" lineHeight="1.4" color="fg.muted" mb="16px">
        Linux, x86-64 or arm64 (Ubuntu 22.04+, Debian 12+). Needs sudo and outbound HTTPS; no open ports. The token in this command is single-use.{' '}
        <StepLink fontSize="12px" onClick={onNewCommand} disabled={!install}>Get a new command</StepLink>
      </Text>
    </>
  )
}

/** Under "Connect a server" while no server has ever connected: the command, then the wait. */
export function ConnectInline(props: { pending: PendingServer | null; onCopy: () => void; onNewCommand: () => void }) {
  return (
    <Box pl="44px" pr="12px" pb="16px">
      <Text fontSize="13px" lineHeight="1.5" color="fg.muted" mb="8px">Run this on the server varic should work on:</Text>
      <InstallCommand {...props} />
      {!props.pending?.error && (
        <Flex role="status" align="center" gap="10px" fontSize="13px" mt="-4px">
          <PulseDot />
          <Text as="span" fontSize="13px">Waiting for it to connect…</Text>
        </Flex>
      )}
    </Box>
  )
}

/** The checklist's box step for a member: connecting a server is an admin's (R538). */
export function AskAnAdmin() {
  return (
    <Box pl="44px" pr="12px" pb="16px">
      <Text fontSize="13px" lineHeight="1.5" color="fg.muted">Ask a workspace admin to connect a worker.</Text>
    </Box>
  )
}
