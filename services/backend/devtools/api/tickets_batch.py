"""Batch ticket creation: topo sort, cross-lane problems, plan claim.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from django.db import transaction
from ninja.errors import HttpError

from .. import api, conversation_access, issue_keys
from ..api import BatchProblemError
from ..models import DevToolsTicket
from ..schemas import BatchCreateRequest, TicketRow

router = api.router


def _topo_sort_batch(tickets: list, symbol_to_idx: dict) -> list[int]:
    """Return ticket indices in dependency-first insertion order.

    Raises BatchProblemError (an HttpError 400, message unchanged) if a cycle is detected or
    a symbol references an index that was not registered in symbol_to_idx.
    """
    n = len(tickets)
    # deps[i] = set of ticket indices that ticket i must be inserted after
    deps: dict[int, set] = {i: set() for i in range(n)}
    for i, t in enumerate(tickets):
        for p in t.prerequisites:
            if p.startswith('$'):
                j = symbol_to_idx.get(p)
                if j is None:
                    raise api.BatchProblemError(
                        f'Unknown intra-batch symbol: {p}',
                        kind='unknown_symbol',
                        ticket_index=i,
                        value=p,
                    )
                deps[i].add(j)

    in_degree = {i: len(deps[i]) for i in range(n)}
    queue = sorted(i for i in range(n) if in_degree[i] == 0)
    order: list[int] = []

    while queue:
        i = queue.pop(0)
        order.append(i)
        for j in range(n):
            if i in deps[j]:
                in_degree[j] -= 1
                if in_degree[j] == 0:
                    queue.append(j)
        queue.sort()

    if len(order) != n:
        # No ticket_index: a cycle is a property of the SET, and blaming one member of it
        # would point the user at an arbitrary ticket.
        raise api.BatchProblemError(
            'Circular dependency detected in batch prerequisites', kind='cycle'
        )

    return order


def _batch_plan(tickets: list) -> tuple[list[int], dict]:
    """Fill in missing `local_id`s and return `(creation order, symbol → index)`, raising
    BatchProblemError on a duplicate symbol, an unknown symbol or a cycle.

    Split out of `create_tickets_batch` so the same reasoning runs WITHOUT writing anything
    (see `_batch_problems`). Mutates `tickets` (the local_id fill) so the pre-flight pass and
    the creation pass agree on which symbol is which.
    Twin of orchestrator/queue/__init__.py:_plan_batch."""
    for i, t in enumerate(tickets):
        if not t.local_id:
            t.local_id = f'$T{i + 1}'
    symbol_to_idx: dict[str, int] = {}
    for i, t in enumerate(tickets):
        if t.local_id in symbol_to_idx:
            raise api.BatchProblemError(
                f'Duplicate local_id in batch: {t.local_id}',
                kind='duplicate_local_id',
                ticket_index=i,
                field='local_id',
                value=t.local_id,
            )
        symbol_to_idx[t.local_id] = i
    return _topo_sort_batch(tickets, symbol_to_idx), symbol_to_idx


def _batch_problems(project, tickets: list, lane_id) -> list[BatchProblemError]:
    """EVERY reason `create_tickets_batch` would refuse this batch, one entry per offending
    field of one ticket. Writes nothing.

    Single source for both directions: `_validate_tickets_batch` raises the first entry (and
    the create route calls it, so the refusal is exactly what this reports) while
    `POST /tickets/validate/` serialises the whole list for the drafts UI. No rule has a
    second implementation for the two to drift apart on — only whether it is raised or
    returned.

    Only the non-`$` prerequisites can offend: a `$` symbol resolves to a ticket created by
    THIS batch, and every ticket in a batch inherits the same lane, so an intra-batch prereq
    is same-lane by construction.
    Twin of orchestrator/queue/__init__.py:batch_problems."""
    if not tickets:
        return []
    try:
        _batch_plan(tickets)
    except api.BatchProblemError as problem:
        # Stop here: with a duplicate symbol, an unknown `$`-ref or a cycle, "which ticket
        # depends on what" is unanswerable, so anything reported after it would be a guess.
        return [problem]
    problems: list[api.BatchProblemError] = []
    # ONE query for the whole batch. Every draft's non-`$` prereqs at once, resolved to
    # their lanes in memory below — the loop used to issue a filter() per draft.
    every_prereq = {p for t in tickets for p in t.prerequisites if not p.startswith('$')}
    lanes = (
        dict(
            DevToolsTicket.objects.filter(project=project, id__in=sorted(every_prereq)).values_list(
                'id', 'stream_id'
            )
        )
        if every_prereq
        else {}
    )
    for i, t in enumerate(tickets):
        offenders = api._cross_lane_offenders(
            project, [p for p in t.prerequisites if not p.startswith('$')], lane_id, lanes=lanes
        )
        # One entry per offending PREREQUISITE, not per ticket: the UI marks the chip, and a
        # chip cannot be marked by a sentence naming three of them. The refusal below still
        # groups a ticket's offenders into the single sentence it has always raised.
        problems.extend(
            api.CrossLaneHttpError(
                api._cross_lane_message([o], lane_id), offenders=[o], ticket_index=i, value=o[0]
            )
            for o in sorted(offenders)
        )
    return problems


def _validate_tickets_batch(project, tickets: list, lane_id) -> None:
    """Every check `create_tickets_batch` makes, run BEFORE the Build stamp and before the
    first INSERT. Raises the same HttpError it always did; writes nothing."""
    problems = _batch_problems(project, tickets, lane_id)
    if not problems:
        return
    first = problems[0]
    if isinstance(first, api.CrossLaneHttpError):
        # Every offender on the SAME ticket in one sentence — what this has always raised,
        # rebuilt from the per-chip entries rather than recomputed.
        offenders = [
            o
            for p in problems
            if isinstance(p, api.CrossLaneHttpError) and p.ticket_index == first.ticket_index
            for o in p.offenders
        ]
        raise api.CrossLaneHttpError(
            api._cross_lane_message(offenders, lane_id),
            offenders=offenders,
            ticket_index=first.ticket_index,
            value=first.value,
        )
    raise first


class PlanBuildConflict(Exception):
    """The Build race was lost. Carries the JSON body the route answers 409 with — a
    dict rather than an HttpError message because ninja stringifies those, and the loser
    needs the WINNER'S TICKET IDS ('View tickets'), not a sentence about them."""

    def __init__(self, body: dict):
        super().__init__(body.get('error', 'This plan has already been built.'))
        self.body = body


