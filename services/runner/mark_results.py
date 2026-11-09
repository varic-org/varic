"""Per-mark outcomes for an extension-envelope run (EVIDENCE_THROUGH_PLAN §4).

The outcome channel's runner half. After an envelope run (a claimed ticket id starting
`EXT-`) the runner reads two machine-readable signals the objective's standing rules
required of the agent and reports them on the completion payload as `mark_results`:

  * a commit trailer — `Varic-Mark: <key>` on its own line — marks a commit as THE
    change for one mark → `{key, outcome: 'placed', sha}`. The trailer, never the
    commit ordinal, is the attribution key (ordinals shift the moment one mark cannot
    be placed). First trailer per key wins; a commit with no trailer is noted in the
    runner log and ignored for results.
  * a final-output line — `VARIC-MARK-RESULT: <key> could_not_place — <reason>` →
    `{key, outcome: 'could_not_place', reason}`. The separator is tolerated as an em
    dash, en dash or hyphen, with any surrounding whitespace; codex-style JSONL
    transcripts (where the line rides JSON-escaped inside an event) are unescaped and
    re-scanned, the `_extract_marker_json` precedent.

`placed` wins over `could_not_place` for the same key: a commit is evidence, a sentence
is a claim. Everything here is best-effort by contract — `collect` catches everything
and answers `[]`, because completion (the queue's spine) must never block on the audit
channel riding it.

A sibling of main (see `main._seam_module`): main.py is AT the file-size ceiling, and
everything it needs from main is reached as `main.<name>`.
"""

import json
import re
import sys

main = sys.modules['runner.main']

TRAILER_PREFIX = 'Varic-Mark:'
RESULT_PREFIX = 'VARIC-MARK-RESULT:'

# `VARIC-MARK-RESULT: <key> could_not_place — <reason>` — separator em/en dash or
# hyphen(s), all optional whitespace tolerated, reason optional.
_RESULT_RE = re.compile(
    re.escape(RESULT_PREFIX) + r'\s*(\S+)\s+could_not_place\s*(?:[—–-]+\s*)?(.*)'
)
_TRAILER_RE = re.compile(r'^\s*' + re.escape(TRAILER_PREFIX) + r'\s*(\S+)\s*$', re.MULTILINE)

# One ASCII Unit Separator between commits; %H%n%B keeps sha and body apart. git never
# emits \x1f in a hash and a commit message containing one only splits that message.
_GIT_FORMAT = '%H%n%B%x1f'


def is_envelope_batch(ticket_ids) -> bool:
    """Does this claim carry a build's envelope ticket (`EXT-<build_id>`)?"""
    return any(str(tid).startswith('EXT-') for tid in ticket_ids or [])


def parse_trailer_commits(git_log_text: str) -> list:
    """`[{key, outcome: 'placed', sha}]` from `git log --format='%H%n%B%x1f'` output,
    OLDEST FIRST — the first commit carrying a key is that mark's commit and later
    repeats are ignored. A commit with no trailer is noted in the runner log (the
    objective demanded one per commit) and produces no result."""
    seen: dict = {}
    for record in (git_log_text or '').split('\x1f'):
        record = record.strip('\n')
        if not record.strip():
            continue
        sha, _, body = record.partition('\n')
        sha = sha.strip()
        if not sha:
            continue
        match = _TRAILER_RE.search(body)
        if match is None:
            print(
                f'[varic-runner] mark-results: commit {sha[:12]} carries no '
                f'{TRAILER_PREFIX} trailer — not attributable to any mark.',
                flush=True,
            )
            continue
        key = match.group(1)
        if key not in seen:
            seen[key] = {'key': key, 'outcome': 'placed', 'sha': sha}
    return list(seen.values())


def _texts_of(log_text: str):
    """Every string value of any JSONL event line carrying the RESULT prefix, then the
    raw transcript — so a JSON-escaped line (codex: the marker is a VALUE inside an
    event, braces and newlines backslash-escaped) is still seen. Mirrors the second
    shape `main._extract_marker_json` learned the expensive way. DECODED VALUES FIRST:
    first-report-per-key-wins would otherwise keep the raw line's still-escaped tail
    (`\\u2014 …"}}`) as the reason instead of the decoded sentence."""
    for line in (log_text or '').splitlines():
        line = line.strip()
        if not line.startswith('{') or RESULT_PREFIX not in line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        stack = [event]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                stack.extend(node.values())
            elif isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, str) and RESULT_PREFIX in node:
                yield node
    yield log_text


def parse_result_lines(log_text: str) -> list:
    """`[{key, outcome: 'could_not_place', reason}]` from the agent's output text.
    First report per key wins (deterministic under a retried or echoed line)."""
    seen: dict = {}
    for text in _texts_of(log_text):
        for match in _RESULT_RE.finditer(text or ''):
            key = match.group(1)
            if key in seen:
                continue
            reason = ' '.join(match.group(2).split())
            seen[key] = {
                'key': key,
                'outcome': 'could_not_place',
                'reason': reason[:2000],
            }
    return list(seen.values())


def merge(placed: list, could_not: list) -> list:
    """One result per key, placed winning: the commit exists whatever the agent said."""
    placed_keys = {item['key'] for item in placed}
    return placed + [item for item in could_not if item['key'] not in placed_keys]


def collect(base_ref: str, branch: str, ticket_ids, logs: dict, fallback_log: str) -> list:
    """The whole channel: `[]` for a non-envelope batch, else the merged results read
    from the work branch's new commits (`base_ref..branch` — the same range
    `_branch_commit_count` calls "work this run produced") and from the per-ticket
    transcripts (plus `fallback_log`, the legacy single-orchestrator capture).

    NEVER RAISES. Any failure logs and answers `[]`: the completion POST this feeds is
    the call the queue insists on, and an audit channel that could wedge it would cost
    more than it reports.
    """
    try:
        if not is_envelope_batch(ticket_ids):
            return []
        res = main._git(
            ['log', '--reverse', f'--format={_GIT_FORMAT}', f'{base_ref}..{branch}'],
            check=False,
        )
        placed = parse_trailer_commits(res.stdout) if res.returncode == 0 else []
        if res.returncode != 0:
            print(
                f'[varic-runner] mark-results: git log {base_ref}..{branch} failed: '
                f'{(res.stderr or "").strip()}',
                flush=True,
            )
        text = '\n'.join([*(logs or {}).values(), fallback_log or ''])
        results = merge(placed, parse_result_lines(text))
        if results:
            print(
                f'[varic-runner] mark-results: reporting {len(results)} mark outcome(s) '
                f'({sum(1 for r in results if r["outcome"] == "placed")} placed).',
                flush=True,
            )
        return results
    except Exception as exc:
        print(
            f'[varic-runner] mark-results: collection failed ({exc!r}) — completing without.',
            flush=True,
        )
        return []
