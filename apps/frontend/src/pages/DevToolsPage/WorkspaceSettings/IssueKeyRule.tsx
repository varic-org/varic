// Workspace settings › Branches & PRs › Require a ticket key. A switch: turning it on opens
// the details and puts the caret in the pattern; a delivery failure links here
// (`?focus=issue-keys`) and outlines it. The server validates the pattern and holds work
// whose names would lack a match — this pane only edits the three values and shows what a
// refused push suggested.

import { useEffect, useRef } from 'react'
import { Box, Button, Checkbox, Code, Field, Flex, Input, Switch, Text } from '@varic/ui'
import type { IssueKeyPlace, IssueKeySuggestion, NamingTemplates } from '../../../services/devtoolsService'
import { ISSUE_KEY_PLACES } from '../SettingsTab/namingState'

export const ISSUE_KEYS_FOCUS = 'issue-keys'

type RuleFields = Pick<NamingTemplates, 'require_issue_key' | 'issue_key_pattern' | 'issue_key_required_in'>

interface Props extends RuleFields {
  suggestion: IssueKeySuggestion | null
  disabled: boolean
  patternError: string | null
  placesError: string | null
  /** Arrived from a delivery failure: outlined, scrolled to. */
  focus: boolean
  onChange: (fields: Partial<RuleFields>) => void
}

const placeLabel = (p: IssueKeyPlace) => ISSUE_KEY_PLACES.find(x => x.id === p)?.label.toLowerCase() ?? p

export function IssueKeyRule({
  require_issue_key: on, issue_key_pattern: pattern, issue_key_required_in: places,
  suggestion, disabled, patternError, placesError, focus, onChange,
}: Props) {
  const ref = useRef<HTMLDivElement | null>(null)
  const patternRef = useRef<HTMLInputElement | null>(null)
  const turnedOn = useRef(false)
  useEffect(() => { if (focus) ref.current?.scrollIntoView?.({ block: 'center' }) }, [focus])
  // Switching it on is asking to type the pattern: the caret goes there once it shows.
  useEffect(() => {
    if (on && turnedOn.current) patternRef.current?.focus()
    turnedOn.current = false
  }, [on])
  const toggle = (p: IssueKeyPlace, checked: boolean) =>
    onChange({ issue_key_required_in: ISSUE_KEY_PLACES.map(x => x.id).filter(x => (x === p ? checked : places.includes(x))) })
  const open = on || !!patternError || !!placesError

  return (
    <Box ref={ref} mb="22px" p="12px 14px" borderRadius="lg" border="1px solid"
      borderColor={focus ? 'accent.solid' : 'border.default'} bg={focus ? 'accent.subtle' : undefined}>
      <Switch checked={on} disabled={disabled} display="flex" justifyContent="space-between" w="100%"
        onChange={v => { turnedOn.current = v; onChange({ require_issue_key: v }) }}>
        <Text as="span" textStyle="body" fontWeight="medium" color="fg.default">Require a ticket key</Text>
      </Switch>
      <Text textStyle="bodySmall" color="fg.default" mt="4px" lineHeight="1.5">
        Work whose names would lack a matching key waits before it runs — no AI time is spent —
        and says why on its workstream.
      </Text>
      {!on && suggestion && (
        <Flex mt="12px" p="8px 10px" borderRadius="6px" bg="warning.subtle" align="center" gap="10px" wrap="wrap">
          <Text textStyle="bodySmall" color="fg.default" flex="1" minW="220px">
            A push was refused for a missing ticket key in the {suggestion.required_in.map(placeLabel).join(' and ')}.
            Suggested: <Code textStyle="codeSmall">{suggestion.pattern}</Code>
          </Text>
          <Button size="sm" variant="outline" disabled={disabled}
            onClick={() => onChange({ require_issue_key: true, issue_key_pattern: suggestion.pattern, issue_key_required_in: suggestion.required_in })}>
            Use suggestion
          </Button>
        </Flex>
      )}
      {open && (
        <Box id="issue-key-rule" mt="12px">
          <Field label="Key pattern" helperText="A regular expression. e.g. PROJ-123 → pattern [A-Z]+-\d+"
            errorText={patternError ?? undefined} invalid={!!patternError}>
            <Input ref={patternRef} fontFamily="mono" spellCheck={false} autoComplete="off" placeholder="[A-Z]+-\d+"
              value={pattern} disabled={disabled} onChange={e => onChange({ issue_key_pattern: e.target.value })} />
          </Field>
          <Box role="group" aria-label="Required in" mt="12px">
            <Text textStyle="label" color="fg.default" mb="6px">Required in</Text>
            <Flex gap="16px" wrap="wrap">
              {ISSUE_KEY_PLACES.map(p => (
                <Checkbox key={p.id} checked={places.includes(p.id)} disabled={disabled}
                  onChange={(c: boolean) => toggle(p.id, c)} label={p.label} />
              ))}
            </Flex>
            {placesError && <Text role="alert" textStyle="caption" color="danger.solid" mt="6px">{placesError}</Text>}
          </Box>
        </Box>
      )}
    </Box>
  )
}
