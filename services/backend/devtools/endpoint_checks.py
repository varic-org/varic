"""Test server, the backend half: start a check run, run it in the background, read it, stop
it, and let a save adopt it (R552–R554).

ONE BACKEND FOR BOTH PLANES. `core.background.submit` runs the task on the desktop's thread
pool or a celery worker on hosted (its own `checks` queue, `config/settings_common.py`), so
nothing here asks which plane it is on. The run can take twenty minutes; nothing holds a
request open for it — the panel reads rows as they land (`api/endpoint_checks.py`).

THE KEY. Encrypted on the row (`crypto.encrypt`), handed to the task as the row id only,
and wiped when the run ends however it ends.

THE KIND IS THE PROBER'S, the rule `kind_for` states: the local
(loopback-allowed) guard only where this process IS the machine the project runs on.
"""

import functools
import hashlib
import hmac
import json
import logging
import time
import uuid
from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from core import background
from credentials_core import (
    ENDPOINT_SERVER_CLOUD,
    ENDPOINT_SERVER_LOCAL,
    checks,
    serverprobe,
    urlguard,
)
from credentials_core.checks import readiness

from . import crypto, local_box
from .endpoint_keep import kept_key
from .models import EndpointCheckRun

log = logging.getLogger('varic.endpoint_checks')

State = EndpointCheckRun.State
ACTIVE = (State.QUEUED, State.RUNNING)
#: Rows (and their evidence) are kept a day; a save adopts a finished run as long as it exists.
KEEP_FOR = timedelta(hours=24)
#: A run still "running" this long after its last write died with its worker.
STALE_S = serverprobe.TOTAL_BUDGET_S + 60
#: At most one read of the Stop flag every this many seconds.
CANCEL_POLL_S = 2

INTERRUPTED = (
    'The test was interrupted before it finished — the app or its worker restarted. Test again.'
)
CRASHED = 'The test stopped on an error of its own, not your server’s. Test again.'
TEST_FIRST = 'Test this server first, then save.'
NOT_READY = (
    "Can't save yet: {model} failed {n} {checks} Varic needs — {names}. Pick another model or "
    "change your server's settings, then test again."
)
UNFINISHED = (
    "Can't save yet: the test ran out of time before {names}. Test again — the model is "
    'loaded now, so the second run is usually faster.'
)
UNCONFIRMED = (
    "Can't save yet: Varic couldn't confirm {names} — your server didn't answer in time. "
    'Test again.'
)


def kind_for(project):
    """The guard kind for a probe THIS process makes — a fact about the prober, never the
    project. `execution_mode` is client-set, so deriving the kind from it let any signed-in
    user aim varic's backend at an internal address (an SSRF hole found in review): the cloud
    kind, unless the project runs on the machine this backend runs on (`local_box`), which
    only the desktop profile ever creates. With no project yet it is the profile's answer."""
    here = local_box.runs_here(project) if project is not None else local_box.on_this_computer()
    return ENDPOINT_SERVER_LOCAL if here else ENDPOINT_SERVER_CLOUD


def server_key(base_url):
    return hmac.new(
        settings.SECRET_KEY.encode(), urlguard.canonical(base_url).encode(), hashlib.sha256
    ).hexdigest()


def fingerprint(kind, base_url, token, model):
    """What a finished run tested, bound so a save can prove it is saving the same thing."""
    text = '|'.join((kind, urlguard.canonical(base_url), token or '', (model or '').strip()))
    return hmac.new(settings.SECRET_KEY.encode(), text.encode(), hashlib.sha256).hexdigest()


@functools.lru_cache(maxsize=1)
def kit():
    """The product's real tools, prompts and readers, for the checks (`checks.kit`)."""
    from agentbuilder.llm import _classify_prompts, _match_label
    from llm_core import budget
    from llm_core.prompts.assemble import assemble_system_prompt
    from llm_core.sources.catalog import catalog_tools

    from .api.chat_tools import CHAT_TOOL_DEFINITIONS
    from .chat_vendor_rounds import looks_like_tool_call_text

    pi = checks.kit.pi_request()

    def need(prompt):
        return (
            prompt + max(budget.MARGIN_MIN, int(prompt * budget.MARGIN_FRAC)) + budget.ANSWER_FLOOR
        )

    chat = budget.estimate(
        assemble_system_prompt(None, general=True),
        CHAT_TOOL_DEFINITIONS,
        catalog_tools(None),
        'An opening question about this project.',
    )
    agent = max(
        budget.estimate(p['request'].get('system'), p['request']['messages'], p['request']['tools'])
        for p in pi.values()
    )
    return checks.Kit(
        tools=tuple(CHAT_TOOL_DEFINITIONS),
        min_window=max(need(chat), need(agent)),
        prose_call=looks_like_tool_call_text,
        classify=_classify_prompts,
        match_label=_match_label,
        pi=pi,
    )


