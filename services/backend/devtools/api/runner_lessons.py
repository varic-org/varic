"""Runner lesson reads and capture.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from django.http import HttpResponse

from .. import api
from ..api import RunnerTokenAuth
from ..models import Run, RunJob
from ..schemas import RunnerLessonOut, RunnerLessonsCaptureIn, RunnerLessonsOut

router = api.router


@router.get('/runner/lessons/', auth=RunnerTokenAuth(), response=RunnerLessonsOut)
def runner_lessons(
    request,
    response: HttpResponse,
    agent: str = '',
    kind: str = '',
    tags: str = '',
    paths: str = '',
    count_hit: int = 1,
):
    """Recall the most relevant ACTIVE lessons for the token's project (ReasoningBank).
    Project is derived SOLELY from the runner token — no project_id param. `tags`/`paths`
    are optional comma-separated ticket hints used for dumb relevance ranking (no
    embeddings). Bumps hit_count/last_used_at on the returned rows. Prompt-only: the
    runner injects these, never writes them to disk.

    `count_hit=0` means SECONDARY READ: same lessons back, no hit recorded. A ticket
    recalls TWICE (implementer, then reviewers narrowed to kind='avoid') and discards the
    second call's ids, so counting it gave avoid-kind lessons twice the denominator of
    prefer/fact and made `usefulness = helped/hit` incomparable ACROSS KINDS. One ticket
    is one hit.

    The runner has sent this since the parameter landed, and the local orchestrator has
    honoured it since then; the cloud silently dropped it as an unknown query param —
    documented at the time as an additive LOCAL extension. That reasoning does not hold:
    the ratio it protects is a headline metric of the ReasoningBank evaluation, and the
    evaluation runs HERE. Honouring it makes the two homes agree semantically, not just
    on the wire (docs/MEMORY_PHASE0_SPECS.md §S1.8)."""
    from ..lessons import mark_recalled, recall_lessons, render_lessons

    response['Cache-Control'] = 'no-store'
    project = request.auth.project
    tag_list = [t.strip() for t in tags.split(',') if t.strip()]
    path_list = [p.strip() for p in paths.split(',') if p.strip()]
    lessons = recall_lessons(project, agent=agent, kind=kind, tags=tag_list, paths=path_list)
    if count_hit:
        mark_recalled(lessons)
    return RunnerLessonsOut(
        rendered=render_lessons(lessons),
        ids=[l.id for l in lessons],
        lessons=[
            RunnerLessonOut(
                kind=l.kind, title=l.title, body=l.body, agent=l.agent, tags=l.tags or []
            )
            for l in lessons
        ],
    )


def _reinforcement_mode(project, lessons_in) -> str:
    """Effective ReasoningBank mode for THIS capture. Primary source is the RUN SNAPSHOT
    (`Run.reasoningbank_mode`, models.py:226) of the first batch item that resolves to a run
    in this project: it is stamped at claim precisely so a mid-flight project toggle cannot
    retroactively change how an in-progress run treated lessons. The project's CURRENT
    effective mode is only the fallback, for when no run resolves (no source_run_id, an
    unknown id, or an empty batch)."""
    for item in lessons_in:
        if item.source_run_id is not None:
            run = Run.objects.filter(id=item.source_run_id, project=project).first()
            if run:
                return run.reasoningbank_mode or 'off'
    return project.effective_reasoningbank_mode()


@router.post('/runner/lessons/', auth=RunnerTokenAuth(), response=dict)
def runner_lessons_capture(request, payload: RunnerLessonsCaptureIn):
    """Persist a batch of learned lessons for the token's project (ReasoningBank).
    Project is derived SOLELY from the runner token. Server-side dedup by content_hash
    (upsert_lesson). `recalled_lesson_ids` (the lessons surfaced to this run) drive
    conditional reinforcement: a recalled lesson that recurs is DECAYED, not rewarded.
    A CLEAN run (payload.clean) instead CREDITS the recalled lessons as having HELPED.
    source_run/source_job are resolved by id within THIS project and silently ignored
    if absent (fail-soft) — a bad item never rejects the batch."""
    from ..lessons import credit_helped, upsert_lesson

    project = request.auth.project
    # Defensive bound: the runner only ever sends a handful (top-N recall + a few lessons).
    # Cap both so a buggy/compromised token can't tie up a worker with a giant list (fail-soft truncate).
    recalled_ids = set(payload.recalled_lesson_ids[:200])
    lessons_in = payload.lessons[:100]

    # ── THE REINFORCEMENT CONTRACT (parity with the local orchestrator, app.py:595) ──
    # `recalled_lesson_ids` mean "these lessons WERE IN THE PROMPT" — the only reading under
    # which decay ("shown, and the mistake recurred anyway") and credit_helped ("shown, and
    # the run came out clean") are evidence of anything. Only mode 'on' injects: shadow
    # COMPUTES recall and injects NOWHERE, so charging its ids for the run's outcome corrupts
    # exactly the data shadow mode exists to collect (locally, measured: a lesson RETIRED
    # after two shadow tickets without ever appearing in a prompt). Cloud projects default to
    # shadow, so this is the common case, not the edge.
    # The runner may also stop sending them, but THIS check is the one that has to hold — a
    # stale runner binary talking to a fixed backend is the normal state after an upgrade.
    # Shadow keeps its observability on the RECALL side (hit_count/last_used_at); what it
    # loses is only the ability to MUTATE confidence. Capture itself is unchanged.
    mode = _reinforcement_mode(project, lessons_in)
    if mode != 'on' and recalled_ids:
        api.logger.info(
            '[lessons] project=%s mode=%s: ignoring %d recalled id(s) for '
            'reinforcement - nothing was injected, so nothing is decayed or credited',
            project.id,
            mode,
            len(recalled_ids),
        )
        recalled_ids = set()

    saved = 0
    for item in lessons_in:
        source_run = None
        if item.source_run_id is not None:
            source_run = Run.objects.filter(id=item.source_run_id, project=project).first()
        source_job = None
        if item.source_job_id:
            try:
                source_job = RunJob.objects.filter(
                    id=int(item.source_job_id), project=project
                ).first()
            except (TypeError, ValueError):
                source_job = None
        try:
            upsert_lesson(
                project,
                agent=item.agent,
                kind=item.kind,
                title=item.title,
                body=item.body,
                tags=item.tags,
                path_globs=item.path_globs,
                outcome=item.outcome,
                source_run=source_run,
                source_job=source_job,
                recalled_ids=recalled_ids,
            )
            saved += 1
        except Exception:
            api.logger.exception(
                '[lessons] upsert failed for project=%s title=%r', project.id, item.title[:60]
            )
    if payload.clean:
        try:
            credit_helped(project, recalled_ids)
        except Exception:
            api.logger.exception('[lessons] credit_helped failed for project=%s', project.id)
    return {'saved': saved}
