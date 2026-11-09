import { Button, Flex, Text } from '@varic/ui'
import type { versionNotice } from './onboardingState'

/** The line under a box on another release than its server (`versionNotice`): quiet for another
 *  patch, a highlighted panel for another minor or major. Reinstall only when `onReinstall`. */
export function VersionNotice({ notice, name, onReinstall }: {
  notice: NonNullable<ReturnType<typeof versionNotice>>
  name: string
  onReinstall?: () => void
}) {
  const button = notice.reinstall && onReinstall && (
    <Button variant={notice.strong ? 'solid' : 'ghost'} size="sm" aria-label={`Reinstall ${name}`} onClick={onReinstall}>
      Reinstall
    </Button>
  )
  return notice.strong
    ? <Flex align="center" gap="12px" p="10px 14px" borderRadius="6px" borderWidth="1px"
        borderColor="warning.solid" bg="warning.subtle" wrap="wrap">
        <Text textStyle="bodySmall" lineHeight="1.5" flex="1">{notice.text}</Text>
        {button}
      </Flex>
    : <Flex align="center" gap="8px" wrap="wrap">
        <Text textStyle="caption" color="fg.muted" flex="1">{notice.text}</Text>
        {button}
      </Flex>
}
