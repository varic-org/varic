"""Chrome extension build submission — accept-then-work (memo §2.2).

ACCEPT-THEN-WORK is the whole design. The handler does four cheap things — resolve the
origin to a project, run the early rejects, persist the packet verbatim, split it into
route work items — and hands back a build_id before any agent runs. That is what makes
"the laptop slept" a non-event rather than a lost build.

`router` IS api.py's router, so importing this module registers the routes; api.py
imports the split modules last and that import order is the route-registration order.
"""

import logging
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from core import background

from .. import api
from ..credresolve import has_github
from ..extension import assets as extension_assets
from ..extension import ingest as extension_ingest
from ..extension import tasks as extension_tasks
from ..extension.auth import ExtensionTokenAuth, resolve_origin
from ..extension.trace import trace
from ..models import ExtensionBuild, Project, RunnerToken
from ..schemas import ExtensionBuildAcceptedOut, ExtensionBuildStatusOut

router = api.router
logger = logging.getLogger('varic.devtools')

# THE DAILY BUILD CEILING IS GONE. It was removed outright after it stopped ordinary
# testing — no cap on extension builds, none on builds at all.
#
# What it was: OQ-7, a hard ceiling of 20 agent runs per project per day over a rolling 24h
# window, enforced at accept with a 429. What it was FOR: a spend ceiling — one accepted
# build is one agent run, and an agent run costs money on the project's own key. Nothing
# replaces it, so a project's spend on extension builds is now unbounded by this route.
# Recorded here rather than deleted silently, because the next person to ask "what stops a
# runaway loop from spending a customer's balance" deserves the answer, which is: nothing.
# Same discipline as preview.seed_build's SEED_LEASE: a lease older than this belonged to
# a worker that died, and is reclaimed rather than parking the build forever.
ENQUEUE_LEASE = timedelta(minutes=5)

# How stale a local project's runner check-in may be before the 202 carries a
# runner_offline warning. Liveness is RunnerToken.last_seen_at, stamped by
# RunnerTokenAuth with 5-minute coarsening — so 10 minutes means "missed two polls",
# not "one coarsened write behind".
RUNNER_OFFLINE_AFTER = timedelta(minutes=10)


def _reject(status: int, message: str):
    raise HttpError(status, message)


def _assert_extension_run_allowed(project) -> None:
    """The early rejects (memo §2.2). A twenty-minute agent run that ends with "no GitHub
    credential" is the worst available failure shape, and services/runner/main.py already
    demonstrates the correct instinct by hard-failing a creds-less cloud run rather than
    proceeding. These cost a millisecond at accept time.

    NOT `api._assert_run_allowed`: that gate is behind CREDENTIAL_RUN_GATE_ENFORCED,
    which is off by default so local dev and CI can run without an encryption key. A
    build submitted from a browser has no second chance to be told why nothing happened,
    so the credential check here is unconditional and checks only the one thing that is
    always required (a GitHub token) rather than the harness-provider matrix.

    The execution-mode reject is GONE (D-A1's pre-authorized reversal, 2026-08-29). It
    existed because a build accepted for a local project would strand — nothing on that
    plane would ever move it. The 24h extension reaper (`tasks_extension`) now owns the
    unclaimed case, and the local project's own varic-runner claims the envelope through
    the ordinary claim endpoints, so a local build is accepted like a cloud one. The
    credential 403 stays: a creds-less local run never pushes (runner/main.py hard-fails
    it), so accepting one would promise a PR that cannot exist.
    """
    # PRESENCE is the question here, and `has_github` is the presence question — it never
    # hands this endpoint a plaintext token, and it cannot raise on a box with no encryption
    # key (the resolver reads an unreadable secret as absent). That is the same intent the
    # old `github_token_enc` blob check had; what it could not do was see a token living in
    # an Integrations connection, which 403'd builds for projects that were fully connected.
    if not has_github(project):
        _reject(
            403,
            'This project has no GitHub credential, so nothing could be opened as a pull '
            'request. Add one in the project Credentials panel, then press Build again.',
        )
    # Twins-always (D4): a repo-less twin can hold a token, so the credential check
    # alone would 202 — and the run then silently produces no PR. Refuse honestly.
    if not (project.github_repo or '').strip():
        _reject(
            403,
            'This project has no GitHub repository connected, so nothing could be opened '
            'as a pull request. Add an `origin` remote to the project folder — the '
            'desktop app connects it automatically — then press Build again.',
        )


