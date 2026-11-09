"""The learned-lesson loop (ReasoningBank): what a run RECALLS before it starts and
what it DISTILLS after it ends, plus the ticket-derived tags and domain those lessons are
filed under.

Lifted verbatim out of `main.py`; a sibling of it (see `main._seam_module` for why the
import below is indirect). Anything this module needs from main is reached as
`main.<name>` rather than imported by value: `main` stays the namespace of record, so
`runner.main.<name>` keeps resolving for every importer, and every monkeypatch the tests
apply to `main` still reaches this code. That is also why a few names DEFINED here are
still called as `main.<name>` — the tests patch them on `main`, and a bare reference
would bypass that seam.
"""

import json
import os
import re
import sys

import requests

# The one live `main` module object, whichever spelling loaded it first — `runner.main`,
# a flat `import main`, or `__main__`. main.py registers all three up front. Same argument
# as `main._seam_module`: two copies would be two namespaces with two sets of state.
main = sys.modules['runner.main']


_LESSON_STOPWORDS = {
    'this',
    'that',
    'with',
    'from',
    'have',
    'will',
    'should',
    'when',
    'what',
    'which',
    'their',
    'there',
    'about',
    'into',
    'then',
    'than',
    'your',
    'make',
    'need',
    'want',
    'also',
    'some',
    'only',
    'must',
    'does',
    'done',
    'file',
    'files',
    'code',
    'test',
    'tests',
}
_LESSON_PATH_PREFIXES = ('apps/', 'services/', 'packages/', 'infra/', 'docs/', 'src/')


_SLUG_RE = re.compile(r'[^a-z0-9]+')


def _slug(name: str) -> str:
    """Slugify matching the server-side semantics (api.py `_slugify_vertical`,
    orchestrator `verticals._slugify`): lowercase, non-alphanumeric runs → '-', stripped."""
    return _SLUG_RE.sub('-', name.strip().lower()).strip('-')


def _ticket_tag_hints(slug: str, ticket: dict, stream_slug: str = '', domain_tag: str = '') -> str:
    """Cheap retrieval tags for lesson recall, leading tag first, then significant
    lowercased words (len>3, non-stopword) from the ticket title/what_to_do.
    Order-preserving dedup, capped at 12, comma-joined. '' when nothing useful.

    The LEADING tag is the recall-scoping key — it decides which slice of the project's
    lessons this ticket recalls. Precedence (docs/private/VERTICALS_TO_KNOWLEDGE_PLAN.md D9):
    the computed `domain_tag` when the claim carries one, else the stream-name slug,
    else `slug` (the legacy agent slug — empty once the claim drops the field). Both
    claim fields are additive, so an older control plane simply falls through."""
    leading = _slug(domain_tag) or _slug(stream_slug) or slug.lower()
    text = f'{ticket.get("title", "")} {ticket.get("what_to_do", "")}'.lower()
    words = [
        w for w in re.findall(r'[a-z0-9_]+', text) if len(w) > 3 and w not in _LESSON_STOPWORDS
    ]
    out: list[str] = []
    for tok in ([leading] if leading else []) + words:
        if tok and tok not in out:
            out.append(tok)
        if len(out) >= 12:
            break
    return ','.join(out)


# Computed, non-authoritative domain label for a finished ticket (D4 /
# docs/private/VERTICALS_TO_KNOWLEDGE_PLAN.md §2.3). Matched in order, first hit wins — keep it
# ordered most-specific-first, so adding a broad prefix (a bare 'apps/') can never
# shadow the narrower rows above it.
_DOMAIN_BUCKETS: list[tuple[str, str]] = [
    ('apps/frontend/', 'frontend'),
    ('apps/desktop/', 'desktop'),
    ('apps/control-panel/', 'control-panel'),
    ('services/backend/', 'backend'),
    ('services/runner/', 'runner'),
    ('packages/', 'packages'),
    ('infra/', 'infra'),
    ('docs/', 'docs'),
]

_DOMAIN_MIXED_SHARE = 0.25


