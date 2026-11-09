"""Django adapter for ReasoningBank lessons — dedup hashing, upsert, dumb selective recall,
and compact prompt render. The DB is the source of truth; lessons are injected into
runner prompts only (never written to a customer worktree).

The storage-free half of this module lives in `lessons_core` (services/lessons_core/), so
the local orchestrator's SQLite store can run the SAME logic instead of a drifting copy
(docs/MEMORY_LOCAL_SPEC.md §S4.1). What stays here is exactly the ORM: querysets, saves,
bulk_updates, aggregates, and the clock. Rows cross the boundary as plain dicts."""

from datetime import timedelta

from django.db.models import Avg, Count, Q, Sum
from django.utils import timezone

import lessons_core
from lessons_core import (  # noqa: F401 — public re-exports, this module's API is unchanged
    CONFIDENCE_DECAY,
    CONFIDENCE_HELPED,
    RETIRE_FLOOR,
    compute_content_hash,
)

from .models import ProjectLesson


def _core_row(lesson) -> dict:
    """Project a ProjectLesson onto the plain-dict row contract lessons_core reads.
    `obj` rides along untouched so the ranked output maps back to model instances."""
    return {
        'agent': lesson.agent,
        'kind': lesson.kind,
        'title': lesson.title,
        'body': lesson.body,
        'tags': lesson.tags,
        'path_globs': lesson.path_globs,
        'outcome': lesson.outcome,
        'status': lesson.status,
        'confidence': lesson.confidence,
        'miss_count': lesson.miss_count,
        'created_at': lesson.created_at.timestamp(),
        'obj': lesson,
    }


def upsert_lesson(
    project,
    *,
    agent,
    kind,
    title,
    body,
    tags,
    path_globs,
    outcome,
    source_run=None,
    source_job=None,
    recalled_ids=(),
) -> ProjectLesson:
    """Dedup by (project, content_hash) → conditional reinforcement.

    On a dedup hit to an existing ACTIVE lesson L:
      • if L.id ∈ recalled_ids → L was surfaced to the run and the mistake recurred
        ANYWAY → negative signal: miss_count +1, stamp last_recurred_at, decay
        confidence by CONFIDENCE_DECAY; if it drops below RETIRE_FLOOR, retire L
        (recall already filters ACTIVE, so retired lessons stop surfacing). This is
        the decay/retire safeguard.
      • else (an independent re-occurrence the run never saw) → confidence is NOT
        moved (repetition is not evidence of correctness — that was a poisoning
        vector). We still refresh body if longer. Grounded positive credit comes
        from credit_helped (recalled-into-a-clean-run), not from re-capture.

    Matching is by EXACT content_hash — deliberately conservative: we only decay
    when we're sure it's the same lesson. Free-text review findings whose titles
    vary run-to-run won't dedup and so won't trigger decay; that's acceptable
    (better to under-decay than wrongly retire a good lesson). Broadening the match
    (semantic / embeddings) is a FUTURE trigger, not built here."""
    content_hash = compute_content_hash(agent, kind, title, tags)
    existing = ProjectLesson.objects.filter(
        project=project,
        content_hash=content_hash,
        status=ProjectLesson.LessonStatus.ACTIVE,
    ).first()
    decision = lessons_core.decide_upsert(
        _core_row(existing) if existing else None,
        recalled=bool(existing) and existing.id in recalled_ids,
        body=body,
    )
    if decision.action == lessons_core.CREATE:
        return ProjectLesson.objects.create(
            project=project,
            agent=agent,
            kind=kind,
            title=title,
            body=body,
            tags=tags,
            path_globs=path_globs,
            outcome=outcome,
            source_run=source_run,
            source_job=source_job,
            content_hash=content_hash,
        )
    if decision.action != lessons_core.NOOP:
        for field, value in decision.updates.items():
            setattr(existing, field, value)
        update_fields = list(decision.updates)
        if decision.stamp_recurred:
            existing.last_recurred_at = timezone.now()
            update_fields.append('last_recurred_at')
        existing.save(update_fields=update_fields + ['updated_at'])
    return existing


