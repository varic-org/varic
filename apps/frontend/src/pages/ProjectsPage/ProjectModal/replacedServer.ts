// The create wizard's My model, kept for the whole workspace, takes the place of the server the
// workspace already holds. That is never silent: the scope field names the one it replaces, and
// "This project only" keeps it. The stored side is a host (`scheme://host:port`, never a path --
// `api/endpoint.py _host_of`), so the two are compared on that, with the backend's same-server
// rule (`urlguard.same_server`): localhost, ::1 and 127.0.0.1 are one host. Both planes' tests
// run the one list of pairs, services/backend/devtools/shared_rules/same_server.json.
import { useEffect, useState } from 'react'
import { endpointService } from '../../../services/endpointService'
import { hasTeamBridge, teamService } from '../../../services/teamService'

export function serverOf(url: string): string {
  try {
    const u = new URL(url.trim())
    const host = ['localhost', '[::1]'].includes(u.hostname) ? '127.0.0.1' : u.hostname
    return `${u.protocol}//${host}${u.port ? `:${u.port}` : ''}`
  } catch {
    return url.trim()
  }
}

/** The host of the workspace's server a workspace-wide save would replace, else ''. */
export function replaced(held: { connected: boolean; host: string } | null, url: string): string {
  if (!held?.connected || !url.trim()) return ''
  return serverOf(held.host) === serverOf(url) ? '' : held.host || 'the server connected now'
}

export function useReplacedServer(workspaceId: number | null | undefined, url: string, asked: boolean): string {
  const [held, setHeld] = useState<{ connected: boolean; host: string } | null>(null)
  useEffect(() => {
    if (!asked || !workspaceId) { setHeld(null); return }
    let live = true
    endpointService.get({ workspaceId }).then(s => { if (live) setHeld(s) }, () => { if (live) setHeld(null) })
    return () => { live = false }
  }, [workspaceId, asked])
  return replaced(held, url)
}

/** The server a new project on the workspace's AI would use when it connects none of its own:
 *  the workspace's (`{workspaceId}`: this computer's in the app, the team's on the web), else --
 *  in the app -- the team's, read through the shell. Its host, 'Team server' when the shell keeps
 *  no address, or '' for none. */
export function useWorkspaceServer(workspaceId: number | null | undefined): string {
  const [found, setFound] = useState('')
  useEffect(() => {
    if (!workspaceId) { setFound(''); return }
    let live = true
    const team = () => (hasTeamBridge()
      ? teamService.server().then(s => (s.data?.connected ? s.data.host || 'Team server' : ''), () => '')
      : Promise.resolve(''))
    endpointService.get({ workspaceId })
      .then(s => (s.connected ? s.host || 'connected' : team()), team)
      .then(h => { if (live) setFound(h) })
    return () => { live = false }
  }, [workspaceId])
  return found
}
