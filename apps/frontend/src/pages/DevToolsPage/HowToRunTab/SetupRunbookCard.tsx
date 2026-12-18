import { useState } from 'react'
import { Box, Button, Code, Flex, Text } from '@varic/ui'
import { Lock } from '@varic/ui/icons'
import { Spinner } from '../../../design-system/components/Spinner'
import { AnswerMarkdown } from '../ChatTab/AnswerMarkdown'
import { dashes } from '../ChatTab/questionChoices'
import { TEST_LOGIN_NOTE, TEST_LOGIN_USER, hasTestLogin } from './setupAutonomyCopy'

// The runbook is the artifact setup v2 produces (D6): prose a teammate can follow by hand,
// which a person edits freely afterwards. It replaces the JSON recipe card on an agent run —
// not as a prettier rendering of the same thing, but because what gets recorded changed.
//
// Two states it must never blur:
//   VERIFIED — varic evaluated the end check and it passed, on values it FOUND.
//   PARTIAL  — it came up, but only because the agent made a value up. Recording is still
//              offered (the runbook is useful either way) and the card says, in words, what
//              was not tested. A process answering is not an app working, and this surface
//              has shipped that lie twice already.
//
// Collapsed by default past a few lines: a 4,000-character document below a live transcript
// pushes everything else off the screen.

const PREVIEW_LINES = 14

