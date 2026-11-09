import { useEffect, useState } from 'react'
import { Box, Button, Code, Flex, Link, Logo, Text } from '@varic/ui'
import { colors } from '../design-system'
import { versionService } from '../services/versionService'
import { connectUrl } from '../utils/openInApp'
import { isWebOperatorHost } from '../utils/runnerStatus'
import { appLine, downloads, releasesBase, versionsUrl, type Download } from '../utils/serverDownload'

/**
 * This server's own download page (/download): its address and version, "Open in Varic app"
 * (`varic://connect?server=<this origin>`, which the app confirms natively), what to do without
 * the app, and the app of this server's major.minor for each platform, linked from Varic's
 * release feed (utils/serverDownload.ts). Outside every gate: it carries no account data and is
 * meant to be handed to someone who has neither an account nor the app.
 *
 * Plain HTTP (a trial server) gets no Open button: the desktop app refuses a server that is not
 * https, so the page says so instead of offering a link that can only fail.
 */
export default function ServerDownloadPage() {
  const origin = window.location.origin
  const secure = window.location.protocol === 'https:'
  const base = releasesBase()
  const [version, setVersion] = useState<string | null | undefined>(undefined)
  const [links, setLinks] = useState<Download[] | null>(null)
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    versionService.get().then(r => setVersion(r.version)).catch(() => setVersion(null))
  }, [])

  useEffect(() => {
    if (!base || !version) return
    let live = true
    // Unreadable (offline, no CORS, not JSON): every platform links to "Other versions" instead.
    fetch(`${base}/releases.json`, { cache: 'no-store' })
      .then(r => (r.ok ? r.json() : null))
      .catch(() => null)
      .then(index => { if (live) setLinks(downloads(index, version, base)) })
    return () => { live = false }
  }, [base, version])

  const copy = () => {
    navigator.clipboard.writeText(origin).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    }).catch(() => {})
  }
  const line = appLine(version)

  return (
    <Flex minH="100vh" justify="center" align="center" bg={colors.bg} px="16px" py="32px">
      <Box bg={colors.cardBg} border={`1px solid ${colors.border}`} borderRadius="8px" p={{ base: '24px', md: '32px' }} w="100%" maxW="440px">
        <Flex justify="center" mb="24px">
          <Logo height={30} />
        </Flex>
        <Text fontSize="15px" fontWeight={600} color="fg.default" textAlign="center" mb="8px">
          Get the Varic desktop app
        </Text>
        <Text fontSize="13px" lineHeight="1.6" color="fg.muted" textAlign="center" mb="4px">
          For this server
        </Text>
        <Flex justify="center" align="center" gap="8px" wrap="wrap" mb="24px">
          <Code textStyle="codeSmall" color="fg.default" wordBreak="break-all">{origin}</Code>
          <Text fontSize="13px" color="fg.muted" data-testid="server-version">
            {version ? `v${version}` : version === null ? 'version unknown' : '…'}
          </Text>
        </Flex>

        {secure ? (
          <>
            <Button variant="solid" fullWidth fontWeight={600} onClick={() => { window.location.href = connectUrl(origin) }}>
              Open in Varic app
            </Button>
            <Text fontSize="12px" lineHeight="1.6" color="fg.muted" textAlign="center" mt="8px" mb="24px">
              The app asks you to confirm this server before it switches.
            </Text>
            <Text fontSize="13px" fontWeight={600} color="fg.default" mb="6px">Don&rsquo;t have the app yet?</Text>
            <Box as="ol" listStyleType="decimal" fontSize="13px" lineHeight="1.6" color="fg.muted" pl="20px" mb="24px">
              <li>Download it for your computer below and install it.</li>
              <li>Open it and choose <b>Change server</b> on the sign-in screen.</li>
              <li>
                Enter this server&rsquo;s address:
                <Flex align="center" gap="8px" mt="4px" wrap="wrap">
                  <Code textStyle="codeSmall" color="fg.default" wordBreak="break-all">{origin}</Code>
                  {navigator.clipboard && (
                    <Link onClick={copy} fontSize="12px" fontWeight={600} color="accent.solid">
                      {copied ? 'Copied' : 'Copy'}
                    </Link>
                  )}
                </Flex>
              </li>
            </Box>
          </>
        ) : (
          <Box role="note" bg="warning.subtle" border="1px solid" borderColor="warning.solid" borderRadius="8px" px="12px" py="10px" mb="24px">
            <Text fontSize="13px" fontWeight={600} color="fg.default" mb="2px">The desktop app needs an https server</Text>
            <Text fontSize="12px" lineHeight="1.6" color="fg.default">
              This server is in trial mode (plain HTTP), and the app refuses to connect to it. Use Varic in this
              browser until whoever runs the server adds a domain, then come back here.
            </Text>
          </Box>
        )}

        <Text fontSize="13px" fontWeight={600} color="fg.default" mb="6px">
          Downloads{line ? ` · Varic ${line}.x` : ''}
        </Text>
        {!base ? (
          <Text fontSize="13px" lineHeight="1.6" color="fg.muted">
            This server names no download source. Ask whoever runs it for the Varic app{line ? ` ${line}.x` : ''}.
          </Text>
        ) : version === null ? (
          <Text fontSize="13px" lineHeight="1.6" color="fg.muted">
            This server&rsquo;s version could not be read, so the matching app is unknown. Try again in a minute.
          </Text>
        ) : !links ? (
          <Text fontSize="13px" color="fg.muted">Loading…</Text>
        ) : (
          <Box as="ul" listStyleType="none" p={0} m={0} data-testid="downloads">
            {links.map(d => (
              <Flex as="li" key={d.key} justify="space-between" align="baseline" gap="12px" py="8px" borderTop="1px solid" borderColor="border.subtle">
                <Text fontSize="13px" color="fg.default">{d.label}</Text>
                <Link href={d.url} fontSize="13px" fontWeight={600} color="accent.solid" textAlign="right" {...(d.version ? {} : { target: '_blank', rel: 'noopener' })}>
                  {d.version ? `v${d.version}${d.sizeMb ? ` · ~${d.sizeMb} MB` : ''}` : 'Find a build'}
                </Link>
              </Flex>
            ))}
          </Box>
        )}

        <Flex justify="center" gap="16px" wrap="wrap" mt="24px">
          {base && version && (
            <Link href={versionsUrl(base, version)} target="_blank" rel="noopener" fontSize="12px" fontWeight={600} color="accent.solid">
              All versions and checksums
            </Link>
          )}
          {isWebOperatorHost() && (
            <Link href="/login" fontSize="12px" fontWeight={600} color="accent.solid">
              Use Varic in this browser
            </Link>
          )}
        </Flex>
      </Box>
    </Flex>
  )
}
