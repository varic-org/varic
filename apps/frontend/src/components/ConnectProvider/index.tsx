// "Connect an AI provider" — THE one way the app connects one, for a project or a workspace.
//
//   <ProviderList scope holders />           a surface's own cards (Settings, a project's AI providers)
//   const connect = useConnectProvider(…)    the same cards in a dialog, for a model picker:
//   <ModelPicker … connect={connect} />  {connect.dialog}
//
// The providers, and how each may connect in this scope, are the registry's (`src/providers/`), so a
// new provider reaches every surface from its one entry. The dialog answers true only once the
// server says the provider is connected — a picker reopens on that answer, and reopening onto a
// provider still "needing your connection" would be the bug this exists to prevent.
import { useCallback, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Button, Modal } from '@varic/ui'
import type { CredentialStatus, WorkspaceKeys } from '../../services/devtoolsService'
import { providerDef, providerLabel } from '../../providers/registry'
import ServerPane from './server/ServerPane'
import { isAppBackendHost } from '../../utils/runnerStatus'
import { ConnectCards } from './ConnectCards'
import { useSavedTarget } from './target'

export { ProviderList } from './ProviderList'
export { useSavedTarget } from './target'
export type { ProviderTarget, Held } from './target'

/** What a model picker needs to offer connecting. `canConnect` is asked BEFORE anything is drawn,
 *  so a surface that cannot connect renders the reason in place of a dead button. */
export interface ProviderConnect {
  /** null ⇒ a real connect can start here. A string is the reason it cannot. */
  canConnect: (provider: string) => string | null
  /** Resolves true only once the provider is connected and the caller's status says so. */
  connect: (provider: string) => Promise<boolean>
  /** Every provider in the one dialog: true once any of them is connected. */
  connectAny: () => Promise<boolean>
  /** The connected server's models and their Test server, in a dialog; resolves once it closes. */
  test: () => Promise<void>
}

/** The providers a workspace's AI accounts connect: its keys, its Claude subscription (Claude)
 *  and its ChatGPT sign-in (OpenAI). */
export function workspaceProviders(keys: WorkspaceKeys): string[] {
  const names = keys.keys.map(k => (k.provider === 'subscription' ? 'anthropic' : k.provider))
  return [...new Set([...names, ...(keys.chatgpt_account ? ['openai'] : [])])]
}

export interface UseConnectProviderOptions {
  /** null: the WORKSPACE's accounts (`workspaceId`). */
  projectId: number | null
  workspaceId?: number | null
  /** A project's refreshed credential status after a connect. */
  onConnected?: (status: CredentialStatus) => void
  /** The providers connected after a connect, on either scope. */
  onProviders?: (providers: string[]) => void
  /** The dialog closed after something changed (the team's lines too): read everything again. */
  onChanged?: () => void
}

export function useConnectProvider(
  { projectId, workspaceId = null, onConnected, onProviders, onChanged }: UseConnectProviderOptions,
): ProviderConnect & { dialog: ReactNode } {
  // null = closed; [] = every provider; [id] = one.
  const [only, setOnly] = useState<string[] | null>(null)
  const scope = projectId !== null ? { projectId } : workspaceId !== null ? { workspaceId } : null
  const target = useSavedTarget(scope, { enabled: only !== null, onStatus: onConnected, onProviders })
  // Every exit goes through close(), or a picker waits on a promise forever.
  const resolveRef = useRef<((ok: boolean) => void) | null>(null)
  const okRef = useRef(false)
  // Something landed on any line (the team's or mine count, not only the caller's own scope).
  const movedRef = useRef(false)

  const close = useCallback(() => {
    setOnly(null)
    if (movedRef.current) { movedRef.current = false; void target?.reload(); onChanged?.() }
    const resolve = resolveRef.current
    resolveRef.current = null
    resolve?.(okRef.current)
  }, [target, onChanged])

  const canConnect = useCallback((provider: string): string | null => {
    const def = providerDef(provider)
    return def && !def.hidden && scope ? null : `varic doesn’t manage ${providerLabel(provider)} credentials yet.`
  }, [scope])

  const open = useCallback((next: string[]): Promise<boolean> => {
    // One `connect` serves every picker on a surface: a second request answers the first "no".
    resolveRef.current?.(false)
    okRef.current = false
    movedRef.current = false
    setOnly(next)
    return new Promise<boolean>(resolve => { resolveRef.current = resolve })
  }, [])

  const connect = useCallback((provider: string) => (canConnect(provider) ? Promise.resolve(false) : open([provider])),
    [canConnect, open])
  const connectAny = useCallback(() => (scope ? open([]) : Promise.resolve(false)), [scope, open])

  // A line changed: the caller's scope now holding what was asked closes the dialog at once;
  // otherwise it stays open, and Done reads again.
  const changed = useCallback(() => {
    movedRef.current = true
    void target?.reload().then(on => {
      if (only && (only.length ? on.includes(only[0]) : on.length)) { okRef.current = true; close() }
    })
  }, [target, only, close])

  const [testing, setTesting] = useState(false)
  const testedRef = useRef<(() => void) | null>(null)
  const test = useCallback(() => {
    setTesting(true)
    return new Promise<void>(resolve => { testedRef.current = resolve })
  }, [])
  const endTest = useCallback(() => {
    setTesting(false)
    testedRef.current?.()
    testedRef.current = null
  }, [])

  const title = only?.length === 1 ? `Connect ${providerLabel(only[0])}` : 'Connect an AI provider'
  const dialog = only === null || !scope ? null : (
    <Modal open onOpenChange={o => { if (!o) close() }} size="4xl" aria-label={title}>
      <Modal.Header>
        <Modal.Title>{title}</Modal.Title>
      </Modal.Header>
      <Modal.Body>
        <ConnectCards scope={scope} target={target} only={only.length ? only : undefined} onChange={changed} />
      </Modal.Body>
      <Modal.Footer>
        <Button onClick={close}>Done</Button>
      </Modal.Footer>
    </Modal>
  )

  const server = projectId !== null ? { projectId } : workspaceId !== null ? { projectId: null, workspaceId } : null
  const tester = testing && server && (
    <Modal open onOpenChange={o => { if (!o) endTest() }} size="4xl" aria-label="Test your server">
      <Modal.Header>
        <Modal.Title>Test your server</Modal.Title>
        <Modal.CloseButton aria-label="Close test your server" />
      </Modal.Header>
      <Modal.Body>
        <ServerPane {...server} projectIsLocal={isAppBackendHost()} />
      </Modal.Body>
      <Modal.Footer>
        <Button variant="outline" onClick={endTest}>Close</Button>
      </Modal.Footer>
    </Modal>
  )

  return { canConnect, connect, connectAny, test, dialog: <>{dialog}{tester}</> }
}
