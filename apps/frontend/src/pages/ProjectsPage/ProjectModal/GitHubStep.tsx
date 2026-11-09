// The create wizard's GitHub row — one click instead of a pasted `ghp_…`.
//
// AN INSET ROW, not a form field, because what it asks for is not a value: it is an identity
// that already exists or does not. The mark, the status and the two controls read as a
// connection, which is what makes "Connect GitHub" legible next to a step full of text boxes.
//
// The word "GitHub" is NOT repeated inside the row: `Section` already prints it in the label
// column 186px to the left, and the vendor mark anchors the row on its own. Printing it twice
// in one band is the kind of duplication this screen was reduced to remove.
//
// PASTE IS A PEER, NOT A FALLBACK (`components/ProviderConnections/index.tsx:9`). It is a
// ghost button beside an outline one rather than a hidden lane, because one-click is
// unavailable on some platforms and unwanted by anybody who already holds a token — but it is
// the quieter of the two, because for everyone else it is the longer road.
//
// NOTHING IN THIS ROW BLOCKS CREATE. What a cloud project needs is the REPOSITORY (the server
// refuses one without), and `stepGate.canSubmit` answers for that field, not for this row.
import { Box, Button, Field, Flex, PasswordInput, Text, VendorMark } from '@varic/ui'
import type { GitHubConnectState } from '../../../hooks/useGitHubConnect'
import { OAUTH_NOT_HERE, OAUTH_UNCONFIGURED, oauthUnconfigured } from '../../DevToolsPage/IntegrationsTab/githubConnect'
import { GITHUB_DOORS, type GitHubStepStatus } from './githubStatus'
import { isAppBackendHost } from '../../../utils/runnerStatus'

export interface GitHubStepProps {
  github: GitHubConnectState
  status: GitHubStepStatus
  /** The paste lane is open. Held by the wizard's state so it survives a step change. */
  tokenLane: boolean
  onOpenTokenLane: () => void
  token: string
  onTokenChange: (value: string) => void
  disabled: boolean
}

export function GitHubStep({
  github, status, tokenLane, onOpenTokenLane, token, onTokenChange, disabled,
}: GitHubStepProps) {
  const pasting = tokenLane || !!status.pasteOnly
  return (
    <Box border="1px solid" borderColor="border.default" borderRadius="10px"
      bg="bg.subtle" px="14px" py="12px">
      <Flex align="center" gap="12px" wrap="wrap" minH="32px">
        {/* Colour is earned, exactly as on the Integrations row: the brand mark only once
            GitHub has said the identity works. */}
        <VendorMark id="github" tone={status.live ? 'brand' : 'muted'} />
        <Text textStyle="caption" color={status.color} flex="1" minW="120px">{status.text}</Text>
        {/* THE BUTTON'S DOOR IS DECIDED IN THE LEAF, not here. One button, three github.com
            endpoints behind it, and the wrong one renders perfectly and fails in a browser
            three seconds later — so the mapping is under `node --test` with the words.

            THE PAIRING THAT HAS BROKEN THIS FLOW TWICE is Connect pointing at the INSTALL page.
            An install page has nothing to install for someone who already has the App, so
            github.com renders that installation — `Configure` on `installations/new`, the
            installation's settings on `select_target` — and never redirects back. No code, no
            callback, no error; the poll simply runs out and the row reads `abandoned`. Connect
            opens AUTHORIZE for that reason (2026-09-21): authorize answers about a USER and
            always redirects back, and the repository grant that authorize cannot give is
            chained on by the server's callback. An earlier version of this comment called
            authorize the wrong answer for an already-authorized identity — it is the right one,
            and seeing no consent screen is the one-press connect, not a failure.

            A map rather than a ternary: a fourth door must not be able to fall through to a
            default that silently means `connect`. */}
        {status.canConnect && (
          <Button variant="outline" size="sm" disabled={disabled}
            onClick={GITHUB_DOORS[status.connectAction](github)}>
            {status.connectLabel}
          </Button>
        )}
        {!pasting && (
          <Button variant="ghost" size="sm" disabled={disabled} onClick={onOpenTokenLane}>
            Use a token instead
          </Button>
        )}
      </Flex>

      <Text textStyle="caption" color="fg.muted" mt="8px" lineHeight="1.5">
        Required: cloud runs work in the repository you choose. Encrypted at rest and used only by your runs.
      </Text>
      {status.lane && (
        <Text textStyle="caption" color="fg.muted" mt="6px" lineHeight="1.5">{status.lane}</Text>
      )}
      {/* The server's own sentence, verbatim. The local plane's 409 explains that GitHub
          connects through the cloud and names the fix; our wording cannot. */}
      {github.error && (
        <Text textStyle="caption" color="danger.solid" mt="8px">
          {!oauthUnconfigured(github.error) ? github.error : isAppBackendHost() ? OAUTH_NOT_HERE : OAUTH_UNCONFIGURED}
        </Text>
      )}

      {pasting && (
        <Box mt="12px" maxW="360px">
          <Field label="GitHub token">
            <PasswordInput
              toggleLabel="GitHub token"
              placeholder="ghp_…"
              value={token}
              onChange={(e) => onTokenChange(e.target.value)}
              disabled={disabled}
            />
          </Field>
        </Box>
      )}
    </Box>
  )
}
