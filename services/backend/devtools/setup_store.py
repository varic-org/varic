"""One address for the setup row: who holds the run, and what may be written down.

Two callers, and that is the whole reason this is not in a route. `POST /setup/record/` writes
what a person watched; `POST /host/work/<id>/result/` writes what a BOX did while nobody
watched. Both must refuse the same things, and the unattended path is exactly the one where a
laxer near-copy would never be noticed: an unverified run, a runbook with no end check, or a
password in a command would all have gone down on it.

It is a plain module rather than an `api.<helper>`, because the lease sweeper is a celery task
that writes the same row and must not need ninja to run.

**The claim is a conditional UPDATE, never a read-then-write.** `/setup/capture/` used to
clone and enqueue with no claim at all, so a double press started two containers. The claim
below loses on the database, which is the only place two web workers can both be looking.

**The lease is READ, not just written.** A worker SIGKILLed at celery's hard limit, OOMed, or
restarted by a deploy never reaches `release()`, and the first cut left that row `running`
with a lease nothing consulted -- so the project said "already running" forever, with a
spinner over a run that did not exist. `claim()` now treats an expired lease as free, and
`status_extras()` flips an expired `running` to `failed` as it reads (a lazy sweeper), so the
page heals on its next poll without a beat task.
"""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import ProjectSetupRecipe

RunState = ProjectSetupRecipe.RunState

#: How long a claim stays believable without the box saying anything. Every H4 post pushes it
#: out (`touch`), and a conversation waiting for the person still posts, so this bounds a SILENT
#: box, not a run: a live conversation lasts until it pauses (30 minutes idle) or is stopped.
#: Kept above the box's old wall (`host_agent.work.WALL_S`); `test_setup_store` pins that.
#:
#: It is the OUTER of two leases. `host_work.LEASE_S` (10 min) covers the box itself and is
#: extended on every beat; this one covers the project row. The box's is shorter on purpose:
#: a box that stopped answering is reclaimed while the row it was working on is still held.
RUN_LEASE_S = 20 * 60 + 300

#: Said to the second caller, in the same words the local plane uses
#: (`orchestrator.setup_session.ALREADY_RUNNING`) minus its desktop-only second half -- there is
#: no other Varic window to go and look in when the run is on a server.
ALREADY_RUNNING = (
    'Setup is already running for this project. Wait for it to finish before starting another.'
)

#: The deployment's sandbox is off. Said to a person, in `/setup/status/` and in
#: `/setup/capture/`.
#:
#: It does NOT end "a teammate on their own machine can do it today". A desktop pointed at a
#: cloud project reads this exact sentence through the proxy, and a local capture of a cloud
#: project is not a thing that exists. A refusal must not name an escape that is closed.
CAGE_OFF = (
    'Working out how to run a project means running it in a sandbox, and this deployment has '
    'that sandbox switched off. Whoever runs this varic can switch it on; until then there is '
    'nothing here to press.'
)

#: The box's run ended without an answer. The underlying error is in that box's journal,
#: never here: it is a stack-trace fragment, and a person cannot act on
#: "no such file or directory".
RUN_STOPPED = (
    'Varic was working this out and the run stopped before it finished. Nothing was saved.'
)

#: The Stop button, and nothing else -- the laptop's sentence (`setup_session.STOPPED`).
STOPPED = 'Varic stopped setting this project up because you pressed Stop.'

#: The lease ran out with no word from the box: the run passed twenty minutes without landing.
TIMED_OUT = 'This run passed twenty minutes, so varic stopped it. Nothing was saved.'


#: The `run_detail` keys a conversation keeps across its runs (`queued`: said while a Stop landed).
_CONVERSATION = ('transcript', 'digest', 'queued', 'autonomy', 'folder_branch', 'repo_image')
#: What a claim keeps from the last run: settings of the project, not of a run.
_REMEMBERED = ('autonomy', 'folder_branch', 'repo_image')


class SetupRefused(Exception):
    """A write that broke one of the rules. Carries the sentence shown to the person.

    An exception rather than a returned string because both callers must be unable to ignore
    it, and they surface it differently: `/setup/record/` turns it into a 400,
    `/host/work/<id>/result/` into a failed run with the same sentence on the row.
    """


# -- the run ---------------------------------------------------------------------------------


def _held(now) -> Q:
    """A claim that is still believable: running, with a lease that has not run out."""
    return Q(run_state=RunState.RUNNING, run_lease_expires_at__gt=now)


def deleted(project) -> bool:
    """The project was deleted (soft) -- by this very request or since: a setup that finishes
    after that writes nothing for it."""
    from .models import Project

    return Project.objects.filter(pk=project.pk, deleted_at__isnull=False).exists()


