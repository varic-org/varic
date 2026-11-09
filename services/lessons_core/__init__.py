"""lessons_core — the storage-free ReasoningBank core (docs/MEMORY_LOCAL_SPEC.md §S4.1).

One brain, two homes. The same lesson logic runs in two places that share no database:

  services/backend/devtools/lessons.py — cloud host (Django ORM + Postgres)
  services/orchestrator/               — local/desktop host (SQLite), later step

Duplicating the logic guarantees drift, so the pure half lives here exactly once and both
sides are thin adapters over it. Rows cross this boundary as PLAIN DICTS — never Django
model instances, never sqlite3.Row. Every write stays in the adapter; nothing in this
module touches storage, clocks, or a framework.

Row dict contract (only the keys a given function reads are required):
  agent, kind, title, body : str
  tags, path_globs         : list[str]
  outcome                  : 'success' | 'failure' | 'mixed'
  status                   : 'active' | 'retired' | 'superseded'
  confidence               : float
  miss_count               : int
  created_at               : float (epoch seconds — the adapter converts its own type)
Extra keys are ignored and preserved, so an adapter may carry its own row object along.

Import contexts (all must keep working — same four as preview_core):
  1. repo dev/tests:  cwd=services/ or PYTHONPATH=services → top-level `lessons_core`
  2. backend Django:  config/settings.py appends services/ to sys.path when needed
  3. backend Docker:  images build from the REPO ROOT and COPY this dir to /app/lessons_core
  4. packaged desktop: electron-builder extraResources → Resources/py/lessons_core (wired
     when the orchestrator adapter lands)
"""

import fnmatch
import hashlib
from typing import NamedTuple

# Verifier-grounded confidence. Confidence moves ONLY on grounded recall outcomes —
# never on repetition. CONFIDENCE_DECAY > CONFIDENCE_HELPED on purpose: a single
# recurrence outweighs one help (conservative).
CONFIDENCE_HELPED = 0.1
CONFIDENCE_DECAY = 0.2
RETIRE_FLOOR = 0.15
# What a freshly captured lesson starts at. The cloud gets this from the ORM column
# default (ProjectLesson.confidence); SQLite has its own DEFAULT 0.5 in the DDL. Named
# here so the two homes cannot drift apart silently on the number itself.
DEFAULT_CONFIDENCE = 0.5

STATUS_ACTIVE = 'active'
STATUS_RETIRED = 'retired'
OUTCOME_FAILURE = 'failure'

# decide_upsert actions.
CREATE = 'create'
DECAY = 'decay'
REFRESH_BODY = 'refresh_body'
NOOP = 'noop'


def compute_content_hash(agent: str, kind: str, title: str, tags: list) -> str:
    """Deterministic dedup key: sha256 over a normalized (lowercase, stripped, sorted-tags) join."""
    agent = (agent or '').lower().strip()
    kind = (kind or '').lower().strip()
    title = (title or '').lower().strip()
    sorted_tags = sorted(t.lower().strip() for t in (tags or []))
    content = f'{agent}\n{kind}\n{title}\n{",".join(sorted_tags)}'
    return hashlib.sha256(content.encode('utf-8')).hexdigest()


def rank_lessons(rows, *, agent='', kind='', tags=(), paths=(), limit=6) -> list:
    """Dumb selective retrieval (NO embeddings), ranked by — (1) tag/path RELEVANCE to this
    ticket, (2) agent-match-or-global, (3) confidence, (4) FAILURE outcome (tiebreak), (5)
    recency. Returns the top `limit` rows, the same dict objects, in order.

    relevance = tag_overlap + path_score, where tag_overlap = |row.tags ∩ tags| (lowercased)
    and path_score = number of the row's path_globs that fnmatch / substring-match any
    ticket path. `kind`, when given, filters by exact equality first (an adapter that
    already filtered in SQL may pass it or not — the result is identical)."""
    want_tags = {t.lower().strip() for t in tags if isinstance(t, str) and t}
    rows = [r for r in rows if not kind or r.get('kind') == kind]

    def _relevance(r) -> int:
        row_tags = {t.lower().strip() for t in (r.get('tags') or []) if isinstance(t, str) and t}
        path_score = sum(
            1
            for g in (r.get('path_globs') or [])
            if isinstance(g, str)
            and any(
                isinstance(p, str) and (fnmatch.fnmatch(p, g) or g in p or p in g) for p in paths
            )
        )
        return len(row_tags & want_tags) + path_score

    return sorted(
        rows,
        key=lambda r: (
            -_relevance(r),
            0 if (r.get('agent') == agent or r.get('agent') == '') else 1,
            -(r.get('confidence') or 0.0),
            0 if r.get('outcome') == OUTCOME_FAILURE else 1,
            -(r.get('created_at') or 0.0),
        ),
    )[:limit]


