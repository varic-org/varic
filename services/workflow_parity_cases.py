"""What a workflow engine in this repo MUST do — one spec, both planes.

This repo runs the same workflow product on two engines that are meant to be mirrors:
`orchestrator/workflow_engine.py` (SQLite, desktop) and
`agentbuilder/workflow/executor.py` + `agentbuilder/run_builder.py` (Django/Postgres,
cloud). Nothing mechanical held them together — ~37 "Mirror of…" docstrings, one
byte-pinned file, and reviewer memory. A whole epic landed on LOCAL and never reached
CLOUD, and no test noticed, because every workflow test in the tree is written against
ONE plane and asserts against that plane's storage.

This module is the guard. It holds behavioural CASES as data: a graph, a scripted set of
model replies, and a `check(outputs, status)` that names the behaviour it is defending.
It imports NOTHING — no Django, no orchestrator, no engine — so the same case runs on
both planes and the two runners
(`orchestrator/tests/test_engine_parity.py`, `agentbuilder/test_engine_parity.py`)
carry all the plane-specific adapting.

READ THIS FILE AS THE SPEC. Every `Case` below is a sentence about what a workflow
engine here must do; the two runners are just the machinery that asks each engine
whether it does it.

A case going RED on one plane is the harness working, not the harness broken. Fix the
engine, or delete the behaviour from both. Never weaken a case, and never skip/xfail it
to make a plane green — a silently-adjusted case restores exactly the blindness this
file exists to remove.

  - `nodes` are BUILDER-shaped (`config.cfg`), because that is what both `_translate`s
    take and where single-predecessor auto-binding lives. The runners call their own
    plane's `_translate`.
  - node types come from `STUB_NODES` below (pure, shared, identical on both planes) —
    except `agent`, which each runner wires to ITS OWN plane's real agent step, with the
    model replaced by `scripted_model(case.replies)`. Agent-step behaviour (shape
    enforcement, review-vs-free-form) is a real product contract and cannot be proven by
    a stub. The script sits BELOW the plane's metrics seam — the vendor client on cloud,
    the SDK runner on local — because what a pass COST is a product contract too, and a
    fake at `_run_agent` / `_llm_text` would prove the shape and un-meter the pass.
  - a reply is a `str`, or a `Reply(text, usage=Usage(...))` when the case reads the
    pass's numbers back; the usage is plane-neutral and each runner speaks it in its own
    wire's words.
  - `SKILL` in a node's `skills` is a placeholder the runner swaps for a skill it
    created on that plane carrying `case.skill_returns`.
"""

from workflow_parity_data_cases import DATA_CASES
from workflow_parity_database_cases import DATABASE_CASES
from workflow_parity_engine_cases import ENGINE_CASES
from workflow_parity_kit import (
    SKILL,  # noqa: F401  (re-exported: both runners reach it as parity.SKILL)
    STUB_NODES,  # noqa: F401  (re-exported: both runners reach it as parity.STUB_NODES)
    Case,  # noqa: F401  (re-exported: the case shape, for anyone adding one here)
    Reply,  # noqa: F401  (re-exported: a scripted reply that carries its usage)
    Usage,  # noqa: F401  (re-exported: what a scripted reply cost, plane-neutral)
    database_resolver,  # noqa: F401  (re-exported: both runners hand it to their query/dest)
    edge,  # noqa: F401  (re-exported: case-authoring helper)
    node,  # noqa: F401  (re-exported: case-authoring helper)
    scripted_model,  # noqa: F401  (re-exported: both runners call parity.scripted_model)
)
from workflow_parity_metrics_cases import METRICS_CASES

# The spec, in the order a reader should meet it: how the graph runs, then the steps
# that shape and decide without a model, then the database steps, then what a model pass
# costs. Both runners import ONLY this name.
CASES = ENGINE_CASES + DATA_CASES + DATABASE_CASES + METRICS_CASES