def _claim_plan_for_build(project, plan_id, approved_revision, user):
    """Win the Build race for `plan_id`, or 409 — returns None when no plan was named.

    §7: approving the drafts IS the Build, so the conditional `built_at` stamp (and the
    snapshot of the approved bytes) is taken HERE, and the DB decides the race rather than a
    read-then-write in this route. The loser gets a 409 that NAMES the tickets the winner
    created ("View tickets"), never a second silent batch off the same plan.

    The stamp is taken BEFORE the tickets are created, deliberately: the hazard being closed
    is two viewers double-creating, and only stamping first closes it. It is taken AFTER the
    batch has been validated, equally deliberately — the caller checks the lanes first. This
    used to be the other way round, and the cost was a plan stamped with no tickets behind
    it: every retry answered "already built" with an empty list, permanently, and no button
    in the UI recovers from that. Validation writes nothing, so ordering it first costs the
    race nothing — both presses still reach the stamp and the DB still picks one.

    A plan_id that does not resolve is a 404, never a silent ''. A caller that asked for
    provenance and got tickets without it would have no way to tell.

    `approved_revision` is the revision the CLIENT had on screen when the human pressed
    Build. It is the whole point of the guard: reading the current revision here and
    then asking `stamp_built` whether the plan is still at it compares a value with
    itself, so the "changed since these drafts were made" branch was unreachable and an
    edit landing between draft and approve got snapshotted as though it had been
    blessed. None = a client too old to send it; the old (unguarded) behaviour is kept
    for those rather than refusing their Builds outright.
    """
    from .. import plans as plans_mod

    plan_id = (plan_id or '').strip()
    if not plan_id:
        return None
    plan = plans_mod.read_plan(project, plan_id)
    if plan is None:
        raise HttpError(404, 'Plan not found')
    # Building a plan continues its chat: the author's to do, like posting to it.
    conversation_access.conversation_or_404(user, plan.conversation_id, project=project, write=True)
    want = plan.revision if approved_revision is None else int(approved_revision)
    claimed = plans_mod.stamp_built(project, plan_id, want)
    if claimed is None:
        # THE RE-READ CAN MISS, and this is the one place it matters. `stamp_built`'s
        # transaction has closed and the batch route's has not opened, so a concurrent
        # conversation delete — which CASCADEs through DevToolsPlan.conversation — can
        # remove the row inside that window. Dereferencing None here turned the conflict
        # the user needs to see into a bodyless 500. Millisecond-wide, and one branch
        # wide to close. (PR #451)
        current = plans_mod.read_plan(project, plan_id)
        if current is None:
            raise HttpError(
                404, 'Plan not found — it may have been deleted while you were building it.'
            )
        raise PlanBuildConflict(
            {
                'error': (
                    'This plan has already been built.'
                    if current.built_at is not None
                    else 'The plan changed since these drafts were made — reload it and '
                    'build again.'
                ),
                'plan_id': plan_id,
                'revision': current.revision,
                'built_at': current.built_at.isoformat() if current.built_at else None,
                'tickets': list(
                    DevToolsTicket.objects.filter(project=project, plan_id=plan_id)
                    .order_by('created_at', 'id')
                    .values_list('id', flat=True)
                ),
            }
        )
    return claimed


