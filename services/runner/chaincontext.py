"""The frame `run_chain` used to reach through a closure, turned into two objects.

`run_chain` was 658 lines nested inside `_implement_batch`, reading THIRTY-FIVE names out
of the enclosing function's frame. Eight of them were mutable objects written by several
chain threads at once, and nothing in the source said so: inside a closure, reading shared
state and reading a local look exactly the same. That is the property this module exists
to destroy.

  * `BatchConfig` — frozen, keyword-only. Everything the batch decided ONCE and only ever
    reads afterwards. Frozen so a chain thread cannot write to it; keyword-only because a
    thirty-field positional constructor is a silent mis-ordering waiting to happen.
  * `SharedState` — mutable BY DESIGN, and named so it cannot be mistaken for anything
    else. Every field is written from more than one thread. The locks that guard them live
    in the same object, and the class docstring says which lock covers which field.

They are passed as two separate arguments and never merged into one bag. Merging them
would restore precisely the property the closure had — a reader unable to tell, at the use
site, whether a name is safe to touch. `SharedState` holds the only objects shared between
chain threads, so "may I mutate this?" is answered by the parameter's name.

A sibling of main (see `main._seam_module` for why the import below is indirect). Anything
this module needs from main is reached as `main.<name>` rather than imported by value:
`main` stays the namespace of record, so every monkeypatch the tests apply to `main` still
reaches this code.
"""

import datetime
import sys
import threading
from dataclasses import dataclass, field

# The one live `main` module object, whichever spelling loaded it first — `runner.main`,
# a flat `import main`, or `__main__`. main.py registers all three up front. Same argument
# as `main._seam_module`: two copies would be two namespaces with two sets of state.
main = sys.modules['runner.main']


@dataclass(frozen=True, kw_only=True)
class BatchConfig:
    """What the batch decided once. A chain thread may only READ these.

    Every field below was a local of `_implement_batch` that `run_chain` closed over.
    Frozen makes the type system enforce what the closure only promised: not one of the
    thirty-five captured names was ever rebound inside `run_chain`, and now none can be.

    NOT deep-frozen, and deliberately so. `extra_env`, `headers`, `claude_creds`,
    `model_config`, `tickets` and `job_for_ticket` are the SAME dict objects the caller
    built, never copies. Copying was the quiet way to break this refactor: every test would
    still have passed while `fast_lane = cfg is not batch.model_config` — an IDENTITY
    comparison, and the whole preview fast lane hangs off it — started answering a
    different question.
    """

    # ── which run, and where on disk ──────────────────────────────────────────
    branch: str
    job_num: str
    first_job_id: int
    worktree_path: str
    single: bool  # one-ticket batch: work in the run worktree, no sub-worktree

    # ── the control plane ─────────────────────────────────────────────────────
    base_url: str
    token: str
    headers: dict

    # ── what to build ─────────────────────────────────────────────────────────
    tickets: dict
    job_for_ticket: dict
    knowledge_block: str
    plan_block: str
    rulebook_export: str
    responsive_profile: dict | None
    claim_domain_tag: str
    stream_name: str

    # ── which models, at what effort ──────────────────────────────────────────
    model_config: dict
    worker_model: str
    review_model: str
    worker_effort: str | None
    review_effort: str | None

    # ── what every child process inherits ─────────────────────────────────────
    extra_env: dict
    claude_creds: dict | None

    # ── ReasoningBank, already resolved from the mode ─────────────────────────
    reasoningbank_mode: str
    rb_recall: bool
    rb_inject: bool
    rb_capture: bool
    rb_distill: bool
    distill_model: str

    # ── stack packs ───────────────────────────────────────────────────────────
    packs_on: bool

    # ── batch-abort signal ────────────────────────────────────────────────────
    # Set by the heartbeat thread on a lease-lost 409 (the server reaper requeued
    # this batch's jobs — nothing produced from here on will be recorded). run_chain
    # checks it between ticket cells and stops starting new ones; no mid-agent
    # abort. None on legacy callers.
    lease_lost: threading.Event | None = None


