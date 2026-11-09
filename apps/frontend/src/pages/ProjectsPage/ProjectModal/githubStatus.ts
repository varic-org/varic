// What the wizard's GitHub row says, and WHICH repository control the state calls for.
//
// A REACT-FREE LEAF beside the step, for the reason the Integrations twin is one: the wrong
// answer here renders perfectly. Two of them matter more than the words:
//
//   1. `pending` MUST NOT READ AS CONNECTED. A non-admin who asks for an org install gets no
//      installation and no token, so a wizard that draws that as connected sends the user
//      to Create with a credential that does not exist (plan §8 R-2 — shipping the pending
//      state only in Integrations makes the wizard lie).
//   2. `pending` HIDES the repository field rather than disabling it. An empty picker reads
//      as "you granted no repositories", which is the one sentence this state exists not to
//      say. Disabled and empty is the same lie with the cursor turned off.
//
// It is deliberately NOT the Integrations mapping. That one describes a project that exists
// and can be rejected; this one describes an account, before there is a project to reject
// anything. Sharing them would mean one function answering to two different records.
//
// Run: npm test -w apps/frontend  (test/github_step.test.mjs)
import type { GitHubGrant } from '../../../services/githubTypes'
import type { ConnectPhase, GitHubConnectState } from '../../../hooks/useGitHubConnect'

/** Which control the Repository field is, in this state. */
export type RepoField = 'text' | 'picker' | 'hidden'

export interface GitHubStepStatus {
  /** The one right-aligned status line. Never two. */
  text: string
  /** Semantic colour token for it. */
  color: string
  /** Offer the one-click Connect. False once there is nothing for it to do. */
  canConnect: boolean
  /**
   * WHICH github.com page that button opens, and they are not interchangeable.
   *
   * `connect` opens `url`, and `url` is the OAuth AUTHORIZE page — the door that always
   * answers. It authorizes a USER whether or not an installation exists and always redirects
   * back with a code, so pressing Connect always ends in a connected identity. It grants no
   * repository access, and it does not need to: the server's callback chains straight on to the
   * install page when the token it just minted reaches nothing.
   *
   * `install` opens `install_url`, the App install page. It is the only place repository access
   * is granted, and it is the one that can strand a user — with the App already installed on the
   * account being picked, github.com renders that installation's settings and never redirects
   * back. That is why Connect must never point at it, and why `incomplete` must never point
   * anywhere else.
   *
   * (This sentence was false between 2026-09-09 and 2026-09-21, when `url` was the install page
   * and this block still described authorize. The server moved; the description was the half
   * that was right.)
   */
  connectAction: 'connect' | 'install' | 'authorize'
  /** What that button SAYS. "Connect GitHub" over a grant that is already connected is the
   *  label half of the same mistake the action half makes. */
  connectLabel: string
  /** GitHub has told us this identity WORKS. The vendor mark earns its brand colour on this
   *  and on nothing else — not on "a row exists", which is the bug that once put a rejected
   *  Slack in cheerful Slack purple. It is deliberately not the same question as `repoField
   *  === 'picker'`: an `incomplete` grant pushes fine and still cannot list repositories. */
  live: boolean
  repoField: RepoField
  /**
   * THE ESCAPE HATCH UNDER THE LIST, labelled — '' when there is none.
   *
   * ITS OWN FIELD, NOT A FOURTH `connectAction`, and the distinction is the point. A connected
   * grant has nothing for a Connect button to do (`canConnect: false`), and `GitHubStep` draws
   * the primary button only when it does — so until this existed there was NOTHING on a
   * connected wizard that could reach the install page, and a repository the grant does not
   * cover was unreachable from the screen the person was standing on. The maintainer hit it:
   * connected weeks earlier, a new project, a third repository, and the only roads were another
   * project's Integrations tab or github.com by hand.
   *
   * It stayed invisible because the Connect bug was masking it — while `url` was the install
   * page, pressing Connect over an installed App landed on GitHub's *Configure* screen, which
   * is exactly where repositories are added. A dead end was serving as this screen's only
   * repo-management door until #760 fixed it.
   *
   * It opens `install` DIRECTLY (`GitHubStepStatus` does not route it; the caller does), so
   * `GITHUB_DOORS` keeps the three keys whose exhaustiveness `github_authorize_door.test.mjs`
   * is protecting. Offered exactly when `repoField === 'picker'`: this is the bottom of a LIST,
   * and a state with no list has nothing for it to sit under. `incomplete` is excluded on the
   * same rule and on its own — it already has a working install door as its PRIMARY button.
   */
  manageRepos: string
  /** Extra explanation, rendered under the row AND in place of a hidden repository field —
   *  the field's absence is the thing that most needs explaining. '' for none. */
  lane: string
  /** This server has no GitHub App (the oauth/start 503): no one-click button, and the token
   *  field is drawn open as the row's control rather than behind "Use a token instead". */
  pasteOnly?: boolean
}

