"""How a finished tool call is REPORTED — the log line and the live status frame.

Split out of agent_sdk.py (500-line file-size ratchet). Two audiences, one set of
hygiene rules, which is why they sit together: `_log_tool_call` writes the FB-33
diagnostic line into the debug log we collect from users, and
`_tool_result_status` / `_tool_result_detail` / `_emit_result_status` build the
one-line pill the live chat pipe renders. NEITHER may carry file contents or a raw
search pattern — a length plus a short digest (`_pattern_fingerprint`) answers what
a diagnosis asks without writing a customer's secret into a log.

One-way: the tool bodies in sdk_tools.py call into here; nothing here calls a tool.
"""

import hashlib
import logging
import math
import re
import time

_log = logging.getLogger('orchestrator.agent_sdk')


# ── tool-call instrumentation (FB-33) ────────────────────────────────────────
# run_turn — the agentic chat/edit path — logged NOTHING. A 19,242-line desktop debug
# log captured a real failure (chat told a user a string in their own repo did not
# exist) and contained no record of what was searched or what came back, so nobody
# could tell whether the model had received [no matches], [timeout] or [truncated].
# That indistinguishability IS the bug; these lines are what make the next report
# diagnosable without access to the reporter's machine.
#
# NEVER log file CONTENTS, and never a raw SEARCH PATTERN. Paths, markers, sizes and a
# fingerprint only — these lines ship inside the debug log attached to feedback, and a
# customer's source may not. The pattern is the sharp edge: "is this key used anywhere:
# sk-ant-…" is an ordinary thing to ask chat, and echoing it verbatim would write the
# secret into a log we collect. A length plus a short digest still answers the only
# questions a diagnosis asks — was it the same search twice? did the scope change
# between calls? — without carrying the text.
_TOOL_ARG_CHARS = 120

#: Result-string prefix → short label. Matched at the LAST line first: grep appends
#: [timeout]/[truncated] after partial results, and that trailing marker qualifies
#: everything above it.
_RESULT_MARKERS = (
    ('[no matches]', 'no-matches'),
    ('[timeout]', 'timeout'),
    ('[truncated', 'truncated'),
    ('[error]', 'error'),
    ('[ok]', 'ok'),
    ('[unavailable]', 'unavailable'),
    ('This project has no connected repository', 'no-repo'),
)


#: A grep match line is `path/to/file.py:42: content` — one per line. Marker and
#: facts lines never carry the `:<line>: ` shape, so counting these counts matches.
_MATCH_LINE_RE = re.compile(r'^.+?:\d+: ', re.MULTILINE)


def _tool_result_status(name: str, args: dict, text: str, elapsed_s: float, outcome=None) -> str:
    """One compact line about a FINISHED tool call, for the live status pill.

    FB-33 hygiene, same as _log_tool_call: the path the model asked about, the
    outcome, counts and elapsed — NEVER the search pattern (a secret is an
    ordinary thing to grep for) and NEVER file contents.

    read_file takes its verdict from `outcome` (read_file_outcome's out-of-band
    channel) because its success text is RAW file content — sniffing it let a log
    file starting with '[error]' forge a false failure pill. grep_code still
    reads its own markers: every content channel in a grep result is
    _defang_markers-armored, so there a marker line really is the tool speaking."""
    if name == 'get_diff':
        # Same out-of-band discipline as read_file, for the same reason: a patch's text
        # is customer source and a hunk beginning with marker vocabulary must not be able
        # to forge a verdict. _get_diff_tool hands the facts over directly.
        return _diff_result_status(outcome)
    if name == 'read_file':
        path = args.get('path') or 'file'
        if outcome == 'ok':
            n = len((text or '').splitlines())
            return f'Read {path} ({n} line{"s" if n != 1 else ""})'
        if outcome == 'truncated':
            return f'Read {path} (large file, truncated)'
        if outcome == 'no-repo':
            return 'No repository connected'
        return f'Could not read {path}'
    # grep_code
    marker = _outcome_marker(text)
    if marker == 'no-matches':
        return f'No matches ({elapsed_s:.1f}s)'
    if marker == 'no-repo':
        return 'No repository connected'
    if marker == 'error':
        return 'Search failed'
    n = len(_MATCH_LINE_RE.findall(text or ''))
    if marker == 'timeout':
        return f'Search timed out ({n} match{"es" if n != 1 else ""} so far)'
    plus = '+' if marker == 'truncated' else ''
    return f'Found {n}{plus} match{"es" if n != 1 else ""} ({elapsed_s:.1f}s)'


