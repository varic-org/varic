"""Stream lookup, lane rules and branch normalisation.

Lifted verbatim out of `api.py`, which re-exports everything defined here. Shared
names are read as `api.<name>` - one address per helper, and never a by-value
import, so a test that patches it on `devtools.api` reaches the real call site.
"""

from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from .. import api, branch_naming, issue_key_rule, issue_keys, workstream_chat
from ..api import BatchProblemError
from ..models import DevToolsTicket, RetiredBranch, Run, RunSession
from ..schemas import StreamOut
from . import core_chat


class CrossLaneHttpError(BatchProblemError):
    """A prerequisite is in a different lane (stream) than its dependent ticket — the 422
    `_assert_prereqs_same_lane` has always raised.

    `offenders` — [(prereq_id, the lane it is actually in)] — is carried so a per-chip problem
    can be regrouped into the one multi-offender sentence the refusal raises, without a second
    cross-lane implementation to disagree with the first.
    Twin of orchestrator/queue/__init__.py:CrossLaneError."""

    kind = 'cross_lane'

    def __init__(self, message, *, offenders=(), **kw):
        super().__init__(message, status=422, **kw)
        self.offenders = list(offenders)


# ── Streams (UI) ─────────────────────────────────────────────────────────────
# A Stream is a durable RunSession(auto_close=False).


def get_stream_or_404(request, project, stream_id: int) -> RunSession:
    try:
        return RunSession.objects.get(id=stream_id, project=project, auto_close=False)
    except RunSession.DoesNotExist:
        raise HttpError(404, 'Workstream not found')


def _resolve_stream(project, stream_id):
    """Resolve a stream_id to its (active) Stream RunSession, or None for General. Never raises."""
    if not stream_id:
        return None
    return RunSession.objects.filter(
        id=stream_id,
        project=project,
        auto_close=False,
        status=RunSession.Status.ACTIVE,
    ).first()


# Shipped streams are FULLY read-only: no sends, no extraction, no draft→ticket conversion,
# no new conversations. The predicate is status == CLOSED (not merge_state) so ANY closed
# stream is frozen — shipped is just the only path to CLOSED for durable streams.
_STREAM_READONLY_DETAIL = 'This workstream shipped — its conversations are read-only.'


_STREAM_NEW_CHAT_DETAIL = 'This workstream shipped — new chats go in General or a new workstream.'


def _assert_conversation_writable(conversation):
    """409 when the conversation belongs to a CLOSED stream (shipped streams are read-only)."""
    stream = conversation.stream
    if stream is not None and stream.status == RunSession.Status.CLOSED:
        raise HttpError(409, _STREAM_READONLY_DETAIL)


def _lane_label(lane_id) -> str:
    """How a lane is named to a human. ONE vocabulary for the extraction prompt, the
    refusal, and the board — a prompt that says "General" while the refusal says "stream 3"
    makes the user reconcile two names for one thing. NULL = General.
    Twin of orchestrator/queue/__init__.py:lane_label."""
    return f'workstream {lane_id}' if lane_id is not None else 'General'


def _cross_lane_message(offenders, lane_id) -> str:
    """The sentence a person reads when a prerequisite is in the wrong lane.

    It NAMES the offender and says what to do, because the only fix is a human decision.
    The alternative — silently dropping the bad prereq and creating the rest — throws away
    a dependency the model believed was real, which is a worse failure than refusing: the
    tickets would then run in parallel and the user would never be told why.

    Twin of orchestrator/queue/__init__.py:cross_lane_message. Keep the two byte-identical."""
    offenders = sorted(offenders)
    here = _lane_label(lane_id)
    named = ', '.join(f'{pid} is in {_lane_label(sid)}' for pid, sid in offenders)
    other = {sid for _, sid in offenders}
    move = (
        f', or create these tickets in {_lane_label(other.pop())} instead'
        if len(other) == 1
        else ''
    )
    if len(offenders) == 1:
        pid, sid = offenders[0]
        return (
            f"{pid} can't be a prerequisite here: it's in {_lane_label(sid)}, and these "
            f'tickets are being created in {here}. A prerequisite has to be in the same lane '
            f"as the ticket that depends on it. Either remove {pid} from that ticket's "
            f'prerequisites and record the dependency in Notes{move}.'
        )
    ids = ', '.join(pid for pid, _ in offenders)
    return (
        f'These prerequisites are in another lane: {named}. The tickets are being created '
        f'in {here}, and a prerequisite has to be in the same lane as the ticket that '
        f'depends on it. Either remove {ids} from the prerequisites and record the '
        f'dependencies in Notes{move}.'
    )


