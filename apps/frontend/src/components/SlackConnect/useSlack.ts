import { useCallback, useEffect, useState } from 'react'
import { agentsTriggerService as service } from '../../services/agentsTriggerService'
import type { SlackScope } from '../../services/agentsTriggerService'
import type { SlackConnection } from '../../services/agentsTriggerTypes'
import { extractError } from '../../utils/apiError'
import { isAppBackendHost, isCloudWindowHost } from '../../utils/runnerStatus'
import { useCloudAccount } from '../../auth/useCloudAccount'
import { KINDS, kindsFor } from './model'
import type { Place } from './model'

export const POLL_MS = 5000

/** The connected bot's name, once this page has read it; '' until then or when none is. */
let named: string | null = null
const remember = (s: SlackConnection) => { named = s.connected ? s.bot_user : '' }

/** The bot people write in Slack for agents made on this page: the connected bot's own name
 *  (a team's own app may be @anything), else the kind's default. Reads it once, in the
 *  background, for the pieces drawn outside any Slack hook; the next render has it. */
export function pageHandle(): string {
  if (named === null) {
    named = ''
    service.slack({}).then(remember, () => { named = null })
  }
  return named || KINDS[isAppBackendHost() ? 'computer' : 'cloud'].handle
}

export function placeHere(): Place {
  if (isAppBackendHost()) return 'desktop'
  return isCloudWindowHost() ? 'cloudWindow' : 'web'
}

/** This backend's Slack connection (its kind), polled while mounted. */
export function useSlackStatus(scope: SlackScope | null) {
  const [status, setStatus] = useState<SlackConnection | null>(null)
  const [error, setError] = useState('')
  const load = useCallback(async () => {
    if (!scope) return
    try { const s = await service.slack(scope); remember(s); setStatus(s); setError('') }
    catch (e) { setError(extractError(e, 'Could not check Slack.')) }
  }, [scope])
  useEffect(() => {
    void load()
    const timer = window.setInterval(() => void load(), POLL_MS)
    return () => window.clearInterval(timer)
  }, [load])
  return { status, setStatus, error, load }
}

/** In the desktop app, signed in: the server's (Cloud) Slack connection, read through the
 *  shell. null while unknown; `unread` when this shell or the server cannot say. */
export function useCloudSlack(enabled: boolean): SlackConnection | null | 'unread' {
  const [answer, setAnswer] = useState<SlackConnection | null | 'unread'>(null)
  useEffect(() => {
    const read = window.varic?.cloudRead
    if (!enabled) return
    if (!read) { setAnswer('unread'); return }
    let live = true
    const once = () => read('slack').then(
      a => { if (live) setAnswer(a.signedIn && a.data ? a.data as SlackConnection : 'unread') },
      () => { if (live) setAnswer('unread') })
    void once()
    const timer = window.setInterval(() => void once(), POLL_MS * 3)
    return () => { live = false; window.clearInterval(timer) }
  }, [enabled])
  return answer
}

/** Every kind this page shows, with this backend's connection and the other kind's (read
 *  where it lives). One answer for the Integrations row, its dialog and the Agents card. */
export function useSlackKinds(scope: SlackScope | null) {
  const place = placeHere()
  const signedIn = useCloudAccount() !== null
  const { shown, note } = kindsFor(place, signedIn, !!window.varicCloudHandsBack?.includes('slack-computer'))
  const mine = useSlackStatus(scope)
  const other = useCloudSlack(place === 'desktop' && signedIn)
  const statusOf = (kind: SlackConnection['kind']) => (shown.find(x => x.kind === kind)?.manage ? mine.status : other)
  return { place, shown, note, other: place === 'desktop' ? other : 'unread' as const, statusOf, ...mine }
}