def _runner_offline_warning(project) -> dict | None:
    """A WARNING, never a reject: a local project whose runner has not checked in
    recently still gets its 202 — the build is queued and starts whenever varic-runner
    comes back (the 24h reaper is the backstop) — but the designer deserves to know NOW
    rather than after a day of silence. Cloud projects never warn here: their box's
    liveness is the box's business, not this token stamp's."""
    if project.execution_mode != Project.ExecutionMode.LOCAL:
        return None
    token = RunnerToken.objects.filter(project=project).first()
    if (
        token is not None
        and token.last_seen_at is not None
        and token.last_seen_at >= timezone.now() - RUNNER_OFFLINE_AFTER
    ):
        return None
    return {
        'code': 'runner_offline',
        'detail': (
            'This project runs on your own machine and its runner has not checked in '
            'recently. The build is queued and will start when varic-runner is running.'
        ),
    }


def _accepted(build) -> tuple[int, ExtensionBuildAcceptedOut]:
    return 202, ExtensionBuildAcceptedOut(
        build_id=build.build_id,
        status=build.status,
        routes=build.routes,
        warnings=build.warnings,
        poll=f'/api/devtools/extension/builds/{build.build_id}/',
    )


# 202 is the FIRST one in this backend — every other route returns 200/201/204 or raises.
# It is the honest code here: the response describes work that has been accepted and not
# performed, and a 200 would tell the extension the build is done.
@router.post(
    '/extension/builds/', auth=ExtensionTokenAuth(), response={202: ExtensionBuildAcceptedOut}
)
def submit_extension_build(request):
    """Ingest one evidence packet.

    The body is read as a RAW DICT rather than through a ninja Schema, deliberately —
    see the module docstring of `schemas/extension.py`. The envelope is validated by
    `extension_ingest.validate_envelope` against a short explicit list; everything else
    is stored exactly as received.
    """
    token = request.auth  # ExtensionToken — has .user, NOT .project
    raw = request.body
    try:
        # parse_packet, not json.loads: the depth bound has to be applied BEFORE the parse
        # (json.loads is what recurses) and NaN/Infinity have to be refused DURING it.
        packet = extension_ingest.parse_packet(raw)
        warnings = extension_ingest.validate_envelope(packet, len(raw))
    except extension_ingest.EnvelopeError as exc:
        raise HttpError(400, str(exc))

    trace(
        '01',
        'ingest.packet',
        build=packet.get('build_id'),
        origin=(packet.get('site') or {}).get('origin'),
        entries=len(packet.get('entries') or []),
        bytes=len(raw),
        user=token.user_id,
    )

    site = packet.get('site') or {}
    # The hint is threaded into resolution as a TIE-BREAK among the caller's own claims
    # on a private origin (resolve_origin's docstring says why that is selection, not
    # authorization). It stays a hint everywhere else — the mismatch warning below.
    hint = site.get('project_hint')
    resolved = resolve_origin(token.user, site.get('origin') or '', project_hint=hint)
    if resolved is None:
        # 404, NEVER 403 (api.py's house rule). A 403 would confirm that some project
        # somewhere claims this origin, which is exactly the tenant boundary this
        # endpoint is the front door to.
        raise HttpError(404, 'No project is connected to this site.')
    project, origin_row = resolved
    trace(
        '02',
        'ingest.resolved',
        build=packet.get('build_id'),
        project=project.id,
        plane=project.execution_mode,
        repo=project.github_repo or '(none)',
    )

    if hint is not None and str(hint) != str(project.id):
        # A HINT, never trusted. Logging the mismatch is the point: it is how a designer
        # marking up staging with the extension pointed at prod gets caught.
        logger.warning(
            'extension build project_hint mismatch: hint=%s resolved=%s origin=%s user=%s',
            hint,
            project.id,
            site.get('origin'),
            token.user_id,
        )
        warnings.append(
            {
                'code': 'project_hint_mismatch',
                'detail': f'This site is connected to project {project.id}.',
                'at': 'site.project_hint',
            }
        )

    key = str(packet['idempotency_key'])[:128]
    existing = ExtensionBuild.objects.filter(project=project, idempotency_key=key).first()
    if existing is not None:
        # A retry returns the SAME build_id and the SAME 202 — checked BEFORE the
        # ceiling, so a resubmitted build can never be refused for spend it already
        # accounted for.
        return _accepted(existing)

    _assert_extension_run_allowed(project)

    offline = _runner_offline_warning(project)
    if offline is not None:
        # FIRST, before the row is created: persisted with the rest (so "why did my
        # build warn?" stays answerable), and at index 0 because the panel renders
        # only warnings[0]'s detail in full — "your runner is off" must outrank a
        # project_hint mismatch without an extension release.
        warnings.insert(0, offline)

    routes = extension_ingest.split_routes(packet)
    if len(routes) > extension_ingest.MAX_ROUTES:
        _reject(
            400,
            f'This build covers {len(routes)} pages; the limit is '
            f'{extension_ingest.MAX_ROUTES}. One build becomes one pull request, and one '
            'spanning that many pages is not reviewable — split the marks and press Build '
            'more than once.',
        )

    page = packet.get('page') or {}
    build_id = str(packet['build_id'])[:64]
    try:
        with transaction.atomic():
            build = ExtensionBuild.objects.create(
                project=project,
                created_by=token.user,
                build_id=build_id,
                idempotency_key=key,
                # The NORMALIZED spelling, from the row we resolved — NOT the raw string.
                # Two reasons, one of which was a 500: the raw value carries the path, so
                # an origin with a 600-char path blew the varchar(500) at INSERT; and a
                # denormalization that spells the claim differently from
                # ProjectSiteOrigin.origin is a denormalization nobody can join on. The
                # raw string is still in `packet` verbatim, which is where the record is.
                origin=origin_row.origin[:500],
                page_url=page.get('url') or '',
                page_path=(page.get('path') or '')[:500],
                schema_envelope=(packet.get('schema') or {}).get('envelope') or 1,
                schema_client=((packet.get('schema') or {}).get('client') or '')[:40],
                packet=packet,
                packet_bytes=len(raw),
                warnings=warnings,
                routes=routes,
            )
    except IntegrityError:
        # TWO unique constraints can fire here — (project, idempotency_key) and
        # (project, build_id) — and this branch used to assume the first, so losing on the
        # second raised DoesNotExist on the re-fetch and returned a 500. Resolve by trying
        # both rather than by reading the constraint name out of the driver's diagnostics,
        # which is psycopg-specific and silently wrong on any other backend.
        build = ExtensionBuild.objects.filter(project=project, idempotency_key=key).first()
        if build is not None:
            # Lost the race against a concurrent submit of the same key. The unique
            # constraint IS the idempotency mechanism; this is the branch that makes it one.
            return _accepted(build)
        if ExtensionBuild.objects.filter(project=project, build_id=build_id).exists():
            # Same build_id, DIFFERENT idempotency key: not a retry, a collision. Note the
            # truncation above — two ids differing only past character 64 land here too,
            # which is the only way a well-behaved client reaches this message.
            _reject(
                409,
                f'Build id {build_id} is already used by another build in this project. '
                'Build ids must be unique per project and are compared on their first 64 '
                'characters.',
            )
        raise

    # Bind the pixels the packet NAMES. Upload came first, so a name that resolves is proof
    # the bytes are on disk; one that does not is a warning, never a refusal — a build whose
    # picture went missing still runs, text-only, and says so per mark.
    claimed, missing = extension_assets.claim_for_build(build, packet, token.user)
    if missing:
        warnings.append(
            {
                'code': 'asset_missing',
                'detail': (
                    f'{len(missing)} image(s) named by this build were not found, so those '
                    'marks run without a picture.'
                ),
                'at': 'assets',
            }
        )
        build.warnings = warnings
        build.save(update_fields=['warnings', 'updated_at'])
    trace(
        '02a',
        'ingest.assets',
        build=build.build_id,
        claimed=claimed,
        missing=len(missing),
    )
    trace(
        '03',
        'ingest.accepted',
        build=build.build_id,
        project=project.id,
        routes=len(routes),
        warnings=','.join(w.get('code', '?') for w in warnings) or 'none',
    )
    _enqueue_once(build)
    return _accepted(build)


