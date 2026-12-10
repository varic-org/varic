import { useState } from 'react'
import { Box, Button, Checkbox, Field, Flex, Heading, Input, Text } from '@varic/ui'
import { SettingsCard } from './TeamsPane'
import { extractError } from '../../../utils/apiError'
import type { WorkspaceRoster } from './TeamsPane'
import { InfoRow } from './InfoRow'
import { devtoolsService } from '../../../services'
import type { Workspace } from '../../../services/devtoolsService'
import { WORKSPACES_CHANGED } from '../../../utils/activeWorkspace'

function WorkspacePane({ workspace, roster, onSaved }: {
  workspace: Workspace
  roster: WorkspaceRoster
  onSaved: () => Promise<unknown>
}) {
  const [name, setName] = useState(workspace.name)
  const [discoverable, setDiscoverable] = useState(workspace.discoverable)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)

  const trimmed = name.trim()
  const dirty = trimmed !== workspace.name || discoverable !== workspace.discoverable
  const canSave = roster.is_admin && dirty && !!trimmed && !saving

  const save = () => {
    setSaving(true)
    setError(null)
    setSaved(false)
    devtoolsService.patchWorkspace(workspace.id, { name: trimmed, discoverable })
      // Refetch rather than trust the PATCH response: the workspace name is also the
      // rail's group heading and the switcher's label, so a rename that only updated this
      // pane would leave them naming the old workspace.
      .then(() => { setSaved(true); window.dispatchEvent(new Event(WORKSPACES_CHANGED)); return onSaved() })
      .catch(err => setError(extractError(err)))
      .finally(() => setSaving(false))
  }

  return (
    <Box>
      <Heading level={2} mb="4px">Workspace</Heading>
      <Text textStyle="bodySmall" color="fg.muted" mb="20px">
        How {workspace.name} identifies itself, and whether strangers can find it.
      </Text>

      {error && (
        <Text role="alert" textStyle="bodySmall" color="danger.solid" mb="16px">
          {error}
        </Text>
      )}

      <SettingsCard title="Identity">
        {roster.is_admin ? (
          <Field label="Name" helperText="Shown in the switcher, on invitations, and in email.">
            <Input
              value={name}
              maxLength={120}
              disabled={saving}
              onChange={e => setName(e.target.value)}
            />
          </Field>
        ) : (
          <InfoRow label="Name" value={workspace.name} />
        )}

        <Box mt={roster.is_admin ? '16px' : '0'}>
          <InfoRow label="URL slug" value={workspace.slug} mono divider={false} />
          {/* Deliberately not editable, and the reason belongs on screen: every
              invitation already sent carries this slug in its URL. */}
          <Text textStyle="caption" color="fg.muted" mt="4px">
            Fixed. Invitations already in people's inboxes carry it, and changing it
            would silently break them.
          </Text>
        </Box>
      </SettingsCard>

      <SettingsCard title="Discovery">
        <Checkbox
          checked={discoverable}
          disabled={!roster.is_admin || saving}
          onChange={setDiscoverable}
          label="Let people with a matching work email find this workspace"
        />
        <Text textStyle="caption" color="fg.muted" mt="8px">
          On, someone signing up with your email domain can search for {workspace.name} and
          ask to join — an admin still approves every request. Off, the only way in is an
          invitation. A public email domain (gmail.com and friends) can't be used for
          discovery at all.
        </Text>
      </SettingsCard>

      {roster.is_admin ? (
        <Flex align="center" gap="12px">
          <Button loading={saving} disabled={!canSave} onClick={save}>
            Save changes
          </Button>
          {saved && !dirty && (
            <Text textStyle="caption" color="fg.muted">Saved.</Text>
          )}
        </Flex>
      ) : (
        <Text textStyle="caption" color="fg.muted">
          Only a workspace admin can change these.
        </Text>
      )}
    </Box>
  )
}

export { WorkspacePane }