def _cross_lane_offenders(project, prereq_ids, lane_id, lanes=None):
    """The prerequisites that are NOT in `lane_id`, as [(ticket_id, the lane it IS in)].

    THE cross-lane rule, in one place. The refusal at write time and the warning the drafts
    UI shows before anyone presses anything are both derived from this list, so "what counts
    as cross-lane" cannot come to mean two different things depending on which one you asked.

    Only prereqs that ALREADY exist as tickets are checked; unknown ids are ignored (they may
    be created later in the same plan/batch — the run-time gate blocks them if they never
    become same-lane+done). Twin of orchestrator/queue/__init__.py:cross_lane_offenders.

    `lanes` is an optional {ticket_id: stream_id} map a caller has ALREADY fetched. The
    batch validator asks this question once per draft, and one query per draft is how a
    15-draft Build came to pay ~30 Postgres round trips for a rule answerable in one. The
    rule itself stays here, in one place, either way — only the fetch moves. (PR #451)"""
    ids = list(prereq_ids or [])
    if not ids:
        return []
    if lanes is not None:
        # Unknown ids are IGNORED, exactly as the query path ignores rows that do not
        # exist — a prereq absent from the map is absent from the table.
        return [(tid, lanes[tid]) for tid in ids if tid in lanes and lanes[tid] != lane_id]
    return [
        (t.id, t.stream_id)
        for t in DevToolsTicket.objects.filter(project=project, id__in=ids).only('id', 'stream_id')
        if t.stream_id != lane_id
    ]


def _assert_prereqs_same_lane(project, prereq_ids, lane_id):
    """Reject cross-lane prerequisites (HttpError 422). A prereq must be in the SAME lane
    as its dependent — lane = stream_id, NULL = General."""
    offenders = _cross_lane_offenders(project, prereq_ids, lane_id)
    if offenders:
        raise CrossLaneHttpError(api._cross_lane_message(offenders, lane_id), offenders=offenders)