def _tool_result_detail(name: str, args: dict, text: str, outcome=None) -> str:
    """The FULL-RESULT detail for the live pipe's per-step detail panel (chat trace
    redesign, 2026-08-15). Two deliberately different policies:

    grep_code — the tool's full output text VERBATIM. grep_code already
    marker-defangs every content channel and bounds its own size, so this is the
    exact text the model saw; re-deriving or re-trimming it here would be a second
    truth. The matched lines echo the pattern only as the tool output itself does.

    read_file — FACTS ONLY: the outcome facts (path, line count, truncation state)
    and NEVER file content. A successful read's text IS raw customer source; it
    must not ride a frame.

    get_diff — SPLIT along the same line. The changed-file SUMMARY is paths and counts,
    which is exactly what the Changes pane already shows this user about this stream, so it
    rides verbatim. A PATCH is customer source (more revealing than a file read, since it
    is the code plus its history), so it degrades to the same facts-only line."""
    if name == 'grep_code':
        return text or ''
    if name == 'get_diff':
        kind = (outcome or {}).get('kind')
        if kind == 'summary':
            return text or ''
        if kind == 'patch':
            return (
                f'{outcome.get("path") or "file"} — patch read ({outcome.get("lines", 0)} lines).'
            )
        return text or ''
    path = args.get('path') or 'file'
    if outcome == 'ok':
        n = len((text or '').splitlines())
        return f'{path} — read fully ({n} line{"s" if n != 1 else ""}).'
    if outcome == 'truncated':
        return f'{path} — large file, read truncated.'
    if outcome == 'no-repo':
        return 'No repository connected.'
    return f'{path} — could not be read.'


def thinking_status(elapsed_s) -> str:
    """Label for a RESOLVED thinking step ('Thought for 12s'). Round-level honesty:
    a duration is claimed only when the measurement is sane (finite, >= 1s) —
    otherwise the bare 'Thought' rather than a fake number."""
    try:
        if elapsed_s is None or not math.isfinite(elapsed_s) or elapsed_s < 1:
            return 'Thought'
        return f'Thought for {int(round(elapsed_s))}s'
    except Exception:  # noqa: BLE001 — a label may never break the turn
        return 'Thought'


def _emit_result_status(
    on_result, name: str, args: dict, text: str, started: float, outcome=None
) -> None:
    """Best-effort, like _log_tool_call: a status line may never cost the answer.
    `on_result(status_line, detail, tool)` — the compact outcome line, the
    full-result detail (grep: verbatim output; read_file: facts only —
    _tool_result_detail), and the BARE TOOL NAME so the client can pair the
    result with the right start row even if tool calls ever run out of order
    (the SDK dispatches control requests as separate tasks — today's CLI runs
    them serially, but pairing must not depend on that)."""
    if on_result is None:
        return
    try:
        on_result(
            _tool_result_status(name, args, text, time.monotonic() - started, outcome=outcome),
            _tool_result_detail(name, args, text, outcome=outcome),
            name,
        )
    except Exception:  # noqa: BLE001 — a status may never break the turn
        pass


def _diff_result_status(outcome) -> str:
    """The compact outcome line for a finished get_diff call."""
    kind = (outcome or {}).get('kind')
    if kind == 'summary':
        n = outcome.get('files', 0)
        return (
            f'Read {n} changed file{"s" if n != 1 else ""} '
            f'(+{outcome.get("additions", 0)} -{outcome.get("deletions", 0)})'
        )
    if kind == 'patch':
        n = outcome.get('lines', 0)
        return (
            f'Read the patch for {outcome.get("path") or "file"} ({n} line{"s" if n != 1 else ""})'
        )
    if kind == 'stale':
        return 'The branch moved — patch not read'
    if kind == 'none':
        return f'No diff to read ({outcome.get("state")})'
    return 'Could not read the diff'


def _outcome_marker(text: str) -> str:
    """The outcome label a tool result carries, or 'ok' for a plain result."""
    if not text:
        return 'empty'
    lines = text.splitlines()
    for line in (lines[-1].strip(), lines[0].strip()):
        for prefix, label in _RESULT_MARKERS:
            if line.startswith(prefix):
                return label
    return 'ok'


def _clip(value) -> str:
    text = str(value)
    return text if len(text) <= _TOOL_ARG_CHARS else text[:_TOOL_ARG_CHARS] + '…'


def _pattern_fingerprint(pattern) -> str:
    """`len=27 sha=1f4a9c02` — enough to correlate two calls, useless to an eavesdropper."""
    text = str(pattern or '')
    digest = hashlib.sha256(text.encode('utf-8', errors='replace')).hexdigest()[:8]
    return f'len={len(text)} sha={digest}'


def _log_tool_call(name: str, args: dict, result: str, started: float) -> None:
    """One INFO line per tool call: what was asked, which marker came back, how long
    it took, how big the result was. Instrumentation may never break a turn, so every
    failure in here is swallowed."""
    try:
        ms = int((time.monotonic() - started) * 1000)
        shown = ', '.join(f'{k}={_clip(v)}' for k, v in args.items() if v != '' and v is not None)
        _log.info(
            'tool %s(%s) → %s in %dms, %d chars',
            name,
            shown,
            _outcome_marker(result),
            ms,
            len(result or ''),
        )
    except Exception:  # noqa: BLE001 — a log line may never cost the user their answer
        pass