def render_lessons(rows) -> str:
    """Compact markdown for prompt injection. Hard char-cap ~4000; '' when empty."""
    if not rows:
        return ''
    lines = []
    for r in rows:
        body = r.get('body') or ''
        body_trunc = body[:240] + ('…' if len(body) > 240 else '')
        lines.append(
            f'- [{r.get("kind")}|{r.get("agent") or "general"}] {r.get("title")} — {body_trunc}'
        )
    return '\n'.join(lines)[:4000]


# The exact key set of a memory-health stats payload. Both adapters build the dict
# through assemble_stats, so this is the ONE place the shape is declared — a new key
# reaches the cloud panel and the local panel in the same commit or in neither.
STATS_KEYS = frozenset(
    {
        'active',
        'retired',
        'total',
        'avg_confidence',
        'hit_total',
        'helped_total',
        'miss_total',
        'usefulness',
        'recurred_rate',
        'created_last_7d',
        'created_last_30d',
        'by_kind',
        'top_lessons',
    }
)


def assemble_stats(
    *,
    active,
    retired,
    total,
    avg_confidence,
    hit_total,
    helped_total,
    miss_total,
    avoid,
    prefer,
    fact,
    created_last_7d,
    created_last_30d,
    top_lessons,
) -> dict:
    """Turn raw per-project counts into the insights-panel payload. Adapters COUNT
    (ORM aggregate / SQL); this owns the shape, the None→0 coercion an empty table
    hands back, and the two derived ratios (zero hits ⇒ 0.0, never a ZeroDivisionError).

    Lifetime hit/helped/miss are summed across ALL lessons (a retired lesson's track
    record still counts); active/avg/by_kind/top reflect ACTIVE lessons only."""
    hit_total = hit_total or 0
    helped_total = helped_total or 0
    miss_total = miss_total or 0
    return {
        'active': active or 0,
        'retired': retired or 0,
        'total': total or 0,
        'avg_confidence': avg_confidence or 0.0,
        'hit_total': hit_total,
        'helped_total': helped_total,
        'miss_total': miss_total,
        'usefulness': (helped_total / hit_total) if hit_total else 0.0,
        'recurred_rate': (miss_total / hit_total) if hit_total else 0.0,
        'created_last_7d': created_last_7d or 0,
        'created_last_30d': created_last_30d or 0,
        'by_kind': {'avoid': avoid or 0, 'prefer': prefer or 0, 'fact': fact or 0},
        'top_lessons': list(top_lessons or []),
    }


class UpsertDecision(NamedTuple):
    """What the caller must write: `updates` is column → value; `stamp_recurred` means also
    set last_recurred_at = now (this module owns no clock)."""

    action: str
    updates: dict
    stamp_recurred: bool


def decide_upsert(existing, *, recalled, body='') -> UpsertDecision:
    """Dedup-hit decision, storage-free. `existing` is None (no ACTIVE row with this
    content_hash) or a row dict; `recalled` says the hit row was surfaced to this run.

      • no existing            → CREATE (the caller inserts its own payload)
      • existing + recalled    → DECAY: the lesson was shown and the mistake recurred
        anyway → miss_count +1, stamp last_recurred_at, confidence −CONFIDENCE_DECAY,
        retire below RETIRE_FLOOR.
      • existing, not recalled → an independent re-occurrence the run never saw: confidence
        does NOT move (repetition is not evidence — that was a poisoning vector). Only
        REFRESH_BODY when this capture carries a longer one, else NOOP."""
    if existing is None:
        return UpsertDecision(CREATE, {}, False)
    if recalled:
        confidence = max(0.0, existing['confidence'] - CONFIDENCE_DECAY)
        status = STATUS_RETIRED if confidence < RETIRE_FLOOR else existing['status']
        return UpsertDecision(
            DECAY,
            {
                'confidence': confidence,
                'miss_count': existing['miss_count'] + 1,
                'status': status,
            },
            True,
        )
    if len(body) > len(existing.get('body') or ''):
        return UpsertDecision(REFRESH_BODY, {'body': body}, False)
    return UpsertDecision(NOOP, {}, False)