def _domain_tag(paths) -> str:
    """Bucket touched repo paths into ONE domain label (§2.3). Pure — paths in, tag out.

    Unrecognised paths (repo root files, a non-monorepo customer repo) are ignored
    rather than counted: they are not evidence for or against any bucket, and letting
    them dilute the shares would suppress a legitimate `mixed`. The share denominator
    is therefore the number of BUCKETED files, not the number of touched files.

    ≥2 buckets each holding ≥25% → 'mixed'; otherwise the largest bucket. No bucketed
    path at all → '' (never guess)."""
    counts: dict[str, int] = {}
    for raw in paths or []:
        p = str(raw or '').replace('\\', '/').lstrip('/')
        while p.startswith('./'):
            p = p[2:]
        for prefix, bucket in _DOMAIN_BUCKETS:
            if p.startswith(prefix):
                counts[bucket] = counts.get(bucket, 0) + 1
                break
    if not counts:
        return ''
    total = sum(counts.values())
    if sum(1 for n in counts.values() if n / total >= _DOMAIN_MIXED_SHARE) >= 2:
        return 'mixed'
    # Name tie-break so the tag never depends on the order the paths arrived in.
    return min(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0]


def _ticket_path_hints(ticket: dict) -> str:
    """Path-looking tokens scraped from the ticket markdown — tokens containing a slash
    that either carry a file extension or start with a known repo dir prefix. Order-
    preserving dedup, capped at 12, comma-joined. '' when nothing matches."""
    text = ticket.get('raw_markdown') or f'{ticket.get("title", "")} {ticket.get("what_to_do", "")}'
    out: list[str] = []
    for tok in re.findall(r'[\w./-]+/[\w./-]+', text):
        tok = re.sub(r'[^A-Za-z0-9./_-]', '', tok)
        if not tok:
            continue
        if re.search(r'\.[A-Za-z0-9]{1,5}$', tok) or tok.startswith(_LESSON_PATH_PREFIXES):
            if tok not in out:
                out.append(tok)
        if len(out) >= 12:
            break
    return ','.join(out)


def _fetch_lessons(
    base_url: str,
    headers: dict,
    agent: str = '',
    kind: str = '',
    tags: str = '',
    paths: str = '',
    count_hit: bool = True,
) -> tuple[str, list]:
    """Fetch the project's most relevant ReasoningBank lessons (rendered markdown + ids).
    Project is derived server-side from the runner token. `tags`/`paths` are cheap ticket
    hints (comma-separated) used for dumb relevance ranking. Returns ('', []) on ANY error
    or non-200 — NEVER crashes the run. Recall is prompt-only; nothing is written to disk.

    `count_hit=False` marks a SECONDARY read: same lessons back, no hit_count bump. A
    ticket recalls twice (implementer, then reviewers filtered to kind='avoid') and the
    second call's ids are discarded on purpose — provenance is the implementer's recall.
    Counting it anyway gave avoid-kind lessons twice the hit denominator of prefer/fact,
    so `usefulness = helped/hit` was not comparable across kinds. The read that carries no
    provenance now carries no bookkeeping either; one ticket is one hit."""
    try:
        r = requests.get(
            f'{base_url}/api/devtools/runner/lessons/',
            params={
                'agent': agent,
                'kind': kind,
                'tags': tags,
                'paths': paths,
                'count_hit': '1' if count_hit else '0',
            },
            headers=headers,
            timeout=15,
        )
    except requests.RequestException as exc:
        print(f'[varic-runner] Could not fetch lessons: {exc} — skipping recall.', flush=True)
        return ('', [])
    if r.status_code != 200:
        print(f'[varic-runner] Lessons fetch HTTP {r.status_code} — skipping recall.', flush=True)
        return ('', [])
    try:
        data = r.json()
    except ValueError:
        return ('', [])
    rendered = data.get('rendered') or ''
    ids = data.get('ids') or []
    if rendered:
        print(
            f'[varic-runner] Lessons loaded ({len(rendered)} bytes, {len(ids)} items).', flush=True
        )
    return (rendered, ids)


def _lesson_distill_model(worker_model: str) -> str:
    """The cheap SAME-VENDOR model to distill lessons with, or '' meaning DON'T DISTILL.

    The run's worker model was already resolved against the project's provider pin (the
    control plane stamps a harness on the claim), so it is the honest statement of which
    vendor this project runs on — no second source of truth, no re-derivation from which
    credentials happen to be lying around. We take that vendor's `auxiliary` model from
    the catalog, because lessons are metadata and must never burn a frontier model.

    A vendor we cannot name a cheap model for returns '' and distillation is SKIPPED.
    Skipping costs a project a few generalized lessons; guessing costs it a run on a
    credential its owner never chose, which is the failure store.py refuses to allow."""
    provider = next(
        (m['provider'] for m in main._catalog.MODEL_CATALOG if m['id'] == worker_model), ''
    )
    if not provider:
        # An uncataloged worker model (a custom harness id we don't recognise). Distilling
        # on the Anthropic default here is exactly the old bug, so decline instead.
        return ''
    return main._catalog.auxiliary_model(provider) or ''


