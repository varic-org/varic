"""LaunchRunExec — lifted out of run_builder.py (2026-08-21 file-size paydown).

Reaches run_builder-level helpers through `rb` (see rb_ns.py): the tests patch
names on the run_builder module, and a by-value import would freeze them at
import time and leave those patches invisible.
"""

from devtools import branch_naming  # leaf module (imports `re`): no cycle, no models

from .agent_tools import (
    _TOOL_FILE_LIMIT,  # noqa: F401  (re-exported: read by the suite)
    MAX_TOOL_CALLS_PER_STEP,  # noqa: F401  (re-exported: read by the suite)
)

# Not `rb.NodeSpec`: a class body runs at import, where `rb` is a cycle.
from .contracts import NodeSpec
from .helpers import (
    _text_of,
)
from .llm import (
    _AGENT_DEFAULT_MODEL,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _AGENT_REVIEW_DEFAULT,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _CLASSIFY_MODEL,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _match_label,  # noqa: F401  (re-exported: the suite reaches it through this module)
)
from .rb_ns import rb

# Nodes that park on a MACHINE — the runner — rather than on a human, so nothing in the UI
# may settle them. Named as a set rather than compared one type at a time because that is
# how the guard drifted: `api_workflow_trigger` refused `launch_run` by literal, and when
# `await_tickets` arrived as the second such node the guard silently did not cover it. The
# damage is worse than a premature resume — settling by hand bypasses the exactly-once CAS
# on AWAITING_APPROVAL -> DONE, leaving every WorkflowRunCallback PENDING with no parked
# node to find, so the runner's real completions land on nothing.
MACHINE_PARKED_NODE_TYPES = frozenset({'launch_run', 'await_tickets'})


