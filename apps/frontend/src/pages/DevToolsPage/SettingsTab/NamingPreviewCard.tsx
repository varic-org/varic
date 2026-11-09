// Settings › Naming — the preview card. The focal point of the pane and the only
// bordered, mono, fg.default element on it, because a user who reads nothing here and
// only watches this change still learns the syntax, the variables and the id rule.
//
// Every string it renders comes from the dry-run: the names, the sample it used, and
// where the mint appended the id. Nothing about the template language is known here.

import type { ReactNode } from 'react'
import { Box, Code, Flex, Grid, Skeleton, Span, Text } from '@varic/ui'
import type { NamingPreview } from '../../../services/devtoolsService'
import { splitAppendedId } from './namingState'

interface NamingPreviewCardProps {
  /** null until the first response lands. */
  preview: NamingPreview | null
  /** The dry-run could not be reached. Degraded, never blocking — the save still works. */
  down: boolean
  /** A request is in flight. With a previous rendering we dim it rather than swapping in
   *  a skeleton: a placeholder that flashes on every keystroke is worse than 300ms of
   *  slightly stale text. */
  pending: boolean
  /** Both templates are empty, so this IS varic's own naming. */
  inherited: boolean
  /** The BRANCH template alone is empty. Separate from `inherited` because the
   *  falls-back note is only ever about a template the user wrote. */
  branchInherited: boolean
}

function Caption({ children, mt = '12px' }: { children: ReactNode; mt?: string }) {
  return (
    <Text textStyle="caption" color="fg.muted" mt={mt} lineHeight="1.5">
      {children}
    </Text>
  )
}

function BranchValue({ preview }: { preview: NamingPreview }) {
  const { head, appended } = splitAppendedId(preview.branch)
  return (
    <Code textStyle="code" color="fg.default" wordBreak="break-all">
      {head}
      {appended && (
        <Span color="accent.solid" borderBottom="1px solid" borderColor="accent.solid">
          {appended}
        </Span>
      )}
      {/* Colour and an underline are nothing to a non-visual user, and the note that
          explains them sits outside the live region. This is inside it. */}
      {appended && <Span srOnly>{' — this run id was added automatically'}</Span>}
    </Code>
  )
}

function Unpreviewable() {
  return (
    <Text textStyle="bodySmall" color="fg.muted">
      Can{'’'}t preview — see the message above.
    </Text>
  )
}

export function NamingPreviewCard(
  { preview, down, pending, inherited, branchInherited }: NamingPreviewCardProps,
) {
  const branch = preview?.branch
  const split = branch ? splitAppendedId(branch) : null

  return (
    <Box
      mt="24px"
      p="14px 16px"
      bg="bg.subtle"
      border="1px solid"
      borderColor="border.default"
      borderRadius="lg"
    >
      <Text textStyle="label" color="fg.muted" mb="10px">
        Preview
      </Text>

      {down ? (
        <Text textStyle="bodySmall" color="fg.muted">
          Preview unavailable right now. Your template still saves.
        </Text>
      ) : (
        <>
          {/* Live region scoped to the values: on the whole card it would re-announce
              the header and every caption on each keystroke. The 300ms debounce plus
              the round trip is the throttle. */}
          <Grid
            templateColumns="72px 1fr"
            columnGap="12px"
            rowGap="8px"
            role="status"
            aria-live="polite"
            aria-atomic="true"
            opacity={pending && preview ? '0.55' : '1'}
            transition="opacity 0.12s"
          >
            <Text textStyle="caption" color="fg.muted">Branch</Text>
            <Box minW="0">
              {!preview
                ? <Skeleton height="16px" width="60%" />
                : preview.branch.valid
                ? <BranchValue preview={preview} />
                : <Unpreviewable />}
            </Box>
            <Text textStyle="caption" color="fg.muted">PR title</Text>
            <Box minW="0">
              {!preview
                ? <Skeleton height="16px" width="60%" />
                : preview.pr_title.valid
                ? <Code textStyle="code" color="fg.default" wordBreak="break-all">
                    {preview.pr_title.rendered}
                  </Code>
                : <Unpreviewable />}
            </Box>
          </Grid>

          {/* The one place varic overrules the user, shown as work rather than as a
              locked door: what was added, the consequence it prevents, and how to take
              it back. Both this and the underline vanish the instant the user's own
              {id} appears. */}
          {branch?.valid && split?.appended && (
            <Caption>
              varic added {split.appended} — every branch it makes ends with a unique run id,
              or two streams could overwrite each other{'’'}s work. Put {'{id}'} anywhere in
              your template to place it yourself.
            </Caption>
          )}

          {/* Only ever about the USER's template. varic's own default ALSO renders to
              nothing for a nameless session (it names {slug}), so the server says
              falls_back_to_default there too — and "varic will use its own name instead"
              printed under varic's own name is a sentence that reads as a bug.
              The flag is about a session with no name and no ticket, never the sample
              above (which has both), so the sentence names that case. */}
          {branch?.valid && branch.falls_back_to_default && !branchInherited && (
            <Caption>
              When a workstream{'’'}s name and ticket give this template nothing to use, it
              renders to nothing but the run id, so varic uses its own name for that workstream
              instead.
            </Caption>
          )}

          {/* The case that actually surprises people — a stream is created before its
              tickets. Shown only when it renders differently; an identical second line
              teaches nothing. */}
          {branch?.valid && branch.rendered_no_ticket && (
            <Flex align="baseline" gap="8px" mt="12px" wrap="wrap">
              <Text textStyle="caption" color="fg.muted">A workstream with no ticket yet:</Text>
              <Code textStyle="codeSmall" color="fg.muted" wordBreak="break-all">
                {branch.rendered_no_ticket}
              </Code>
            </Flex>
          )}

          {preview && (
            <Caption>
              {inherited && <>Using varic{'’'}s default. </>}
              Rendered by the same code that names the real branch — a stream called
              {' '}{'“'}{preview.sample.title}{'”'} on ticket {preview.sample.ticket}.
            </Caption>
          )}
        </>
      )}
    </Box>
  )
}