/**
 * What that control SAYS, on both surfaces.
 *
 * IT NAMES THE JOB. The person is looking for a repository that is not in the list; they are
 * not thinking "App installation permissions", and a control that opens with those words is one
 * they have to decode before they can believe it is for them. It borrows the picker's own
 * helper sentence — *"Only repositories you granted Varic access to."* — so the field and its
 * escape hatch share one vocabulary rather than teaching two.
 *
 * `githubConnect.ts` holds a second copy for the Integrations surface, the way the two leaves
 * already hold two copies of the `connecting` lane: they answer to different records and must
 * not become one function. `github_manage_repos.test.mjs` is what keeps the copies equal.
 */
export const MANAGE_REPOS = 'Grant access to another repository…'

export interface GitHubStepInput {
  /** `@login` of the connected account, served by `GET /github/repos/` off the stored
   *  `GitHubAccount` row — never guessed from a repo owner, which an org installation would
   *  get wrong. '' degrades the name out of the sentence. */
  login?: string
  /** The organisation awaiting approval, and NOTHING EVER PASSES IT: GitHub's
   *  `setup_action=request` redirect names no account and creates no installation to ask
   *  about, so there is nothing stored to serve. The named branch is where it lands the day
   *  GitHub sends one; until then the generic sentence is the honest one. */
  org?: string
  /** One-click was refused because this server has no GitHub App — `oauthUnconfigured`. */
  oauthOff?: boolean
}

/**
 * Which control EDIT mode's Repository field is. Two answers, never three.
 *
 * Editing is not creating, and `hidden` is the difference. In the wizard the field vanishes
 * under a Connect row that is printing `status.lane` two millimetres above, so its absence is
 * explained where it happens. The edit panel has no GitHub row at all — a field that vanished
 * there would be a project whose repository simply cannot be changed, with nothing on screen
 * saying why, which is the original complaint restored in a new state.
 *
 * So: the picker exactly when the grant can list repositories, and today's free-text
 * `owner/repository` box for every other state — including `pending`, where the wizard hides
 * it. Not being connected must never make a project uneditable.
 */
export function editRepoField(status: GitHubStepStatus): 'picker' | 'text' {
  return status.repoField === 'picker' ? 'picker' : 'text'
}

export function githubStepStatus(
  grant: GitHubGrant | null,
  phase: ConnectPhase,
  input: GitHubStepInput = {},
): GitHubStepStatus {
  const s = statusFor(grant, phase, input)
  // A second press is the same 503, so the button goes and paste is the whole row — the
  // Integrations twin's `githubActions(state, oauthOff)`.
  return input.oauthOff && s.canConnect ? { ...s, canConnect: false, pasteOnly: true } : s
}

