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
export const NOT_CHECKED = 'Not checked yet: no project in this workspace has a repo to try it on'
const TOKEN_HELP = 'Paste a GitHub token (github.com › Settings › Developer settings › Personal access tokens) with access to the repos your agents work on.'

/** `inline`: the paste field alone, for a card that already says what it is for. */
export function MyGitHub({ workspaceId, inline, onChange }: { workspaceId: number; inline?: boolean; onChange?: () => void }) {
  const [connected, setConnected] = useState<boolean | null>(null)
  const [unchecked, setUnchecked] = useState(false)
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const epoch = useCloudEpoch()
  useEffect(() => {
    devtoolsService.getMyGithub(workspaceId).then(show).catch(() => setConnected(false))
  }, [workspaceId, epoch])
  function show(r: MyGithub) { setConnected(r.connected); setUnchecked(r.state === 'unchecked') }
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
  if (inline) return connected ? null : paste
  return <Box {...CARD} aria-label={MY_GITHUB} role="group">
    <Row label={MY_GITHUB} hint={connected && unchecked ? `${MY_GITHUB_HINT} · ${NOT_CHECKED}` : MY_GITHUB_HINT}
      whose="Only you" connected={!!connected}>
      {connected && <Button size="sm" variant="ghost" disabled={busy}
        onClick={() => void run(() => devtoolsService.removeMyGithub(workspaceId))}>Remove</Button>}
    </Row>
    {connected === false && <Box mt="12px">{paste}</Box>}
  </Box>
}