class LaunchRunExec:
    """Launches a coding Run and parks the workflow until it finishes.

    Creates a queued devtools ticket (the runner claims it on its own clock — the
    runner stays an opaque Run, never an inline node), writes a WorkflowRunCallback
    correlating ticket → this run+node, then raises PauseSignal. The resume comes
    out-of-band: devtools.complete_job enqueues resume_workflow_from_run when the
    Run flips terminal, which flips this NodeRun to DONE with outputs
    {pr_url, branch, run_status, ticket_id} — the fields downstream nodes bind to.

    The objective comes from cfg `objective`, falling back to the upstream input
    text (so `llm → launch_run` needs no config, mirroring ActionExec's body
    default). One ticket per execution; ticket ids are WF-<run_id>-<n>.
    """

    spec = NodeSpec(type='launch_run')

    def __init__(self, project):
        self.project = project

    def run(self, ctx):
        from django.db.models import Q

        # lazy: heavy module, avoid import cycle
        from devtools import issue_keys
        from devtools.api import _assert_run_allowed, _branch_taken
        from devtools.models import DevToolsHarness, DevToolsTicket, RunSession

        from .models import WorkflowRunCallback

        objective = (ctx.config.get('objective') or '').strip()
        if not objective:
            inp = ctx.config.get('input')
            objective = (_text_of(inp) if inp else '').strip()
            if objective in ('null', '{}', '[]'):  # _summarize()'s empty-input artifacts
                objective = ''
        if not objective:
            raise ValueError(
                'launch_run needs an objective (set one on the node, '
                'or feed it text from an upstream node)'
            )
        # Notes: extra context the node author supplies, appended to the objective so the
        # coding agent sees it. Bindable ({{ }}) upstream; here it's already resolved text.
        notes = (ctx.config.get('notes') or '').strip()
        if notes:
            objective = f'{objective}\n\nNotes:\n{notes}'

        # Delivery override (node-owned, wins over the project default). {mode, base_branch}.
        mode, base_branch = rb._parse_delivery(ctx.config.get('delivery'))
        # Harness override (node-owned, wins over the project default — same ownership
        # pattern as delivery). cfg `harness` = a harness id; '' ⇒ project default.
        # Validated BEFORE any side effect (ticket/session) so a stale id fails honestly.
        harness_id = (ctx.config.get('harness') or '').strip()
        harness = None
        if harness_id:
            harness = DevToolsHarness.objects.filter(
                Q(is_builtin=True) | Q(owner=ctx.run.owner), pk=harness_id
            ).first()
            if harness is None:
                raise ValueError(
                    f'unknown harness {harness_id!r} — pick one of your '
                    'harnesses from Settings, or clear it for the project default'
                )
        # The implementing issue: the node's `issue_key` (bindable — `{{ <create_issue>.key }}`),
        # else what the trigger chose (a Slack thread's key, or "create a new issue").
        chosen = ctx.run.trigger_payload or {}
        raw_key = (ctx.config.get('issue_key') or chosen.get('issue_key') or '').strip()
        try:
            issue_key = issue_keys.clean_key(raw_key) if raw_key else ''
        except branch_naming.InvalidTemplateError as exc:
            raise ValueError(f'issue_key {raw_key!r}: {exc}') from None
        create_issue = not issue_key and bool(chosen.get('create_issue'))
        _assert_run_allowed(self.project)  # same gate as every UI run-creation path

        run = ctx.run
        seq = WorkflowRunCallback.objects.filter(workflow_run=run).count() + 1
        ticket = DevToolsTicket.objects.create(
            id=f'WF-{run.id}-{seq}',
            agent='general',
            type='feature',
            status=DevToolsTicket.Status.QUEUED,  # queued directly — no UI ready→queued hop
            what_to_do=objective,
            acceptance_criteria=[],
            notes=f'Created by workflow run #{run.id} (launch_run node {ctx.node_id!r}).',
            owner=run.owner,
            project=self.project,
        )
        # Delivery must reach the runner via the claim. next_job_v2 reads base_branch (the WORK
        # branch), delivery_mode, and delivery_base_branch (the fork/PR base) off the ticket's
        # session — so carry them on a dedicated single-ticket lane whenever the node's delivery
        # differs from "PR into the project default" (a plain default run stays in the General
        # lane, unchanged). The WORK branch is a cleanly-named fresh branch (not the internal
        # runner/stream-<id> lane name); the runner forks it off `base_branch` (below) and,
        # in PR mode, opens the PR into that base. R11 branch-fidelity.
        # An issue needs a lane of its own: it is the workstream's, and names its branch.
        if (
            base_branch
            or mode != self.project.delivery_mode
            or harness is not None
            or issue_key
            or create_issue
        ):
            from devtools import branch_claim, tracker_agents

            # The tracker is asked before the workstream exists: no network call sits between
            # creating it and storing its branch.
            found, note = tracker_agents.prepare(
                self.project, issue_key, create_issue, objective.split('\n', 1)[0][:200], objective
            )
            session = RunSession.objects.create(
                owner=run.owner,
                project=self.project,
                status=RunSession.Status.ACTIVE,
                auto_close=True,
                name=f'wf-{run.id}-{ctx.node_id}',
                delivery_mode=mode,
                delivery_base_branch=base_branch,  # '' ⇒ project default
                harness=harness,  # None ⇒ claim resolves the project default
            )
            note = tracker_agents.give(session, issue_key, found, note)
            if note:
                ctx.emit({'kind': 'issue', 'note': note})
            # Named off the objective's first line; `wf<run>-<seq>` keeps two nodes apart.
            branch_claim.store(
                session,
                lambda: branch_naming.mint_branch(
                    objective,
                    f'wf{run.id}-{seq}',
                    f'codeagent/{ticket.id.lower()}',
                    template=issue_keys.naming(self.project).branch_template,
                    target=base_branch or self.project.default_branch,
                    taken=lambda b: _branch_taken(self.project, b),
                    issue=issue_keys.key_of(session),
                ),
            )
            ticket.stream = session
            ticket.save(update_fields=['stream'])
        WorkflowRunCallback.objects.create(
            workflow_run=run,
            node_id=ctx.node_id,
            ticket=ticket,
            delivery_mode=mode,
            delivery_base_branch=base_branch,
        )
        ctx.emit(
            {
                'kind': 'launch_run',
                'ticket_id': ticket.id,
                'delivery_mode': mode,
                'base_branch': base_branch,
                'harness': harness_id,
            }
        )
        # Park. NOT a human gate: approve_gate_endpoint refuses to settle this node;
        # the runner's completion (or the TTL reaper) is what un-parks the run.
        raise rb.PauseSignal(
            [
                {
                    'summary': f'Coding run launched — ticket {ticket.id}: {objective[:150]}',
                    'blast_radius': 'reversible',
                    'integration': 'runner',
                    'capability': 'launch_run',
                    'params': {'ticket_id': ticket.id},
                }
            ]
        )


