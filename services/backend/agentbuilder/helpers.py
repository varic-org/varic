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
    """Read a field off the trigger node's output on a run (the trigger_payload).
    NodeRun outputs are the durable copy the resume path also reads."""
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
