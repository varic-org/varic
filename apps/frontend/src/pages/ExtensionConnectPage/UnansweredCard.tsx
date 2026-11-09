import { Button, Link } from '@varic/ui'
import { desktopDownloadUrl, extensionInstallUrl } from '../../utils/webDistribution'
import { Body, FinePrint, Heading } from './CardCopy'

/**
 * The token was posted and nothing answered within ACK_MS. The honest reading is "the
 * extension is not here" — not installed, or off for this profile — never "you are not
 * signed in": the mint succeeded, so the session is fine. "Try again" is a fresh mint AND a
 * fresh wait (a new attempt number upstairs), because the first token went nowhere.
 */
export function UnansweredCard({ onRetry }: { onRetry: () => void }) {
  return (
    <>
      <Heading>You&rsquo;re signed in, but Varic Pointer didn&rsquo;t pick it up</Heading>
      <Body>
        Check that the extension is installed and turned on for this profile, then try again.
        Your marks are still in the other tab.
      </Body>
      <Button variant="solid" fullWidth fontWeight={600} onClick={onRetry}>
        Try again
      </Button>
      <Button
        variant="outline"
        fullWidth
        fontWeight={600}
        mt="8px"
        onClick={() => window.open(extensionInstallUrl(), '_blank', 'noopener')}
      >
        Get the Chrome extension
      </Button>
      <FinePrint>
        Want the desktop app instead?{' '}
        <Link href={desktopDownloadUrl()} target="_blank" rel="noopener" fontWeight={600}>
          Download varic
        </Link>
      </FinePrint>
    </>
  )
}
