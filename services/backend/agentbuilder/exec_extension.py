"""The extension's Build arc as workflow steps: queue and report.

`resolve_marks` IS GONE (2026-08-27, EVIDENCE_THROUGH_PLAN §2-4). The server-side
resolver pass is deleted from the arc — the coding agent resolves, riding the evidence
objective the queue step now writes — so the node type is registered as the same
`PassthroughExec` that `ask_questions` became on 2026-08-25: a definition saved before
today (including a customer's `customized` copy, which the template resync deliberately
skips) still runs, with the node passing its input forward and doing nothing. An
unregistered type would fail those graphs outright; a passthrough keeps them running
with the node doing what production now does anyway, which is nothing.

What remains here:

  * `queue_changes` — every mark becomes a PENDING ledger row and the whole build
    becomes ONE envelope ticket (`EXT-<build_id>`) carrying the evidence objective. An
    infrastructure failure (cannot mint the stream or the envelope) RAISES so the node
    goes red; a per-mark oddity never does (EVIDENCE_THROUGH_PLAN §4's status
    semantics).
  * `report_build` — composes the audit body and settles the build's status. Outcome
    shortfalls (marks not yet placed) are ledger states, not failures.

NODE TYPES, NEVER `ActionExec` CAPABILITIES. An unknown capability falls through to
`{'kind': 'skipped'}` and passes its input along, so a typo would make a Build silently
do nothing and report success. An unregistered node TYPE raises instead.
"""

import logging

logger = logging.getLogger('varic.agentbuilder')

# EMITTED ON EVERY `queue_changes` NODE, so it reaches the run's activity feed — this is
# CODE a human reads, not a comment. R187: the confident work must not sit behind a wait;
# the thing that waits is `await_tickets`, which is last.
_ORDER_NOTE = (
    'Queue before anything that waits: the queued work must not sit behind a '
    'gate or a runner wait (R187).'
)

#: Ledger states, in the order a human wants to hear them — the new outcome states
#: first, then the historical resolver-era decisions old builds still hold.
_DECISIONS = (
    'pending',
    'placed',
    'could_not_place',
    'no_outcome',
    'applied',
    'applied_flagged',
    'asked',
    'skipped',
)

# The config keys the queue step reads off its node. `branch` is the step's own
# delivery-branch override, ranked first by `extension_stream.delivery_base` — the same
# rank a resolve-node branch had. `apply_bands` died with the bands.
_ACT_KEYS = ('branch',)


def _opts(config, keys) -> dict:
    """The step's settings, blanks dropped so an empty field means "use the default"
    rather than "use the empty string"."""
    out = {}
    for key in keys:
        value = config.get(key)
        if value not in (None, '', []):
            out[key] = value
    return out


class ExtensionNodeError(Exception):
    """The step could not do its job — a missing or foreign build, or no build_id at all.

    Deliberately distinct from "the arc ran and its answer was FAILED": the first is a
    broken graph and must fail the node; the second is a legitimate outcome that must
    still reach the steps after it, because a build that failed is exactly when a human
    most needs telling.
    """


def _id_from(value) -> str:
    """A build id out of whatever the graph handed this step."""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return str(value.get('build_id') or '').strip()
    return ''


def build_id_from(config) -> str:
    """Where a step finds its build, in the order a user is likely to have meant it.

    THIS IS WHAT MAKES THE STEPS DRAGGABLE. `run_builder._translate` auto-binds a node's
    `input` to its single predecessor's WHOLE output, and every step here returns
    `build_id` — so a graph a user assembles by simply chaining the steps needs no
    configuration at all: the trigger payload carries `build_id`, each step passes it
    on, and `input` picks it up. Explicit config still wins, so a graph that names a
    build (a re-run of an old one) keeps working.
    """
    for key in ('build_id', 'source', 'input'):
        found = _id_from(config.get(key))
        if found:
            return found
    return ''


def _queued_ticket_ids(build) -> list:
    """Every ticket this build's marks were queued into, in queue order, deduplicated.

    One envelope per build now, so this is normally one id — but an answered question's
    amend ticket also lands here, and a waiter registers one callback per ticket.
    """
    from devtools.models import ExtensionVerdict

    seen: list = []
    for row in ExtensionVerdict.objects.filter(build=build).order_by('id'):
        if row.ticket_id and row.ticket_id not in seen:
            seen.append(row.ticket_id)
    return seen


