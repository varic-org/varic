import { Text, Button } from '@varic/ui'
import { colors } from '../../design-system'
import { desktopDownloadUrl } from '../../utils/webDistribution'
import { useOpenInApp } from '../../hooks/useOpenInApp'
import { Body, FinePrint, Heading } from './CardCopy'

/**
 * The extension has the token. The designer's marks are in another tab; this card's job is
 * to send them back there, and to be the way into the desktop app if that is what they came
 * for — which is why the tab stays open now instead of the worker closing it.
 *
 * `account` is the SERVER's answer from the mint, not the ack's echo of what the page sent.
 * "Open varic" fires only on the press: a page that fires a scheme on arrival is asking the
 * browser's "open this app?" question of someone who has not asked for anything yet.
 *
 * No "Not you? Sign out" here: by the time this card renders the extension already HOLDS a
 * token for this account, and a web sign-out cannot take it back — the control only ever
 * did half the job. Revoking lives in Settings.
 */
export function ConnectedCard({ account }: { account: string }) {
  const { fire, settled } = useOpenInApp('')

  return (
    <>
      <Text fontSize="12px" fontWeight={600} color={colors.riskOn} textAlign="center" mb="8px">
        Extension connected
      </Text>
      <Heading>Varic Pointer is signed in as {account}</Heading>
      <Body>
        Go back to the page you were marking up — the panel is ready, press Build when
        you&rsquo;re done. To open your projects, use the app.
      </Body>
      <Button variant="solid" fullWidth fontWeight={600} onClick={fire}>
        Open varic
      </Button>
      <Button
        variant="outline"
        fullWidth
        fontWeight={600}
        mt="8px"
        onClick={() => window.open(desktopDownloadUrl(), '_blank', 'noopener')}
      >
        Download varic
      </Button>
      {/* Revealed rather than rendered from the start: "nothing opened?" beside a launch that
          has not been asked for reads as a failure the user has not had yet. `settled` is
          false until the first press and false again from every press until its window. */}
      {settled && (
        <FinePrint>
          Nothing opened? If your browser asked to open varic, allow it — or install the
          desktop app.
        </FinePrint>
      )}
    </>
  )
}
