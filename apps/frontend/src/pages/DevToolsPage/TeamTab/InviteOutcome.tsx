import { Box, Flex, Text } from '@varic/ui'
import type { InviteBatch } from '../../../services/devtoolsService'
import { CopyInviteLink } from './CopyInviteLink'

// Why an address was not sent, in the order the groups are shown.
const SKIP_LABELS: [string, string][] = [
  ['invalid_email', 'Not a valid email address'],
  ['daily_limit', 'Daily invite limit reached — try again tomorrow'],
  // One invite mail an hour per address, from anyone — so this says nothing about who.
  ['recently_invited', 'Invited recently — try again in an hour'],
  ['already_invited', 'Already invited — their earlier link still works'],
  ['already_member', 'Already in this workspace'],
]
const KNOWN = new Set<string>(SKIP_LABELS.map(([reason]) => reason))
// Nothing went wrong for these: the person is in, or already has a working link.
const HARMLESS = new Set(['already_member', 'already_invited'])

interface InviteOutcomeProps {
  batch: InviteBatch
  // False on a server with no mail provider: the copied link is then the only delivery.
  emailEnabled: boolean
}

/** What one Add-people batch did: who was invited, and why each other address was not. */
export function InviteOutcome({ batch, emailEnabled }: InviteOutcomeProps) {
  const n = batch.invited.length
  const k = batch.skipped.length
  const groups = [...SKIP_LABELS, ['', 'Not sent'] as [string, string]]
    .map(([reason, label]) => ({
      label,
      emails: batch.skipped
        .filter(s => (reason ? s.reason === reason : !KNOWN.has(s.reason)))
        .map(s => s.email),
    }))
    .filter(g => g.emails.length > 0)
  const tone = n > 0 ? 'success' : batch.skipped.every(s => HARMLESS.has(s.reason)) ? 'neutral' : 'warning'

  return (
    <Box
      role="status"
      aria-live="polite"
      data-tone={tone}
      px="12px"
      py="10px"
      borderRadius="6px"
      bg={tone === 'neutral' ? 'bg.subtle' : `${tone}.subtle`}
      border="1px solid"
      borderColor={tone === 'neutral' ? 'border.default' : `${tone}.solid`}
    >
      <Text textStyle="bodySmall" fontWeight="600" color="fg.default">
        {n > 0 ? `Invited ${n} ${n === 1 ? 'person' : 'people'}.` : 'Nobody was invited.'}
        {n > 0 && k > 0 && ` ${k} not sent.`}
      </Text>
      {n > 0 && (
        // The create call returns before the mail provider does, so even with email on
        // this says the mail was sent, never that it arrived.
        <>
          <Text textStyle="caption" color="fg.muted" mt="4px">
            {emailEnabled
              ? 'We’ve emailed each of them a join link. You can also copy it below — it only works for that address and expires in 7 days.'
              : 'This server doesn’t send email. Copy each link and send it yourself — it only works for that address and expires in 7 days.'}
          </Text>
          <Box mt="8px" maxH="240px" overflowY="auto">
            {batch.invited.map(invite => (
              <CopyInviteLink key={invite.id} url={invite.invite_url} email={invite.email}>
                {(copyButton, copyFallback) => (
                  <Box py="6px" borderBottom="1px solid" borderColor="border.subtle" _last={{ borderBottom: 'none' }}>
                    <Flex justify="space-between" align="center" gap="12px">
                      <Text
                        textStyle="caption"
                        color="fg.default"
                        minW="0"
                        overflow="hidden"
                        textOverflow="ellipsis"
                        whiteSpace="nowrap"
                      >
                        {invite.email}
                      </Text>
                      {copyButton}
                    </Flex>
                    {copyFallback}
                  </Box>
                )}
              </CopyInviteLink>
            ))}
          </Box>
        </>
      )}
      {k > 0 && (
        <Box
          mt={n > 0 ? '10px' : '6px'}
          pt={n > 0 ? '10px' : undefined}
          borderTop={n > 0 ? '1px solid' : undefined}
          borderColor="border.subtle"
        >
          {groups.map(g => (
            <Box key={g.label} mb="8px" _last={{ mb: 0 }}>
              <Text textStyle="caption" fontWeight="600" color="fg.default">
                {g.label} ({g.emails.length})
              </Text>
              <Text textStyle="caption" color="fg.muted" wordBreak="break-all">
                {g.emails.join(', ')}
              </Text>
            </Box>
          ))}
        </Box>
      )}
    </Box>
  )
}
