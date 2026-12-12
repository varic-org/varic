// Browse › a preset that signs in: ONE primary — Connect — and the token form behind a
// disclosure. A Sentry person needs neither a name, an address nor a token to connect, so
// none of them are on the screen until asked for.
import { useId, useState } from 'react'
import { Box, Button, Flex, Text, VendorMark } from '@varic/ui'
import { ChevronDown, ChevronLeft, ChevronRight, ExternalLink } from '@varic/ui/icons'
import type { CatalogPreset } from '../../../services/integrationsCatalogTypes'
import { ByAddressForm } from './ByAddressForm'

export interface SignInPaneProps {
  preset: CatalogPreset
  /** A row of this preset exists: a second one is a second org. */
  another: boolean
  /** Open on the token form — the vendor refused to sign in to this server's address. */
  tokenOpen?: boolean
  runsOnThisMachine: boolean
  busy: boolean
  error: string
  onBack: () => void
  onCancel: () => void
  onConnect: () => void
  onStartBlank: () => void
  onSubmit: (name: string, url: string, headers: string, preset: string) => void
}

export function SignInPane({
  preset, another, tokenOpen = false, runsOnThisMachine, busy, error, onBack, onCancel, onConnect, onStartBlank, onSubmit,
}: SignInPaneProps) {
  const [open, setOpen] = useState(tokenOpen)
  const panelId = useId()
  return (
    <Box>
      <Button variant="plain" onClick={onBack} disabled={busy}
        display="inline-flex" alignItems="center" gap="6px"
        textStyle="caption" color="fg.muted" mb="14px" _hover={{ color: 'fg.default' }}>
        <ChevronLeft size={14} /> Browse connections
      </Button>
      <Flex align="center" gap="13px" mb="5px">
        <VendorMark id={preset.id} tone="default" />
        <Text textStyle="h3" color="fg.default">{another ? `Connect another ${preset.name}` : preset.name}</Text>
      </Flex>
      <Text textStyle="bodySmall" color="fg.muted" mb="18px">{preset.blurb}</Text>

      {!open && error && (
        <Text textStyle="bodySmall" color="danger.solid" mb="12px" lineHeight="1.5">{error}</Text>
      )}
      <Flex gap="8px">
        <Button variant={open ? 'outline' : 'solid'} size="sm" loading={busy} disabled={busy} onClick={onConnect}
          aria-label={`Connect ${preset.name} (opens your browser)`}>
          Connect
          <Box as="span" lineHeight="0" aria-hidden="true"><ExternalLink size={12} /></Box>
        </Button>
        <Button variant="ghost" size="sm" disabled={busy} onClick={onCancel}>Cancel</Button>
      </Flex>

      <Button variant="plain" mt="14px" onClick={() => setOpen(o => !o)}
        aria-expanded={open} aria-controls={open ? panelId : undefined}
        display="inline-flex" alignItems="center" gap="4px" textStyle="caption" color="fg.muted" px="0"
        _hover={{ color: 'fg.default' }}>
        <Box lineHeight="0" aria-hidden="true">{open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}</Box>
        Use a token instead
      </Button>
      {open && (
        <Box id={panelId} mt="12px" pl="17px">
          <ByAddressForm embedded preset={preset} runsOnThisMachine={runsOnThisMachine} busy={busy}
            error={error} onStartBlank={onStartBlank} onCancel={onCancel} onSubmit={onSubmit} />
        </Box>
      )}
    </Box>
  )
}