NO_STORED = 'This project has no server connected. Connect one first.'
BAD_KEY = (
    "The key has a character that can't be sent — often an invisible one from copy-paste. "
    'Paste it again, or type it.'
)


def clean_token(token):
    """The key as it can go on the wire: surrounding whitespace and newlines dropped (G1); a
    character no HTTP header can carry is the person's to fix, by name, not a traceback."""
    key = (token or '').strip()
    if not key.isascii() or any(ord(c) < 32 or ord(c) == 127 for c in key):
        raise HttpError(422, BAD_KEY)
    return key


#: A run still queued this long has not been picked up: the worker is down or busy (F7).
QUEUED_WARN_S = 60


def start(user, project, base_url, token, model, *, stored=False, workspace=None):
    """A run for this person on this connection — or the one already running on it.

    ONE RUN PER CONNECTION TARGET: a second press while one is queued or running for the same
    person, project and fingerprint answers with that run, and nothing else is cancelled —
    another project's test, or the wizard's, keeps going. `stored` tests the saved connection
    on `model` -- the project's, or with `workspace` (no project) the workspace's server, the
    one every project with none of its own dials -- so the browser never holds its key."""
    from .tasks import run_endpoint_checks

    now = timezone.now()
    reap(now)
    if stored:
        saved = _saved(project, workspace)
        if not saved.get('base_url'):
            raise HttpError(409, NO_STORED)
        base_url, token = saved['base_url'], saved.get('auth_token', '')
    elif project is not None or workspace is not None:
        token = kept_key(_saved(project, workspace), base_url, clean_token(token))
    token = clean_token(token)
    kind = kind_for(project)
    fp = fingerprint(kind, base_url, token, model)
    active = (
        EndpointCheckRun.objects.filter(
            started_by=user, project=project, workspace=workspace, fingerprint=fp, state__in=ACTIVE,
            cancel_requested=False, updated_at__gte=now - timedelta(seconds=STALE_S),
        ).order_by('-created_at').first()
    )  # fmt: skip
    if active is not None:
        return active
    _admit(user, now, server_key(base_url))
    run = EndpointCheckRun.objects.create(
        started_by=user,
        project=project,
        workspace=workspace,
        kind=kind,
        fingerprint=fp,
        server=server_key(base_url),
        model=(model or '').strip(),
        stored=stored,
        secret_enc=crypto.encrypt(json.dumps({'base_url': base_url, 'token': token or ''})),
    )
    background.submit(run_endpoint_checks, str(run.pk))
    return run


#: At most this many tests at once for one person, and — on the desktop, whose four background
#: threads are shared with workflows — on the whole machine (G2). Hosted runs on its own
#: `checks` worker (eight threads), so there only the per-person cap applies.
MAX_ACTIVE = 2
BUSY = 'Two tests are already running{where}. Wait for one to finish, or stop one, then test again.'


SAME_SERVER = (
    'A test is already running on this server. Wait for it to finish, or stop it — two at '
    'once on one server slow each other down and skew the results.'
)


def _admit(user, now, server):
    live = EndpointCheckRun.objects.filter(
        state__in=ACTIVE, cancel_requested=False, updated_at__gte=now - timedelta(seconds=STALE_S)
    )
    mine = live.filter(started_by=user)
    # Per person (review #942): hosted, a shared public endpoint must not make a stranger wait,
    # nor tell them someone is testing it. A run carries no workspace to widen this to.
    if mine.filter(server=server).exists():
        raise HttpError(409, SAME_SERVER)
    if mine.count() >= MAX_ACTIVE:
        raise HttpError(409, BUSY.format(where=''))
    if settings.BACKGROUND_BACKEND == 'threads' and live.count() >= MAX_ACTIVE:
        raise HttpError(409, BUSY.format(where=' on this computer'))


def _row(project, workspace=None):
    """The credential row a saved connection lives on: the project's, or the workspace's."""
    if project is not None:
        return getattr(project, 'credential', None)
    if workspace is not None:
        from .models import WorkspaceCredential

        return WorkspaceCredential.of(workspace)
    return None


def _saved(project, workspace=None):
    credential = _row(project, workspace)
    stored = credential.endpoint if credential is not None else {}
    return stored if isinstance(stored, dict) else {}


