// Slack's one-click install, above Slack's fields in the browse dialog's install pane.
//
// It is an ALTERNATIVE to typing the bot token, not a second concept, so it is one button
// standing over the fields it saves you filling in. The paragraphs that used to explain
// what OAuth is and where to set allowed channels are gone with every other paragraph on
// this screen — the channels field is right underneath and says its own name.
import { useState } from 'react'
import { Box, Button, Text } from '@varic/ui'
import { connectionService } from '../../../services/connectionService'
import type { ConnectionScope } from '../../../services/connectionService'
import type { Connection } from '../../../services/connectionTypes'

export function SlackInstall({ scope, rows }: { scope: ConnectionScope; rows: Connection[] }) {
  const [error, setError] = useState('')
  const connected = rows.length > 0

  const connect = async () => {
    setError('')
    try {
      const url = await connectionService.slackOAuthStart(scope)
      // Desktop: the consent flow opens in the SYSTEM browser, not the app window.
      if (window.varic?.openExternal) window.varic.openExternal(url)
      else window.location.href = url
    } catch (e) {
      // Only a 503 actually means "OAuth isn't configured". This used to report every
      // failure that way — a 404 (not your project) and an expired session both read as
      // a server misconfiguration, sending people to look in the wrong place entirely.
      // A 409 carries the server's own sentence, which names the fix, so it is shown verbatim rather than replaced by ours.
      const err = e as { response?: { status?: number; data?: { detail?: unknown } } }
      const st = err?.response?.status
      const detail = err?.response?.data?.detail
      setError(st === 503
        ? 'Slack OAuth isn’t configured on this server — paste a bot token below instead.'
        : st === 404
          ? 'This project isn’t available to you any more — reload the page and try again.'
          : st === 409 && typeof detail === 'string' && detail.trim()
            ? detail
            : 'Couldn’t start the Slack install. Please try again.')
    }
  }

  return (
    <Box mb="18px">
      <Button variant="outline" size="sm" onClick={connect}>
        {connected ? 'Reconnect Slack' : 'Add to Slack'}
      </Button>
      {error && <Text textStyle="caption" color="danger.solid" mt="8px">{error}</Text>}
    </Box>
  )
}
