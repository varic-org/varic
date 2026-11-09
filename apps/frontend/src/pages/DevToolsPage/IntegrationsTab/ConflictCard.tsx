// R293 — a credential conflict is CHOSEN, never guessed.
//
// Two different secrets for the same thing, both surviving a migration that refused to pick
// silently. The card names both records, says which one acts, gives the vendor's verdict on
// each, and offers the two choices. Nothing else: the generated "before this change, X ran
// your workflows" history was cut on 2026-09-07, and the `was_effective` record it read is
// still written server-side.
//
// NO DISMISS, NO CLOSE, NO COLLAPSE. A dismissed conflict is exactly the invisible-loser
// state this whole change exists to delete, so the only ways out are the two choices.
//
// `role="region"`, NOT `role="alert"`. It is present on arrival and stays until resolved;
// an alert is for something that just happened, and a permanent one is a landmark this
// screen has no business adding (the same mistake WarningLive documents at length).
import { useState } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import type { Connection } from '../../../services/connectionTypes'
import type { ConflictParty } from './conflictCopy'
import {
  confirmSentence, keepLabel, nowSentence, useInsteadLabel, verdictSentence,
} from './conflictCopy'
import { recordState, stampsOf } from './credentialState'

function partyOf(row: Connection): ConflictParty {
  const { error } = stampsOf(row)
  return { id: row.id, name: row.name, state: recordState(row), error }
}

export interface ConflictCardProps {
  winner: Connection
  loser: Connection
  /** Who is asked whether a secret works — "GitHub", "Anthropic". Never hardcoded per
   *  vendor inside the copy; the card renders whatever the slot is. */
  vendor: string
  /** What `acts` does not cover on this project — empty when there is nothing to add.
   *  Generated in the leaf, so this component never decides what is true. */
  actsCaveat?: string
  busy: boolean
  error: string
  /** `winnerId` is the row the user chose to KEEP. */
  onResolve: (winnerId: number) => void
}

export function ConflictCard(
  { winner, loser, vendor, actsCaveat, busy, error, onResolve }: ConflictCardProps,
) {
  // Which choice is awaiting its confirm, if any. The losing secret is unrecoverable, so
  // neither button acts on the first press.
  const [confirming, setConfirming] = useState<number | null>(null)

  const parties = [partyOf(winner), partyOf(loser)]
  const kept = confirming === null ? null : parties.find(p => p.id === confirming)!
  const dropped = confirming === null ? null : parties.find(p => p.id !== confirming)!

  return (
    <Box
      role="region"
      aria-label={`Two ${vendor} credentials — choose one`}
      bg="warning.subtle"
      border="1px solid"
      borderColor="warning.solid"
      borderRadius="8px"
      px="16px"
      py="16px"
      mb="24px"
    >
      {/* Every line at fg.default — muted grey on a tinted fill fails AA in the two dark
          palettes (measured; see WarningBox). Hierarchy is weight, not colour. */}
      <Text textStyle="h4" color="fg.default">This project has two {vendor} credentials</Text>
      <Text textStyle="caption" color="fg.default" mt="4px" lineHeight="1.5">
        {nowSentence(winner.name)} Keeping one deletes the other.
      </Text>
      {/* `acts` answers "which ROW acts". Where that is not the whole truth, say so
          HERE rather than letting the badge below imply otherwise. */}
      {actsCaveat && (
        <Text textStyle="caption" color="fg.default" mt="8px" lineHeight="1.5">{actsCaveat}</Text>
      )}

      <Box mt="16px" border="1px solid" borderColor="warning.solid" borderRadius="6px" bg="bg.surface">
        {parties.map((p, i) => (
          <Flex key={p.id} align="baseline" justify="space-between" gap="12px" wrap="wrap"
            px="12px" py="10px" borderTop={i ? '1px solid' : undefined} borderTopColor="border.subtle">
            <Text textStyle="bodySmall" fontWeight={600} color="fg.default">
              {p.name}{p.id === winner.id ? (actsCaveat ? ' — acts, except for reviews' : ' — acts now') : ''}
            </Text>
            <Text textStyle="caption"
              color={p.state === 'invalid' ? 'danger.solid' : p.state === 'valid' ? 'success.solid' : 'fg.muted'}>
              {verdictSentence(vendor, p.state, p.error)}
            </Text>
          </Flex>
        ))}
      </Box>

      {confirming === null ? (
        <Flex gap="8px" mt="16px" wrap="wrap">
          <Button variant="solid" size="sm" disabled={busy} onClick={() => setConfirming(winner.id)}>
            {keepLabel(winner.name)}
          </Button>
          <Button variant="outline" size="sm" disabled={busy} onClick={() => setConfirming(loser.id)}>
            {useInsteadLabel(loser.name)}
          </Button>
        </Flex>
      ) : (
        <Box mt="16px">
          <Text textStyle="caption" color="fg.default" lineHeight="1.5">
            {confirmSentence(dropped!.name, kept!.name)}
          </Text>
          <Flex gap="8px" mt="10px" wrap="wrap">
            <Button variant="danger" size="sm" loading={busy} disabled={busy}
              onClick={() => onResolve(confirming)}>
              Delete {dropped!.name}
            </Button>
            <Button variant="ghost" size="sm" disabled={busy} onClick={() => setConfirming(null)}>
              Cancel
            </Button>
          </Flex>
        </Box>
      )}

      {error && <Text textStyle="caption" color="danger.solid" mt="10px">{error}</Text>}
    </Box>
  )
}
