// The GitHub identity slot, once GitHub can be CONNECTED rather than only pasted.
//
// SAME ROW GRAMMAR, NOT A NEW ONE. One mark, one `h4` title with ` · type` appended muted,
// exactly ONE status sentence, right-aligned actions, a kebab for the deliberate acts, tinted
// ground only for a rejection, and every explanation in the expansion lane under the row
// rather than as a second sentence. All of that is `RowLine` and `credentialState`, unchanged
// — this file adds states, never a shape.
//
// It stands beside `IdentityCard` instead of inside it because the two rows now answer to
// different records. Claude's row is a project credential and nothing else; GitHub's is a
// project credential PLUS an account-level grant that can be pending, revoked or unreadable,
// and folding a five-state grant into the slot that draws Claude would have made every
// Claude render pay for it. `index.tsx` picks between them on one condition.
//
// WHAT IS NOT HERE: the state machine and every word it says. Those are `githubConnect.ts`,
// a react-free leaf under `node --test`, because "pending drawn as connected" is a lie no
// screenshot catches.
import { useState } from 'react'
import { useCloudSession } from '../../../auth/CloudSessionContext'
import { Box, Button, Field, Flex, Menu, MenuContent, MenuItem, MenuTrigger, Text } from '@varic/ui'
import { MoreHorizontal } from '@varic/ui/icons'
import { GitHubRepoPicker } from '../../../components/GitHubRepoPicker'
import { githubService } from '../../../services/githubService'
import { useGitHubConnect } from '../../../hooks/useGitHubConnect'
import { axiosMessage, extractError, statusOf } from '../../../utils/apiError'
import { TRACKS_ISSUES } from './catalog'
import { SENTENCE_COLOR, markTone, needsAttention, stampsOf } from './credentialState'
import {
  MANAGE_REPOS, OAUTH_NOT_HERE, OAUTH_UNCONFIGURED, disconnectConfirm, githubActions, githubCopy, githubMenu,
  githubRowState, oauthUnconfigured,
} from './githubConnect'
import type { GitHubMenuItem } from './githubConnect'
import { IdentityForm, RemoveConfirm } from './IdentityCard'
import type { IdentityCardProps } from './IdentityCard'
import { RowLine } from './RowLine'
import { isAppBackendHost } from '../../../utils/runnerStatus'

export interface GitHubSlotProps extends IdentityCardProps {
  /** `oauth/start/` echoes it back so the browser lands where it left, and `link-repo`
   *  needs it to write the row. */
  projectId: number
  /** A LOCAL desktop project. The states, the copy and the round trip are one
   *  implementation; it only picks how a link that got no answer is worded. */
  isLocal: boolean
  /** The project's connections changed under us — reload them. */
  onChanged: () => void
  /** Varic reads and creates GitHub issues through this connection: said once connected. */
  tracksIssues?: boolean
}

const LINK_FAILED = 'Couldn’t link that repository — try again.'

const MENU_LABEL: Record<GitHubMenuItem, string> = {
  check: 'Check now',
  repos: 'Change repositories…',
  // NAMED FOR WHAT IT IS FOR, not for the page it opens. It is the same install door
  // `Choose repositories` opens on an unfinished grant, but a user who is already connected
  // is not looking for that sentence — they are looking for the one that says their other
  // organisation can be added here. The listing spans every installation, so it is: install
  // the App on that org and its repositories join the same flat list.
  install: 'Add another organization…',
  token: 'Use a token instead',
  // TWO ACTS, NAMED FOR THEIR SCOPE. `Remove` touches this project's row; `Disconnect GitHub`
  // destroys the account grant and every project's copy of it. One item called `Disconnect`
  // that did the first while its dialog described the second is the defect this splits.
  remove: 'Remove from this project',
  disconnect: 'Disconnect GitHub…',
}

