// Workspace settings › Branches & PRs › Ticket tracker: which connected tracker Varic reads
// and creates tickets in, and where new ones go there. Only trackers connected in Integrations
// are offered (the server serves them); with none, it says where to connect one. Left on
// Automatic, the one Varic detected shows, tagged — saving untouched keeps it Automatic.

import { Badge, Box, Checkbox, Field, Flex, Input, Select, Text, Tooltip } from '@varic/ui'
import type { NamingTemplates } from '../../../services/devtoolsService'

type TrackerFields = Pick<NamingTemplates, 'issue_tracker' | 'issue_tracker_scope' | 'agents_create_issues'>

interface Props extends TrackerFields {
  trackers: NonNullable<NamingTemplates['trackers']>
  effective?: NamingTemplates['effective']
  disabled: boolean
  trackerError: string | null
  scopeError: string | null
  onChange: (fields: Partial<TrackerFields>) => void
}

export function IssueTracker({ issue_tracker: id, issue_tracker_scope: scope, agents_create_issues: agents, trackers, effective, disabled, trackerError, scopeError, onChange }: Props) {
  const detected = effective?.detected ? effective.tracker ?? '' : ''
  const shown = id || detected
  const shownScope = id ? scope : effective?.scope ?? ''
  const chosen = trackers.find(t => t.id === shown)
  // The tag goes as soon as the pair differs from the detected one, before any save.
  const tagged = !!detected && detected === shown && shownScope === effective!.scope
  if (trackers.length === 0 && !id) {
    return (
      <Box mt="16px" p="14px 16px" border="1px solid" borderColor="border.default" borderRadius="lg">
        <Text textStyle="label" mb="4px">Ticket tracker</Text>
        <Text textStyle="bodySmall" color="fg.default">
          Connect Jira, Linear or GitHub in Integrations to read and create tickets from a workstream.
        </Text>
      </Box>
    )
  }
  return (
    <Box mt="16px" p="14px 16px" border="1px solid" borderColor="border.default" borderRadius="lg">
      <Flex gap="12px" wrap="wrap" align="flex-start">
        <Field flex="1" minW="180px" errorText={trackerError ?? undefined} invalid={!!trackerError}
          label={tagged
            ? (
              <Flex align="center" gap="6px">
                Ticket tracker
                <Tooltip label="Picked from your connections">
                  <Badge tone="neutral" variant="subtle" size="sm" shape="pill">Detected</Badge>
                </Tooltip>
              </Flex>
            ) : 'Ticket tracker'}
          helperText="Varic reads the ticket a workstream names and can create one. It never changes a ticket’s status.">
          <Select value={shown} disabled={disabled}
            onChange={e => onChange({ issue_tracker: e.target.value, issue_tracker_scope: '' })}>
            <option value="">Automatic</option>
            {trackers.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}
          </Select>
        </Field>
        {chosen && (
          <Field label={chosen.scope_label} flex="1" minW="180px" helperText={chosen.scope_help}
            errorText={scopeError ?? undefined} invalid={!!scopeError}>
            <Input spellCheck={false} autoComplete="off" value={shownScope} disabled={disabled}
              placeholder={chosen.ops.includes('scopes') ? 'Found automatically' : undefined}
              onChange={e => {
                // Back to the detected, still-unresolved pair: Automatic again, not an admin pick.
                const back = !!detected && shown === detected && !effective!.scope && !e.target.value
                onChange({ issue_tracker: back ? '' : shown, issue_tracker_scope: e.target.value })
              }} />
          </Field>
        )}
      </Flex>
      {chosen && (
        <Box mt="10px">
          <Checkbox checked={agents} disabled={disabled} label="Agents may create tickets"
            onChange={(c: boolean) => onChange({ agents_create_issues: c })} />
          <Text textStyle="caption" color="fg.default" mt="4px">
            Workflows and agents create tickets, and comment on the ones they made, without asking first. Never a status change.
          </Text>
        </Box>
      )}
    </Box>
  )
}
