"""Stream lookup, lane rules and branch normalisation.

`api.py` re-exports everything defined here. Shared
names are read as `api.<name>` - one address per helper, and never a by-value
import, so a test that patches it on `devtools.api` reaches the real call site.
"""

from django.utils import timezone
from ninja.errors import HttpError

from .. import branch_naming, issue_keys, workstream_chat
from ..models import DevToolsTicket, RetiredBranch, RunSession
from ..schemas import StreamOut

# ── Streams (UI) ─────────────────────────────────────────────────────────────
# A Stream is a durable RunSession(auto_close=False).


def get_stream_or_404(request, project, stream_id: int) -> RunSession:
    try:
        return RunSession.objects.get(id=stream_id, project=project, auto_close=False)
    except RunSession.DoesNotExist:
        raise HttpError(404, 'Workstream not found')


def _normalize_target_branch(project, raw) -> str:
    """FB-3: validate + normalize a requested stream target branch (creation only). Empty or
    equal-to-default ⇒ '' (stored blank = "use the project default"). A non-default value is kept
    verbatim after a light git-ref-name sanity check; existence is NOT verified here (cloud lists
    via ls-remote, local via the orchestrator)."""
    t = (raw or '').strip()
    if not t or t == project.default_branch:
        return ''
    bad = (' ', '\t', '\n', '~', '^', ':', '?', '*', '[', '\\', '..')
    if len(t) > 200 or t.startswith('/') or t.endswith('/') or any(b in t for b in bad):
        raise HttpError(422, f'Invalid branch name: {t!r}')
    return t


# Kept BYTE-IDENTICAL to `streams_policy.MINTABLE_BRANCH_DETAIL` — a user refused a name on
# the desktop and again in cloud must not be told two different stories about one rule.
MINTABLE_BRANCH_DETAIL = (
    '{branch} is a name varic mints for this project — the next workstream it names could land '
    'on that exact branch and reset it. Pick one of your own branches, or change the branch '
    'template in Settings.'
)


def _normalize_work_branch(project, raw, target_branch: str) -> str:
    """FB-27/FB-30: validate a requested USER-OWNED work branch (creation only). Empty ⇒ ''
    (varic mints its own from the project's `branch_template`, defaulting to
    `runner/<type>/<slug>-s<id>`; an unsluggable name falls back to `runner/stream-<id>`).

    Three refusals, each with a reason the UI shows verbatim:

    * **Same ref on both sides.** A workstream whose work branch IS its target has nothing
      to open a pull request from. Compared against the RESOLVED target (blank target ⇒ the
      project default).
    * **Ref-name shape** — `branch_naming.ref_shape_error`, the same function the settings
      template's rendered sample is checked with. FB-5 Phase 3 D4: it now also catches the
      three git rules this path always missed (a `.lock` segment, a trailing '.', a leading
      '-'), each of which used to pass here and then kill the run at `git worktree add`,
      after the claim, with nobody watching. Existence is deliberately NOT verified (the
      picker lists real branches; the runner fails loud at claim time if the ref has since
      gone), so a valid-but-absent branch is a runner-time error, not a 422.
    * **A branch varic already minted for this project.** THIS REPLACES THE `runner/` PREFIX
      REFUSAL (D4). Once `branch_template` lets a project mint outside `runner/`, a prefix
      test no longer knows what varic owns — it would refuse names varic has vacated and
      wave through names varic is about to take. The lookup is what the prefix was always
      approximating, and it is strictly stronger: it catches the REAL collision, which is
      not a namespace question but a data-loss one. `git worktree add -B` force-moves the
      ref, so two sessions on one name means one session's commits are rewound away on a
      throwaway clone with no reachable reflog, and `gh pr view <branch>` then hands the
      second session the first's pull request.
    * **A branch varic COULD mint for this project** — `branch_naming.is_mintable_name`.
      The lookup above only sees rows that ALREADY EXIST, while the prefix refusal it
      replaced blocked the whole namespace, unminted names included; replacing one with the
      other quietly dropped that half. A user can otherwise nominate `runner/feat/rebrand-s2`
      a moment before varic mints exactly that name for the next stream — both calls
      succeed, the second is varic-owned, and it force-moves the ref the first has been
      committing to. The name is fully predictable: the template is a visible setting and
      `s<id>` is sequential. Asked of the TEMPLATE rather than of a prefix, so it moves
      when the project's naming does.
    """
    w = (raw or '').strip()
    if not w:
        return ''
    resolved_target = target_branch or project.default_branch
    if w == resolved_target:
        raise HttpError(
            422,
            f"A workstream can't work on {w} and open a pull request into {w}. "
            f'Pick a different target.',
        )
    why = branch_naming.ref_shape_error(w)
    if why:
        raise HttpError(422, branch_naming.ref_refusal(w, why))
    if _varic_minted_here(project, w):
        raise HttpError(
            422,
            f'{w} is a branch varic already minted for this project. Pick one of your own '
            f'branches, or let varic create its own.',
        )
    if branch_naming.is_mintable_name(w, issue_keys.naming(project).branch_template):
        raise HttpError(422, MINTABLE_BRANCH_DETAIL.format(branch=w))
    return w


