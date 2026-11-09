"""Codex runner: the orchestrator's Runner-contract driver for `codex exec`.

Same seam as _AgentSDKRunner (run_turn / run_completion -> TurnResult), served
by a per-call `codex exec --json` subprocess instead of the Claude Agent SDK.
Events are decoded by codex_events.CodexStream (pure, fixture-tested); the env
jail / auth-file recipe / failure taxonomy come from codex_env (mirrored from
services/runner/runtime/codex.py — the services never import each other).

THE SIGNATURES ARE FROZEN — byte-for-byte _AgentSDKRunner's. _LoggedRunner
forwards *args positionally and _pick_arg reads HARDCODED indices (model=args[2],
prompt=args[0], attachments=args[9]/args[4]); tape.py forwards the first 8 / 3
args positionally. Inserting, reordering, or keyword-only-ing ANY parameter
silently mis-binds callbacks or mislabels every [llm] log line. That is why
`project` enters ONLY via __init__, `purpose` is never declared (_LoggedRunner
strips it), and `on_progress` IS declared (agent_sdk._accepts_kwarg silently
drops it otherwise, killing preview's liveness heartbeat). Pinned by the
signature-parity test in tests/test_codex_runner_contract.py.

CREDENTIAL LAW: Codex means codex, and it is not optional. There is a key for
codex only, otherwise it fails — using another key for anything is a security
hole. Structurally: the
child env is built from codex_env's ALLOWLIST (never a copy of os.environ), so
no ANTHROPIC_*/CLAUDE_*/OPENAI_API_KEY can reach the child; the oauth_token
argument (a Claude subscription token) is ignored outright; and a missing
project codex_auth raises NoProjectCredential instead of borrowing anything.

STREAMING HONESTY (CODEX_FACTS §3-4): codex emits NO token deltas. What it DOES
emit live is one item.completed agent_message per round of its tool loop, and
run_turn forwards exactly those to on_delta — round-level, real events, joined
with '\n\n' into turn_text() so the deltas sum to the returned text. Liveness
otherwise comes from item.started activity (on_status) and accumulated-output
growth (on_progress). Do not fake anything finer-grained than that here.

WHERE THE CODE IS. This module is now the family's import surface: it re-exports every
name — the definitions AND the imports the original module bound — so no call site had
to change, and the implementation lives in flat siblings.

  - `codex_limits` — the logger, the one-shot warning set, the tally/cap limits
  - `codex_call`   — `CodexRunner` itself: run_turn, run_completion, prompt/attachment
                     shaping and the credential
  - `codex_spawn`  — `CodexSpawnMixin`: the one subprocess loop both public methods
                     share, plus its timeout. A mixin so `CodexRunner`'s frozen public
                     signatures and `self._*` state resolve exactly as before the split

`codex_call` reaches back through `codex_ns.cx`, never by value: the suites patch names
HERE (`codex_runner.subprocess.Popen`, `codex_runner.codex_env.prepare_codex_home`), and a
frozen import would leave the patch unseen and the test pinning nothing. `codex_ns`'s
docstring names the reasoning, and `codex_limits`'s the one thing that did NOT move by
value — `_warned`, which travels with `_warn_once` because the spawn suite re-arms it by
mutating the set the parent re-exports.
"""

import base64  # noqa: F401  (re-exported: the original module bound it)

# `json` and `stdio_proxy` are bound HERE, not in `spawn`, because the siblings reach every
# module-level name back through `cx` — see `ns.py`. `stdio_proxy` in particular is what a
# suite patches to keep a spawn test from opening a real socket.
import json  # noqa: F401  (re-exported: read as cx.json by the proxy mount in _call)
import logging  # noqa: F401  (re-exported: the original module bound it)
import os  # noqa: F401  (re-exported: the original module bound it)
import queue  # noqa: F401  (re-exported: the original module bound it)
import shutil  # noqa: F401  (re-exported: the original module bound it)

# `subprocess` is NOT decoration: `codex_runner_harness` patches
# `codex_runner.subprocess.Popen`, and `codex_call` reads it back through `codex_ns.cx` —
# so the name has to live HERE to be reachable.
import subprocess  # noqa: F401  (re-exported: patched by the runner harness)
import tempfile  # noqa: F401  (re-exported: the original module bound it)
import threading  # noqa: F401  (re-exported: the original module bound it)
import time  # noqa: F401  (re-exported: the original module bound it)

from ...catalog import (
    model_catalog_gen as _catalog,  # noqa: F401  (re-exported: reached as cx._catalog)
)

# `codex_env` is patched the same way (`test_codex_runner_spawn` swaps
# `prepare_codex_home` on it), and `agent_sdk` carries `COMPLETION_TOTAL_S`, which
# `test_preview_timeout` rebinds by assignment.
from ...sources import stdio_proxy  # noqa: F401  (re-exported: reached as cx.stdio_proxy)
from ..claude import agent_sdk  # noqa: F401  (re-exported: patched through here)
from . import env as codex_env  # noqa: F401  (re-exported: both are patched through here)
from .call import CodexRunner  # noqa: F401  (re-export)
from .events import (  # noqa: F401  (re-exported: the original module bound them)
    CodexStream,
    classify_command,
)
from .limits import (  # noqa: F401  (re-exported: the original module bound them)
    _CAP_RUNAWAY_MULTIPLIER,
    _TALLY_KEY_MAX,
    _log,
    _warn_once,
    _warned,
)
from .spawn import (  # noqa: F401  (re-exported: read as cx._IMAGE_EXT_BY_TYPE by _compose/_call)
    _IMAGE_EXT_BY_TYPE,
)