def _distill_lessons(
    ticket: dict,
    status: str,
    files: list,
    notes: str,
    findings: list,
    tail: str,
    model: str,
    creds: dict | None = None,
) -> list:
    """Distill 2-3 generalized lessons from a finished ticket via one cheap LLM call.
    Returns a list of {'kind','title','body','tags'} dicts, or [] on ANY failure (never
    breaks the run). Lessons are metadata — always the cheapest model."""
    tid = ticket.get('id', '?')
    title = ticket.get('title') or ticket.get('raw_markdown', '')[:120]
    findings_block = '\n'.join(f'- {f}' for f in findings) if findings else '(none)'
    files_block = ', '.join(files) if files else '(none)'
    prompt = (
        f'Ticket {tid}: {title}\n'
        f'Outcome: {status}\n'
        f'Files changed: {files_block}\n'
        f'Notes: {notes}\n'
        f'Review findings:\n{findings_block}\n'
        f'Last worker output (truncated):\n{tail}\n\n'
        'Distill 2-3 GENERALIZED, reusable lessons for future work ON THIS PROJECT — not '
        "ticket-specific restatements. Prefer 'avoid' lessons from mistakes/findings.\n"
        'Output ONLY a JSON array of 2-3 objects, each '
        '{"kind":"avoid|prefer|fact","title":"...","body":"...","tags":["..."]}. '
        'No prose, no markdown fences.'
    )
    env = {**os.environ, 'NO_COLOR': '1', 'TERM': 'dumb'}
    main.apply_claude_auth(env, creds)
    try:
        res = main.run_model(
            prompt=prompt,
            model=model,
            base_env=env,
            creds=creds,
            full_tools=True,
            output='text',
            timeout=120,
            stream=False,
        )
        # `output='text'` is a CLAUDE flag — the other two adapters ignore it and hand
        # back their own JSONL stream, in which the `[...]` regex matches an ESCAPED
        # fragment and json.loads throws straight into the except below. Result: no
        # lesson was ever learned on GPT or Gemini, silently. assistant_text_for is the
        # one reader that knows all three shapes; the raw join stays the fallback, which
        # is what keeps the claude path (real prose, no stream events) byte-identical.
        out = main.assistant_text_for(res, model) or res.text
        m = re.search(r'\[.*\]', out, re.DOTALL)
        if not m:
            return []
        data = json.loads(m.group(0))
        if not isinstance(data, list):
            return []
    except Exception:
        return []
    cleaned = []
    for item in data:
        if not isinstance(item, dict):
            continue
        t = (item.get('title') or '').strip()
        if not t:
            continue
        kind = (item.get('kind') or 'avoid').lower().strip()
        if kind not in ('avoid', 'prefer', 'fact'):
            kind = 'avoid'
        tags = item.get('tags')
        cleaned.append(
            {
                'kind': kind,
                'title': t[:200],
                'body': (item.get('body') or '').strip(),
                'tags': tags if isinstance(tags, list) else [],
            }
        )
    return cleaned[:3]


