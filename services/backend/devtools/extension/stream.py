"""One Build = one stream = one branch = one reused PR — and now ONE envelope ticket.

Nothing new is invented here. A Stream is a `RunSession` with `auto_close=False`; every
ticket in it shares one base branch, so the runner's own rule — one base branch ⇒ one PR —
still holds. What changed (2026-08-27, EVIDENCE_THROUGH_PLAN §4) is what rides the stream:
the per-file ticket ceremony is gone, and the whole build ships as ONE invisible envelope
ticket (`EXT-<build_id>`), the Slack-pattern `launch_run` adopts exactly — objective text
in, runner claims it, nobody authors criteria or touches a board. One agent run, one
branch, one PR, one commit per mark (the objective's standing rules keep that discipline,
so a bad change can still be dropped alone).

The branch plumbing below (`delivery_base`, `ensure_stream`) is PRESERVED byte-for-byte
from the resolver era — branch fidelity is load-bearing and the bugs its docstrings
recount were paid for once already.
"""

from django.db import IntegrityError, transaction

from .. import api, branch_naming
from ..models import DevToolsTicket, RunSession
from . import resolve as extension_resolve
from .objective import RESULT_PREFIX, TRAILER_PREFIX


def delivery_base(build, override: str = '') -> str:
    """The branch the work must fork off and open its PR into.

    RANK 1: whatever `branch_for` says — the step's own setting, else a branch the DESIGNER
    chose in the packet. That is the same function, on the same input, that decided which tree
    the marks were READ from, so the two cannot disagree.

    RANK 2: WHAT THE BUILD ACTUALLY READ, and this is not belt-and-braces. `queue_step` is a
    separate workflow node from `resolve_step` and `run_builder` hands each node only its OWN
    `config.cfg` — `_ACT_KEYS` is `('apply_bands',)`, so a `branch` pinned on the resolve node
    is simply not in scope here. Without this rank, such a build was searched against
    `release/2.0` and delivered onto the project default: the agent forked off a tree it was
    never shown, and the audit body named a branch the diff did not belong to. Requiring the
    same branch to be configured on two nodes would be a setting that silently drifts.

    `searched_branch` is stamped only AFTER a page has really been searched, so it is a record
    of fact rather than of intent. It is skipped when it merely repeats the project default,
    because '' already means exactly that to the runner (`fork_base = delivery_base or
    cred_default_branch`) and preserves today's behaviour byte for byte.
    """
    chosen = extension_resolve.branch_for(build, override)
    if chosen:
        return chosen
    searched = (getattr(build, 'searched_branch', '') or '').strip()
    default = (getattr(build.project, 'default_branch', '') or '').strip()
    return searched if searched and searched != default else ''


def ensure_stream(build, override: str = '') -> RunSession:
    """The build's stream, created once. Idempotent: a retried enqueue reuses it rather
    than minting a second branch, which would mean a second PR.

    `override` is the step's own `branch` setting, ranked first by `branch_for` exactly as
    it is at resolve time — so the tree the marks were READ from and the tree the work is
    DELIVERED onto are decided by one function from one input, and cannot disagree.
    """
    if build.stream_id:
        return build.stream
    stream = RunSession.objects.create(
        owner=build.created_by or build.project.owner,
        project=build.project,
        name=f'Extension build {build.build_id}',
        auto_close=False,
        status=RunSession.Status.ACTIVE,
    )
    # varic mints the work branch (never a user-owned one): nothing on the designer's side
    # nominated a branch to push onto, and attaching to a branch a human owns has different
    # rules in the runner (no -B, never rebased, delivered by PR).
    #
    # Named off the PAGE the designer marked up. The objective text would read better, but it
    # is a parameter of `mint_envelope`, not of this frame, and the other caller
    # (`queue_amend`) has no objective at all — threading an optional one through would give
    # the same build two branch names depending on which door it came in by. A build with no
    # page path keeps `runner/stream-<id>`.
    # Resolved ONCE: it is both what the work forks off (below) and the target the minted
    # name must not collide with — asking `branch_for` twice invites the two answers to
    # drift, which is the exact failure `delivery_base`'s own docstring recounts.
    base = delivery_base(build, override)
    stream.base_branch = branch_naming.mint_branch(
        build.page_path,
        f's{stream.id}',
        f'runner/stream-{stream.id}',
        template=build.project.branch_template,
        # The envelope id is derived from the build, so it is known here even though the
        # ticket itself is minted later (`mint_envelope`).
        ticket=envelope_ticket_id(build),
        target=base or build.project.default_branch,
        taken=lambda b: api._branch_taken(build.project, b),
    )
    # WHAT THE WORK BRANCH FORKS OFF, AND WHAT ITS PULL REQUEST OPENS INTO.
    #
    # Every ticket on this stream cites `path:line` read out of `branch_for(build)` — the
    # resolver clones exactly that branch and refuses a substituted checkout. Leaving this
    # blank sent the runner to `cred_default_branch` instead (main.py `fork_base`/`pr_base`),
    # so a designer who chose `release/2.0` got an agent forked off `main`, told to edit a
    # line number read from `release/2.0`, opening a PR into `main` — while the audit body
    # rendered ``Branch searched: `release/2.0` ``, naming a branch the diff did not belong
    # to. The picker made that reachable for the first time; before it, `branch_for` always
    # returned '' and the two trees were the same one by accident.
    #
    # '' WHEN NOBODY CHOSE A BRANCH, which is what `branch_for` returns for the project
    # default — the runner then falls back to the repo default exactly as it does for
    # streams and classic runs, so the untouched path stays byte-identical.
    stream.delivery_base_branch = base
    stream.save(update_fields=['base_branch', 'delivery_base_branch'])
    build.stream = stream
    build.save(update_fields=['stream', 'updated_at'])
    return stream


