"""Reading the `<<<RESULT>>>` block out of a worker stream, whatever runtime produced it.

Lifted out of `main.py` (at its file-size ceiling) when the third dialect had to be
handled. A sibling of main — see `main._seam_module` — so everything it needs from main
is reached as `main.<name>` and every monkeypatch the tests apply to `main` still lands.

THE SHAPE PROBLEM, once per dialect. The marker is the LAST thing the worker prints, but
each runtime surfaces assistant text differently, and each miss costs the same thing: an
unparsed marker means `_parse_worker_result` sees no claim of success, refuses to commit
the agent's dirty worktree on its behalf, reports BLOCKED with "no changes produced", and
the retry ladder then RESETS the tree. Correct work, destroyed — on codex, before the
escaped branch existed.
"""

import json
import re
import sys

main = sys.modules['runner.main']

_MARKER_RE = re.compile(r'<<<RESULT>>>\s*(\{.*?\})\s*<<<END>>>', re.DOTALL)


def _loads(match) -> dict | None:
    if not match:
        return None
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError:
        return None


def _last_parsed(text: str) -> dict | None:
    """The LAST marker in `text` that is valid JSON, or None.

    THE LAST, NOT THE FIRST, and this is the docstring above made true. The worker
    prompt hands the model BOTH marker templates verbatim ("output EXACTLY this
    block", main._worker_prompt) and models routinely quote one while narrating what
    they are about to do. `re.search` read the ECHO:
      * the IMPLEMENTED template is not valid JSON (`"files":["path",...]`), so an
        echo followed by a real marker parsed to None — no claim of success at all;
      * the BLOCKED template IS valid JSON, so an echo of it followed by a real
        IMPLEMENTED marker graded a finished ticket BLOCKED;
      * two attempts in one stream read as the first one.
    All three land on the same path: `main._parse_worker_result` sees a
    non-IMPLEMENTED payload, refuses to commit the dirty worktree, and the retry
    ladder runs `_reset_tree` — `git reset --hard` + `git clean -fd` over work that
    was finished. That is the incident this module exists to stop, entered from the
    other end.

    Unparseable matches are SKIPPED rather than being the answer, for the same
    reason: a half-written final block must fall back to the complete claim before
    it, never to None. So is a block whose notes are still `<reason>`: it is the
    prompt, echoed back whole by pi's own events or parroted by the model, and a real
    run blocked with the note "<reason>" because of it."""
    found = None
    for match in _MARKER_RE.finditer(text):
        if (parsed := _loads(match)) is not None and not main._degenerate.is_template(parsed):
            found = parsed
    return found


def _marker_strings(node):
    """Every string under a decoded event that carries a marker, in DOCUMENT order.

    Order is the point — `stack.pop()` on a plain `extend` walks a dict's values
    backwards, which would make "the last marker" mean "whichever one the traversal
    happened to reach last" the moment one event carries two."""
    stack = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            stack.extend(reversed(list(cur.values())))
        elif isinstance(cur, list):
            stack.extend(reversed(cur))
        elif isinstance(cur, str) and '<<<RESULT>>>' in cur:
            yield cur


def extract_marker_json(lines: list[str]) -> dict | None:
    """Parse the <<<RESULT>>>...<<<END>>> block from worker output. Returns None if absent.

    Two shapes, because runtimes differ in how they surface assistant text:
      - PLAIN: the marker sits in the stream as-is (claude).
      - JSON-ESCAPED: the marker is the VALUE of a field inside a JSONL event, so the
        braces and newlines are backslash-escaped and the raw regex cannot see it
        (codex: {"item":{"type":"agent_message","text":"<<<RESULT>>>\\n{...}"}}; pi's
        `message_end`, which restates the whole message its dropped deltas streamed).
    A real ticket proved the cost of missing the second: codex implemented the change
    correctly, said so in the marker, and the runner reported "no changes produced".

    EVERY branch reads the LAST parseable marker, never the first — see `_last_parsed`.
    """
    if (found := _last_parsed(''.join(lines))) is not None:
        return found
    # JSON-escaped: decode each event and re-scan any string values it carries. Every
    # event is visited (no early return) so a stream whose last event carries the real
    # marker is not outranked by an echo in its first.
    found = None
    for line in lines:
        line = line.strip()
        if not line.startswith('{') or '<<<RESULT>>>' not in line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        for text in _marker_strings(ev):
            found = _last_parsed(text) or found
    return found
