import { useState } from 'react'
import { Box, Button, Checkbox, Field, Flex, Heading, Input, Radio, Stack, Text } from '@varic/ui'
import { TriangleAlert } from '@varic/ui/icons'
import { SettingsCard } from './TeamsPane'
import { extractError } from '../../../utils/apiError'
import type { WorkspaceRoster } from './TeamsPane'
import { InfoRow } from './InfoRow'
import { devtoolsService } from '../../../services'
import type { OutsideAccess, Workspace } from '../../../services/devtoolsService'
import { emailGapLines } from '../../../utils/outsidePeople'
import { WORKSPACES_CHANGED } from '../../../utils/activeWorkspace'

const OUTSIDE_OPTIONS: { value: OutsideAccess; title: string; help: string }[] = [
  { value: 'anyone', title: 'Anyone who can reach the agent', help: 'People without a Varic account still get answers.' },
  { value: 'members', title: 'Only Varic members', help: 'Others are told to ask an admin for an invite.' },
]

export type WorkspacePart = 'identity' | 'privacy'

/** Workspace (name, slug) and Privacy (discovery, outside Varic) — one form, two rail
 *  items. Each part saves only its own fields. */
function WorkspacePane({ workspace, roster, onSaved, part }: {
  workspace: Workspace
  roster: WorkspaceRoster
  onSaved: () => Promise<unknown>
  part: WorkspacePart
}) {
  const [name, setName] = useState(workspace.name)
  const [discoverable, setDiscoverable] = useState(workspace.discoverable)
  const [outsideAccess, setOutsideAccess] = useState<OutsideAccess>(workspace.outside_access)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)

  const trimmed = name.trim()
  const dirty = part === 'identity'
    ? trimmed !== workspace.name
    : discoverable !== workspace.discoverable || outsideAccess !== workspace.outside_access
  const canSave = roster.is_admin && dirty && !!trimmed && !saving
  const changes = part === 'identity' ? { name: trimmed } : { discoverable, outside_access: outsideAccess }

  const save = () => {
    setSaving(true)
    setError(null)
    setSaved(false)
    devtoolsService.patchWorkspace(workspace.id, changes)
      // Refetch rather than trust the PATCH response: the workspace name is also the
      // rail's group heading and the switcher's label, so a rename that only updated this
      // pane would leave them naming the old workspace.
      .then(() => { setSaved(true); window.dispatchEvent(new Event(WORKSPACES_CHANGED)); return onSaved() })
      .catch(err => setError(extractError(err)))
      .finally(() => setSaving(false))
  }

  return (
    <Box>
      <Heading level={2} mb="4px">{part === 'identity' ? 'Workspace' : 'Privacy'}</Heading>
      <Text textStyle="bodySmall" color="fg.muted" mb="20px">
        {part === 'identity'
          ? `How ${workspace.name} identifies itself.`
          : `Who can find ${workspace.name}, and who agents answer outside Varic.`}
      </Text>

      {error && (
        <Text role="alert" textStyle="bodySmall" color="danger.solid" mb="16px">
          {error}
        </Text>
      )}

      {part === 'identity' && <SettingsCard title="Identity">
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
      </SettingsCard>}

      {part === 'privacy' && <>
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

      <SettingsCard title="Outside Varic">
        <Text textStyle="caption" color="fg.muted" mb="12px">
          Who agents answer when someone asks from Slack or Teams.
        </Text>
        <Stack gap="12px">
          {OUTSIDE_OPTIONS.map(o => (
            <Radio
              key={o.value}
              name="outside-access"
              value={o.value}
              checked={outsideAccess === o.value}
              disabled={!roster.is_admin || saving}
              onChange={() => setOutsideAccess(o.value)}
              aria-describedby={`outside-access-${o.value}-help`}
              label={
                <Box>
                  <Text textStyle="bodySmall">{o.title}</Text>
                  <Text id={`outside-access-${o.value}-help`} textStyle="caption" color="fg.muted">
                    {o.help}
                  </Text>
                </Box>
              }
            />
          ))}
        </Stack>
        <Box role="status">
          {emailGapLines(outsideAccess, roster.outside_email_gaps).map(line => (
            <Flex key={line} gap="6px" mt="12px" color="warning.solid">
              <Box as="span" display="flex" mt="3px" flexShrink="0" aria-hidden="true">
                <TriangleAlert size={14} />
              </Box>
              <Text textStyle="bodySmall" color="warning.solid">{line}</Text>
            </Flex>
          ))}
        </Box>
      </SettingsCard>
      </>}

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
