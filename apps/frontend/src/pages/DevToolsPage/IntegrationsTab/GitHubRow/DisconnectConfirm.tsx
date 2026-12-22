import { Box, Button, Flex, Text } from '@varic/ui'

export interface DisconnectConfirmProps {
  sentence: string
  busy: boolean
  error: string
  onConfirm: () => void
  onCancel: () => void
}

export function DisconnectConfirm({ sentence, busy, error, onConfirm, onCancel }: DisconnectConfirmProps) {
  return (
    <Box mt="12px" role="group" aria-label="Disconnect GitHub?">
      <Text textStyle="bodySmall" fontWeight="600">Disconnect GitHub?</Text>
      <Text textStyle="caption" color="fg.muted" mt="2px" lineHeight="1.5">{sentence}</Text>
      {error && <Text textStyle="caption" color="danger.solid" mt="8px" role="alert">{error}</Text>}
      <Flex gap="8px" mt="10px">
        <Button variant="danger" size="sm" loading={busy} disabled={busy} onClick={onConfirm}>Disconnect</Button>
        <Button variant="ghost" size="sm" disabled={busy} onClick={onCancel}>Cancel</Button>
      </Flex>
    </Box>
  )
}