@router.get(
    '/extension/builds/{build_id}/', auth=ExtensionTokenAuth(), response=ExtensionBuildStatusOut
)
def get_extension_build(request, build_id: str):
    """The `poll` URL the 202 hands out (docs: poll, not SSE).

    SCOPED THE SAME WAY THE SUBMIT IS, by the only means a GET has. The submit resolves
    the project from `site.origin`; a poll carries no origin, so the equivalent question
    is "may this token's human reach the project this build belongs to" — Project.access_q
    plus the explicit soft-delete guard, exactly as resolve_origin does, and `.distinct()`
    for the same multi-valued membership join.

    404, never 403, for a build in someone else's project — the same house rule the submit
    follows, and for the same reason: a 403 would confirm the build_id exists.
    """
    build = (
        ExtensionBuild.objects.filter(
            Project.access_q(request.auth.user, 'project__'),
            project__deleted_at__isnull=True,
            build_id=build_id,
        )
        .distinct()
        .first()
    )
    if build is None:
        raise HttpError(404, 'No such build.')
    from agentbuilder import extension_trigger

    from ..extension import pr as extension_pr
    from ..extension import verdicts as extension_verdicts

    run = extension_trigger.run_for(build)
    did = extension_pr.outcome(build)
    return ExtensionBuildStatusOut(
        build_id=build.build_id,
        status=build.status,
        routes=build.routes,
        warnings=build.warnings,
        created_at=build.created_at.isoformat(),
        updated_at=build.updated_at.isoformat(),
        pr_body=build.pr_body,
        failure_reason=build.failure_reason,
        project_id=build.project_id,
        run_id=None if run is None else run.id,
        changed=did['changed'],
        asked=did['asked'],
        skipped=did['skipped'],
        pr_url=did['pr_url'],
        marks=extension_verdicts.marks_for_status(build),
        local=build.project.execution_mode == 'local',
    )