def _varic_minted_here(project, branch: str) -> bool:
    """Has varic ever minted `branch` for this project? The predicate behind the work-branch
    collision refusal above, and the local twin passes the same question in as `is_varic_branch`.

    It must survive a discard: `discard_stream` permanently DELETES
    the row while the git ref lives on, frequently with an open pull request, so the
    RunSession lookup alone starts answering "no" for a name varic made. `RetiredBranch` is
    the tombstone that keeps the answer true; its docstring carries the reasoning."""
    return (
        RunSession.objects.filter(
            project=project, base_branch=branch, user_owned_branch=False
        ).exists()
        or RetiredBranch.objects.filter(project=project, name=branch).exists()
    )


def _branch_taken(project, branch: str) -> bool:
    """Is `branch` already spoken for in this project? The predicate every MINT site passes
    to `branch_naming.mint_branch` as `taken`.

    Deliberately WIDER than `_varic_minted_here`: that one answers "did varic make this",
    which is a question about ownership, and this one answers "would storing this name put
    two sessions on one ref", which is a question about collision. A branch the user
    nominated for stream A is not varic's, and varic must still not mint it for stream B —
    a pull request is found by bare branch name whoever owns the ref. Retired names count for the same reason they do above: the ref outlived its
    row."""
    from .. import branch_claim

    return branch_claim.taken(project, branch)


def _retire_branch(stream: RunSession) -> None:
    """Record a discarded stream's varic-minted branch name as permanently spoken for.

    Only varic-minted names (the `_varic_minted_here` predicate, asked of this one row): a
    branch the USER nominated is theirs, and reserving it forever because they once pointed
    a discarded stream at it would be varic taking over a namespace it was lent."""
    if stream.base_branch and not stream.user_owned_branch:
        RetiredBranch.objects.get_or_create(project=stream.project, name=stream.base_branch)


def _stream_to_out(s: RunSession) -> StreamOut:
    default_branch = s.project.default_branch
    return StreamOut(
        id=s.id,
        name=s.name,
        status=s.status,
        base_branch=s.base_branch,
        created_at=s.created_at.isoformat(),
        closed_at=s.closed_at.isoformat() if s.closed_at else None,
        target_branch=s.target_branch or default_branch,
        default_branch=default_branch,
        is_branch_target=bool(s.target_branch) and s.target_branch != default_branch,
        user_owned_branch=s.user_owned_branch,
        issue=issue_keys.issue_out(s),
        build=workstream_chat.out(s),
    )


def _close_drained_sessions(project) -> None:
    """Close the project's AUTO-CLOSE run-sessions once its queue is fully drained (no more
    queued tickets to claim). A new 'run all' then starts a fresh session/base branch.
    Keeping it open across dependency levels is what lets dependents see prereq code.

    Streams (RunSession with auto_close=False) are durable and are NEVER auto-closed here —
    a Stream stays ACTIVE across drains until the user archives it. Without this exemption
    the first drained stream would bulk-close every other stream in the project."""
    if not DevToolsTicket.objects.filter(project=project, status='queued').exists():
        RunSession.objects.filter(
            project=project,
            status=RunSession.Status.ACTIVE,
            auto_close=True,
        ).update(status=RunSession.Status.CLOSED, closed_at=timezone.now())


USER_BRANCH_CAP = 'user-branch'


def _runner_caps(raw: str | None) -> set[str]:
    """FB-27/FB-30: the capabilities a claiming runner advertises, as `?caps=a,b`.

    WHY A HANDSHAKE AND NOT A VERSION CHECK: the control plane already sends
    `contract_version` on every claim, but the runner never reads it (grep `contract_version`
    in services/runner/main.py — no hits), so it cannot refuse work it doesn't understand.
    A user-owned work branch is the first payload field that is genuinely UNSAFE to ignore:
    an older runner would run `git worktree add -B <that branch>`, which resets the ref to the
    fork base and orphans the user's commits. So the direction is inverted — the runner states
    what it can do, and work that needs a capability is withheld from claimants that don't
    claim it. An out-of-date runner idles on those lanes instead of destroying a branch.
    """
    return {c.strip() for c in (raw or '').split(',') if c.strip()}
