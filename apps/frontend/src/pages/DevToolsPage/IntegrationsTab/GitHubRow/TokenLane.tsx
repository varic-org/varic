// The token lane under the GitHub row: one field, checked against the account on Connect.
import { useState } from 'react'
import { Box, Button, Field, Flex, Link, PasswordInput } from '@varic/ui'

const NEW_TOKEN = 'https://github.com/settings/personal-access-tokens/new'

export interface TokenLaneProps {
  busy: boolean
  error: string
  onSave: (token: string) => void
  onCancel: () => void
}

export function TokenLane({ busy, error, onSave, onCancel }: TokenLaneProps) {
  const [token, setToken] = useState('')
  const save = () => { if (token.trim()) onSave(token.trim()) }
  return (
    <Box mt="12px">
      <Field label="Personal access token" invalid={Boolean(error)} errorText={error || undefined}
        helperText={<>Give it read and write access to <b>Contents</b> and <b>Pull requests</b> on the
          repositories Varic should use.{' '}
          <Link href={NEW_TOKEN} target="_blank" rel="noreferrer" color="accent.solid">Create one on GitHub</Link></>}>
        <PasswordInput value={token} placeholder="ghp_… or github_pat_…" autoComplete="off" disabled={busy}
          onChange={e => setToken(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') save() }} />
      </Field>
      <Flex gap="8px" mt="10px">
        <Button variant="solid" size="sm" loading={busy} loadingText="Checking…" disabled={busy || !token.trim()} onClick={save}>
          Connect
        </Button>
        <Button variant="ghost" size="sm" disabled={busy} onClick={onCancel}>Cancel</Button>
      </Flex>
    </Box>
  )
}