def execute(run_id):
    """The task body. Writes rows with `update()` only, so the API's Stop flag is never
    overwritten by a save of a stale row."""
    rows = EndpointCheckRun.objects.filter(pk=run_id)
    run = rows.filter(state=State.QUEUED).first()
    if run is None or not run.secret_enc:
        return
    if not rows.filter(state=State.QUEUED).update(state=State.RUNNING, updated_at=timezone.now()):
        return  # cancelled between the read and the claim
    try:
        secret = json.loads(crypto.decrypt(run.secret_enc))
        polled = [0.0, False]

        def cancelled():
            if not polled[1] and time.monotonic() - polled[0] >= CANCEL_POLL_S:
                polled[0] = time.monotonic()
                polled[1] = rows.filter(cancel_requested=True).exists()
            return polled[1]

        ctx = checks.Ctx(
            secret['base_url'],
            secret['token'],
            private_ok=run.kind == ENDPOINT_SERVER_LOCAL,
            kit=kit(),
            model=run.model,
            cancelled=cancelled,
            on_wait=lambda note: rows.update(note=note, updated_at=timezone.now()),
        )
        results = {}

        def on_result(row):
            row['seq'] = len(results) + 1
            results[row['id']] = row
            rows.update(
                results=checks.capped(results),
                seq=row['seq'],
                tested_model=ctx.model,
                updated_at=timezone.now(),
            )

        report = checks.run(ctx, on_result)
        # The evidence lives once, on the rows; the report keeps the roll-up and statuses.
        report['rows'] = [{k: v for k, v in r.items() if k != 'requests'} for r in report['rows']]
        state = State.CANCELLED if report['verdict'] == checks.STOPPED_VERDICT else State.DONE
        log.info(
            'check run %s: %s %s', run_id, report['verdict'], ','.join(report['blocking']) or '-'
        )
        run.report, run.tested_model, run.finished_at = report, report['model'], timezone.now()
        # Onto the connection BEFORE the run reads finished (review #942): the panel re-reads
        # the connection once when it sees the end, and a recording that raises must fail a
        # run nobody was yet shown as done.
        if run.stored and state == State.DONE:
            record_on_connection(
                run.project, secret['base_url'], secret['token'], run, run.workspace
            )
        rows.update(
            report=report, state=state, tested_model=run.tested_model, finished_at=run.finished_at
        )
    except Exception:
        log.exception('check run %s did not finish', run_id)
        rows.update(state=State.FAILED, error=CRASHED, finished_at=timezone.now())
    finally:
        rows.update(secret_enc=None, updated_at=timezone.now())


def record_on_connection(project, base_url, token, run, workspace=None):
    """A test of the SAVED connection adds its model's summary (and measurement) to it —
    only while the connection is still the one tested (same address and key)."""
    credential = _row(project, workspace)
    stored = credential.endpoint if credential is not None else {}
    if not stored or not urlguard.same_server(stored.get('base_url'), base_url):
        return
    if str(stored.get('auth_token') or '') != str(token or '').strip():
        return
    # A run that never reached the server names no model of its own: it is still the result
    # for the model it was asked to test, which must stop reading as its older pass.
    model = run.report.get('model') or run.tested_model or run.model
    measured = ((run.report.get('legacy') or {}).get('compat') or {}).get('models') or {}
    credential.endpoint = {
        **stored,
        'compat': readiness.merged_compat(stored, base_url, token, {'models': measured}),
        'checks': readiness.merged(stored, base_url, token, model, stored_summary(run)),
    }
    credential.save(update_fields=['endpoint_enc', 'updated_at'])


def owned(user, run_id):
    run = EndpointCheckRun.objects.filter(pk=run_id, started_by=user).first()
    if run is None:
        raise HttpError(404, 'No such test.')
    return run


def state_of(run):
    """The state a reader sees: a run that stopped writing long ago died with its worker —
    and is settled as such the moment anyone looks (its key wiped with it)."""
    stale = timezone.now() - timedelta(seconds=STALE_S)
    if run.state in ACTIVE and run.updated_at < stale:
        EndpointCheckRun.objects.filter(pk=run.pk, state__in=ACTIVE).update(
            state=State.FAILED, error=INTERRUPTED, secret_enc=None, finished_at=timezone.now()
        )
        return State.FAILED
    return run.state


def view(run, after=0):
    """A page of the run: rows that arrived after `after`, and the roll-up once it ends."""
    state = state_of(run)
    rows = sorted(
        (r for r in (run.results or {}).values() if r.get('seq', 0) > after),
        key=lambda r: r['seq'],
    )
    report = run.report or {}
    waited = (timezone.now() - run.created_at).total_seconds()
    out = {
        'run_id': str(run.pk),
        'state': state,
        'seq': run.seq,
        'tested_model': run.tested_model,
        'requested_model': run.model,
        'rows': rows,
        'error': (run.error or INTERRUPTED) if state == State.FAILED else '',
        'queued_s': int(waited) if state == State.QUEUED else 0,
        'note': run.note if state in ACTIVE else '',
    }
    for key in ('verdict', 'blocking', 'unfinished', 'unconfirmed', 'warnings', 'models', 'embedding_models',
                'needs_model', 'requests', 'min_window', 'wire', 'http_note'):  # fmt: skip
        if key in report:
            out[key] = report[key]
    return out


