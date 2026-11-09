"""Review findings: splitting a diff, gathering findings out of a gate's input, and
turning one finding (or one invalid PR comment) into the proposal a human approves.

(KEEP IN LOCKSTEP with orchestrator/workflow_engine — the gate on either plane must
recognise the same set of shapes.) Split out of run_builder.py.
"""


# (KEEP IN LOCKSTEP with orchestrator/workflow_engine — copied verbatim. The gate on
# either plane must recognise the same set of shapes, or the same graph parks a
# human on one and posts nothing on the other.)
def split_diff_by_file(diff: str) -> list:
    """A unified diff split into one `{path, diff}` per file.

    Deterministic — `diff --git` already delimits it — so this is the source's own job,
    never a model's. A file whose header cannot be parsed keeps its hunk under a blank
    path rather than being dropped: silent truncation is the one unacceptable outcome.
    """
    if not (diff or '').strip():
        return []
    out, cur, path = [], [], ''
    for line in diff.splitlines(keepends=True):
        if line.startswith('diff --git '):
            if cur:
                out.append({'path': path, 'diff': ''.join(cur)})
            cur, path = [line], ''
            parts = line.split(' b/', 1)
            if len(parts) == 2:
                path = parts[1].strip()
        else:
            cur.append(line)
    if cur:
        out.append({'path': path, 'diff': ''.join(cur)})
    return out


def _checkpoint_proposal(summary):
    """A generic (non-review, non-reply) gate card: a summary and nothing to execute.

    The same five keys were written out twice inside GateExec — the empty-input
    fail-closed card and the per-row checkpoint — which is two places for a shape the
    approval path reads as one. (KEEP IN LOCKSTEP across planes.)
    """
    return {
        'summary': summary,
        'blast_radius': 'reversible',
        'integration': '',
        'capability': '',
        'params': {},
    }


NO_ISSUES_NOTE = 'The review found no issues on this PR — nothing to approve or post.'


def no_pr_target_error(n: int) -> str:
    """The review gate refusing to park findings it could never post.

    A review card is a promise: approve it and this goes on the PR. With no repo+number
    the promise cannot be kept, and the old code only found that out at APPROVAL — after
    a human had read every card and clicked. Fail here, while the run is still the
    thing that is wrong. (KEEP IN LOCKSTEP across planes.)
    """
    return (
        f'the review produced {n} finding(s) but this run names no PR to post them to, '
        'so nothing was parked for approval. A review gate needs the PR fetch upstream '
        'in the same run (it publishes repo + number). Wire it in and run again.'
    )


