// The two rows that wrap the repository picker: the header that can re-read the list, and the
// notes under it that say what the last read did.
//
// SUB-COMPONENTS AND NOT MORE BRANCHES IN `fields.tsx`, because there are two pickers — the
// create wizard's and the edit panel's — and the whole point of this control is that the two
// surfaces answer "how old is this list" the same way. Inlined twice they would drift on the
// first change, which is exactly how the escape hatch below them came to need a test to keep
// its two copies equal.
//
// THE PICKER ITSELF STAYS IN `fields.tsx`, deliberately. `github_manage_repos.test.mjs` reads
// that file's picker branches to prove the escape hatch sits UNDER the list on all three
// surfaces; moving the picker in here would move the claim out of the file the test can see.
import { Button, Flex, Text } from '@varic/ui'
import { ExternalLink, RefreshCw } from '@varic/ui/icons'
import {
  CHECKING_LABEL, CHECK_LABEL, MISSING_REPO, checkedStamp, newRepoNotice, staleNotice,
} from './recheck'

export interface RepoCheckRowProps {
  /** The field's own label. The wizard says "Repository" under a row that already names the
   *  vendor; the edit panel, which has no GitHub row at all, says "GitHub repository". */
  label: string
  checkedAt: number
  checking: boolean
  disabled?: boolean
  onCheck: () => void
}

/**
 * The field header: label on the left, how old the list is and the way to re-read it on the
 * right.
 *
 * IT REPLACES `<Field label=…>` RATHER THAN DECORATING IT. `Field` renders its label as a real
 * `<label htmlFor>`, and a button inside a label is a button that also drives the control it
 * labels — press "Check again" and the picker takes focus. The picker carries its own
 * `aria-label`, so the accessible name survives the swap.
 */
export function RepoCheckRow({ label, checkedAt, checking, disabled, onCheck }: RepoCheckRowProps) {
  const stamp = checkedStamp(checkedAt)
  return (
    <Flex align="center" justify="space-between" gap="10px" wrap="wrap">
      <Text textStyle="bodySmall" fontWeight="600" color="fg.default">{label}</Text>
      <Flex align="center" gap="8px">
        {/* The stamp, and it is `aria-live` because it is the receipt for the press: a screen
            reader that hears "Checking…" and then nothing has been told the button did
            something and never told what. */}
        {stamp && (
          <Text textStyle="caption" color="fg.muted" role="status" aria-live="polite">{stamp}</Text>
        )}
        <Button
          variant="outline"
          size="sm"
          // DISABLED WHILE IN FLIGHT, and not as polish. Every one of these is a live fan-out
          // to github.com — `/user/installations` plus a page walk of each, up to 81 calls with
          // no cache anywhere — so a double press is a third party's rate limit spent twice on
          // the same answer. The hook refuses a second one too; this is the half the user sees.
          disabled={disabled || checking}
          onClick={onCheck}
          leftIcon={<RefreshCw size={13} opacity={checking ? 0.4 : 1} />}
        >
          {checking ? CHECKING_LABEL : CHECK_LABEL}
        </Button>
      </Flex>
    </Flex>
  )
}

export interface RepoCheckNotesProps {
  checkedAt: number
  /** The last re-check did not land. The list above is the one from `checkedAt` and it still
   *  works — this only dates it. */
  checkFailed: boolean
  /** What the last successful re-check found that the previous list did not hold. */
  newRepos: number
}

/**
 * What the last read DID, under the list — at most one line, and usually none.
 *
 * NO BANNER WHEN NOTHING CHANGED. The refreshed stamp above is the receipt; a "no new
 * repositories" line on every press turns the ordinary outcome into something to dismiss.
 */
export function RepoCheckNotes({ checkedAt, checkFailed, newRepos }: RepoCheckNotesProps) {
  if (checkFailed) {
    return (
      <Text textStyle="caption" color="danger.solid" role="alert">
        {staleNotice(checkedAt)}
      </Text>
    )
  }
  const found = newRepoNotice(newRepos)
  if (!found) return null
  return (
    <Text textStyle="caption" color="success.solid" role="status" aria-live="polite">
      {found}
    </Text>
  )
}

export interface RepoHatchProps {
  /** `MANAGE_REPOS`, passed in rather than imported, so the two leaves that hold the string
   *  stay the two leaves that hold it — see `githubStatus.ts`. '' draws nothing. */
  label: string
  /**
   * THE LIST IS EMPTY, so this is no longer an escape hatch — it is the only thing to do on
   * the screen. A ghost link under a list nobody can use is a road sign with no road; promoted
   * it becomes the control, which is the one case where it outranks the picker.
   */
  promoted?: boolean
  disabled?: boolean
  onClick: () => void
}

/**
 * The way out of the list, reshaped into the question it answers.
 *
 * THE WORDS ARE NOT OURS TO CHANGE. `MANAGE_REPOS` names the job rather than the mechanism and
 * is pinned byte-for-byte across its two copies; all that moves here is the frame around it.
 * "Missing a repository?" is the lead-in that turns a link into an answer — the reader who has
 * just failed to find their repo is asking exactly that, and reading their own question back is
 * what makes the link beside it obviously theirs.
 */
export function RepoHatch({ label, promoted, disabled, onClick }: RepoHatchProps) {
  if (!label) return null
  if (promoted) {
    return (
      <Button variant="outline" size="sm" alignSelf="flex-start" disabled={disabled}
        onClick={onClick} rightIcon={<ExternalLink size={13} />}>
        {label}
      </Button>
    )
  }
  return (
    <Flex align="center" gap="6px" wrap="wrap">
      <Text textStyle="caption" color="fg.muted">{MISSING_REPO}</Text>
      {/* GHOST AND QUIET, because the picker is the control. This is the road out for the
          minority who need it, not a second thing to choose between — and it leaves this app,
          which the icon is there to say before the click rather than after it. */}
      <Button variant="plain" size="sm" color="fg.muted" disabled={disabled}
        onClick={onClick} rightIcon={<ExternalLink size={12} />}>
        {label}
      </Button>
    </Flex>
  )
}
