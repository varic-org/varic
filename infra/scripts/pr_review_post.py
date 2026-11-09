#!/usr/bin/env python3
"""Map review findings onto a PR's diff and post them as ONE review with inline comments.

Why this is a script and not a model instruction
------------------------------------------------
Anchoring a finding to a diff line is arithmetic, not judgment. A model asked to do it
will occasionally hand GitHub a line that is not in the diff, and the whole review POST
fails with one unhelpful 422 — losing every comment, not just the bad one. So the model
produces findings; this script decides where they land.

Two failure modes are baked in because both happened on a real run (PR #451, 2026-08-17):

1. **GitHub omits `patch` for large files.** `/pulls/{n}/files` returns the file with no
   patch body, which naively reads as "this file has zero changed lines" and silently
   demotes every finding in it. We fall back to `git diff --unified=0 base...head -- <file>`
   in a local clone, which knows the truth.
2. **The REST *list* endpoints can 404 while single-object reads and writes are fine.**
   Mapping therefore never requires the API (local git is authoritative when available),
   and verification falls back to GraphQL, which stayed up when REST did not.

Input JSON (see docs/PR_REVIEW_WORKFLOW.md for the full contract):

    {
      "target":   {"repo": "owner/name", "pr": 451, "head_sha": "...", "base_sha": "..."},
      "body":     "the review summary, already written in prose",
      "findings": [
        {"file": "...", "line": 123, "severity": "CRITICAL|HIGH|MEDIUM|LOW",
         "category": "correctness", "verdict": "CONFIRMED|PLAUSIBLE",
         "title": "one line", "body": "markdown"}
      ]
    }

Exit codes: 0 posted (or dry-run OK), 2 bad input, 3 nothing mappable, 4 post failed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

SEVERITY_BADGE = {
    'CRITICAL': '🔴 **CRITICAL**',
    'HIGH': '🟠 **HIGH**',
    'MEDIUM': '🟡 **MEDIUM**',
    'LOW': '⚪ **LOW**',
}
SEVERITY_RANK = {'CRITICAL': 0, 'HIGH': 1, 'MEDIUM': 2, 'LOW': 3}

# How far a finding may be moved to reach a changed line before we give up and put it in
# the body instead. Findings often point at the function that must change rather than at
# the touched line itself; 40 covers that without silently relocating a finding to an
# unrelated hunk.
DEFAULT_SNAP = 40

HUNK_RE = re.compile(r'^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@')


def _run(cmd: list[str], cwd: str | None = None) -> tuple[int, str, str]:
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def right_lines_from_patch(patch: str | None) -> set[int]:
    """Lines present on the RIGHT side of a unified diff — the only ones GitHub accepts."""
    out: set[int] = set()
    if not patch:
        return out
    ln: int | None = None
    for line in patch.split('\n'):
        m = HUNK_RE.match(line)
        if m:
            ln = int(m.group(1))
            continue
        if ln is None:
            continue
        if line.startswith('+'):
            out.add(ln)
            ln += 1
        elif line.startswith('-') or line.startswith('\\'):
            continue
        else:
            ln += 1
    return out


def api_changed_lines(repo: str, pr: int) -> dict[str, set[int]]:
    """Changed lines per file from the API. Files whose patch GitHub omitted map to an
    EMPTY set, which the caller must treat as 'unknown', never as 'no changes'."""
    rc, out, err = _run(['gh', 'api', f'repos/{repo}/pulls/{pr}/files', '--paginate'])
    if rc != 0:
        print(
            f'[pr-review] file list unavailable ({err.strip()[:120]}); using local git only',
            file=sys.stderr,
        )
        return {}
    try:
        files = json.loads(out)
    except json.JSONDecodeError:
        return {}
    return {f['filename']: right_lines_from_patch(f.get('patch')) for f in files}


def git_changed_lines(repo_path: str, base: str, head: str, path: str) -> set[int]:
    rc, out, _ = _run(['git', 'diff', '--unified=0', f'{base}...{head}', '--', path], cwd=repo_path)
    if rc != 0:
        return set()
    return right_lines_from_patch(out)


def local_head_matches(repo_path: str, head_sha: str) -> bool:
    """A finding's line numbers are only meaningful against the commit they were read at."""
    rc, out, _ = _run(['git', 'rev-parse', 'HEAD'], cwd=repo_path)
    return rc == 0 and out.strip() == head_sha


