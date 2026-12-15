// USED BY VARIC — the two fixed identity slots (who varic acts as, and what pays for its
// thinking: exactly one each, and the ABSENCE of an add affordance is what says so), then
// every other row varic acts with, in one container. The heading is the group shell's
// (`ConnectionGroups.tsx`); this draws the body.
//
// Split out of the tab shell for the same reason as `ConnectionsList`: the shell was at the
// 500-line wall. The shell still owns the state, the handlers and the arbitration; this draws
// what it is handed — including the ONE choice of which component draws a slot, which lives
// here because this is where a slot becomes a rendered row.
import { Box, Flex, Text } from '@varic/ui'
import type { Connection } from '../../../services/connectionTypes'
import type { CheckDoor, SolidButton, ValidationState } from './credentialState'
import { isEnabled, quietRuns, recordState, slotPolicy } from './credentialState'
import { tracksIssues } from './catalog'
import type { IdentitySlotDef } from './catalog'
import { connectionRow } from './ConnectionsList'
import type { RowHandlers } from './ConnectionsList'
import type { ClaudeSlotView } from '../../../components/ClaudeAccess/claudeAccess'
import { ClaudeSlot } from './ClaudeSlot'
import { GitHubSlot } from './GitHubSlot'
import { IdentityCard } from './IdentityCard'
import { SlackSlot } from '../../../components/SlackConnect/SlackSlot'
import type { SlackScope } from '../../../services/agentsTriggerService'
import type { IdentityCardProps } from './IdentityCard'

/** One slot, already resolved by the shell: its definition, its row (if it has one — the
 *  local Claude subscription has none), the state that was served, and the ONE door a check
 *  would go through. `door` is computed once and read by both the menu item and the handler:
 *  computed apart they drift into a `Check now` that is offered and then returns early. */
export interface IdentitySlotState {
  def: IdentitySlotDef
  row: Connection | null
  state: ValidationState
  /** One muted line under the row, or ''/absent — see `orphanKeyNote`. */
  note?: string
  formOpen: boolean
  door: CheckDoor
}

/** A line in the container: one of the two slots, or an acts row after them. Both carry
 *  what `quietRuns` reads, so a rejected Slack promotes out of the container exactly as a
 *  rejected GitHub does — and a turned-off one never does. */
type Line =
  | { kind: 'slot'; key: string; state: ValidationState; formOpen: boolean; slot: IdentitySlotState }
  | { kind: 'row'; key: string; state: ValidationState; formOpen: false; enabled: boolean; row: Connection }

export interface IdentitySectionProps {
  slots: IdentitySlotState[]
  /** The acts rows, drawn after the slots. Sorted here, by name, like every other group. */
  rows: Connection[]
  list: RowHandlers
  /** The screen's ONE fill, or null when nothing needs attention. */
  solid: SolidButton
  /** A `?section=` deep link named this slot. */
  focused: string | null
  checkingKey: string | null
  busyKey: string | null
  errors: Record<string, string>
  unavailable: boolean
  isLocal: boolean
  /** `oauth/start/` echoes it back so the browser lands where it left, and `link-repo`
   *  needs it to write the row. GitHub's slot only. */
  projectId?: number
  /** Whose Slack the Slack slot manages (`SlackSlot`, its own dialog), and the page's
   *  `?section=`, which opens it. */
  slackScope: SlackScope
  section?: string
  /** The project's connections changed under `GitHubSlot` — the shell should reload them. */
  onChanged: () => void
  /** Said under the slots, not inside one: it is a fact about which IDENTITY is spent, and
   *  the row badges cannot carry it. Empty string when there is nothing to say. */
  caveat: string
  now: number
  /** Present where the project chooses how it pays for Claude: the Claude row then opens
   *  that choice (`onOpenClaude`) instead of a sign-in or a key form. */
  claude?: ClaudeSlotView | null
  onOpenClaude?: () => void
  onSignIn?: (key: string) => void
  onOpenForm: (key: string) => void
  onCloseForm: () => void
  onSave: (def: IdentitySlotDef, values: Record<string, string>) => void
  onCheck: (def: IdentitySlotDef, door: CheckDoor) => void
  onRemove: (def: IdentitySlotDef) => void
}