export function GitHubSlot(props: GitHubSlotProps) {
  const {
    def, row, state, checking, formOpen, solid, focused, busy, unavailable, error,
    onCheck, canCheck, onRemove, now, projectId, isLocal, onChanged, tracksIssues,
  } = props
  // `undefined` while the probe is unresolved, and it must stay undefined here: reading it
  // as "signed out" would flash the paste-only row at every signed-in user on every load.
  const signedIn = useCloudSession()
  const gh = useGitHubConnect({ projectId, onSettled: () => onChanged() })
  const [confirmingRemove, setConfirmingRemove] = useState(false)
  const [confirmingDisconnect, setConfirmingDisconnect] = useState(false)
  const [disconnecting, setDisconnecting] = useState(false)
  const [disconnectError, setDisconnectError] = useState('')
  const [picking, setPicking] = useState(false)
  const [pick, setPick] = useState('')
  const [linking, setLinking] = useState(false)
  const [linkError, setLinkError] = useState('')

  const locked = busy || Boolean(unavailable) || linking || disconnecting
  const { error: vendorError, validatedAt } = stampsOf(row)
  const rowState = githubRowState({
    grant: gh.grant,
    record: state,
    connecting: gh.phase === 'connecting',
    abandoned: gh.phase === 'abandoned',
    checking,
    // ONLY ON LOCAL. A signed-out WEB session never reaches this screen at all — the route
    // gate sends it to /login — so asserting it there would be describing a state that
    // cannot occur, on the plane where the answer is least trustworthy.
    signedOut: isLocal && signedIn === false,
  })
  const copy = githubCopy(rowState, {
    blurb: def.blurb,
    // `GET /github/repos/` now serves the connected account's login, so the row reads
    // `GitHub · @you` instead of the generic sentence it degraded to.
    login: gh.login,
    // STILL EMPTY, and not for want of plumbing: GitHub's `setup_action=request` redirect
    // names no account, so nothing about the organisation is ever stored to serve. The
    // pending sentence stays generic rather than naming a company we guessed.
    org: '',
    error: vendorError,
    validatedAt,
    now,
  })
  const oauthOff = oauthUnconfigured(gh.error)
  const acts = githubActions(rowState, oauthOff)
  const menu = githubMenu(rowState, {
    canCheck,
    granted: gh.grant === 'connected',
    // An account grant we have actually READ and that is not "never connected". `null` (a
    // failed read) is deliberately NOT an account: offering an account-wide delete over a
    // grant we could not see would put a button on screen that may destroy nothing at all.
    account: gh.grant !== null && gh.grant !== 'unset',
    record: state,
  })

  const press = () => {
    if (acts.primary === 'Cancel') gh.cancel()
    // `Check again` re-asks the ACCOUNT grant, which is the thing a pending row is waiting
    // on; the row's own `Check now` asks the vendor about the project's stored secret. Two
    // different questions, and offering only the second is what made pending a dead end.
    else if (acts.primary === 'Check again') gh.reload()
    // The INSTALL page, not the authorize page. Pressing Connect here would authorize an
    // identity that is already authorized and come straight back to this same row.
    else if (acts.primary === 'Choose repositories') gh.install()
    // THE AUTHORIZE PAGE, not the install page this row arrived through. `abandoned` reads
    // as "a tab was closed", but its commonest cause is an App that is ALREADY installed:
    // the install door then has nothing to do, renders github.com's settings page and never
    // redirects back. Retrying that same door is a loop with no exit. Authorize answers with
    // a code whether or not an installation exists.
    else if (acts.primary === 'Try again') gh.authorize()
    else gh.connect()
  }

  const chooseMenu = (item: GitHubMenuItem) => {
    if (item === 'check') onCheck()
    else if (item === 'repos') { setPick(''); setLinkError(''); setPicking(true) }
    // The same round trip and the same poll the row's own `Choose repositories` runs — the
    // install page is where an installation is added, and a new organisation's repositories
    // reach the picker by joining this grant's listing, not by a second connection.
    else if (item === 'install') gh.install()
    else if (item === 'token') props.onOpenForm()
    else if (item === 'remove') setConfirmingRemove(true)
    else { setDisconnectError(''); setConfirmingDisconnect(true) }
  }

  // THE ONE CALL THAT REALLY DISCONNECTS: the account grant and every project's copy of its
  // token, in one server-side act. `onChanged` reloads this project's rows; `gh.reload` re-reads
  // the account grant, which is now `unset` — two records, two reads, no guessing.
  const disconnect = () => {
    setDisconnecting(true); setDisconnectError('')
    // SCOPED TO THE GRANT THIS PROJECT USES. The user may hold several (D2) and an untargeted
    // disconnect would revoke whichever one the server happened to find first.
    githubService.disconnect({ projectId, connectId: gh.connectId })
      .then(() => { setConfirmingDisconnect(false) })
      .catch(e => setDisconnectError(
        extractError(e, 'Couldn’t disconnect GitHub. Nothing was changed — try again.'),
      ))
      .finally(() => { setDisconnecting(false); gh.reload(); onChanged() })
  }

  const link = () => {
    if (!pick) return
    setLinking(true); setLinkError('')
    // The repo only: the token is the workspace's (R617), connected in Integrations.
    const linked = githubService.linkRepo(projectId, pick)
    linked
      .then(() => { setPicking(false); setPick('') })
      // A link that never got an answer (no status) says so in the transport's words.
      .catch(e => setLinkError(
        isLocal && statusOf(e) === undefined ? axiosMessage(e) || LINK_FAILED : extractError(e, LINK_FAILED),
      ))
      .finally(() => { setLinking(false); onChanged() })
  }

  const line = (
    <RowLine
      markId="github"
      // `markTone`: grey only for a refused or expired token; a pending grant keeps its colour.
      tone={markTone(copy.sentenceState)}
      title={def.name}
      type={copy.titleSuffix || undefined}
      sentence={copy.sentence}
      // `RowLine` takes the COLOUR now rather than the state, so the sentence and its colour
      // come from one decision (`rowVerdict`) and cannot drift apart. This row composes its own
      // sentence — the connect flow has states the generic vocabulary has no word for — so it
      // hands over the matching colour directly.
      sentenceColor={SENTENCE_COLOR[copy.sentenceState]}
      focused={focused}
      actions={(
        <>
          {acts.primary && (
            <Button variant={solid === 'connect' ? 'solid' : 'outline'} size="sm"
              disabled={locked} onClick={press}>
              {acts.primary}
            </Button>
          )}
          {/* A PEER, not a fallback — and only here, where one-click has demonstrably not
              worked. Outline beside outline, same size, no "or". */}
          {acts.token && (
            <Button variant="outline" size="sm" disabled={locked} onClick={props.onOpenForm}>
              Use a token instead
            </Button>
          )}
          {menu.length > 0 && (
            <Menu>
              <MenuTrigger asChild>
                <Button variant="ghost" size="sm" px="8px" color="fg.muted" disabled={locked}
                  aria-label={`${def.name} actions`}>
                  <MoreHorizontal size={14} />
                </Button>
              </MenuTrigger>
              <MenuContent>
                {menu.map(item => (
                  <MenuItem key={item} value={item} onClick={() => chooseMenu(item)}>
                    {MENU_LABEL[item]}
                  </MenuItem>
                ))}
              </MenuContent>
            </Menu>
          )}
        </>
      )}
    >
      {/* THE EXPANSION LANE. Everything a row would otherwise say in a second sentence
          lives here, under it, where it can be as long as it needs to be. */}
      {tracksIssues && rowState === 'valid' && (
        <Text textStyle="caption" color="fg.muted" mt="8px">{TRACKS_ISSUES}</Text>
      )}
      {copy.lane && (
        <Text textStyle="caption" color="fg.muted" mt="8px" lineHeight="1.5">{copy.lane}</Text>
      )}
      {gh.error && (
        <Text textStyle="caption" color="danger.solid" mt="8px">
          {!oauthOff ? gh.error : isAppBackendHost() ? OAUTH_NOT_HERE : OAUTH_UNCONFIGURED}
        </Text>
      )}
      {picking && (
        <Box mt="14px">
          <Field label="Repository" helperText="Only repositories you granted Varic access to.">
            <GitHubRepoPicker repos={gh.repos} value={pick} onChange={setPick}
              disabled={linking} aria-label="Repository" />
            {/* THE SAME DOOR THE KEBAB HOLDS, at the bottom of the list instead of above it.
                The kebab item is named for an ORGANISATION and is the control for a row at
                rest; a repository missing from an org that is ALREADY installed is discovered
                HERE, with the picker open, and an answer that needs the picker cancelled to go
                and find it is the dead end one screen over.

                INSIDE the `Field`, not beside it, for the same reason as the wizard's: it
                belongs to the list, and below it sit `Use this repository` and `Cancel` — a
                third button in that band would read as a third thing to commit to. Ghost and
                quiet; the picker is the control. */}
            <Button variant="ghost" size="sm" alignSelf="flex-start" px="0" color="fg.muted"
              disabled={linking} onClick={gh.install}>
              {MANAGE_REPOS}
            </Button>
          </Field>
          {linkError &&<Text textStyle="caption" color="danger.solid" mt="8px">{linkError}</Text>}
          <Flex gap="8px" mt="10px" wrap="wrap">
            <Button variant="outline" size="sm" loading={linking} disabled={linking || !pick}
              onClick={link}>
              Use this repository
            </Button>
            <Button variant="ghost" size="sm" disabled={linking}
              onClick={() => setPicking(false)}>Cancel</Button>
          </Flex>
        </Box>
      )}
      {confirmingRemove && (
        <RemoveConfirm def={def} busy={busy}
          onConfirm={() => { setConfirmingRemove(false); onRemove() }}
          onCancel={() => setConfirmingRemove(false)} />
      )}
      {/* ITS OWN CONFIRM, because `RemoveConfirm`'s sentence is about one project's pasted
          secret and this destroys an account-level grant several projects may be spending.
          The count comes from the server (`linked_projects`) — see `disconnectConfirm`. */}
      {confirmingDisconnect && (
        <Box mt="12px">
          <Text textStyle="caption" color="fg.default" lineHeight="1.5">
            {disconnectConfirm(gh.login, gh.linkedProjects)}
          </Text>
          {disconnectError && (
            <Text textStyle="caption" color="danger.solid" mt="8px">{disconnectError}</Text>
          )}
          <Flex gap="8px" mt="10px" wrap="wrap">
            <Button variant="danger" size="sm" loading={disconnecting} disabled={disconnecting}
              onClick={disconnect}>
              Disconnect GitHub
            </Button>
            <Button variant="ghost" size="sm" disabled={disconnecting}
              onClick={() => setConfirmingDisconnect(false)}>Cancel</Button>
          </Flex>
        </Box>
      )}
      {formOpen && <IdentityForm {...props} />}
      {error && <Text textStyle="caption" color="danger.solid" mt="10px">{error}</Text>}
    </RowLine>
  )

  // Only a REJECTED slot leaves the shared container. A pending grant is not an emergency —
  // somebody else has to press a button on github.com, and tinting the row would spend the
  // screen's one alarm on a wait.
  if (!needsAttention(copy.sentenceState)) return line
  return (
    <Box border="1px solid" borderColor="danger.subtle" borderRadius="10px"
      overflow="hidden" bg="danger.subtle">
      {line}
    </Box>
  )
}