def _enqueue_once(build) -> None:
    """CAS lease + re-assert under the row lock, the seed_build discipline exactly.

    The claim is a conditional UPDATE (0 rows ⇒ someone else holds a fresh lease); the
    marker is re-asserted under `select_for_update()` because a worker that reclaimed a
    stale lease may have finished the work while ours was running; the lease is cleared
    in `finally` so a raising enqueue does not park the build for the lease duration.
    """
    now = timezone.now()
    claimed = (
        ExtensionBuild.objects.filter(pk=build.pk)
        .filter(Q(enqueue_started_at__isnull=True) | Q(enqueue_started_at__lt=now - ENQUEUE_LEASE))
        .update(enqueue_started_at=now)
    )
    if not claimed:
        return
    try:
        with transaction.atomic():
            row = ExtensionBuild.objects.select_for_update().get(pk=build.pk)
            if row.status != ExtensionBuild.Status.ACCEPTED:
                return  # already picked up by whoever reclaimed the lease
            # ON_COMMIT, never inline: the task looks the build up by id and would race
            # this transaction's INSERT. The same idiom api_runner_jobs.py uses for the
            # workflow resume, and for the same reason.
            logger.info(
                'extension build %s accepted for project %s (%d route(s))',
                row.build_id,
                row.project_id,
                len(row.routes or []),
            )
            pk = row.pk
            transaction.on_commit(lambda: _dispatch(pk))
    finally:
        # Conditional on the value WE set, exactly like the claim above. An unconditional
        # clear erases a lease this call does not own: if this worker stalls past
        # ENQUEUE_LEASE and another stale-reclaims, the unconditional UPDATE releases the
        # live holder's lease and a third worker can claim the same build — a duplicate
        # PAID agent run the moment the resolver is wired below.
        ExtensionBuild.objects.filter(pk=build.pk, enqueue_started_at=now).update(
            enqueue_started_at=None
        )


def _dispatch(pk: int) -> None:
    """Hand an accepted build to the Pointer WORKFLOW if the project has an active one,
    else straight to the arc's own celery task.

    Both paths end in `extension_arc.run_build`, so this is a wrapper choice and never a
    second implementation. Deactivating the workflow definition row is the rollback.

    Runs inside `transaction.on_commit`, so the row is committed and visible to whichever
    worker picks it up — the reason the enqueue was on_commit in the first place.
    """
    from agentbuilder import extension_trigger

    build = ExtensionBuild.objects.filter(pk=pk).select_related('project').first()
    if build is None:
        return  # deleted between commit and dispatch; nothing to do and nothing wrong
    if extension_trigger.fire(build):
        trace(
            '04',
            'dispatch.workflow',
            build=build.build_id,
            project=build.project_id,
            via='pointer-workflow',
        )
        return
    trace(
        '04',
        'dispatch.arc',
        build=build.build_id,
        project=build.project_id,
        via='celery:resolve_extension_build',
    )
    background.submit(extension_tasks.resolve_extension_build, pk)