export function IdentitySection({
  slots, rows, list, solid, focused, checkingKey, busyKey, errors, unavailable, isLocal,
  projectId, slackScope, section, onChanged, caveat, now, claude, onOpenClaude, onSignIn, onOpenForm, onCloseForm,
  onSave, onCheck, onRemove,
}: IdentitySectionProps) {
  // GitHub gets its OWN row on BOTH PLANES, and the same `IdentityCard` as Claude for
  // everything else. The extra row exists because GitHub's state comes from two records —
  // this project's connection and the account-level grant, which can be pending or revoked.
  //
  // `!isLocal` USED TO GATE THIS, and it was a slicing decision (plan §6 slice 5) rather
  // than a technical one: the App install does redirect a browser to a public URL, but the
  // cloud is the one holding that URL either way, and the desktop already opens consent in
  // the system browser and comes back through `varic://`. What was genuinely missing was
  // custody of the token on this side, which the sealed pointer row now provides. With
  // seven local projects to one cloud one, the gate made the feature a demo.
  const card = (s: IdentitySlotState) => {
    const p: IdentityCardProps = {
      def: s.def,
      row: s.row,
      state: s.state,
      checking: checkingKey === s.def.key,
      formOpen: s.formOpen,
      solid: solid && 'slot' in solid && solid.slot === s.def.key ? solid.kind : null,
      focused: focused === s.def.key,
      busy: busyKey === s.def.key,
      unavailable,
      error: errors[s.def.key] ?? '',
      note: s.note,
      onSignIn: isLocal && s.def.key === 'anthropic' && onSignIn
        ? () => onSignIn('anthropic')
        : undefined,
      onOpenForm: () => onOpenForm(s.def.key),
      onCloseForm,
      onSave: (values) => onSave(s.def, values),
      canCheck: s.door !== 'none',
      onCheck: () => onCheck(s.def, s.door),
      policy: slotPolicy(s.def.key, isLocal),
      onRemove: () => onRemove(s.def),
      now,
    }
    if (s.def.key === 'anthropic' && claude && onOpenClaude) {
      return (
        <ClaudeSlot def={s.def} row={s.row} view={claude} checking={p.checking} solid={p.solid === 'connect'}
          focused={p.focused} busy={p.busy} unavailable={unavailable} error={p.error}
          onCheck={p.onCheck} onOpen={onOpenClaude} now={now} />
      )
    }
    // Slack is managed in its own dialog: two kinds, each with its own way to connect.
    if (s.def.key === 'slack') return <SlackSlot scope={slackScope} section={section} solid={p.solid === 'connect'} />
    // The GitHub App connect picks THIS project's repo; the workspace's GitHub is a token row.
    return s.def.key === 'github' && projectId !== undefined
      ? <GitHubSlot {...p} projectId={projectId} isLocal={isLocal} onChanged={onChanged}
          tracksIssues={tracksIssues('github', list.trackers)} />
      : <IdentityCard {...p} />
  }

  const lines: Line[] = [
    ...slots.map((s): Line => ({ kind: 'slot', key: s.def.key, state: s.state, formOpen: s.formOpen, slot: s })),
    ...[...rows].sort((a, b) => a.name.localeCompare(b.name)).map((c): Line => ({
      kind: 'row', key: `row-${c.id}`, state: recordState(c), formOpen: false, enabled: isEnabled(c), row: c,
    })),
  ]
  // A slot draws its own tinted ground when promoted; a connection row does not, so the
  // ground `ConnectionsList` gives a rejected row is given here.
  const draw = (l: Line) => (l.kind === 'slot' ? card(l.slot) : (
    <Box borderRadius="10px" overflow="hidden" bg="danger.subtle">{connectionRow(l.row, list)}</Box>
  ))

  return (
    <>
      <Flex direction="column" gap="12px">
        {/* The quiet ones share ONE bordered container separated by hairlines — a
            healthy identity is a LINE, not a card. A slot that needs attention has
            already promoted itself out of the container onto its own tinted ground, so
            the runs of quiet lines are grouped and everything else renders between
            them, in source order. */}
        {quietRuns(lines).map(run => (run.quiet ? (
          <Box key={run.key} border="1px solid" borderColor="border.default"
            borderRadius="10px" overflow="hidden">
            {run.items.map((l, i) => (
              <Box key={l.key} borderTop={i ? '1px solid' : undefined} borderTopColor="border.subtle">
                {l.kind === 'slot' ? card(l.slot) : connectionRow(l.row, list)}
              </Box>
            ))}
          </Box>
        ) : (
          <Box key={run.key}>{run.items.map(l => <Box key={l.key}>{draw(l)}</Box>)}</Box>
        )))}
      </Flex>
      {caveat && (
        <Text textStyle="caption" color="fg.muted" mt="12px" lineHeight="1.5">
          {caveat}
        </Text>
      )}
    </>
  )
}
