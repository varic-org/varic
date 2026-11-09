"""Small pure-ish helpers shared by the builder's node executors.

Nothing here calls a model or an integration: parsing a node's config, rendering an
upstream output as text, and finding the one field a trigger payload carried. Split
out of run_builder.py so the executors read as executors.
"""

import json

from devtools import connection_scope


def _parse_list(s):
    """A node's `skills` (and friends) as a list of ids.

    Stored as a JSON STRING by the canvas, so `json.loads` is the normal path. An actual
    LIST used to fall into the except and come back EMPTY — silently disabling shape
    enforcement and reviewer mode on that step, with no error and no trace note. Any API
    or fixture that passes a real list hit that; accepting one is strictly safer than
    treating it as malformed."""
    if isinstance(s, (list, tuple)):
        return list(s)
    try:
        return json.loads(s) if s else []
    except Exception:
        return []


def _parse_delivery(raw):
    """Normalize a launch_run node's `cfg.delivery` into (mode, base_branch).

    mode ∈ {'pr','branch'} (default 'pr'); base_branch is a stripped string ('' = the
    project's default branch). Tolerates a JSON string (older builder payloads) or a
    dict; anything unparseable defaults to PR-into-default (preserves prior behavior).
    """
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = {}
    if not isinstance(raw, dict):
        raw = {}
    mode = raw.get('mode')
    if mode not in ('pr', 'branch'):
        mode = 'pr'
    base_branch = (raw.get('base_branch') or '').strip()
    return mode, base_branch


def _as_dicts(outputs):
    """A node's outputs as a list of DICTS to scan.

    A REPEATED step's outputs are a LIST of per-item results, not a dict. Every consumer
    on this plane used to call `.get()` straight onto `nr.outputs`, which was safe only
    while nothing repeated — the moment per-item repeat landed, the same call raised
    AttributeError inside the run-detail route and inside gate approval, i.e. AFTER the
    run had already happened. Flattening here is what keeps those readers honest.
    (KEEP IN LOCKSTEP with orchestrator/workflow_engine + workflow_store, which harden
    the same three readers.)"""
    if isinstance(outputs, list):
        return [o for o in outputs if isinstance(o, dict)]
    return [outputs] if isinstance(outputs, dict) else []


def _text_of(inp, limit=8000):
    """Pull clean human text out of an upstream output (agent review, file content,
    a plain string) for posting — falls back to a summary for structured data."""
    if isinstance(inp, str):
        return inp[:limit]
    if isinstance(inp, dict):
        for k in ('output', 'content', 'text', 'summary', 'diff'):
            v = inp.get(k)
            if isinstance(v, str) and v.strip():
                return v[:limit]
    return _summarize(inp, limit)


def _summarize(inp, limit=4000):
    if isinstance(inp, dict) and 'rows' in inp:
        rows = inp.get('rows') or []
        s = f'{len(rows)} row(s). Sample: ' + json.dumps(rows[:5], default=str)
    elif isinstance(inp, str):
        s = inp
    else:
        s = json.dumps(inp, default=str)
    if len(s) > limit:
        # Truncation must be VISIBLE, not silent: a classifier/summarizer that
        # decides whether to spend money must never mistake a mid-cut blob for the
        # whole story. Callers that need the head preserved should compose the input
        # so the ground-truth (e.g. a thread root) leads the string.
        return s[:limit] + f'\n…[truncated {len(s) - limit} chars]'
    return s


def _trigger_field(run, key):
    """Read a field off the trigger node's output on a run (the trigger_payload) —
    the fallback for a Slack reply's channel/thread_ts when the cfg binding is
    absent. NodeRun outputs are the durable copy the resume path also reads."""
    if run is None:
        return None
    for nr in run.node_runs.all():
        if nr.node_type == 'trigger':
            for out in _as_dicts(nr.outputs or {}):
                v = out.get(key)
                if v:
                    return v
    return None


def _github_conn_id(project, ctx):
    """The GitHub Connection a node should read through: the one selected on the node,
    else its workspace's. Shared by `ReadExec` and by an agent step's `read_file` tool, so
    a file read by a tool resolves its credential exactly as a `read` node's does."""
    cid = ctx.config.get('connection')
    if cid:
        return cid
    c = connection_scope.first(project, 'github')
    return str(c.id) if c else None


