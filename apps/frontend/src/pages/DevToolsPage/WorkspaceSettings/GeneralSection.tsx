// Workspace settings › General, for a workspace on this computer: where it runs, and its name.
import { useState } from 'react'
import type { FormEvent } from 'react'
import { Box, Button, Field, Flex, Input, Text } from '@varic/ui'
import { devtoolsService } from '../../../services'
import type { Workspace } from '../../../services/devtoolsService'
import { Place } from '../../../components/WorkspaceKind'
import { WORKSPACES_CHANGED } from '../../../utils/activeWorkspace'
import { extractError } from '../../../utils/apiError'
import { InfoRow } from '../TeamTab/InfoRow'

export function GeneralSection({ workspace }: { workspace: Workspace }) {
  const [name, setName] = useState(workspace.name)
  const [saved, setSaved] = useState(workspace.name)
  const [saving, setSaving] = useState(false)
  const [done, setDone] = useState(false)
  const [error, setError] = useState('')
  const next = name.trim()
  const dirty = next !== saved

  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (!next || !dirty || saving) return
    setSaving(true); setError(''); setDone(false)
    try {
      await devtoolsService.patchWorkspace(workspace.id, { name: next })
      setName(next); setSaved(next); setDone(true)
      window.dispatchEvent(new Event(WORKSPACES_CHANGED))
    } catch (err) {
      setError(extractError(err))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Box as="form" maxW="640px" onSubmit={save}>
      <InfoRow label="Where it runs" value={<Place kind="local" />} />
      <Box mt="16px">
        <Field label="Name" helperText="Shown in the workspace switcher.">
          <Input value={name} maxLength={120} disabled={saving} onChange={e => setName(e.target.value)} />
        </Field>
      </Box>
      {error && <Text role="alert" textStyle="bodySmall" color="danger.solid" mt="12px">{error}</Text>}
      <Flex align="center" gap="12px" mt="16px">
        <Button type="submit" loading={saving} disabled={!next || !dirty || saving}>Save changes</Button>
        {done && !dirty && <Text role="status" textStyle="caption" color="fg.muted">Saved.</Text>}
      </Flex>
    </Box>
  )
}