@dataclass
class SharedState:
    """The objects several chain threads write to at once. Mutable on purpose.

    WHICH LOCK GUARDS WHAT
    ----------------------
      `result_lock`      done_ids, blocked_ids, batch_errors, ticket_logs, ticket_files,
                         recalled_map, review_notes — every per-ticket outcome, appended or keyed by the
                         thread that produced it.
      `merge_lock`       not a field of this object: it serialises `git merge` of a ticket
                         branch into the shared run worktree. Separate from `result_lock`
                         on purpose — a merge holds it for a whole `git merge` plus a
                         possible model-driven rebase, and putting every result append
                         behind that would serialise the batch it exists to parallelise.
      `packs_memo_lock`  packs_memo.

    LOCK ORDER. The two general locks meet on exactly one path: a merge that still fails
    after the review model rebases it records the block while `merge_lock` is held, so the
    order is `merge_lock` then `result_lock`, never the reverse. `merge_lock` is never
    taken while `result_lock` is held, so there is no cycle. That nesting was lifted
    verbatim and `chainsteps.land_ticket` still spells it the same way round.

    `packs_memo` and `packs_memo_lock` were NOT among the eight fields anybody had counted.
    They were captured by `_packs_for`, a fourteen-line closure, so "a repo detection result
    is memoised across chain threads" sat one level below where anyone was looking.
    Surfacing them is half the reason this object exists.
    """

    done_ids: list = field(default_factory=list)
    blocked_ids: list = field(default_factory=list)
    ticket_logs: dict = field(default_factory=dict)  # ticket id -> captured worker transcript
    # ticket id -> touched paths, bucketed into domain_tag at completion
    ticket_files: dict = field(default_factory=dict)
    # ticket id -> recalled lesson ids (ReasoningBank provenance)
    recalled_map: dict = field(default_factory=dict)
    # ticket id -> (error_kind, error_message) for blocked tickets
    batch_errors: dict = field(default_factory=dict)
    # ticket id -> why a finished ticket was not reviewed (absent = it was)
    review_notes: dict = field(default_factory=dict)
    result_lock: threading.Lock = field(default_factory=threading.Lock)
    merge_lock: threading.Lock = field(default_factory=threading.Lock)
    # Repo-level pack detection is identical across this run's worktrees, so it is memoised
    # per worktree_path and only the cheap per-ticket applies_to filter runs in the loop.
    packs_memo: dict = field(default_factory=dict)
    packs_memo_lock: threading.Lock = field(default_factory=threading.Lock)


def packs_for(batch, shared, cwd: str, agent: str) -> str:
    """Rendered STACK PACKS block for this worktree+agent, or '' (gated/none/fail-soft)."""
    if not batch.packs_on:
        return ''
    try:
        with shared.packs_memo_lock:
            detected = shared.packs_memo.get(cwd)
            if detected is None:
                detected = main._detect_packs(cwd, agent='')  # repo-level: ignore applies_to here
                shared.packs_memo[cwd] = detected
        applicable = [p for p in detected if not p['applies_to'] or p['applies_to'] == agent]
        return main.render_packs(applicable)
    except Exception:
        return ''


def record_metric(batch, tid: str, ticket: dict, status: str, metrics: dict | None) -> None:
    m = metrics or {}
    # A cost-less runtime (Codex) reports None when the model carries no catalog
    # pricing. round(None, 6) is a TypeError, and coercing it to 0.0 would be
    # worse than crashing: it invents a $0.00 spend that never happened. Keep
    # the honest absence and let readers render it as unavailable.
    # Key ABSENT = metrics never parsed → keep the historical 0.0. Key present
    # and None = the runtime genuinely reports no cost → preserve the absence.
    cost = m.get('cost_usd', 0.0)
    main._write_metric(
        {
            # `datetime.timezone.utc`, NOT `datetime.UTC`. The alias landed in Python
            # 3.11 and the RUNNER BOX RUNS 3.10.12 — so this line raised
            # AttributeError("module 'datetime' has no attribute 'UTC'") and took the whole
            # delivery down with "runner orchestration crashed", on a build that was
            # otherwise fine. Nothing catches it earlier: it is valid syntax at every
            # version, CI runs 3.12, and ruff targets py312 (see pyproject.toml, which
            # records the floor as knowingly wrong). noqa because UP017 would rewrite it
            # straight back at that target.
            'ts': datetime.datetime.now(datetime.timezone.utc).isoformat(),  # noqa: UP017
            'ticket': tid,
            'agent': ticket.get('agent'),
            'project_id': ticket.get('project_id'),
            'run_branch': batch.branch,
            'job': batch.first_job_id,
            'status': status,
            'route': m.get('route'),
            'turns': m.get('turns'),
            'cost_usd': round(cost, 6) if cost is not None else None,
            'input_tokens': m.get('input_tokens'),
            'output_tokens': m.get('output_tokens'),
            'cache_read': m.get('cache_read'),
            'cache_write': m.get('cache_write'),
        }
    )


def capture_lessons_for(
    batch, shared, tid, ticket, status, result, findings, transcript, verified=True
):
    """Forwards to lessons.capture_lessons with what this batch captured."""
    return main._lessons_mod.capture_lessons(
        tid,
        ticket,
        status,
        result,
        findings,
        transcript,
        verified=verified,
        reasoningbank_mode=batch.reasoningbank_mode,
        rb_inject=batch.rb_inject,
        rb_distill=batch.rb_distill,
        distill_model=batch.distill_model,
        recalled_map=shared.recalled_map,
        job_for_ticket=batch.job_for_ticket,
        result_lock=shared.result_lock,
        claude_creds=batch.claude_creds,
        base_url=batch.base_url,
        headers=batch.headers,
    )
