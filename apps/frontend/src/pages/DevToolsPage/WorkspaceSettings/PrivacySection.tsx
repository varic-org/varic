// Workspace settings › Privacy, on a team workspace: who can find it, and who its agents answer
// outside Varic. Members read it; owners and admins change it.
import { useEffect, useState } from 'react'
import { Box, Button, Checkbox, Flex, Radio, Stack, Text } from '@varic/ui'
import { TriangleAlert } from '@varic/ui/icons'
import { devtoolsService } from '../../../services'
import type { OutsideAccess, Workspace } from '../../../services/devtoolsService'
import { WORKSPACES_CHANGED } from '../../../utils/activeWorkspace'
import { extractError } from '../../../utils/apiError'
import { emailGapLines } from '../../../utils/outsidePeople'
import { SettingsCard } from '../TeamTab/TeamsPane'

const OUTSIDE_OPTIONS: { value: OutsideAccess; title: string; help: string }[] = [
  { value: 'anyone', title: 'Anyone who can reach the agent', help: 'People without a Varic account still get answers.' },
  { value: 'members', title: 'Only Varic members', help: 'Others are told to ask an admin for an invite.' },
]

export function PrivacySection({ workspace, readOnly }: { workspace: Workspace; readOnly: boolean }) {
  const [stored, setStored] = useState({ discoverable: workspace.discoverable, outside_access: workspace.outside_access })
  const [discoverable, setDiscoverable] = useState(stored.discoverable)
  const [outsideAccess, setOutsideAccess] = useState<OutsideAccess>(stored.outside_access)
  // The chat apps that hide people's emails; null when that could not be read.
  const [gaps, setGaps] = useState<string[] | null>([])
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)
  const dirty = discoverable !== stored.discoverable || outsideAccess !== stored.outside_access

  useEffect(() => {
    if (readOnly) return
    let live = true
    devtoolsService.workspaceRoster(workspace.id)
      .then(r => { if (live) setGaps(r.outside_email_gaps) })
      .catch(() => { if (live) setGaps(null) })
    return () => { live = false }
  }, [workspace.id, readOnly])

  const save = () => {
    const next = { discoverable, outside_access: outsideAccess }
    setSaving(true); setError(''); setSaved(false)
    devtoolsService.patchWorkspace(workspace.id, next)
      .then(() => { setStored(next); setSaved(true); window.dispatchEvent(new Event(WORKSPACES_CHANGED)) })
      .catch(err => setError(extractError(err)))
      .finally(() => setSaving(false))
  }

  const warnings = gaps ? emailGapLines(outsideAccess, gaps)
    : outsideAccess === 'members' ? ["Couldn't check whether Slack and Teams share people's emails. Refresh to try again."] : []

  return (
    <Box>
      <Text textStyle="bodySmall" color="fg.muted" mb="20px">
        Who can find {workspace.name}, and who agents answer outside Varic.
      </Text>
      {error && <Text role="alert" textStyle="bodySmall" color="danger.solid" mb="16px">{error}</Text>}

      <SettingsCard title="Discovery">
        <Checkbox
          checked={discoverable}
          disabled={readOnly || saving}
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
              disabled={readOnly || saving}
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
          {warnings.map(line => (
            <Flex key={line} gap="6px" mt="12px" color="warning.solid">
              <Box as="span" display="flex" mt="3px" flexShrink="0" aria-hidden="true">
                <TriangleAlert size={14} />
              </Box>
              <Text textStyle="bodySmall" color="warning.solid">{line}</Text>
            </Flex>
          ))}
        </Box>
      </SettingsCard>

      {readOnly ? (
        <Text textStyle="caption" color="fg.muted">Only a workspace admin can change these.</Text>
      ) : (
        <Flex align="center" gap="12px">
          <Button loading={saving} disabled={!dirty || saving} onClick={save}>Save changes</Button>
          {saved && !dirty && <Text role="status" textStyle="caption" color="fg.muted">Saved.</Text>}
        </Flex>
      )}
    </Box>
  )
}
