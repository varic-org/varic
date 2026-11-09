"""FB-27 Phase 4: a stream's work branch changes hands.

`router` IS api.py's router, so this route registers on import. Shared names are reached
as `api.<name>` — one address per helper — like every other module in this family.

WHAT THIS ENDPOINT IS FOR. varic has always been able to work on a branch the user owns,
but only one they nominated when the stream was created. There was no way to hand varic a
branch IT minted and say "I've taken this over now" — so the moment a person pulled a
`runner/feat/x-s58`, committed on it and pushed, varic's next run would rebase their commits
into new SHAs and force-move the ref underneath them. Adoption is the switch that turns a
varic branch into a shared one.

WHAT IT DOES NOT DO. It never changes `base_branch` (R224: a stored branch name is never
rewritten) and never touches git. It is one flag plus its provenance stamp, and everything it
buys happens at the NEXT claim: `_attach_user_branch_worktree` instead of `worktree add -B`,
`merge` instead of `rebase`, no auto-resolve, delivery by pull request.

THE SAFETY RULES, and why each one is here:

1. **Never while a run or a merge-op is in flight.** The flag is read ONCE, at claim, and
   travels to the runner as `base_branch_is_user_owned`; the runner then holds it for the
   whole cell (a 30-minute job lease, a 15-minute merge lease). Flipping the row mid-flight
   changes nothing in the runner's hands, so the run that is already going keeps doing the
   exact `-B`-and-rebase the flag exists to prevent — for up to half an hour after the UI
   said the branch was yours. Refusing is the only honest answer: there is no way to recall
   a claim that has already left.

2. **Serialized against the claim itself.** "No run is in flight" is a race unless the check
   and the write cannot interleave with a claim that is mid-commit, so this takes the SAME
   two advisory locks the claim paths take (`next_job`/`next_job_v2` and `next_merge_op`).
   Either the claim wins and this 409s, or this wins and the claim reads the new flag. No
   third outcome, which is the whole point — the third outcome is a destroyed branch.

3. **Adoption needs the branch to EXIST — as evidenced by a run, not by asking git.** No
   existence check is made against a repo: the cloud plane would ask GitHub and the local
   plane would ask the user's checkout, and the two would disagree about the same stream.
   Creation already made this call and wrote it down (`_normalize_work_branch`: "existence is
   deliberately NOT verified... the runner fails loud at claim time"). What IS checked is that
   varic has run at least once for this stream, because until then varic has minted a NAME and
   no ref — "I've taken over this branch" is not a thing anyone can mean about a branch that
   was never created, and permitting it just defers the truth to a runner-time attach refusal
   that reads like a bug. A user who wants their own branch from the start already has the
   better door: create the stream with it.

4. **Release is allowed, but only for a branch varic minted.** Handing a branch BACK means
   varic resumes `worktree add -B` on it — a force-move that rewinds whatever the user has
   committed, on a throwaway clone with no reflog they can reach. That is R225's unrecoverable
   failure, one button away. It is still allowed for an ADOPTED branch, because the
   alternative is a one-way door: an accidental adopt would otherwise pin a stream to
   pull-request delivery forever, with discarding the stream (and its chat, and its ticket
   history) as the only escape. It is REFUSED for a branch the user nominated at creation —
   varic never created that ref, has no claim on it, and will not start resetting it. This is
   the asymmetry `branch_adopted_at` exists to record.

5. **A branch deleted remotely after adoption gets NO special handling here, deliberately.**
   The runner already answers it correctly: `_attach_user_branch_worktree` REFUSES a missing
   ref rather than falling back, because inventing one off the default branch would silently
   produce work on a branch nobody asked for. The tempting alternative — auto-releasing the
   stream back to varic when its branch vanishes — is strictly worse: it would have varic
   force-create the ref again, automatically, with no human in the loop, which is precisely
   the destruction the refusal is there to avoid.

Mirror: `orchestrator/streams_crud.py:set_branch_ownership` + `streams_policy.py`. The backend
is authoritative; the refusal sentences are kept byte-identical on both planes.
"""