# (KEEP IN LOCKSTEP with orchestrator/workflow_engine — copied verbatim. The gate on
# either plane must recognise the same set of shapes, or the same graph parks a
# human on one and posts nothing on the other.)
def collect_findings(inp, *, from_run=False):
    """Every finding reachable in a gate's input, plus the review target.

    Returns `(findings, target)` or `(None, {})` when this is not a review input at all.

    `from_run=True` is the run-wide RESCAN — the gate reading every node output on the run
    because nothing review-shaped arrived on the wire. What that loses is PROVENANCE: on
    the wire a human drew an edge from a producing step into the gate, so whatever came
    down it IS the review, while a run's outputs also hold the run's INPUT. A fetched PR
    comment is finding-SHAPED (`list_review_comments` publishes id/user/path/line/body/
    html_url), so the bare "has a path and some prose" test turns a fix run's own 3
    comments into 3 review cards — for a PR the target cannot even name, because the fetch
    publishes `pr_number`, not `number`, which is what "no PR to post it to" was.
    No shape test can separate a comment about `src/x.py:12` from a finding about
    `src/x.py:12`; only who produced it can. So a rescan takes only what a producer MARKED
    as its own product — a `findings` list, or a `verdict` a refuter merged on — and never
    the bare shape. A fetched comment carries neither marker, at any nesting depth.

    Three shapes reach a review gate now:
      - one reviewer, run once            {findings: [...], repo, number, diff}
      - one reviewer, repeated per file   [ {findings: [...]}, ... ]
      - several reviewers converging      {lens: [ {findings: [...]}, ... ], ...}

    Order is preserved and NOTHING is dropped: a lens that failed one file carries an
    error item, which contributes no findings but is not silently skipped either — the
    node it came from is already `failed`, so the run reads `handled`.
    """
    found, target = [], {}
    seen_any = [False]

    def take(node):
        if isinstance(node, list):
            for x in node:
                take(x)
            return
        if not isinstance(node, dict):
            return
        # The review TARGET is captured from ANY dict on the way down, not only from a
        # findings-bearing one: a shaped step returns exactly its declared fields, so the
        # agreement and refutation steps carry findings WITHOUT repo/number. Losing them
        # posts a review at `{'repo': None, 'number': None}`, i.e. nowhere.
        for k in ('repo', 'number', 'diff'):
            if not target.get(k) and node.get(k):
                target[k] = node[k]
        if isinstance(node.get('findings'), list):
            seen_any[0] = True
            found.extend(node['findings'])
            return
        # A finding that has been THROUGH a refuter is a finding in its own right: the
        # verdict was merged onto it, so it no longer sits under a `findings` key.
        # `path` OR `file`: the review layer emits `path` (review.parse_review), while a
        # skill-declared findings shape names it `file`. Recognising only one silently
        # dropped every VERIFIED finding, so the raw pre-refutation copies won instead —
        # the human was asked to approve findings nothing had checked.
        # A `verdict` alone marks it: a finding that has been through a refuter is one,
        # even when it names no file. Not every finding has a line — "this behaviour
        # changed with no test at all" is a real finding about the whole diff, and
        # requiring a path silently dropped it AFTER verification.
        # The bare shape is trusted only on the wire (see `from_run` above) — under a
        # rescan an unmarked finding-shaped dict is just as likely to BE the input.
        if node.get('verdict') or (
            not from_run
            and (node.get('file') or node.get('path'))
            and (node.get('summary') or node.get('body') or node.get('title'))
        ):
            seen_any[0] = True
            found.append(node)
            return
        # A fan-in dict: {node_id: <that node's whole output>}. Only descend one level —
        # deeper would start mining unrelated payloads for anything called `findings`.
        for v in node.values():
            if isinstance(v, (list, dict)):
                take(v)

    take(inp)
    if not seen_any[0]:
        return None, target
    # REFUTED findings are COUNTED, not shown: a review that refutes nothing is not being
    # adversarial with itself, so the number is stated — but a human should not be asked to
    # approve something a verifier already disproved.
    # A finding that has been through a refuter carries a `verdict`. When both the raw
    # and the verified copies reach the gate (the graph feeds it both, so a CLEAN pr can
    # still say so), the verified ones supersede — otherwise every finding would be
    # parked twice, once judged and once not.
    verified = [f for f in found if isinstance(f, dict) and f.get('verdict')]
    if verified:
        found = verified
    # DEDUPE. The scan walks every node output on the run, and a graph legitimately holds
    # the same finding at several stages — raised by a lens, merged by agreement, judged by
    # the refuter, then kept by a filter step. Each stage is a separate output, so without
    # this the human is asked to approve one defect three times.
    #
    # Found by a REAL run (project-todo #16): the graph's own filter said 4 findings and
    # the gate parked 12. Every fake-model test in the suite passed, because a fake graph
    # holds each finding once. `.claude/workflows/pr-review.js` has always done this —
    # `seen` on file:line:summary — and the drawn version needed it the moment the pipeline
    # grew more than one stage.
    seen, unique = set(), []
    for f in found:
        d = f if isinstance(f, dict) else {}
        key = (
            str(d.get('file') or d.get('path') or ''),
            str(d.get('line') or ''),
            str(d.get('title') or d.get('summary') or '')[:60].strip().lower(),
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(f)
    found = unique
    kept = [f for f in found if str((f or {}).get('verdict') or '').upper() != 'REFUTED']
    target['refuted_count'] = len(found) - len(kept)
    return kept, target


def _reply_proposal(c, repo, pr_number):
    """One invalid comment → a structured gate proposal (kind='reply_proposal'):
    the comment plus the PROPOSED REPLY (the classifier's reason). Approving posts
    nothing by itself — the downstream reply node posts only the approved ones."""
    loc = (
        f'{c.get("path")}:{c.get("line")}'
        if c.get('path') and c.get('line')
        else (c.get('path') or '')
    )
    reply = c.get('reason') or 'No change needed for this comment.'
    return {
        'integration': 'github',
        'capability': 'reply_comment',
        'kind': 'reply_proposal',
        'blast_radius': 'reversible',
        'comment': {k: c.get(k) for k in ('id', 'user', 'path', 'line', 'body', 'html_url')},
        'reply': reply,
        'summary': (f'{loc} — ' if loc else '') + f'reply: {reply[:140]}',
        'params': {'repo': repo, 'pr_number': pr_number, 'comment_id': c.get('id')},
    }


def _finding_dict(f):
    """A review Finding → the plain dict a node output / gate proposal carries.

    `title`/`suggestion`/`start_line` are additive: a proposal persisted before they
    existed simply lacks the keys, and `_findings_from` reads them with .get()."""
    return {
        'body': f.body,
        'path': f.path,
        'line': f.line,
        'severity': f.severity,
        'title': f.title,
        'suggestion': f.suggestion,
        'start_line': f.start_line,
    }


def _findings_from(dicts):
    """Rebuild review Findings from carried dicts (node output or gate proposals).
    Every new field is optional so an OLD proposal replays exactly as it used to."""
    from .review import Finding

    return [
        Finding(
            body=d.get('body', ''),
            path=d.get('path'),
            line=d.get('line'),
            severity=d.get('severity', 'info'),
            title=d.get('title') or '',
            suggestion=d.get('suggestion'),
            start_line=d.get('start_line'),
        )
        for d in dicts
        if isinstance(d, dict)
    ]


def _finding_proposal(f, repo, number):
    """One review finding → a structured gate proposal (kind='review_finding').

    `file` OR `path`: the review layer emits `path`, a skill-declared findings shape names
    it `file`. Reading only `path` meant every finding from a declared lens arrived with no
    location — so `build_review` could not anchor it in the diff and folded ALL of them into
    the summary body. The review posted a wall of prose and not one inline comment.
    `collect_findings` learned this distinction; the thing that CONSUMES the finding did not.

    The body is composed for the same reason: the declared shape carries `summary`,
    `failure_scenario` and `evidence`, and no `body` at all — so a lens's findings posted
    with an empty comment.
    (KEEP IN LOCKSTEP with orchestrator/workflow_engine._finding_proposal.)
    """
    if not isinstance(f, dict):
        f = {'body': str(f)}
    path = f.get('path') or f.get('file')
    line = f.get('line')
    sev = f.get('severity', 'info') or 'info'
    title = f.get('title') or ''
    body = f.get('body') or _finding_body(f)
    loc = f'{path}:{line}' if path and line else (path or '')
    return {
        'integration': 'github',
        'capability': 'post_review',
        'kind': 'review_finding',
        'severity': sev,
        'path': path,
        'line': line,
        'body': body,
        'title': title,
        'suggestion': f.get('suggestion'),
        'start_line': f.get('start_line'),
        'blast_radius': 'reversible',
        # The gate card shows the title when there is one — the human approving this
        # is reading a list, and a bolded verdict scans where a paragraph does not.
        'summary': (f'{loc} — ' if loc else '') + (title or body)[:140],
        'params': {'repo': repo, 'number': number},
    }


def _finding_body(f) -> str:
    """The comment a declared finding deserves: the defect, how it fails, the evidence,
    and — when a verifier judged it — what the verifier concluded. Assembled here rather
    than asked of the model, because a shape that already carries these fields separately
    should not also be asked to concatenate them."""
    parts = [str(f.get('summary') or '').strip()]
    if f.get('failure_scenario'):
        parts.append(f'\n**Failure scenario.** {f["failure_scenario"]}')
    if f.get('evidence'):
        parts.append(f'\n\n**Evidence.**\n```\n{f["evidence"]}\n```')
    if f.get('fix_sketch'):
        parts.append(f'\n**Suggested fix.** {f["fix_sketch"]}')
    if f.get('verdict'):
        why = str(f.get('reason') or f.get('verify_reason') or '').strip()
        parts.append(f'\n\n<sub>{f["verdict"]}{f" — {why}" if why else ""}</sub>')
    return ''.join(p for p in parts if p).strip()
