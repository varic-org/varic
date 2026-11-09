import { useEffect, useRef, useState } from 'react'
import { Box, Flex, Link, Logo } from '@varic/ui'
import { colors } from '../../design-system'
import { devtoolsService } from '../../services'
import {
  ACK_MS,
  CONNECT_SIGNAL,
  isExtensionAck,
  mintFor,
} from '../../utils/extensionConnect'
import { Body, FinePrint, Heading } from './CardCopy'
import { ConnectedCard } from './ConnectedCard'
import { UnansweredCard } from './UnansweredCard'

/**
 * Hands the browser extension a token, from a page that is allowed to mint one — and waits
 * to hear that the extension took it.
 *
 * WHY THIS PAGE EXISTS AT ALL. The extension cannot mint its own token, and the reason is
 * not a missing permission — it is Django's CSRF origin check. `POST /extension/token/` is
 * session-authenticated, and a request from `chrome-extension://<id>` fails the check no
 * matter what header it sends, because that origin is not in CSRF_TRUSTED_ORIGINS and cannot
 * be: an unpacked build gets a different id per profile. The session cookie DOES reach the
 * extension's worker (a GET succeeds) — it is only the unsafe method that is refused. So the
 * mint has to happen HERE, on the app's own origin, where axios already carries the CSRF
 * pair, and the token is then handed across.
 *
 * HOW IT IS HANDED ACROSS. `window.postMessage` to this page's own origin. The extension's
 * content script is injected on this page like any other and picks it up. The alternative,
 * `externally_connectable`, needs the site to know the extension's id — which is exactly the
 * thing that is not stable for an unpacked build.
 *
 * WHAT STOPS ANY SITE DOING THIS. The content script only accepts the message when the page's
 * origin is the app origin baked into that build. A hostile page posting the same shape from
 * somewhere else is ignored — otherwise it could hand the extension a token belonging to an
 * account the attacker controls, and the designer's next build would open a pull request in
 * a stranger's project.
 *
 * WHY IT WAITS FOR AN ACK. This page used to say "Extension connected" the instant it had
 * posted — which, in a profile with no extension installed or with it switched off, was a
 * page telling the designer a hand-off worked when nobody received it (R245). The content
 * script now posts `varic-extension-connected` back, and only after the worker replied that
 * it stored the token. The listener goes on BEFORE the post so the reply cannot slip past;
 * silence for ACK_MS means "unanswered", which is the truth whenever the extension is missing.
 *
 * WHY THE TAB STAYS OPEN. The worker used to close this tab on success as a courtesy. It no
 * longer does (background/signIn.ts): this card is where the designer opens or downloads the
 * desktop app, and a page that closes itself is one that cannot say what to do next.
 */
type Phase = 'working' | 'connected' | 'unanswered' | 'failed'

const mint = () => devtoolsService.mintExtensionToken('Chrome extension')

export default function ExtensionConnectPage() {
  // Half of the mint memo's key (utils/extensionConnect.ts). React StrictMode's simulated
  // double-mount preserves refs, so dev still mints once per attempt, while a REAL remount
  // (navigate away and back within the SPA) gets a fresh key and never hands a previously
  // minted token to a different session.
  const mountKey = useRef(Math.random().toString(36).slice(2)).current
  const [attempt, setAttempt] = useState(1)
  const [phase, setPhase] = useState<Phase>('working')
  const [account, setAccount] = useState('')
  const [detail, setDetail] = useState('')

  const retry = () => {
    setPhase('working')
    setAttempt((n) => n + 1)
  }

  useEffect(() => {
    let cancelled = false
    let ackTimer: ReturnType<typeof setTimeout> | null = null
    const onMessage = (event: MessageEvent) => {
      if (!isExtensionAck(event, { window, origin: window.location.origin })) return
      if (ackTimer) clearTimeout(ackTimer)
      setPhase('connected')
    }
    window.addEventListener('message', onMessage)
    void (async () => {
      try {
        const minted = await mintFor(`${mountKey}:${attempt}`, mint)
        if (cancelled) return
        const token = minted.token
        if (typeof token !== 'string' || token === '') throw new Error('no token in the response')
        // `account`, NOT `label`: the label is the string this page just POSTed, so reading
        // it back greeted every designer with "Signed in as Chrome extension". The panel
        // uses this to say which account a build will open its pull request under, and a
        // wrong name there is worse than none. The fallback covers a backend older than
        // this page, which has no `account` to give.
        const who = minted.account ?? 'your account'
        setAccount(who)
        window.postMessage({ source: CONNECT_SIGNAL, token, account: who }, window.location.origin)
        ackTimer = setTimeout(() => setPhase('unanswered'), ACK_MS)
      } catch (err: unknown) {
        if (cancelled) return
        setPhase('failed')
        // The 409 is its own answer: too many live tokens. Anything else is reported as it
        // came, because a generic "something went wrong" on a credential screen is the
        // message that generates a support thread.
        const status = (err as { response?: { status?: number } })?.response?.status
        setDetail(
          status === 409
            ? 'You already have the maximum number of extension connections. Revoke one in Settings, then try again.'
            : ((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ??
              'Could not connect the extension.'),
        )
      }
    })()
    return () => {
      cancelled = true
      window.removeEventListener('message', onMessage)
      if (ackTimer) clearTimeout(ackTimer)
    }
  }, [attempt])

  return (
    <Flex h="100vh" justify="center" align="center" bg={colors.bg}>
      <Box bg={colors.cardBg} border={`1px solid ${colors.border}`} borderRadius="8px" p="32px" w="360px">
        <Flex justify="center" mb="24px">
          <Logo height={30} />
        </Flex>
        {phase === 'working' && (
          <>
            <Heading>Connecting the extension…</Heading>
            <Body>Handing your sign-in to Varic Pointer. One moment.</Body>
          </>
        )}
        {phase === 'connected' && <ConnectedCard account={account} />}
        {phase === 'unanswered' && <UnansweredCard onRetry={retry} />}
        {phase === 'failed' && (
          <>
            <Heading>Could not connect</Heading>
            <Body>{detail}</Body>
            <FinePrint mt="0">
              <Link onClick={retry} fontWeight={600}>
                Try again
              </Link>
            </FinePrint>
          </>
        )}
      </Box>
    </Flex>
  )
}