export function SetupRunbookCard({
  runbook,
  appUrl,
  partial,
  whyPartial,
  invented,
  weakCheck,
  blockedBy,
  savedPath,
  savedLabel,
  healthy,
  onRecord,
  recording,
  recordedPath,
  commitPaths,
  staleCommit,
  fromClone,
  error,
  verdict,
}: {
  runbook: string
  appUrl?: string
  partial?: boolean
  whyPartial?: string
  invented?: Array<{ name?: string; why?: string }>
  weakCheck?: string
  blockedBy?: string
  /** Set when this runbook is ALREADY on disk — the card is showing a file, not a result. */
  savedPath?: string
  /** What stands in the header's right slot when there is no file to name and nothing to
   *  save: 'Saved with the project'. The component stays PLANE-BLIND — it is handed a
   *  sentence, not a boolean it would have to interpret. A cloud run has no checkout, so
   *  `savedPath` is '' by construction, and a button naming a file that will never exist is
   *  the exact lie this feature exists to stop. */
  savedLabel?: string
  /** Whether the end check still passes right now. Only meaningful for a saved runbook:
   *  a recorded setup that no longer works should not read as a working one. */
  healthy?: boolean | null
  onRecord?: () => void
  recording?: boolean
  recordedPath?: string
  /** The files a person has to commit for any of this to reach a teammate. Named, not
   *  counted: "a file changed" left people committing the prose and not the plan, which is
   *  the half that makes the button work. */
  commitPaths?: string[]
  /** Proved at a different commit than the one checked out. Worth saying, never worth
   *  re-running the agent over. */
  staleCommit?: boolean
  /** This runbook arrived with the repo rather than being produced here — somebody else
   *  proved it and committed it. */
  fromClone?: boolean
  error?: string
  /** What Varic's own end check concluded, in one line ('Verified. It's running'). */
  verdict?: string
}) {
  const lines = runbook.split('\n')
  const long = lines.length > PREVIEW_LINES
  const [open, setOpen] = useState(!long)
  const shown = open ? runbook : lines.slice(0, PREVIEW_LINES).join('\n')

  return (
    <Box
      border="1px solid"
      borderColor={partial || blockedBy ? 'warning.solid' : 'border.default'}
      borderRadius="10px"
      bg="bg.surface"
      overflow="hidden"
      mt="16px"
    >
      <Flex
        px="16px"
        py="12px"
        borderBottom="1px solid"
        borderColor="border.default"
        align="center"
        justify="space-between"
        gap="12px"
        flexWrap="wrap"
      >
        <Box minW={0}>
          <Text fontSize="11px" fontWeight={700} letterSpacing="0.08em" color="fg.muted">
            {blockedBy
              ? 'HOW TO RUN THIS — NEEDS YOU FIRST'
              : partial
                ? 'HOW TO RUN THIS — PARTLY PROVEN'
                : fromClone
                  ? 'HOW TO RUN THIS — FROM YOUR REPO'
                  : 'HOW TO RUN THIS PROJECT'}
          </Text>
          {verdict && (
            <Text fontSize="13px" fontWeight={650} color="fg.default" mt="2px">{dashes(verdict)}</Text>
          )}
          {appUrl && (
            <Text fontSize="12px" color="fg.default" mt="2px" wordBreak="break-all">
              {appUrl}
            </Text>
          )}
        </Box>
        {onRecord && !recordedPath && !savedPath && !savedLabel && (
          <Button size="sm" onClick={onRecord} disabled={recording} gap="6px">
            {recording && <Spinner size={10} aria-label="Saving" />}
            {recording ? 'Saving…' : 'Save to .varic/SETUP.md'}
          </Button>
        )}
        {savedLabel && !savedPath && (
          <Text fontSize="11px" color="fg.muted" minW={0} wordBreak="break-word">{dashes(savedLabel)}</Text>
        )}
        {savedPath && (
          <Text fontSize="11px" fontFamily="mono" color="fg.muted" wordBreak="break-all">
            {savedPath.split('/').slice(-2).join('/')}
            {healthy === false ? ' · not answering now' : ''}
          </Text>
        )}
      </Flex>

      {/* The recipe describes a different commit than the one in the working tree. It is
          almost always still right, and saying so plainly beats both silence (which lets a
          stale document lie) and a re-run (which would charge the team for an agent every
          time anybody pulled). */}
      {staleCommit && (
        <Box px="16px" py="10px" bg="warning.subtle">
          <Text fontSize="12px" color="fg.default" lineHeight="1.5">
            This was proved at a different commit than the one you have checked out. It is
            probably still right — most changes do not affect how a project boots. If it
            fails, set up again and varic will work out what moved.
          </Text>
        </Box>
      )}

      {/* Blocked is not a failure and not a retry: nothing varic does on its own changes
          it. The sentence says what the person must decide. */}
      {blockedBy && (
        <Box px="16px" py="11px" bg="warning.subtle">
          <Text fontSize="12.5px" color="fg.default" lineHeight="1.55">
            {dashes(blockedBy)}
          </Text>
        </Box>
      )}

      {/* The honest sentence, not a warning icon: it names what was NOT tested and why. */}
      {partial && (
        <Box px="16px" py="11px" bg="warning.subtle">
          <Text fontSize="12.5px" color="fg.default" lineHeight="1.55">
            {dashes(whyPartial ?? '') || 'Some values had to be made up, so this is not proof it works.'}
          </Text>
          {!!invented?.length && (
            <Text fontSize="11.5px" color="fg.default" mt="6px" lineHeight="1.5">
              {invented
                .map(i => `${i.name ?? '?'}${i.why ? ` — ${i.why}` : ''}`)
                .join(' · ')}
            </Text>
          )}
        </Box>
      )}

      {weakCheck && !partial && (
        <Box px="16px" py="10px" bg="warning.subtle">
          <Text fontSize="12px" color="fg.default" lineHeight="1.5">
            {dashes(weakCheck)}
          </Text>
        </Box>
      )}

      {/* The test login setup made, by NAME: its password is a masked secret, never drawn. */}
      {hasTestLogin(runbook) && (
        <Box px="16px" pt="12px">
          <Flex as="span" display="inline-flex" align="center" gap="6px" bg="bg.subtle"
            borderRadius="9999px" px="10px" py="3px" aria-label={`Test login ${TEST_LOGIN_USER}, value hidden`}>
            <Box as="span" display="inline-flex" color="fg.muted" aria-hidden="true"><Lock size={12} /></Box>
            <Text as="span" fontSize="12px" color="fg.default">Test login:</Text>
            <Code textStyle="codeSmall" bg="transparent" p="0" color="fg.default">${TEST_LOGIN_USER}</Code>
          </Flex>
          <Text fontSize="12px" color="fg.muted" mt="4px">{TEST_LOGIN_NOTE}</Text>
        </Box>
      )}

      {/* Chat's own renderer: the runbook is markdown, and `**Port:**` must not paint raw. */}
      <Box px="16px" py="14px" maxH={open ? '520px' : undefined} overflowY={open ? 'auto' : undefined}>
        <AnswerMarkdown>{dashes(shown)}</AnswerMarkdown>
      </Box>

      {long && (
        <Box px="16px" pb="12px">
          {/* A link, in the app's own link-button idiom: `plain` inherited the card's body
              type, so it read as a large pale sentence rather than something to press. */}
          <Button variant="link" size="sm" color="accent.solid" fontWeight="600"
            onClick={() => setOpen(v => !v)}>
            {open ? 'Show less' : 'Open runbook'}
          </Button>
        </Box>
      )}

      {(recordedPath || error) && (
        <Box px="16px" py="10px" borderTop="1px solid" borderColor="border.default">
          <Text fontSize="12px" color={error ? 'danger.solid' : 'fg.muted'}>
            {error
              || (commitPaths?.length
                ? `Saved to ${commitPaths.join(' and ')}. Commit them and your team has this: a teammate's first open replays it in seconds instead of working it all out again. Edit the prose freely — yours wins.`
                : `Saved to ${recordedPath}. It is a file in your repo — commit it so your team gets it, and edit it freely.`)}
          </Text>
        </Box>
      )}
    </Box>
  )
}