class AwaitTicketsExec:
    """Wait for tickets somebody else queued, and publish the pull request they became.

    THE GENERAL FORM OF A WAIT THAT `launch_run` ONLY DOES FOR ITS OWN TICKET. `launch_run`
    creates one ticket and parks on it; this parks on tickets it did not create. Any graph
    that queues work can therefore wait for the delivery of that work — the extension's
    Build is the first such graph, not the only shape this fits.

    IT TAKES `ticket_ids`, and that is what makes it reusable rather than a Pointer step in
    a general costume: wire it after anything that publishes ticket ids
    (`{{ queue.ticket_ids }}`), or leave it blank and it falls back to the queued tickets of
    the `build_id` flowing through — which is what the default Pointer graph does, so that
    graph still carries no bindings at all.

    NOTHING TO WAIT FOR IS NOT AN ERROR. No ids and no build, or a build that queued
    nothing, returns immediately with an empty `pr_url`. Parking on a delivery that was
    never dispatched is how a run waits until the reaper kills it.

    Resumed by `tasks.resume_workflow_from_run`, the same function `launch_run` resumes
    through — it fills `pr_url`, `branch` and `run_status` into this node's outputs when the
    coding Run flips terminal. One mechanism, two callers.
    """

    type = 'await_tickets'
    label = 'Wait for tickets'

    def __init__(self, project):
        self.project = project

    @property
    def spec(self):
        from .contracts import NodeSpec, Port

        return NodeSpec(
            type=self.type,
            inputs=(Port(name='ticket_ids', type='string'),),
            outputs=(Port(name='pr_url', type='string'),),
            config_schema={
                'ticket_ids': {'type': 'string', 'required': False},
                'build_id': {'type': 'string', 'required': False},
            },
        )

    def _ids(self, ctx) -> list:
        """Ticket ids from the node's own config, however the graph spelled them."""
        raw = ctx.config.get('ticket_ids')
        if isinstance(raw, str):
            raw = [part.strip() for part in raw.split(',')]
        if not isinstance(raw, list):
            return []
        out: list = []
        for value in raw:
            text = str(value).strip()
            if text and text not in out:
                out.append(text)
        return out

    def _ids_from_build(self, ctx) -> list:
        """The fallback: the queued tickets of the build flowing through this graph."""
        from devtools.models import ExtensionBuild

        from .exec_extension import _queued_ticket_ids, build_id_from

        build_id = build_id_from(ctx.config)
        if not build_id:
            return []
        build = ExtensionBuild.objects.filter(build_id=build_id, project=self.project).first()
        return _queued_ticket_ids(build) if build is not None else []

    def run(self, ctx):
        from devtools.models import DevToolsTicket, Run

        from . import rb_loop as rb
        from .models import WorkflowRunCallback

        ids = self._ids(ctx) or self._ids_from_build(ctx)
        # SCOPED TO THIS RUN'S PROJECT. A graph must not be able to name a ticket belonging
        # to somebody else's project and learn when it was delivered.
        ids = list(
            DevToolsTicket.objects.filter(id__in=ids, project=self.project).values_list(
                'id', flat=True
            )
        )
        if not ids:
            ctx.emit({'kind': 'await_tickets', 'waiting': 0, 'pr_url': ''})
            return {'pr_url': '', 'waiting': 0, 'ticket_ids': []}
        # NOTHING LEFT TO WAIT FOR IS THE SAME AS NOTHING TO WAIT FOR. The runner polls on
        # its own clock and `queue_changes` makes a ticket claimable two nodes before this
        # one registers anything, so a ticket can be delivered before the callback that
        # waits for it exists — and its resume already came and went. Parking on that is
        # parking until the reaper.
        settled = _settled(ids)
        if not set(ids) - set(settled):
            done = _outcome(ids)
            ctx.emit({'kind': 'await_tickets', 'waiting': 0, 'pr_url': done['pr_url']})
            status = Run.Status.FAILED if Run.Status.FAILED in settled.values() else Run.Status.DONE
            return {**done, 'waiting': 0, 'run_status': status}
        for ticket_id in ids:
            WorkflowRunCallback.objects.create(
                workflow_run=ctx.run, node_id=ctx.node_id, ticket_id=ticket_id
            )
        ctx.emit({'kind': 'await_tickets', 'waiting': len(ids), 'ticket_ids': ids})
        # Park. NOT a human gate: `approve_gate_endpoint` refuses to settle a node parked
        # this way; the runner's completion (or the TTL reaper) un-parks the run.
        raise rb.PauseSignal(
            [
                {
                    'summary': f'Waiting for the runner to deliver {len(ids)} ticket(s)',
                    'blast_radius': 'reversible',
                    'integration': 'runner',
                    'capability': 'await_tickets',
                    'params': {'ticket_id': ids[0], 'ticket_ids': ids},
                }
            ]
        )