def resolve_anchor(line: int, changed: set[int], snap: int) -> tuple[int | None, bool]:
    if line in changed:
        return line, False
    near = [l for l in changed if abs(l - line) <= snap]
    if not near:
        return None, False
    return min(near, key=lambda l: abs(l - line)), True


def build_comment(f: dict, anchor: int, snapped: bool) -> dict:
    badge = SEVERITY_BADGE.get((f.get('severity') or '').upper(), '')
    verdict = f.get('verdict')
    bits = [b for b in (badge, f'`{f["category"]}`' if f.get('category') else None) if b]
    head = ' · '.join(bits)
    if verdict:
        head = f'{head} · **{verdict}**' if head else f'**{verdict}**'
    header = f'{head} — **{f["title"]}**\n\n' if head else f'**{f["title"]}**\n\n'
    tail = ''
    if snapped:
        tail = (
            '\n\n<sub>↳ anchored to the nearest changed line; the code discussed is at '
            f'**{f["file"]}:{f["line"]}**.</sub>'
        )
    return {
        'path': f['file'],
        'line': anchor,
        'side': 'RIGHT',
        'body': header + f.get('body', '') + tail,
    }


def render_unmappable(items: list[dict]) -> str:
    if not items:
        return ''
    lines = [
        '',
        '---',
        '',
        '### Findings outside this diff',
        '',
        'These could not be anchored inline — the code they describe is not on a changed '
        'line (often the correct place to fix a bug the diff only exposed).',
        '',
    ]
    for f in items:
        badge = SEVERITY_BADGE.get((f.get('severity') or '').upper(), '')
        v = f' · **{f["verdict"]}**' if f.get('verdict') else ''
        lines.append(f'- {badge}{v} — **{f["title"]}** — `{f["file"]}:{f["line"]}`')
        body = (f.get('body') or '').strip()
        if body:
            first = body.split('\n\n')[0].replace('\n', ' ')
            lines.append(f'  <br><sub>{first}</sub>')
    return '\n'.join(lines)


