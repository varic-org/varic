// GitHub in Integrations: the workspace's one connection — Connect GitHub, or a token —
// and every repository it reaches. Projects only pick from that list.
import { useState } from 'react'
import { Box, Button, Text, toaster } from '@varic/ui'
import { codeHostService } from '../../../../services/codeHostService'
import { connectionService } from '../../../../services/connectionService'
import { useCodeHost } from '../../../../hooks/useCodeHost'
import { useGitHubRoundTrip } from '../../../../hooks/useGitHubRoundTrip'
import { extractError } from '../../../../utils/apiError'
import { TRACKS_ISSUES } from '../catalog'
import { RowLine } from '../RowLine'
import { DisconnectConfirm } from './DisconnectConfirm'
import { GitHubMenu } from './GitHubMenu'
import { RepoList } from './RepoList'
import { TONE_COLOR, disconnectSentence, projectCount, rowView } from './rowState'
import type { Action, MenuItem } from './rowState'
import { TokenLane } from './TokenLane'

export interface GitHubRowProps {
  workspaceId?: number
  focused: boolean
  /** An issue tracker reads this GitHub too. */
  tracksIssues?: boolean
  /** The connection changed: the page reads its rows again. */
  onChanged: () => void
}

export function GitHubRow({ workspaceId, focused, tracksIssues, onChanged }: GitHubRowProps) {
  const gh = useCodeHost('github', workspaceId)
  const settle = (h: Parameters<typeof gh.set>[0], said: string) => {
    gh.set(h); onChanged()
    toaster.create({ type: 'success', title: said })
  }
  const trip = useGitHubRoundTrip(workspaceId, h => settle(h, `Connected as ${h.login}`))
  const [lane, setLane] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState<'' | 'check' | 'token' | 'disconnect' | 'turnon'>('')
  const [tokenError, setTokenError] = useState('')
  const [error, setError] = useState('')

  const host = gh.host
  const view = rowView({ host, waiting: trip.phase === 'waiting', detail: trip.detail, checking: busy === 'check', laneOpen: lane })
  const locked = Boolean(busy) || gh.loading

  const run = (kind: 'check' | 'token' | 'disconnect' | 'turnon', work: () => Promise<void>, fallback: string) => {
    setBusy(kind); setError('')
    work().catch(e => setError(extractError(e, fallback))).finally(() => setBusy(''))
  }
  const check = () => run('check', () => codeHostService.check('github', workspaceId).then(gh.set), 'Couldn’t reach GitHub. Try again.')
  const saveToken = (token: string) => {
    setBusy('token'); setTokenError('')
    codeHostService.saveToken('github', token, workspaceId)
      .then(h => { setLane(false); settle(h, `Connected as ${h.login} with a token`) })
      .catch(e => setTokenError(extractError(e, 'Couldn’t save the token. Try again.')))
      .finally(() => setBusy(''))
  }
  const disconnect = () => run('disconnect', () => codeHostService.disconnect('github', workspaceId).then(() => {
    setConfirm(false); onChanged()
    toaster.create({ type: 'info', title: 'GitHub disconnected' })
    return gh.reload()
  }), 'Couldn’t disconnect GitHub. Nothing was changed. Try again.')
  const turnOn = () => run('turnon', () => connectionService.setEnabled(host!.connection_id!, true).then(() => {
    onChanged()
    return gh.reload()
  }), 'Couldn’t turn GitHub on. Try again.')
  const openLane = () => { setLane(true); setTokenError(''); setConfirm(false) }

  const press = (a: Action) => {
    if (a === 'connect') { setLane(false); trip.connect() }
    else if (a === 'token' || a === 'paste') openLane()
    else if (a === 'cancel') trip.cancel()
    else if (a === 'turnon') turnOn()
    else trip.install()
  }
  const choose = (m: MenuItem) => {
    if (m === 'check') check()
    else if (m === 'addrepos' || m === 'addorg') trip.install()
    else if (m === 'token' || m === 'replace') openLane()
    else if (m === 'switchapp') { setLane(false); trip.connect() }
    else { setError(''); setLane(false); setConfirm(true) }
  }

  const line = (
    <RowLine markId="github" tone={view.tone === 'bad' ? 'muted' : 'brand'} title="GitHub"
      sentence={gh.loading ? 'Checking with GitHub…' : view.sentence} sentenceColor={TONE_COLOR[view.tone]}
      focused={focused} live
      actions={(
        <>
          {view.buttons.map(b => (
            <Button key={b.id} variant={b.variant} size="sm" disabled={locked && b.id !== 'cancel'} onClick={() => press(b.id)}>
              {b.label}
            </Button>
          ))}
          <GitHubMenu items={view.menu} disabled={locked || view.busy} onChoose={choose} />
        </>
      )}>
      {tracksIssues && view.tone === 'ok' && <Text textStyle="caption" color="fg.muted" mt="8px">{TRACKS_ISSUES}</Text>}
      {lane && (
        <TokenLane busy={busy === 'token'} error={tokenError} onSave={saveToken}
          onCancel={() => { setLane(false); setTokenError('') }} />
      )}
      {confirm && host && (
        <DisconnectConfirm sentence={disconnectSentence(projectCount(host.repos), host.via)} busy={busy === 'disconnect'}
          error={error} onConfirm={disconnect} onCancel={() => setConfirm(false)} />
      )}
      {(trip.error || gh.error || (!confirm && error)) && (
        <Text textStyle="caption" color="danger.solid" mt="8px" role="alert">{trip.error || error || gh.error}</Text>
      )}
      {view.showRepos && host && <RepoList host={host} busy={locked} onInstall={trip.install} onCheck={check} />}
    </RowLine>
  )
  if (view.tone !== 'bad') return line
  return <Box bg="danger.subtle">{line}</Box>
}
