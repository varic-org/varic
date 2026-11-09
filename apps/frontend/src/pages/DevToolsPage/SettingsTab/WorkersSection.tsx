import { useState, useEffect, useCallback } from 'react'
import { Box, Flex, Text, Button, Input, Field, Code, Badge } from '@varic/ui'
import { devtoolsService } from '../../../services'
import type { WorkerHost, MintedWorker } from '../../../services/devtoolsService'
import { extractError } from '../../../utils/apiError'
import { isAppBackendHost } from '../../../utils/runnerStatus'
import { workerRow, fleetMessage } from './workersState'
import type { Tone } from './workersState'

// DEPLOYMENT scope, not project scope — the one pane on this screen that is not about
// the project in the URL. A box serves every project it is not excluded from (D1), so
// scoping this per project would ask the same question once per repo and answer it
// differently each time.
//
// It exists because "why is nothing happening" had no answer on screen, which is the
// silence that produced the original bug report. A box that has never checked in must
// therefore SAY so; `workersState.ts` owns that decision and is tested on its own.

const BADGE_TONE: Record<Tone, 'success' | 'danger' | 'neutral'> = {
  success: 'success',
  danger: 'danger',
  muted: 'neutral',
}

function WorkersSection() {
  const [hosts, setHosts] = useState<WorkerHost[]>([])
  const [loadStatus, setLoadStatus] = useState(0)
  const [loading, setLoading] = useState(true)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  // The minted token, held in memory for exactly as long as this pane is open. There is
  // no endpoint that returns it again — showing it once is the point, not a limitation.
  const [minted, setMinted] = useState<MintedWorker | null>(null)
  const [copied, setCopied] = useState(false)

  const load = useCallback(() => {
    // The desktop app's own backend refuses its one user every time: its answer, unasked.
    if (isAppBackendHost()) { setLoadStatus(403); setLoading(false); return }
    setLoading(true)
    devtoolsService.listWorkers()
      .then(r => { setHosts(r); setLoadStatus(0) })
      .catch(e => setLoadStatus(e?.response?.status ?? 500))
      .finally(() => setLoading(false))
  }, [])
  useEffect(() => { load() }, [load])

  const mint = () => {
    const value = name.trim()
    if (!value || busy) return
    setBusy(true)
    setError('')
    devtoolsService.mintWorker(value)
      .then(r => { setMinted(r); setName(''); load() })
      .catch(e => setError(extractError(e, 'Could not register this worker.')))
      .finally(() => setBusy(false))
  }

  const copy = (text: string) => {
    navigator.clipboard.writeText(text).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    }).catch(console.error)
  }

  const blocked = fleetMessage(loadStatus)
  if (blocked) {
    // 409 (no deployment) and 403 (not an administrator) are ANSWERS, not breakages —
    // red would tell the reader to report a bug about a state that is working correctly.
    const expected = loadStatus === 403 || loadStatus === 409
    return <Text textStyle="bodySmall" color={expected ? 'fg.muted' : 'danger.solid'}>{blocked}</Text>
  }

  const now = Date.now()
  const rows = hosts.map(h => workerRow(h, now))

  return (
    <Box maxW="720px" display="flex" flexDirection="column" gap="16px">
      <Text textStyle="bodySmall" color="fg.muted">
        A worker is one machine that runs work. It serves every project here unless you exclude
        it, so one worker covers all your repositories.
      </Text>

      <Box border="1px solid" borderColor="border.default" borderRadius="8px" p="14px 16px" bg="bg.subtle" display="flex" flexDirection="column" gap="10px">
        <Field label="Add a worker">
          <Flex gap="8px" alignItems="center">
            <Input
              value={name}
              placeholder="e.g. my-server"
              onChange={e => setName(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter') mint() }}
            />
            <Button variant="solid" size="sm" flexShrink={0} disabled={busy || !name.trim()} onClick={mint}>
              {busy ? 'Registering…' : 'Register'}
            </Button>
          </Flex>
        </Field>
        {error ? <Text textStyle="bodySmall" color="danger.solid">{error}</Text> : null}
      </Box>

      {minted ? (
        <Box border="1px solid" borderColor="accent.solid" borderRadius="8px" p="14px 16px" display="flex" flexDirection="column" gap="8px">
          <Text textStyle="bodySmall" color="fg.default">
            Token for <strong>{minted.name}</strong>. Copy it now — this is the only time
            it is shown, and it cannot be retrieved again.
          </Text>
          <Flex gap="8px" alignItems="center" flexWrap="wrap">
            <Code textStyle="code" fontSize="12px" color="fg.default" wordBreak="break-all">{minted.token}</Code>
            <Button variant="outline" size="sm" flexShrink={0} onClick={() => copy(minted.token)}>
              {copied ? 'Copied!' : 'Copy'}
            </Button>
          </Flex>
        </Box>
      ) : null}

      {loading ? (
        <Text textStyle="bodySmall" color="fg.muted">Loading…</Text>
      ) : rows.length === 0 ? (
        <Text textStyle="bodySmall" color="fg.muted">
          No workers yet. Register one above, then install the host agent on that machine.
        </Text>
      ) : (
        <Box display="flex" flexDirection="column" gap="8px">
          {rows.map(row => (
            <Box key={row.id} border="1px solid" borderColor="border.default" borderRadius="8px" p="12px 16px" display="flex" flexDirection="column" gap="6px">
              <Flex alignItems="center" gap="10px" flexWrap="wrap">
                <Text textStyle="body" color="fg.default">{row.name}</Text>
                <Badge tone={BADGE_TONE[row.statusTone]}>{row.status}</Badge>
                <Text textStyle="caption" fontSize="12px" color="fg.muted">{row.lastSeen}</Text>
              </Flex>
              <Flex gap="18px" flexWrap="wrap">
                <Text textStyle="caption" fontSize="12px" color="fg.muted">Runtime: {row.runtime}</Text>
                <Text textStyle="caption" fontSize="12px" color="fg.muted">Disk: {row.disk}</Text>
                <Text textStyle="caption" fontSize="12px" color="fg.muted">Work: {row.kinds}</Text>
              </Flex>
              {row.note ? (
                <Text textStyle="caption" fontSize="12px" color="fg.muted">{row.note}</Text>
              ) : null}
            </Box>
          ))}
        </Box>
      )}
    </Box>
  )
}

export { WorkersSection }
