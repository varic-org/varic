// "My GitHub on this computer — only you": the GitHub an agent that runs on this computer uses.
// Kept in this computer's own database, never on the Varic server (hosted refuses one). Settings ›
// This computer shows it; a GitHub template's Needs card draws the same field inline.
import { useEffect, useState } from 'react'
import { Box, Button, Text } from '@varic/ui'
import { devtoolsService } from '../../../services'
import type { MyGithub } from '../../../services/devtoolsService/workspacesApi'
import { PasteLane } from '../../../components/ProviderConnections/Lane'
import { extractError } from '../../../utils/apiError'
import { useCloudEpoch } from '../../../hooks/useCloudEpoch'
import { CARD, Row } from './SettingRow'

export const MY_GITHUB = 'My GitHub on this computer'
export const MY_GITHUB_HINT = 'Only you · kept on this computer, never on the Varic server'
export const NOT_CHECKED = 'Not checked yet: GitHub could not be reached'
const TOKEN_HELP = 'Paste a GitHub token (github.com › Settings › Developer settings › Personal access tokens) with access to the repos your agents work on.'

/** `inline`: the paste field alone, for a card that already says what it is for. */
export function MyGitHub({ workspaceId, inline, onChange }: { workspaceId: number; inline?: boolean; onChange?: () => void }) {
  const [connected, setConnected] = useState<boolean | null>(null)
  const [unchecked, setUnchecked] = useState(false)
  /** Why GitHub no longer takes the saved token, or, `unchecked`, why it would not say. */
  const [why, setWhy] = useState('')
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  /** It could not be read: nothing is known of the token, so nothing is said of it. */
  const [unread, setUnread] = useState('')
  const epoch = useCloudEpoch()
  const read = () => {
    setUnread('')
    devtoolsService.getMyGithub(workspaceId).then(show).catch(e => setUnread(extractError(e, 'Could not read whether your GitHub is connected.')))
  }
  useEffect(read, [workspaceId, epoch])
  function show(r: MyGithub) { setConnected(r.connected); setUnchecked(r.state === 'unchecked'); setWhy(r.error) }
  const refused = unchecked ? '' : why
  const run = async (call: () => Promise<MyGithub>) => {
    setBusy(true)
    setError('')
    try { show(await call()); setToken(''); onChange?.() }
    catch (e) { setError(extractError(e, 'Could not save it. Try again.')) }
    finally { setBusy(false) }
  }
  const paste = <PasteLane instruction={TOKEN_HELP} toggleLabel="Show token" placeholder="ghp_… or github_pat_…" value={token}
    invalid={!!error} disabled={busy} saving={busy} saveLabel="Connect GitHub" saveVariant="solid"
    caption={error && <Text role="alert" fontSize="12.5px" color="danger.solid">{error}</Text>}
    onChange={setToken} onSave={() => void run(() => devtoolsService.saveMyGithub(workspaceId, token))} />
  const said = refused && <Text role="alert" fontSize="12.5px" color="danger.solid">{refused} Paste a new one.</Text>
  if (unread) {
    const again = <><Text role="alert" fontSize="12.5px" color="danger.solid">{unread}</Text>
      <Button mt="8px" size="sm" variant="outline" onClick={read}>Try again</Button></>
    return inline ? again : <Box {...CARD} aria-label={MY_GITHUB} role="group">{again}</Box>
  }
  if (inline) return connected && !refused ? null : <>{said}{paste}</>
  return <Box {...CARD} aria-label={MY_GITHUB} role="group">
    <Row label={MY_GITHUB} hint={connected && unchecked ? `${MY_GITHUB_HINT} · ${why ? `Not checked yet: ${why}` : NOT_CHECKED}` : MY_GITHUB_HINT}
      whose="Only you" connected={!!connected && !refused}>
      {connected && <Button size="sm" variant="ghost" disabled={busy}
        onClick={() => void run(() => devtoolsService.removeMyGithub(workspaceId))}>Remove</Button>}
    </Row>
    {said && <Box mt="8px">{said}</Box>}
    {(connected === false || refused) && <Box mt="12px">{paste}</Box>}
  </Box>
}
