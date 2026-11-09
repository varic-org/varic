// Sign in with ChatGPT by device code: Varic shows a link and a one-time code, the person approves
// in any browser, and the sign-in lands on the project -- or, `workspaceId`, on the workspace
// (`devtools/agents_chatgpt.py`).
import { useEffect, useState } from 'react'
import { Button, Flex, Link, Text } from '@varic/ui'
import { devtoolsService } from '../../services'
import { agentsLocalService as service } from '../../services/agentsLocalService'
import type { ChatGptLogin } from '../../services/agentsLocalService'
import { extractError } from '../../utils/apiError'
import { CopyButton } from '../../pages/DevToolsPage/AgentsLocalTab/CopyButton'

const POLL_MS = 3000

type Scope = { projectId: number; workspaceId?: undefined } | { projectId?: undefined; workspaceId: number }

export function ChatGptSignIn({ projectId, workspaceId, onDone }: Scope & { onDone: () => void }) {
  const [login, setLogin] = useState<ChatGptLogin | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!login) return
    const timer = window.setInterval(() => {
      const state = workspaceId !== undefined
        ? devtoolsService.workspaceChatgptLoginState(workspaceId, login.login_id)
        : service.chatgptLoginState(projectId!, login.login_id)
      state.then(s => {
        if (s.state === 'done') { window.clearInterval(timer); setLogin(null); onDone() }
        else if (s.state !== 'pending') {
          window.clearInterval(timer); setLogin(null)
          setError(s.error || 'The code expired. Get a new one.')
        }
      }).catch(() => {})
    }, POLL_MS)
    return () => window.clearInterval(timer)
  }, [login, projectId, workspaceId, onDone])

  const start = async () => {
    setBusy(true); setError('')
    try {
      setLogin(await (workspaceId !== undefined
        ? devtoolsService.workspaceChatgptLogin(workspaceId) : service.chatgptLogin(projectId!)))
    }
    catch (e) { setError(extractError(e, 'Couldn’t start the sign-in — try again.')) }
    finally { setBusy(false) }
  }

  if (!login) return <Flex direction="column" gap="6px">
    <Flex align="center" gap="12px"><Button h="34px" disabled={busy} onClick={() => void start()}>
      {busy ? 'Getting a code…' : 'Get a sign-in code'}</Button>
      <Text fontSize="12.5px" color="fg.muted">You approve it in your browser, on any device.</Text></Flex>
    {error && <Text role="alert" fontSize="12.5px" color="danger.solid">{error}</Text>}
  </Flex>
  return <Flex direction="column" gap="8px" fontSize="13px">
    <Text>1. Open <Link href={login.url} target="_blank" rel="noreferrer" color="accent.solid" fontWeight={500}
      textDecoration="underline" textUnderlineOffset="2px">{login.url.replace(/^https:\/\//, '')}</Link> and sign in to ChatGPT.</Text>
    <Flex align="center" gap="8px"><Text>2. Enter this code:</Text>
      <Text as="span" fontFamily="mono" fontSize="16px" fontWeight={600} letterSpacing="0.08em">{login.code}</Text>
      <CopyButton text={login.code} label="Copy code" /></Flex>
    <Text color="fg.muted" fontSize="12.5px">Waiting for you to approve — this connects on its own. The code expires in 15 minutes.</Text>
  </Flex>
}