def claim(project, origin: str = 'manual', detail: dict | None = None) -> bool:
    """Take the project's one run slot. False means someone else still holds it.

    `detail` starts the run's `run_detail`: a message that continues a conversation carries
    its transcript and digest (`setup_inbox.opening`); a fresh auto-try starts empty.

    The `get_or_create` is not the claim -- the `exclude(...).update(...)` is, and it is one
    statement, so two web workers racing produce one winner and one False. A `running` row
    whose lease has expired is claimable: nothing is going to release it.
    """
    with transaction.atomic():
        row, _ = ProjectSetupRecipe.objects.get_or_create(project=project)
    kept = {k: v for k, v in (row.run_detail or {}).items() if k in _REMEMBERED}
    now = timezone.now()
    return bool(
        ProjectSetupRecipe.objects.filter(project=project)
        .exclude(_held(now))
        .update(
            run_state=RunState.RUNNING,
            run_origin=origin,
            run_started_at=now,
            run_ended_at=None,
            run_reason='',
            run_blocked=False,
            run_detail={**kept, **dict(detail or {})},
            run_lease_expires_at=now + timedelta(seconds=RUN_LEASE_S),
            updated_at=now,
        )
    )


def touch(project) -> None:
    """Push the project row's lease out, because the BOX said it is still working.

    The row's lease was sized to celery's soft limit; the run now happens on a machine
    Django is not watching, and the only news of it is `POST /host/work/{id}/progress/`.
    Without this a capture longer than `RUN_LEASE_S` would be failed on read by `_sweep`
    while the box was still running it -- the page giving up on a live run.

    Conditional on `running`: a row that already ended must not be resurrected by a late
    post from a box that has not noticed yet.
    """
    now = timezone.now()
    ProjectSetupRecipe.objects.filter(project=project, run_state=RunState.RUNNING).update(
        run_lease_expires_at=now + timedelta(seconds=RUN_LEASE_S), updated_at=now
    )


def release(
    project, *, state: str, reason: str, blocked: bool = False, detail: dict | None = None
) -> None:
    """Give the slot back, NAMING how it ended.

    `reason` is never defaulted. The local plane learned that the hard way: releasing with
    `done` and no reason filed a run that died on "this project has no Claude connection" as a
    success with nothing to say, and the page -- correctly -- printed nothing at all for it.

    `blocked` marks a wall a retry cannot move, so the surface can offer something that helps
    instead of a Try-again that re-spends twenty minutes to reach the same place. `detail` is
    the run's own answer -- what blocked it, why it is partial, which credential paid -- kept
    whole so the terminal frame can render it instead of a tautology.
    """
    now = timezone.now()
    # get_or_create FIRST. A release that writes nothing is a run with no record, and the
    # page then has nothing to read but the absence -- which is indistinguishable from a
    # run that never started. The attended path always claims first and so always has a row;
    # the BOX path can reach here on a unit whose project row was swept away underneath it.
    with transaction.atomic():
        row, _ = ProjectSetupRecipe.objects.get_or_create(project=project)
    # The conversation outlives the run: its transcript and digest are what the next message
    # continues and what a reload rebuilds, so an ending never drops them.
    kept = {k: v for k, v in (row.run_detail or {}).items() if k in _CONVERSATION}
    ProjectSetupRecipe.objects.filter(project=project).update(
        run_state=state,
        run_origin='',
        run_ended_at=now,
        run_reason=reason,
        run_blocked=blocked,
        run_detail={**kept, **(detail or {})},
        run_lease_expires_at=None,
        updated_at=now,
    )


def note_end(project, why: str) -> None:
    """End the conversation's transcript on the server's sentence: a reload rebuilds the thread
    from it, and with no `why` the page falls back to "You stopped setup"."""
    with transaction.atomic():
        row = ProjectSetupRecipe.objects.select_for_update().filter(project=project).first()
        if row is None or not (row.run_detail or {}).get('transcript'):
            return
        history = [*row.run_detail['transcript'], {'kind': 'state', 'state': 'stopped', 'why': why}]
        row.run_detail = {**row.run_detail, 'transcript': history}
        row.save(update_fields=['run_detail', 'updated_at'])


def _sweep(row) -> None:
    """Flip a `running` row whose lease has run out to `failed`, in place and in the database.

    Conditional on the lease in the UPDATE too, so a worker that releases in the same instant
    wins and this writes nothing.
    """
    now = timezone.now()
    if row.run_state != RunState.RUNNING or (
        row.run_lease_expires_at is not None and row.run_lease_expires_at > now
    ):
        return
    flipped = (
        ProjectSetupRecipe.objects.filter(pk=row.pk, run_state=RunState.RUNNING)
        .exclude(run_lease_expires_at__gt=now)
        .update(
            run_state=RunState.FAILED,
            run_origin='',
            run_ended_at=now,
            run_reason=TIMED_OUT,
            run_blocked=False,
            run_lease_expires_at=None,
            updated_at=now,
        )
    )
    if flipped:
        row.run_state = RunState.FAILED
        row.run_origin = ''
        row.run_ended_at = now
        row.run_reason = TIMED_OUT
        row.run_blocked = False
        row.run_lease_expires_at = None