# ─── Capturing what a finished ticket taught ──────────────────────────────────
# Lifted out of `main._implement_batch`, where it was a nested closure over ten
# variables and therefore impossible to call from a test. Everything it used to
# capture is now an explicit keyword argument; the caller keeps a thin wrapper so
# `run_chain` still sees the name it always did.
def capture_lessons(
    tid,
    ticket,
    status,
    result,
    findings,
    transcript,
    *,
    verified=True,
    reasoningbank_mode,
    rb_inject,
    rb_distill,
    distill_model,
    recalled_map,
    job_for_ticket,
    result_lock,
    claude_creds,
    base_url,
    headers,
):
    """Build lessons from a finished ticket (deterministic + optional distill) and POST
    a batch to /runner/lessons/. Server dedups by content_hash. Prompt-only: nothing is
    written to disk. Fail-soft — caller wraps this in try/except too."""
    slug = ticket.get('agent', '')
    title = (ticket.get('title') or ticket.get('raw_markdown', '') or tid)[:200]
    files = result.files if result else []
    notes = result.notes if result else ''
    job_id = job_for_ticket.get(tid)
    source_job_id = str(job_id) if job_id is not None else None

    # Deterministic tags so future relevance retrieval has something to match:
    # the agent slug + the basenames of the files this ticket touched.
    det_tags = [slug] if slug else []
    det_tags += [os.path.basename(f) for f in files]

    lessons: list[dict] = []
    # Deterministic (free, no LLM): a block is a reusable "avoid" lesson.
    if status == 'blocked':
        lessons.append(
            {
                'agent': slug,
                'kind': 'avoid',
                'title': title,
                'body': f'Blocked: {notes}'[:2000],
                'outcome': 'failure',
                'tags': det_tags,
                'path_globs': files,
                'source_job_id': source_job_id,
            }
        )
    # Deterministic: every review finding is an "avoid" lesson.
    for f in findings:
        lessons.append(
            {
                'agent': slug,
                'kind': 'avoid',
                'title': f[:200],
                'body': f,
                'outcome': 'failure',
                'tags': det_tags,
                'path_globs': files,
                'source_job_id': source_job_id,
            }
        )

    # Distill (one cheap LLM call, gated, fail-soft). SUPPRESSED in shadow — rb_distill
    # is only true when mode==on AND VARIC_LESSON_DISTILL=1 (keeps shadow ~free).
    # `distill_model` is '' when this run's provider has no cheap model we can name,
    # and rb_distill already folded that in: we skip rather than reach for a vendor
    # this project did not choose.
    if rb_distill:
        tail = '\n'.join((transcript or '').splitlines()[-40:])
        outcome = 'success' if status == 'done' else 'failure'
        for d in main._distill_lessons(
            ticket, status, files, notes, findings, tail, distill_model, claude_creds
        ):
            lessons.append(
                {
                    'agent': slug,
                    'kind': d['kind'],
                    'title': d['title'],
                    'body': d['body'],
                    'tags': d['tags'],
                    'outcome': outcome,
                    'path_globs': files,
                    'source_job_id': source_job_id,
                }
            )

    if reasoningbank_mode == 'shadow':
        with result_lock:
            would_inject = len(recalled_map.get(tid, []))
        print(
            f'[varic-runner] reasoningbank shadow: would-inject {would_inject} lessons, '
            f'captured {len(lessons)} for {tid}',
            flush=True,
        )
    if not lessons:
        return
    # Verifier-grounded confidence: a CLEAN run (made it to 'done' AND zero
    # bughunter/architect findings) credits the recalled lessons as having HELPED.
    #
    # `verified` is the third term and it is not optional: zero findings means "the
    # reviewer found nothing" only when a reviewer actually reached a verdict. A pass
    # that timed out, errored, or got a 401 back instead of a review leaves findings
    # empty too — and crediting the recalled lessons for THAT reinforces them on a
    # review that never happened, which is worse than not learning at all because the
    # number looks earned. Default True: callers that do not run reviews (fast lane)
    # keep today's behaviour.
    clean = status == 'done' and not findings and verified
    # `recalled_lesson_ids` is REINFORCEMENT INPUT, and it means one thing only: these
    # lessons WERE IN THE PROMPT. Only 'on' injects, so only 'on' may send them. In
    # shadow the lessons were computed and deliberately withheld, so decaying them for
    # a recurrence — or crediting them for a clean run — charges them for an outcome
    # they had no chance to affect, and quietly corrupts the very numbers shadow exists
    # to gather. `recalled_map` is still populated in shadow: it is the observability
    # record of what WOULD have been injected, and it feeds the log line above.
    # (The orchestrator enforces this too, because an OTA-stale runner is normal.)
    with result_lock:
        would_have_injected = list(recalled_map.get(tid, []))
    recalled_lesson_ids = would_have_injected if rb_inject else []
    try:
        r = requests.post(
            f'{base_url}/api/devtools/runner/lessons/',
            json={
                'recalled_lesson_ids': recalled_lesson_ids,
                'lessons': lessons,
                'clean': clean,
            },
            headers=headers,
            timeout=20,
        )
        if r.status_code == 200:
            print(f'[varic-runner] Lessons captured for {tid}: {len(lessons)} sent.', flush=True)
        else:
            print(
                f'[varic-runner] Lesson POST HTTP {r.status_code} for {tid} — dropped.',
                flush=True,
            )
    except requests.RequestException as exc:
        print(f'[varic-runner] Lesson POST failed for {tid} ({exc}) — dropped.', flush=True)