def _normalize_target_branch(project, raw) -> str:
    """FB-3: validate + normalize a requested stream target branch (creation only). Empty or
    equal-to-default ⇒ '' (stored blank = "use the project default"). A non-default value is kept
    verbatim after a light git-ref-name sanity check; existence is NOT verified here (cloud lists
    via ls-remote, local via the orchestrator, and the runner's Sync guard fails loud if it's
    absent at merge time)."""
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

    * **Same ref on both sides.** `stream_diff.refs` diffs `target_branch` against `base_branch`, so
      a stream whose work branch IS its target renders as "has not changed any files yet" — the
      success-shaped emptiness R120 exists to prevent. Compared against the RESOLVED target
      (blank target ⇒ the project default), because that is the ref the diff actually uses.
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

    FB-27 Phase 4 — WHY ADOPTION DOES NOT VACATE THE REFUSAL. The lookup used to be
    `user_owned_branch=False`, which read "varic still owns it". Adoption flips that flag on a
    ref varic minted, so the plain lookup would start ANSWERING NO for a branch varic made, and
    a second stream could nominate the same name. Only half the hazard would be gone: two
    user-owned streams do not `-B` each other's commits away, but `delivery.py` and
    `mergecell.py` still dedupe pull requests by BARE BRANCH NAME, so stream B would find
    stream A's pull request, declare "PR already exists", and push its work into it — two
    unrelated changes on one review thread, no error anywhere. `branch_adopted_at` records that
    varic minted the ref, so the refusal survives the hand-over.

    FB-5 Phase 3 — AND IT MUST SURVIVE A DISCARD TOO. `discard_stream` permanently DELETES
    the row while the git ref lives on, frequently with an open pull request, so the
    RunSession lookup alone starts answering "no" for a name varic made. `RetiredBranch` is
    the tombstone that keeps the answer true; its docstring carries the reasoning."""
    return (
        RunSession.objects.filter(project=project, base_branch=branch)
        .filter(Q(user_owned_branch=False) | Q(branch_adopted_at__isnull=False))
        .exists()
        or RetiredBranch.objects.filter(project=project, name=branch).exists()
    )


def _branch_taken(project, branch: str) -> bool:
    """Is `branch` already spoken for in this project? The predicate every MINT site passes
    to `branch_naming.mint_branch` as `taken`.

    Deliberately WIDER than `_varic_minted_here`: that one answers "did varic make this",
    which is a question about ownership, and this one answers "would storing this name put
    two sessions on one ref", which is a question about collision. A branch the user
    nominated for stream A is not varic's, and varic must still not mint it for stream B —
    `delivery.py` and `mergecell.py` dedupe pull requests by bare branch name whoever owns
    the ref. Retired names count for the same reason they do above: the ref outlived its
    row."""
    from .. import branch_claim

    return branch_claim.taken(project, branch)


def _retire_branch(stream: RunSession) -> None:
    """Record a discarded stream's varic-minted branch name as permanently spoken for.

    Only varic-minted names (the `_varic_minted_here` predicate, asked of this one row): a
    branch the USER nominated is theirs, and reserving it forever because they once pointed
    a discarded stream at it would be varic taking over a namespace it was lent."""
    varic_minted = not stream.user_owned_branch or stream.branch_adopted_at is not None
    if stream.base_branch and varic_minted:
        RetiredBranch.objects.get_or_create(project=stream.project, name=stream.base_branch)


def _stream_is_empty(stream: RunSession) -> bool:
    """FB-3: a stream is "empty" (its target is still mutable) until it has produced work — i.e.
    no Run has ever executed for it. Used to keep target_branch immutable after creation."""
    return not Run.objects.filter(session=stream).exists()


def _stream_to_out(s: RunSession) -> StreamOut:
    from . import delivery

    tickets = DevToolsTicket.objects.filter(stream=s)
    shipped = s.merge_state in (
        RunSession.MergeState.SHIPPED,
        RunSession.MergeState.SHIPPED_TO_BRANCH,
    )
    default_branch = s.project.default_branch
    is_branch_target = bool(s.target_branch) and s.target_branch != default_branch
    held = (
        tickets.filter(status='queued')
        .exclude(held_reason='')
        .values_list('held_reason', flat=True)
        .first()
        or ''
    )
    return StreamOut(
        id=s.id,
        name=s.name,
        status=s.status,
        base_branch=s.base_branch,
        merge_state=s.merge_state,
        behind_count=s.behind_count,
        conflict_detail=s.conflict_detail or '',
        conflict_options=s.conflict_options or [],
        merge_note=s.merge_note or '',
        ticket_count=tickets.count(),
        done_count=tickets.filter(status='done').count(),
        running=Run.objects.filter(session=s, status=Run.Status.RUNNING).exists(),
        created_at=s.created_at.isoformat(),
        closed_at=s.closed_at.isoformat() if s.closed_at else None,
        target_branch=s.target_branch or default_branch,
        default_branch=default_branch,
        is_branch_target=is_branch_target,
        user_owned_branch=s.user_owned_branch,
        branch_adopted_at=s.branch_adopted_at.isoformat() if s.branch_adopted_at else None,
        # A user-owned branch ships by pull request; its note is that PR, not a shortfall.
        ship_note=(s.merge_note or '') if shipped and not s.user_owned_branch else '',
        undelivered_count=len(delivery.undelivered(s)),
        unreviewed_count=tickets.filter(status='done').exclude(review_note='').count(),
        issue=issue_keys.issue_out(s),
        held_reason=held,
        keyed_push=issue_key_rule.keyed_push(s, held),
        build=workstream_chat.out(s),
    )


def _summarize_conversation_for_stream(conversation) -> str:
    """Summarize a (General) conversation so a newly-forked Stream's chat can continue it with
    full context. Best-effort: falls back to a truncated transcript if the LLM call fails, and
    returns any existing compact_summary when there is nothing live to summarize. Mirrors the
    in-chat compaction summarizer."""
    msgs = list(conversation.messages.exclude(role='error').order_by('timestamp'))
    parts: list[str] = []
    if conversation.compact_summary:
        parts.append(f'Earlier summary:\n{conversation.compact_summary}\n\n')
    for m in msgs:
        if not m.content:
            continue
        role = 'User' if m.role == 'user' else 'Assistant'
        parts.append(f'{role}: {m.content}\n')
    transcript = ''.join(parts).strip()
    if not transcript:
        return conversation.compact_summary or ''
    try:
        return core_chat._summarise(
            conversation.project,
            "You are seeding a new focused workstream (a 'stream') from a planning chat. "
            "Summarize the conversation so the workstream's assistant can continue the work with full "
            'context. Capture: the objective, key decisions and technical choices, constraints, '
            'deferred items and why, and what is to be built next. Be specific — include names, '
            'numbers, and file paths. Use concise bullet points.',
            transcript[:20000] + '\n\nProduce the summary now.',
            model=conversation.model,
        )
    except Exception as exc:
        api.logger.warning(
            'promote: summary failed for conversation %s (%s); using truncated transcript',
            conversation.id,
            core_chat._why(exc),
        )
        return transcript[:4000]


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