def status_extras(row) -> dict:
    """The run half of `/setup/status/`, in the shape the local plane already returns.

    Keys are OMITTED rather than emptied when there is nothing to say: `running_origin` is
    'auto' or 'manual' and an empty string is neither. The surface is written against that.
    Reading is also where a dead run is noticed (`_sweep`), so a stuck spinner lasts one poll.
    """
    out: dict = {'running': False}
    if row is None:
        return out
    _sweep(row)
    if row.run_state == RunState.RUNNING:
        out['running'] = True
        if row.run_origin:
            out['running_origin'] = row.run_origin
        # Always a capture here. A cloud project has no long-lived machine to replay into,
        # so `/setup/run/` refuses and 'replay' is not a state this plane can be in.
        out['running_kind'] = 'capture'
        if row.run_started_at:
            out['running_since'] = row.run_started_at.isoformat()
        return out
    if row.run_state != RunState.IDLE:
        out['last_attempt'] = {
            'state': row.run_state,
            'reason': row.run_reason or '',
            'at': row.run_ended_at.isoformat() if row.run_ended_at else '',
            'origin': '',
            # A wall, not a failure: the surface paints these differently and must not offer
            # a Try-again that arrives at the identical place.
            'blocked': bool(row.run_blocked),
        }
    # The questions the last run left open, until a press answers or skips them: that press
    # claims the slot, and the claim clears `run_detail`.
    asks = (row.run_detail or {}).get('asks')
    if asks:
        out['asks'] = list(asks)
    return out


# -- the write, and the rules it enforces ----------------------------------------------------


def record(
    project,
    *,
    runbook: str,
    plan: dict,
    verified: bool,
    partial: bool = False,
    by=None,
    machine: dict | None = None,
    commit: str = '',
) -> ProjectSetupRecipe:
    """Save a runbook a capture produced. Raises `SetupRefused` rather than writing a lie.

    The rules, each with the failure it was written for:

    * **There has to be a runbook.** The local route refused an empty one; the proxy bypassed
      that refusal and this writer had none, so an empty runbook could land here.
    * **R370 -- only what was seen to work.** A run that did not finish is not a setup, and
      "record anyway" must be unreachable even by calling the API directly.
    * **Something has to define working.** A setup whose plan carries no end check cannot be
      re-checked later, so there would be no way to tell whether it still worked.
    * **Nothing that must never be recorded.** `setup_core.store.offending_commands` reads both
      halves -- a password pasted into a command and the same password quoted in the prose.

    `machine` is where the run happened (`orchestrator.setup_cage.summary` plus the agent's
    own note about the machine); a person's Record press has none and gets the bare fact.
    """
    if not (runbook or '').strip():
        raise SetupRefused('There is no runbook to record.')
    if not (verified or partial):
        raise SetupRefused('varic only records a setup it has seen work. This one did not finish.')
    plan = plan or {}
    if not [c for c in (plan.get('end_check') or []) if isinstance(c, dict)]:
        raise SetupRefused(
            'varic will not record this: nothing in it defines what working means for this '
            'project, so there is no way to tell later whether it still does.'
        )
    from setup_core import store as recipe_store

    leaks = recipe_store.offending_commands(plan.get('commands'), runbook or '')
    if leaks:
        raise SetupRefused(
            'this setup was not saved, because it carries something varic must never record: '
            + '; '.join(leaks)
        )
    with transaction.atomic():
        return _write(project, runbook, plan, verified, by, machine, commit)


def _write(project, runbook, plan, verified, by, machine, commit) -> ProjectSetupRecipe:
    from .models import Project

    # Locks the project row: a delete in flight finishes first, and then nothing is written.
    if (
        not Project.objects.select_for_update()
        .filter(pk=project.pk, deleted_at__isnull=True)
        .exists()
    ):
        raise SetupRefused('The project was deleted, so nothing was saved.')
    row, _ = ProjectSetupRecipe.objects.get_or_create(project=project)
    row.runbook = runbook or ''
    row.plan = plan
    row.verified_status = (
        ProjectSetupRecipe.VerifiedStatus.OK
        if verified
        else ProjectSetupRecipe.VerifiedStatus.NEVER
    )
    row.verified_at = timezone.now()
    row.verified_by = by
    # Where it ran, not which box. A cloud capture's container is thrown away at the end of
    # the run, so the image and runtime are all a replay could ever match against.
    row.verified_machine = dict(machine) if machine else {'where': 'cage'}
    # What it ran against, so "does it still work" can be asked of a later commit.
    row.verified_commit = commit or None
    row.save()
    return row