def recall_lessons(project, *, agent='', kind='', tags=(), paths=(), limit=6) -> list:
    """Dumb selective retrieval (NO embeddings): project-scoped ACTIVE rows, ranked in
    pure Python by — (1) tag/path RELEVANCE to this ticket, (2) agent-match-or-global,
    (3) confidence (decay makes it meaningful, so it outranks raw outcome), (4) FAILURE
    outcome (tiebreak — avoid-lessons still surface), (5) recency. Returns the top `limit`.

    `tags`/`paths` are cheap ticket hints. relevance = tag_overlap + path_score, where
    tag_overlap = |lesson.tags ∩ tags| (lowercased) and path_score = number of the
    lesson's path_globs that fnmatch / substring-match any ticket path. No SQL ranking —
    the ordering itself is lessons_core.rank_lessons, shared with the local store."""
    qs = ProjectLesson.objects.filter(project=project, status=ProjectLesson.LessonStatus.ACTIVE)
    if kind:
        qs = qs.filter(kind=kind)
    ranked = lessons_core.rank_lessons(
        [_core_row(l) for l in qs], agent=agent, tags=tags, paths=paths, limit=limit
    )
    return [r['obj'] for r in ranked]


def mark_recalled(lessons) -> None:
    """Bump hit_count and stamp last_used_at for the recalled lessons (bulk)."""
    if not lessons:
        return
    now = timezone.now()
    for l in lessons:
        l.hit_count += 1
        l.last_used_at = now
    ProjectLesson.objects.bulk_update(lessons, ['hit_count', 'last_used_at'])


def credit_helped(project, recalled_ids):
    """
    Grounded positive signal — for each lesson recalled into a CLEAN run,
    bump helped_count and confidence (gated on clean outcome by the caller;
    mirrors mark_recalled).
    """
    if not recalled_ids:
        return

    rows = list(
        ProjectLesson.objects.filter(
            project=project, status=ProjectLesson.LessonStatus.ACTIVE, id__in=recalled_ids
        )
    )
    if not rows:
        return

    now = timezone.now()
    for row in rows:
        row.helped_count += 1
        row.confidence = min(1.0, row.confidence + CONFIDENCE_HELPED)
        row.updated_at = now

    ProjectLesson.objects.bulk_update(rows, ['helped_count', 'confidence', 'updated_at'])


def project_stats(project) -> dict:
    """Memory-health aggregates for the ReasoningBank insights panel. ORM-only, few
    queries. This function COUNTS; the payload shape and the derived ratios live in
    lessons_core.assemble_stats, shared with the local SQLite twin — the mitigation
    for two adapters computing the same dashboard two different ways."""
    Status = ProjectLesson.LessonStatus
    Kind = ProjectLesson.Kind
    qs = ProjectLesson.objects.filter(project=project)

    agg = qs.aggregate(
        active=Count('id', filter=Q(status=Status.ACTIVE)),
        retired=Count('id', filter=Q(status=Status.RETIRED)),
        total=Count('id'),
        avg_confidence=Avg('confidence', filter=Q(status=Status.ACTIVE)),
        hit_total=Sum('hit_count'),
        helped_total=Sum('helped_count'),
        miss_total=Sum('miss_count'),
        avoid=Count('id', filter=Q(status=Status.ACTIVE, kind=Kind.AVOID)),
        prefer=Count('id', filter=Q(status=Status.ACTIVE, kind=Kind.PREFER)),
        fact=Count('id', filter=Q(status=Status.ACTIVE, kind=Kind.FACT)),
    )

    now = timezone.now()
    created_last_7d = qs.filter(created_at__gte=now - timedelta(days=7)).count()
    created_last_30d = qs.filter(created_at__gte=now - timedelta(days=30)).count()

    top_lessons = list(
        qs.filter(status=Status.ACTIVE)
        .order_by('-hit_count')
        .values('title', 'kind', 'agent', 'confidence', 'hit_count', 'helped_count', 'miss_count')[
            :8
        ]
    )

    return lessons_core.assemble_stats(
        active=agg['active'],
        retired=agg['retired'],
        total=agg['total'],
        avg_confidence=agg['avg_confidence'],
        hit_total=agg['hit_total'],
        helped_total=agg['helped_total'],
        miss_total=agg['miss_total'],
        avoid=agg['avoid'],
        prefer=agg['prefer'],
        fact=agg['fact'],
        created_last_7d=created_last_7d,
        created_last_30d=created_last_30d,
        top_lessons=top_lessons,
    )


def render_lessons(lessons) -> str:
    """Compact markdown for prompt injection. Hard char-cap ~4000; '' when empty."""
    if not lessons:
        return ''
    return lessons_core.render_lessons([_core_row(l) for l in lessons])
