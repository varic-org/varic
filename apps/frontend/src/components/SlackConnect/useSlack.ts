import { useCallback, useEffect, useState } from 'react'
import { agentsTriggerService as service } from '../../services/agentsTriggerService'
import type { SlackScope } from '../../services/agentsTriggerService'
import type { SlackConnection } from '../../services/agentsTriggerTypes'
import { extractError } from '../../utils/apiError'
import { isAppBackendHost, isCloudWindowHost } from '../../utils/runnerStatus'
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

/** The kind this page shows, with this backend's connection. One answer for the Integrations
 *  row, its dialog and the Agents card. */
export function useSlackKinds(scope: SlackScope | null) {
  const place = placeHere()
  const { shown, note } = kindsFor(place)
  const mine = useSlackStatus(scope)
  const statusOf = (kind: SlackConnection['kind']) => (shown.find(x => x.kind === kind)?.manage ? mine.status : 'unread' as const)
  return { place, shown, note, statusOf, ...mine }
}
