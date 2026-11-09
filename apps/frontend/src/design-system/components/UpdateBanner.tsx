import { useState } from 'react'
import { Box, Flex, Text, Button } from '@varic/ui'

// One banner, one `variant` prop. Only "reload" (same-session UI OTA) is wired
// today; a future "restart" variant (shell update) can hang off the same shell.
type UpdateBannerVariant = 'reload'

interface UpdateBannerProps {
  variant: UpdateBannerVariant
  onDismiss: () => void
}

export function UpdateBanner({ variant, onDismiss }: UpdateBannerProps) {
  const [confirming, setConfirming] = useState(false)
  const [reloading, setReloading] = useState(false)

  if (variant !== 'reload') return null

  // A renderer reload re-hits GET / and serves the hot-swapped bundle. Running
  // streams live in the orchestrator and survive; unsent composer text does not —
  // hence the confirm step before we pull the rug.
  const doReload = () => {
    setReloading(true)
    window.location.reload()
  }

  return (
    <Box
      role="status"
      aria-live="polite"
      position="fixed"
      bottom="20px"
      left="20px"
      zIndex="toast"
      maxWidth="380px"
      bg="bg.surface"
      border="1px solid"
      borderColor="border.default"
      borderRadius="10px"
      boxShadow="0 4px 16px rgba(0,0,0,0.12)"
      px="14px"
      py="12px"
      css={{
        '@keyframes ub-slide-in': { from: { opacity: 0, transform: 'translateY(8px)' }, to: { opacity: 1, transform: 'translateY(0)' } },
        '@keyframes ub-fade-in': { from: { opacity: 0 }, to: { opacity: 1 } },
        animation: 'ub-slide-in 180ms ease-out',
        '@media (prefers-reduced-motion: reduce)': { animation: 'ub-fade-in 180ms ease-out' },
      }}
    >
      {confirming ? (
        <Flex alignItems="center" gap="16px">
          <Text fontSize="13px" fontWeight={600} color="fg.default">
            {"Reload now? You'll lose what you're typing"}
          </Text>
          <Flex gap="8px" flexShrink={0}>
            <Button variant="ghost" size="sm" disabled={reloading} onClick={() => setConfirming(false)}>
              Cancel
            </Button>
            <Button variant="solid" size="sm" disabled={reloading} onClick={doReload}>
              {reloading ? 'Reloading…' : 'Reload'}
            </Button>
          </Flex>
        </Flex>
      ) : (
        <Flex alignItems="center" gap="16px">
          <Box>
            <Text fontSize="13px" fontWeight={600} color="fg.default">
              A new version is ready
            </Text>
            <Text fontSize="12px" color="fg.muted">
              Reload to get the latest
            </Text>
          </Box>
          <Flex gap="8px" flexShrink={0}>
            <Button variant="ghost" size="sm" onClick={onDismiss}>
              Later
            </Button>
            <Button variant="solid" size="sm" onClick={() => setConfirming(true)}>
              Reload
            </Button>
          </Flex>
        </Flex>
      )}
    </Box>
  )
}