def _settled(ticket_ids) -> dict:
    """`{ticket_id: run_status}` for the tickets whose coding Run is already terminal.

    THE ANSWER FOR THEM HAS ALREADY BEEN GIVEN, and nobody is going to give it again:
    `resume_workflow_from_run` is enqueued once per RUN, when that Run flips terminal, and
    `complete_job` only enqueues it at all if a PENDING callback for one of its tickets
    exists at that moment. A ticket delivered before its callback was written therefore
    leaves a callback nothing will ever fire.

    Keyed on the RUN, not the RunJob, for the same reason: a finished job under a
    still-running Run is still going to produce a resume, so it is genuinely in flight.
    """
    from devtools.models import Run, RunJob

    return dict(
        RunJob.objects.filter(
            ticket_id__in=ticket_ids, run__status__in=(Run.Status.DONE, Run.Status.FAILED)
        ).values_list('ticket_id', 'run__status')
    )


def _outcome(ticket_ids) -> dict:
    """The delivery of a whole wait: first `pr_url`/`branch`, plus the plural forms."""
    from devtools.models import RunJob

    pr_urls: list = []
    branches: list = []
    jobs = RunJob.objects.filter(ticket_id__in=ticket_ids).select_related('run', 'ticket')
    for job in jobs.order_by('ticket_id', 'id'):
        url = ((job.run.pr_url if job.run_id else '') or job.pr_url or '').strip()
        if url and url not in pr_urls:
            pr_urls.append(url)
        branch = (job.ticket.runner_branch or '').strip()
        if branch and branch not in branches:
            branches.append(branch)
    return {
        'pr_url': pr_urls[0] if pr_urls else '',
        'pr_urls': pr_urls,
        'branch': branches[0] if branches else '',
        'branches': branches,
        'ticket_ids': sorted(ticket_ids),
    }


def wait_outcome(cb, run, ticket):
    """`(still_waiting, delivered)` for the node parked on `cb`'s ticket.

    THE OTHER HALF OF `AwaitTicketsExec`. That node registers one callback per ticket
    under ONE `node_id`, and `resume_workflow_from_run` claims callbacks one at a time —
    so without this, "the runner delivered" meant "ONE of the tickets was delivered": the
    node published whichever Run happened to land first, and every later callback found no
    parked NodeRun and continued silently. Tickets split across Runs routinely (the runner
    batches only disjoint-file tickets), so this was the normal case, not the edge.

    `still_waiting` is True while a sibling callback of the same node is waiting on work
    that is STILL RUNNING — PENDING alone is not that, see `_settled`. A FAILED coding run
    never waits: the answer cannot change, and the alternative is parking until the 2h
    reaper for a node that is already lost.

    `delivered` is the AGGREGATE. `pr_url`/`branch` keep the single-ticket contract
    byte-for-byte — `launch_run` registers exactly one callback and reads the same values
    it always did — and the plural keys carry the whole wait for a graph that wants it.
    """
    from devtools.models import Run

    from .models import WorkflowRunCallback

    siblings = WorkflowRunCallback.objects.filter(
        workflow_run_id=cb.workflow_run_id, node_id=cb.node_id
    )
    pending = set(
        siblings.filter(state=WorkflowRunCallback.State.PENDING).values_list('ticket_id', flat=True)
    )
    if pending - set(_settled(pending)) and run.status != Run.Status.FAILED:
        return True, {}
    delivered = _outcome(list(siblings.values_list('ticket_id', flat=True)))
    return False, {
        **delivered,
        'pr_url': delivered['pr_url'] or (run.pr_url or ''),
        'branch': delivered['branch'] or ticket.runner_branch,
    }
