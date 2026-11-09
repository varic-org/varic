import { Button, Flex, Text } from '@varic/ui'
import type { SendBlock } from '../../../components/ModelPicker'
import { providerLabel } from '../../../components/ModelPicker'
import type { ProviderConnect } from '../../../components/ConnectProvider'

// ─── Why Send is off ──────────────────────────────────────────────────────────
// The model this chat is on cannot answer for this project — no AI is chosen, nothing is
// connected, or its vendor is not. The picker says so on the row; this says so where the
// person is typing, in the same sentence, with the same fix. A plain render FUNCTION like
// its siblings.

function renderSendBlock({ blocked, connect, chooseAI }: {
  blocked: SendBlock | null; connect?: ProviderConnect; chooseAI: () => void
}) {
  if (!blocked) return null
  const { provider } = blocked
  // No connect flow on this surface, or none for this vendor: the reason, never a dead button.
  const cannot = blocked.chooseAI ? null
    : !connect ? 'Add it in Settings → AI providers.' : provider ? connect.canConnect(provider) : null
  const action = blocked.chooseAI ? { label: 'Choose AI', run: chooseAI }
    : !connect || cannot ? null
      : blocked.any ? { label: 'Connect an AI provider', run: () => connect.connectAny() }
        : provider ? { label: `Connect ${providerLabel(provider)}`, run: () => connect.connect(provider) }
          : null
  return (
    <Flex align="center" gap="10px" mb="8px" wrap="wrap" role="status">
      <Text textStyle="bodySmall" color="fg.default">{blocked.reason}</Text>
      {cannot && (blocked.any || provider) && <Text textStyle="caption" color="fg.muted">{cannot}</Text>}
      {action && (
        <Button variant="outline" size="sm" onClick={() => { void action.run() }}>{action.label}</Button>
      )}
    </Flex>
  )
}

export { renderSendBlock }