def _batch_conversation(project, conversation_id, user):
    """The conversation a batch came from, or None (⇒ General lane) -- one `user` may read.

    One resolver for the create route and its pre-flight twin: a lane derived two ways is a
    lane the two routes can disagree about, which is the whole defect the pre-flight exists
    to close."""
    return conversation_access.source_conversation(project, conversation_id, user)


@router.post('/tickets/validate/', response={200: dict})
def validate_tickets_batch(request, form: BatchCreateRequest, project_id: int):
    """READ-ONLY pre-flight for `/tickets/batch/`. Same request body, writes nothing, always
    200 — the problems are the payload, not the status code.

    Why it exists: the drafts UI already knows the lane and renders every prerequisite as a
    removable chip, so a cross-lane prerequisite is knowable the moment the drafts render.
    Without this the user learned their batch was invalid only by pressing Create after
    reviewing four tickets, and the answer was one flat sentence with nothing to click.

    The problems come from `_batch_problems`, which is what the create route refuses from, so
    this route cannot call a batch clean that creation then rejects.
    Twin of orchestrator/web.py:validate_tickets_batch."""
    project = api.get_project_or_404(request, project_id)
    conversation = _batch_conversation(project, form.conversation_id, request.user)
    if conversation is not None:
        # The shipped-stream guard creation applies FIRST, from the same function so the
        # sentence is the same one. It is not a property of any single draft (hence no
        # ticket_index), but leaving it out would let this route call a batch clean that the
        # 409 then refuses.
        try:
            api._assert_conversation_writable(conversation)
        except HttpError as exc:
            return 200, {
                'problems': [
                    {
                        'ticket_index': None,
                        'field': '',
                        'value': '',
                        'message': exc.message,
                        'kind': 'stream_closed',
                    }
                ]
            }
    stream = conversation.stream if conversation is not None else None
    problems = _batch_problems(project, form.tickets, stream.id if stream else None)
    return 200, {'problems': [p.as_dict() for p in problems]}