def _node_field(run, ref):
    """The text a `<node id>.<field>` ref points at, read off that step's stored outputs.

    The durable copy, deliberately: the Slack answer's technical half is revealed by a
    button that may be pressed an hour later, in another process, long after the run
    finished. `_trigger_field` reads the trigger's NodeRun for the same reason. Returns ''
    for a ref that resolves to nothing — a step that never ran, a field the model left
    empty, a run whose rows are gone — because every caller's answer to that is to say so,
    never to raise at a person who pressed a button.
    """
    node_id, _, field = str(ref or '').partition('.')
    if run is None or not (node_id and field):
        return ''
    nr = run.node_runs.filter(node_id=node_id).order_by('-id').first()
    out = nr.outputs if nr is not None and isinstance(nr.outputs, dict) else {}
    return str(out.get(field) or '').strip()


#: What a Slack reply says when the step above it produced no readable text. A FIXED
#: SENTENCE and not a rendering of the output: see `_slack_body`. The reply action compares
#: against it to decide whether to draw the "Show technical details" button — offering the
#: engineering half beside an apology is worse than offering neither.
NO_ANSWER = (
    "I couldn't put an answer together for that one. Ask again in the thread and I'll have "
    'another go.'
)


def _slack_body(inp):
    """Render an upstream output into a Slack reply body. A launch_run output is
    turned into a human line for EACH terminal outcome so the thread always hears
    back: opened a PR / pushed a branch / the run failed. Anything else (an agent
    answer) posts as its clean text."""
    if isinstance(inp, dict):
        # A routed node failure (on_failure='continue' → {'error': {...},
        # 'branch': 'failure'}) — e.g. the coding run couldn't START (missing
        # credentials, blocked). Check FIRST: its branch is the literal 'failure',
        # which must not fall through to the git-branch line below.
        err = inp.get('error')
        if inp.get('branch') == 'failure' or isinstance(err, dict):
            msg = (err.get('message') if isinstance(err, dict) else '') or ''
            # The vendor's sentence is spliced MID-SENTENCE, and vendors end theirs with a
            # full stop — which read as "…then retry.. Nothing was changed" in the channel.
            tail = f' — {msg.rstrip().rstrip(".")}' if msg.strip() else ''
            # WHICH KIND OF STEP FAILED CHANGES THE SENTENCE. This said "I couldn't start
            # that run … fix the project's credentials" for everything, which was written
            # for the one caller it had — a `launch_run` that could not be started. The
            # debug lane now routes a failed AGENT step here too (2026-09-14), and telling
            # someone whose investigation ran out of API credit to fix their GitHub
            # credentials is a confident wrong answer, which is worse than a vague right
            # one. The vendor's own message rides in `msg` either way.
            if isinstance(err, dict) and err.get('kind') == 'agent':
                return (
                    f"I couldn't finish looking into that{tail}. Nothing was changed — "
                    'ask again in the thread, or open the workflow run for details.'
                )
            return (
                f"I couldn't start that run{tail}. Fix the project's credentials "
                'and try again, or open the workflow run for details.'
            )
        status = inp.get('run_status')
        pr_url = inp.get('pr_url')
        branch = inp.get('branch')
        if pr_url:
            return f'Done — I opened a PR: {pr_url}'
        if status == 'failed':
            return (
                "I couldn't finish this one — the coding run failed. "
                'Take a look and re-try, or give me more detail in this thread.'
            )
        if branch:
            return f'I pushed the changes to branch `{branch}` (no PR was opened).'
        if status in ('done',) and not (pr_url or branch):
            return 'The run finished, but produced no code changes to open a PR for.'
    # NOTHING STRUCTURED LEAVES HERE. `_text_of` falls back to `_summarize`, which
    # `json.dumps` whatever it was handed — and for a shaped agent step that dict holds
    # every declared field, TECHNICAL half included. An answerer that returned a blank
    # `answer` would therefore have dumped the engineering version into the public channel
    # as JSON, which is the exact thing the button exists to prevent. Whatever arrives,
    # what leaves is prose: a sentence costs nothing and says the true thing.
    if isinstance(inp, dict):
        # `report` LEADS, and it has to. It is the COMPOSED plain half — the headline, the
        # reflowed explanation, and the "Couldn't check:" bullets that R330 requires be
        # posted rather than hidden behind a button — assembled by `debug_reply` where the
        # fields still have structure. `output` is the model's raw `diagnosis` field. While
        # the diagnosis reply hardcoded `body: '{{ …report }}'` the distinction never
        # reached here; dropping that binding (so a step which could not produce a report
        # degrades to a worse sentence instead of to NO reply) would have quietly started
        # posting the raw paragraph instead, unreflowed and with the unreachable sources
        # dropped entirely. Composed first, raw second, a written sentence last.
        for key in ('report', 'output', 'answer', 'content', 'text', 'summary', 'diff'):
            v = inp.get(key)
            if isinstance(v, str) and v.strip():
                return v[:8000]
        return NO_ANSWER
    return _text_of(inp)