from django.db import transaction
from ninja.errors import HttpError

from core.dblock import xact_lock

from .. import api
from ..models import Run, RunSession
from ..schemas import StreamBranchOwnership, StreamOut

router = api.router


# The claim paths' advisory-lock keys, by value from their call sites: `api_runner_claim`'s
# CLAIM_LOCK_KEY (v1 and v2 share it) and `api_runner_merge`'s merge-op key. They are literals
# there too — the point of naming them here is that a reader of this file can see WHICH two
# claims this write is serialized against.
_CLAIM_LOCK_KEY = 1_000_001
_MERGE_LOCK_KEY = 4_000_001


_CLOSED_DETAIL = (
    'This workstream is closed — its branch is finished, so there is nothing to hand over.'
)

_RUNNING_DETAIL = (
    'A run is in flight on this workstream. varic decided how to treat this branch when it claimed '
    'that work and is holding a worktree on it right now, so changing the answer underneath it '
    'would not reach the run — wait for it to finish, then try again.'
)

_MERGING_DETAIL = (
    'This workstream is syncing or shipping. varic is moving refs on this branch right now — wait '
    'for that to finish, then try again.'
)


def _never_ran_detail(branch: str) -> str:
    return (
        f'varic has not created {branch} yet — this workstream has never run, so there is no branch '
        f'to take over. To work on a branch of your own from the start, create the workstream with it.'
    )


def _not_ours_detail(branch: str) -> str:
    return (
        f'{branch} is your own branch — varic never created it, and will not start resetting a '
        f'ref it does not own. Create a new workstream if you want varic to work on a branch of its '
        f'own.'
    )


def _assert_ownership_change_allowed(stream: RunSession, user_owned: bool) -> None:
    """The four refusals of rules 1/3/4 above (409 each). Rule 5 is a deliberate absence.

    Called inside the transaction that holds BOTH claim advisory locks, so `running` and
    `merge_state` are answers no concurrent claim — and no concurrent hand-over, which takes the
    same locks — can invalidate before the write lands."""
    if stream.status != RunSession.Status.ACTIVE:
        raise HttpError(409, _CLOSED_DETAIL)
    if stream.merge_state in (RunSession.MergeState.SYNCING, RunSession.MergeState.SHIPPING):
        raise HttpError(409, _MERGING_DETAIL)
    if Run.objects.filter(session=stream, status=Run.Status.RUNNING).exists():
        raise HttpError(409, _RUNNING_DETAIL)
    if user_owned:
        if api._stream_is_empty(stream):
            raise HttpError(409, _never_ran_detail(stream.base_branch))
    elif stream.branch_adopted_at is None:
        raise HttpError(409, _not_ours_detail(stream.base_branch))


@router.post('/streams/{stream_id}/branch-ownership/', response=StreamOut)
def set_branch_ownership(request, stream_id: int, payload: StreamBranchOwnership, project_id: int):
    """Adopt this stream's work branch (`user_owned=true`), or hand it back (`false`).

    Idempotent: setting the ownership it already has returns the stream unchanged and runs no
    refusal — a client re-sending its own state must not be told a run is in flight."""
    project = api.get_project_or_404(request, project_id)
    with transaction.atomic():
        xact_lock(_CLAIM_LOCK_KEY)
        xact_lock(_MERGE_LOCK_KEY)
        stream = api.get_stream_or_404(request, project, stream_id)
        if stream.user_owned_branch == payload.user_owned:
            return api._stream_to_out(stream)
        _assert_ownership_change_allowed(stream, payload.user_owned)
        stream.user_owned_branch = payload.user_owned
        # Set on adopt, CLEARED on release: the stamp means "the user is holding a branch
        # varic minted", which stops being true the moment they hand it back. A released
        # stream is back to plain varic-owned — `user_owned_branch=False` alone carries the
        # collision refusal again, and a stale stamp would only make the next release 409
        # against a state that no longer exists.
        stream.branch_adopted_at = api.timezone.now() if payload.user_owned else None
        stream.save(update_fields=['user_owned_branch', 'branch_adopted_at'])
    return api._stream_to_out(stream)