@router.post('/tickets/batch/', response={200: list[TicketRow], 409: dict})
def create_tickets_batch(request, form: BatchCreateRequest, project_id: int):
    """Create multiple tickets atomically. All succeed or none are written.

    Intra-batch dependencies can be expressed with $T1/$T2-style local_id refs
    in prerequisites. These are resolved to real DB IDs before insertion.
    Cross-batch deps must use real ticket IDs (e.g. GE-027).
    """
    project = api.get_project_or_404(request, project_id)
    if not form.tickets:
        raise HttpError(400, 'No tickets provided')

    # Streams: chat-extracted tickets inherit the stream of the conversation that
    # produced them, so they land on that stream's board + run on its branch. NULL
    # conversation / General conversation ⇒ General.
    conversation = _batch_conversation(project, form.conversation_id, request.user)
    if conversation is not None:
        # Shipped-stream guard: converting drafts onto a CLOSED stream would bind them
        # to a dead lane the claim path never picks up. Block; no fallback to General.
        api._assert_conversation_writable(conversation)
    stream = conversation.stream if conversation is not None else None

    # VALIDATE THE WHOLE BATCH BEFORE THE BUILD STAMP — mirror of the local plane's
    # queue.validate_tickets_batch. The stamp has to come before ticket CREATION (it is what
    # makes two simultaneous Build presses produce one batch) but it does not have to come
    # before validation, and putting it first meant a 422 left the plan permanently
    # unbuildable with an empty ticket list and no button in the UI that recovers. Validation
    # writes nothing, so two racing Builds still both reach the stamp and exactly one wins it.
    #
    # This is the SAME `_batch_problems` the read-only /tickets/validate/ pre-flight
    # serialises for the drafts UI, so the two cannot disagree about this batch.
    lane_id = stream.id if stream else None
    _validate_tickets_batch(project, form.tickets, lane_id)

    # Topological sort ensures each ticket is inserted before any that depend on it.
    order, symbol_to_idx = _batch_plan(form.tickets)

    created_by_idx: dict[int, object] = {}
    symbol_to_real_id: dict[str, str] = {}

    # Build (chat modes §7): win the race and SNAPSHOT the approved bytes before a single
    # ticket exists. None when no plan was named — an ordinary chat extraction. The `detail`
    # wrapper mirrors the local plane's 409 body so one client parses both.
    try:
        plan = _claim_plan_for_build(project, form.plan_id, form.plan_revision, request.user)
    except PlanBuildConflict as exc:
        return 409, {'detail': exc.body}

    # THE STAMP IS ALREADY COMMITTED. `_claim_plan_for_build` runs in its own atomic
    # block and must — it is what makes two simultaneous Build presses produce one
    # batch. But that means anything raising below (a cross-lane prerequisite 422, an
    # unresolved intra-batch symbol 400, an id-allocation failure) would leave the plan
    # stamped built with ZERO tickets, and every retry answers "already built" with an
    # empty list — permanently unbuildable, with no way out from the UI. The local plane
    # has carried this compensation since §7; the cloud plane did not, and the
    # review-sweep over PR #451 found the asymmetry. Fail-soft on the release itself: an
    # exception raised from an exception handler would replace the real error the user
    # needs to see with this one.
    try:
        with transaction.atomic():
            # No per-domain lock roster any more: every ticket in a batch lands in ONE
            # lane (the conversation's stream, or General), so the single counter row the
            # allocator locks serialises the whole batch — and the lock order is trivially
            # deadlock-free because there is only ever one of them.
            for idx in order:
                t = form.tickets[idx]

                # Resolve intra-batch symbolic prereqs to real IDs. Topo order guarantees
                # every $-symbol this ticket references was created (and registered below)
                # in an earlier iteration, so resolution never depends on this ticket's own id.
                resolved_prereqs = []
                for p in t.prerequisites:
                    if p.startswith('$'):
                        real = symbol_to_real_id.get(p)
                        if real is None:
                            raise HttpError(400, f'Unresolved intra-batch symbol: {p}')
                        resolved_prereqs.append(real)
                    else:
                        resolved_prereqs.append(p)

                # Cross-batch (real-id) prereqs must be in the batch's own lane. Intra-batch
                # $-symbols resolved above all point at tickets created in this same lane, so
                # only EXISTING cross-lane ids are rejected (same-lane invariant).
                api._assert_prereqs_same_lane(
                    project, resolved_prereqs, stream.id if stream else None
                )

                ticket = api._create_ticket_with_unique_id(
                    project,
                    stream,
                    type='feature',
                    status='ready',
                    prerequisites=resolved_prereqs,
                    what_to_do=t.what_to_do,
                    acceptance_criteria=t.acceptance_criteria,
                    notes=api._notes_with_guardrail(t.notes, t.what_to_do, t.acceptance_criteria),
                    conversation_id=form.conversation_id,
                    # Provenance: the plan AND the revision that was approved. The pair is what
                    # the claim path checks — a plan_id alone would point at bytes that have
                    # since moved, which is exactly the "runner executes what nobody blessed"
                    # hole council precondition #3 closes.
                    plan_id=plan.message_id if plan else '',
                    built_from_revision=plan.built_revision if plan else None,
                )
                # Register the real id AFTER creation so later tickets resolve the id that
                # actually won the global PK (a retry may have bumped it past a cross-project race).
                if t.local_id:
                    symbol_to_real_id[t.local_id] = ticket.id
                created_by_idx[idx] = api._ticket_to_row(ticket)

    except Exception:
        # Imported here, not at module scope: this module binds `plans_mod` per-function
        # (see _claim_plan_for_build), so referencing it in a handler that never imported
        # it would raise NameError and swallow the caller's real error.
        from .. import plans as plans_mod

        if (
            plan is not None
            and not DevToolsTicket.objects.filter(project=project, plan_id=plan.message_id).exists()
        ):
            try:
                plans_mod.release_built(project, plan.message_id)
            except Exception:  # noqa: BLE001 — the ORIGINAL failure is what the caller is owed
                api.logger.warning(
                    'could not release the Build stamp on plan %s', plan.message_id, exc_info=True
                )
        raise

    # A key the workstream's chat wrote, beside the issue the workstream implements.
    if stream is not None:
        for t in form.tickets:
            key = (t.issue_key or '').strip()
            if issue_keys.KEY_SHAPE.fullmatch(key):
                issue_keys.relate(stream, key, request.user)
    # Return in original submission order for predictable UI
    return 200, [created_by_idx[i] for i in range(len(form.tickets))]