def page_of(build, entry) -> str:
    """Where THIS mark was made, falling back to where the build began.

    A build may cover several pages of one origin. The build's own columns describe where
    the session started and cannot answer for the rest.
    """
    return (
        getattr(entry, 'page_url', '')
        or getattr(entry, 'page_path', '')
        or build.page_url
        or build.page_path
    )


def envelope_ticket_id(build) -> str:
    """`EXT-<build_id>` — the CONTRACT id the runner's completion payload is matched on."""
    return f'EXT-{build.build_id}'


def mint_envelope(build, what_to_do: str, branch: str = '') -> DevToolsTicket:
    """The build's ONE envelope ticket, QUEUED on the build's stream. Idempotent.

    QUEUED, not READY: the designer pressing Build IS the run action. Invisible by
    design — the rendered evidence IS the objective, nobody authors acceptance criteria,
    and extension builds appear in no ticket UI (the `WF-` launch_run precedent).

    RAISES on failure. Not being able to mint the envelope is a whole-build
    infrastructure fact — the workflow node must go red rather than a build reporting
    green with nothing queued.
    """
    ticket_id = envelope_ticket_id(build)
    if len(ticket_id) > 20:
        # DevToolsTicket.id is CharField(20). A build_id long enough to overflow it is
        # not one our own extension mints; failing with a sentence beats a DataError.
        raise IntegrityError(
            f'build id {build.build_id!r} is too long to mint the envelope ticket {ticket_id!r}'
        )
    stream = ensure_stream(build, branch)
    existing = DevToolsTicket.objects.filter(id=ticket_id).first()
    if existing is not None:
        if existing.project_id != build.project_id:
            # `build_id` is unique PER PROJECT, and the ticket PK is global — a client
            # in another project already claimed this id. Refuse loudly rather than
            # attach this build's work to somebody else's ticket.
            raise IntegrityError(f'ticket id {ticket_id!r} already belongs to another project')
        return existing
    with transaction.atomic():
        return DevToolsTicket.objects.create(
            id=ticket_id,
            type='fix',
            status=DevToolsTicket.Status.QUEUED,
            prerequisites=[],
            what_to_do=what_to_do,
            acceptance_criteria=[
                'One commit per mark, in order, each carrying its Varic-Mark trailer',
            ],
            notes='',
            owner=build.created_by or build.project.owner,
            project=build.project,
            stream=stream,
        )


def queue_amend(build, entry, ref: str, chosen: dict, amends: str = '') -> DevToolsTicket:
    """A late human answer -> one more small ticket on the SAME stream (same branch, same
    reused PR, one more commit). The dormant ask-back path's delivery half, kept working
    against the envelope queue with a plain evidence objective and the trailer rule.
    """
    from ..api import _allocate_ticket_id
    from . import marks as extension_marks

    stream = ensure_stream(build)
    label = str(chosen.get('label') or '').strip()
    lines = [
        f'Apply one change the designer marked on {page_of(build, entry)} and has now '
        'confirmed by answering a question about it.',
        '',
        f'The change: {extension_marks.describe(entry)}',
    ]
    if entry.note:
        lines.append(f'The designer wrote: "{entry.note.strip()}"')
    if label:
        lines.append(f'The designer picked the element labelled: "{label}"')
    lines += [
        '',
        'Make ONE commit for this change, and its commit message MUST contain the '
        f'trailer line `{TRAILER_PREFIX} {ref}` on its own line. If you cannot place it, '
        f'commit nothing and include `{RESULT_PREFIX} {ref} could_not_place — <reason>` '
        'in your final output. Never widen beyond this change; do not tidy neighbouring '
        'code.',
    ]
    if amends:
        lines.append(f'This commit answers question {amends}.')

    ticket_id = None
    for attempt in range(5):
        ticket_id = _allocate_ticket_id(build.project, stream)
        try:
            with transaction.atomic():
                return DevToolsTicket.objects.create(
                    id=ticket_id,
                    type='fix',
                    status=DevToolsTicket.Status.QUEUED,
                    prerequisites=[],
                    what_to_do='\n'.join(lines),
                    acceptance_criteria=[
                        'Exactly one commit, carrying the Varic-Mark trailer above',
                    ],
                    notes='',
                    owner=build.created_by or build.project.owner,
                    project=build.project,
                    stream=stream,
                )
        except IntegrityError:
            if attempt == 4:
                raise
    raise IntegrityError(f'could not allocate a ticket id for build {build.build_id}')