function statusFor(
  grant: GitHubGrant | null,
  phase: ConnectPhase,
  input: GitHubStepInput,
): GitHubStepStatus {
  const { login = '', org = '' } = input
  // The ROUND TRIP outranks the grant: while a browser is open, the stored grant is the one
  // from before the user pressed anything.
  if (phase === 'connecting') {
    return {
      text: 'Waiting for GitHub in your browser…',
      color: 'fg.muted',
      canConnect: false,
      connectAction: 'connect',
      connectLabel: '',
      live: false,
      repoField: 'text',
      manageRepos: '',
      // The account clause is the honest half of D2: GitHub's authorize page acts as whoever
      // is signed in to github.com in that browser and there is no `prompt=select_account`, so
      // choosing a different account is something only the user can do, over there.
      lane: 'Finish in your browser, then come back — this page updates on its own. '
        + 'GitHub connects whichever account you’re signed in to there.',
    }
  }
  if (phase === 'abandoned') {
    return {
      // Muted, not danger. A closed tab is not a rejection.
      text: 'Didn’t finish — the browser never came back.',
      color: 'fg.muted',
      canConnect: true,
      // AUTHORIZE, not connect. The browser most often "never came back" because the App was
      // already installed, leaving the install door nothing to do and no code to return —
      // so retrying through `connect` lands here again, every time.
      connectAction: 'authorize',
      connectLabel: 'Connect GitHub',
      live: false,
      repoField: 'text',
      manageRepos: '',
      lane: '',
    }
  }
  if (grant === 'connected') {
    return {
      text: login ? `Connected — @${login}` : 'Connected',
      color: 'success.solid',
      canConnect: false,
      connectAction: 'connect',
      connectLabel: '',
      live: true,
      repoField: 'picker',
      manageRepos: MANAGE_REPOS,
      lane: '',
    }
  }
  if (grant === 'pending') {
    return {
      text: org ? `Waiting for approval from ${org}` : 'Waiting for approval',
      color: 'warning.solid',
      // A second install request is the only lever the user has if the first was never
      // seen, so the button stays — and it is the INSTALL page, because that is the request
      // an admin gets asked to approve. Authorize would mint another token and ask nobody.
      canConnect: true,
      connectAction: 'install',
      connectLabel: 'Ask again',
      live: false,
      repoField: 'hidden',
      manageRepos: '',
      lane: `An admin has to approve Varic${org ? ` for ${org}` : ''}. Once they do, pick the repository here: a cloud project needs one.`,
    }
  }
  if (grant === 'incomplete') {
    // A working token, no installation id — pushes work, the repo list cannot be read. Both
    // halves go in the sentence, because the previous version said only the first: a plain
    // `Connected` in success green over a free-text repo field, and `link-repo` then 409s that
    // repo (`_granted` answers `incomplete`, never `connected`), leaving a project whose
    // wizard called it connected with no credential row at all.
    return {
      text: 'Connected — Varic can’t see any repositories yet',
      // Warning, not success: something the user has to come back to.
      color: 'warning.solid',
      canConnect: true,
      // THE INSTALL PAGE, and the copy above used to name the wrong door: *"press Connect
      // GitHub to finish it"*. Connect goes to the authorize page, which authorizes an
      // identity that is already authorized and returns to this exact state — an instruction
      // that could not work, printed under a button that could not work either.
      connectAction: 'install',
      connectLabel: 'Choose repositories',
      live: true,
      repoField: 'text',
      manageRepos: '',
      lane: 'Pushes will work. Choose which repositories Varic can use on GitHub and we can '
        + 'list them here — or type a repository now and pick one later.',
    }
  }
  // `unset`, `revoked`, and null (a read that failed — a local project's 409, an expired
  // session). All three are "not connected" as far as a project being created is concerned,
  // and the advice is identical, so they share one row rather than three.
  return {
    text: 'Not connected',
    color: 'fg.muted',
    canConnect: true,
    connectAction: 'connect',
    connectLabel: 'Connect GitHub',
    live: false,
    repoField: 'text',
    manageRepos: '',
    lane: '',
  }
}

/** Which of the hook's doors each `connectAction` opens.
 *
 * A RECORD, not the ternary this replaced. `connectAction === 'install' ? install : connect`
 * had one correct branch and one catch-all, so adding a third action silently meant `connect`
 * — and `connect` is precisely the door that dead-ends once the App is installed. Typed by
 * the union, a fourth action now fails typecheck instead of rendering a wrong button.
 */
export const GITHUB_DOORS: Record<
  GitHubStepStatus['connectAction'],
  (gh: GitHubConnectState) => () => void
> = {
  connect: gh => gh.connect,
  install: gh => gh.install,
  authorize: gh => gh.authorize,
}