def _build_for(project, ctx, *, claim=False):
    """Resolve this step's ExtensionBuild, scoped to the run's own project."""
    from devtools.extension import arc as extension_arc
    from devtools.models import ExtensionBuild

    build_id = build_id_from(ctx.config)
    if not build_id:
        raise ExtensionNodeError(
            'This step could not tell which build to work on. Connect it after a step that '
            'carries one, or set its "build_id" (e.g. {{ start.build_id }}).'
        )
    # SCOPED TO THIS RUN'S PROJECT. build_id is unique per project, not globally, and a
    # workflow must never be able to name a build belonging to somebody else's project.
    build = (
        ExtensionBuild.objects.filter(build_id=build_id, project=project)
        .select_related('project')
        .first()
    )
    if build is None:
        raise ExtensionNodeError(f'No extension build {build_id!r} in this project.')
    if claim:
        # The pipeline is claimed ONCE, by its first step. A re-entered run finds the claim
        # taken and reports the build's real state rather than paying for a second run —
        # which is what makes a resume safe.
        return build, extension_arc.claim(build)
    build.refresh_from_db()
    return build, True


def _counts(build) -> dict:
    from devtools.models import ExtensionVerdict

    counts = {d: 0 for d in _DECISIONS}
    for decision in ExtensionVerdict.objects.filter(build=build).values_list('decision', flat=True):
        if decision in counts:
            counts[decision] += 1
    return counts


class _ExtensionStep:
    """Shared plumbing: every step takes a build_id and reports on the same build."""

    type = ''
    label = ''
    config_schema: dict = {}

    def __init__(self, project):
        self.project = project

    @property
    def spec(self):
        from .contracts import NodeSpec, Port

        schema = {'build_id': {'type': 'string', 'required': False}}
        schema.update(self.config_schema)
        return NodeSpec(
            type=self.type,
            inputs=(Port(name='build_id', type='string'),),
            outputs=(Port(name='build_id', type='string'),),
            config_schema=schema,
        )


class QueueChangesExec(_ExtensionStep):
    """Every mark -> one PENDING ledger row; the whole build -> ONE envelope ticket.

    THE FIRST REAL STEP, so it also claims the build (the resolve node that used to
    claim is gone). A re-entered run finds the claim taken, re-reads the ledger, and
    spends nothing.
    """

    type = 'queue_changes'
    config_schema = {'branch': {'type': 'string'}}

    def run(self, ctx):
        from devtools.extension import arc as extension_arc

        build, fresh = _build_for(self.project, ctx, claim=True)
        if not fresh:
            ctx.emit({'kind': 'queue_changes', 'note': 'already claimed', 'status': build.status})
            return {
                'build_id': build.build_id,
                'queued': sum(_counts(build).values()),
                'ticket_ids': _queued_ticket_ids(build),
                're_entered': True,
            }
        # An infrastructure failure inside queue_step RAISES on purpose: the node goes
        # red, which is EVIDENCE_THROUGH_PLAN §4's status rule for whole-build facts.
        out = extension_arc.queue_step(build, _opts(ctx.config, _ACT_KEYS))
        # THE TICKET IDS ARE AN OUTPUT, not an internal detail. A step that queues work and
        # does not say what it queued cannot be waited on by anything.
        out['ticket_ids'] = _queued_ticket_ids(build)
        ctx.emit({'kind': 'queue_changes', **out, 'note': _ORDER_NOTE})
        logger.info(
            'queue step: build %s -> %s mark(s) on envelope %s',
            build.build_id,
            out['queued'],
            out.get('ticket_id'),
        )
        return {'build_id': build.build_id, 're_entered': False, **out}


class ReportBuildExec(_ExtensionStep):
    """Compose the audit body, settle the build's status, and say what happened.

    THE PR URL IS NOT AVAILABLE HERE and must not be faked. The queue step created the
    envelope; the RUNNER opens the pull request on its own clock, after this has
    returned. The summary says what was queued, which is what is actually known now.
    """

    type = 'report_build'

    def run(self, ctx):
        from devtools.extension import arc as extension_arc
        from devtools.models import ExtensionBuild

        build, _ = _build_for(self.project, ctx)
        out = extension_arc.report_step(build)
        counts = _counts(build)
        marks = sum(counts.values())
        summary = _summary(build, marks)
        ctx.emit({'kind': 'report_build', 'status': out['status'], 'marks': marks})
        return {
            'build_id': build.build_id,
            'status': out['status'],
            'ok': build.status == ExtensionBuild.Status.DONE,
            'marks': marks,
            'pending': counts['pending'],
            'placed': counts['placed'],
            'could_not_place': counts['could_not_place'],
            'no_outcome': counts['no_outcome'],
            'failure_reason': build.failure_reason,
            'summary': summary,
        }


def _summary(build, marks: int) -> str:
    """One sentence a human reads in Slack. Says what was QUEUED, never that a PR exists —
    the runner opens that afterwards and this step cannot know its URL."""
    from devtools.models import ExtensionBuild

    if build.status == ExtensionBuild.Status.FAILED:
        return build.failure_reason or 'Varic could not queue this build. Nothing was changed.'
    if not marks:
        return 'Varic found nothing to change in this build.'
    return (
        f'Varic queued {marks} mark{"" if marks == 1 else "s"} into one coding run — '
        'every mark ends as a commit or a stated reason, never a silent skip.'
    )