def verify_via_graphql(repo: str, pr: int, review_id: int) -> int | None:
    """REST list endpoints have been observed 404-ing while writes succeed; GraphQL held up."""
    owner, name = repo.split('/', 1)
    q = (
        '{repository(owner:"%s",name:"%s"){pullRequest(number:%d)'
        '{reviews(last:5){nodes{databaseId comments{totalCount}}}}}}' % (owner, name, pr)
    )
    rc, out, _ = _run(['gh', 'api', 'graphql', '-f', f'query={q}'])
    if rc != 0:
        return None
    try:
        nodes = json.loads(out)['data']['repository']['pullRequest']['reviews']['nodes']
    except (KeyError, json.JSONDecodeError, TypeError):
        return None
    for n in nodes:
        if n.get('databaseId') == review_id:
            return (n.get('comments') or {}).get('totalCount')
    return None


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument('findings_json', help='path to the findings JSON (see module docstring)')
    ap.add_argument('--repo-path', default='.', help='local clone used for diff truth')
    ap.add_argument('--snap', type=int, default=DEFAULT_SNAP)
    ap.add_argument(
        '--dry-run', action='store_true', help='print the mapping and the body; post nothing'
    )
    ap.add_argument('--out', help='write the built payload here (useful with --dry-run)')
    ap.add_argument(
        '--allow-head-drift',
        action='store_true',
        help='post even if the local HEAD is not the PR head (line numbers may lie)',
    )
    a = ap.parse_args()

    try:
        with open(a.findings_json) as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        print(f'[pr-review] cannot read {a.findings_json}: {exc}', file=sys.stderr)
        return 2

    target = data.get('target') or {}
    repo, pr = target.get('repo'), target.get('pr')
    head_sha, base_sha = target.get('head_sha'), target.get('base_sha')
    findings = data.get('findings') or []
    if not (repo and pr and head_sha and base_sha):
        print('[pr-review] target needs repo, pr, head_sha and base_sha', file=sys.stderr)
        return 2

    have_local = os.path.isdir(os.path.join(a.repo_path, '.git'))
    if have_local and not local_head_matches(a.repo_path, head_sha):
        msg = (
            '[pr-review] local HEAD is not the PR head — line numbers were read against a '
            'different commit'
        )
        if not a.allow_head_drift:
            print(
                msg + '. Refusing to post; check out the PR head or pass --allow-head-drift.',
                file=sys.stderr,
            )
            return 2
        print(msg + ' (continuing: --allow-head-drift)', file=sys.stderr)

    api_map = api_changed_lines(repo, pr)

    findings = sorted(
        findings, key=lambda f: SEVERITY_RANK.get((f.get('severity') or '').upper(), 9)
    )

    comments: list[dict] = []
    unmappable: list[dict] = []
    snapped_count = 0
    for f in findings:
        if not f.get('file') or not f.get('line'):
            unmappable.append(f)
            continue
        changed = api_map.get(f['file']) or set()
        # An empty set from the API means "patch omitted" as often as "no changes", so the
        # local clone gets the final word whenever we have one.
        if not changed and have_local:
            changed = git_changed_lines(a.repo_path, base_sha, head_sha, f['file'])
        if not changed:
            unmappable.append(f)
            continue
        anchor, snapped = resolve_anchor(int(f['line']), changed, a.snap)
        if anchor is None:
            unmappable.append(f)
            continue
        snapped_count += snapped
        comments.append(build_comment(f, anchor, snapped))

    body = (data.get('body') or '').rstrip() + render_unmappable(unmappable)

    print(
        f'[pr-review] {len(comments)} inline · {len(unmappable)} in body · '
        f'{snapped_count} snapped to a nearby changed line'
    )
    if not comments and not body.strip():
        print('[pr-review] nothing to post', file=sys.stderr)
        return 3

    payload = {'commit_id': head_sha, 'event': 'COMMENT', 'body': body, 'comments': comments}
    if a.out:
        with open(a.out, 'w') as fh:
            json.dump(payload, fh, indent=1)

    if a.dry_run:
        print('--- review body ---')
        print(body)
        for c in comments:
            print(f'  {c["path"]}:{c["line"]}')
        return 0

    tmp = a.out or os.path.join(os.path.dirname(a.findings_json) or '.', '.pr-review-payload.json')
    with open(tmp, 'w') as fh:
        json.dump(payload, fh)

    rc, out, err = _run(
        ['gh', 'api', f'repos/{repo}/pulls/{pr}/reviews', '--method', 'POST', '--input', tmp]
    )
    if rc != 0:
        print(f'[pr-review] POST failed: {err.strip()[:400]}', file=sys.stderr)
        print(f'[pr-review] payload kept at {tmp}', file=sys.stderr)
        return 4

    try:
        review = json.loads(out)
        rid, url = review.get('id'), review.get('html_url')
    except json.JSONDecodeError:
        rid, url = None, None

    print(f'[pr-review] posted: {url or "(no url returned)"}')
    if rid:
        n = verify_via_graphql(repo, pr, rid)
        if n is None:
            print(
                '[pr-review] could not verify comment count (API degraded); check the URL by hand'
            )
        elif n != len(comments):
            print(
                f'[pr-review] WARNING: posted {len(comments)} comments but the PR shows {n}',
                file=sys.stderr,
            )
        else:
            print(f'[pr-review] verified {n} inline comments landed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