def cancel(run):
    """Stop. A run nothing has picked up yet ends now; a running one stops between requests."""
    now = timezone.now()
    EndpointCheckRun.objects.filter(pk=run.pk, state=State.QUEUED).update(
        state=State.CANCELLED, cancel_requested=True, secret_enc=None, finished_at=now,
        updated_at=now,
    )  # fmt: skip
    EndpointCheckRun.objects.filter(pk=run.pk, state=State.RUNNING).update(
        cancel_requested=True, updated_at=now
    )


def adopt(user, project, base_url, token, model, run_id='', workspace=None):
    """The finished run a save may stand on, or the HttpError refusing it.

    Matched by id when the client sent one, else by fingerprint; either way the fingerprint
    is recomputed against what is being saved, the kind included. No age cap: the fingerprint
    already proves it is the same server, so the run stands until `reap` deletes it
    (KEEP_FOR). The 30-minute window it once had protected nothing and only re-asked the
    person to test — a wizard run expired between Test and Create (2026-11-05).

    A WIZARD RUN (no project) may stand under either kind (review #942): the desktop wizard
    tests under the local guard, and a local project created without a folder resolves to the
    cloud one, so matching only its own kind refused a public server forever. Safe because
    the address has just passed THIS project's guard: a private one a cloud project may not
    reach is refused above, whatever guard the wizard tested it under."""
    kind = kind_for(project)
    refusal = urlguard.refuse(base_url, private_ok=kind == ENDPOINT_SERVER_LOCAL)
    if refusal:
        raise HttpError(422, refusal)
    # A blank key on the server already saved was tested with the key it keeps (`start`).
    keys = {clean_token(token), kept_key(_saved(project, workspace), base_url, clean_token(token))}
    either = [
        fingerprint(k, base_url, key, model)
        for k in (ENDPOINT_SERVER_LOCAL, ENDPOINT_SERVER_CLOUD)
        for key in keys
    ]
    found = EndpointCheckRun.objects.filter(started_by=user, state=State.DONE).filter(
        Q(project__isnull=True, fingerprint__in=either)
        | Q(project=project, fingerprint__in=[fingerprint(kind, base_url, k, model) for k in keys])
    )
    if run_id:
        try:
            found = found.filter(pk=uuid.UUID(str(run_id)))
        except ValueError:
            raise HttpError(409, TEST_FIRST) from None
    run = found.order_by('-created_at').first()
    if run is None:
        raise HttpError(409, TEST_FIRST)
    legacy = run.report.get('legacy') or {}
    if not legacy.get('ok'):
        # A connection the server refused: its own sentence, as the save always gave.
        raise HttpError(422, legacy.get('error') or TEST_FIRST)
    refusal = refusal_for(run.report, model)
    if refusal:
        raise HttpError(422, refusal)
    return run


def refusal_for(report, model=''):
    """The sentence a save is refused with for this report, or '' when it may be saved."""
    blocking = report.get('blocking') or []
    unfinished = report.get('unfinished') or []
    unconfirmed = report.get('unconfirmed') or []
    failed = [i for i in blocking if i not in unfinished and i not in unconfirmed]
    titles = {r['id']: r['title'] for r in report.get('rows') or []}
    names = lambda ids: ', '.join(titles.get(i, i) for i in ids)  # noqa: E731
    if failed:
        return NOT_READY.format(
            model=report.get('model') or model,
            n=len(failed),
            checks='check' if len(failed) == 1 else 'checks',
            names=names(failed),
        )
    if unconfirmed:
        return UNCONFIRMED.format(names=names(unconfirmed))
    if unfinished:
        return UNFINISHED.format(names=names(unfinished))
    return ''


def stored_summary(run):
    return checks.summary(run.report, (run.finished_at or run.updated_at).isoformat())


def reap(now):
    """Settle what nothing will finish, and forget what nobody needs: runs still active long
    after their last write are failed, any row no longer running holds no key, and rows past
    a day are deleted. On every start, on hosted's beat (`reap_endpoint_checks`) and at the
    desktop's boot (`sweep`)."""
    EndpointCheckRun.objects.filter(
        state__in=ACTIVE, updated_at__lt=now - timedelta(seconds=STALE_S)
    ).update(state=State.FAILED, error=INTERRUPTED, secret_enc=None, finished_at=now)
    EndpointCheckRun.objects.exclude(state__in=ACTIVE).exclude(secret_enc=None).update(
        secret_enc=None
    )
    EndpointCheckRun.objects.filter(created_at__lt=now - KEEP_FOR).delete()


def sweep(now):
    """Desktop boot: whatever the last process was running is not running now."""
    return EndpointCheckRun.objects.filter(state__in=ACTIVE).update(
        state=State.FAILED, error=INTERRUPTED, secret_enc=None, finished_at=now, updated_at=now
    )
