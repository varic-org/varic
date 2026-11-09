"""The runner's logger, its one-shot warning set, and the two tally/cap limits.

The family LEAF: it imports nothing from its siblings.

`_log` is named EXPLICITLY rather than from `__name__` — `test_codex_runner_spawn`
asserts `assertLogs('orchestrator.codex_runner')`, and a sibling's own logger is not
a child of the parent's, so the assertion would stop seeing the warnings it was
written to catch.

`_warned` travels WITH `_warn_once`, its only mutator. It is only ever mutated in
place (`.add`, and `.discard` from the spawn suite re-arming a one-shot warning),
never rebound, so `codex_runner._warned` re-exports THE SAME set object and the
suite's `codex_runner._warned.discard('ambient')` still lands on what `_warn_once`
reads. A name a test REBOUND by assignment could not be moved this way.
"""

import logging

# Tally keys are dict keys in a JSON blob persisted to SQLite. `run_command`'s
# name is ours; `mcp_tool_call`'s name is NOT — it is the tool name an MCP
# server (reachable only via the dev-only VARIC_ALLOW_AMBIENT_AUTH escape
# hatch) reports about itself, so it is capped before use as a key — not
# because json.dumps can't handle an arbitrary string key (it can), but so one
# misbehaving/adversarial server can't bloat the tally with a huge label.
_TALLY_KEY_MAX = 100

_log = logging.getLogger('orchestrator.codex_runner')

# One-shot warnings: these fire on EVERY call otherwise (a chat conversation is
# many turns), and a warning repeated hundreds of times is a warning nobody reads.
_warned = set()


def _warn_once(key, msg, *args):
    if key not in _warned:
        _warned.add(key)
        _log.warning(msg, *args)


# The runaway multiplier over the advisory cap. Codex has no deny channel (MCP
# injection is dead: every MCP call returns "user cancelled MCP tool call" —
# verified live under 4 configs), so unlike Claude's PreToolUse hook the cap
# cannot be ENFORCED per call. The advisory prompt line is the soft bound; this
# multiplier is the hard stop that stops a model ignoring it from running a
# paid subprocess forever.
_CAP_RUNAWAY_MULTIPLIER = 4
