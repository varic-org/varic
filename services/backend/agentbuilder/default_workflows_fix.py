"""The "Fix PR comments" default graph — classify, fan out by severity, land, reply.

Pure module-level data, lifted out of `default_workflows.py` unchanged. A LEAF, like
`default_workflows_pr_review`: it imports nothing, so nothing here can cycle.

Edge ORDER in `_FIX_EDGES` is behaviour, not formatting — pauses serialize in topo
(Kahn queue) order, so the invalid lane is declared before the coding launch and the
reply gate parks first. `test_seed_lockstep` pins that order on both planes.
"""

# ── "Fix PR comments": the classify-and-route comment-fix graph ───────────────
# Same node shapes the canvas 'fix' template produces. The GENERIC per-item
# classify (llm) fans out on its non-empty labels; the three severity lanes
# converge on ONE coding fix built on a staging branch cut from the PR head;
# the 'invalid' lane parks per-comment reply proposals. Invalid-path edges are
# declared FIRST: pauses serialize in topo (Kahn queue) order, so the instant
# reply gate parks before the coding launch — a fix-gate rejection can never
# kill replies the human already approved.
_FIX_CLASSIFY_INSTRUCTIONS = (
    'Each item is one inline review comment on a pull request; CONTEXT is the PR '
    'diff. Label a comment "invalid" when it is not an actionable code-change '
    'request or is wrong for this diff — its reason will be proposed as the reply '
    'to the reviewer. Otherwise label its severity: critical, major or minor.'
)

_FIX_OBJECTIVE = (
    'Address these PR review comments, most severe first. Each line is one '
    'comment (JSON with path/line/body).\n'
    '\nCritical:\n{{ classify.groups_text.critical }}\n'
    '\nMajor:\n{{ classify.groups_text.major }}\n'
    '\nMinor:\n{{ classify.groups_text.minor }}'
)

_FIX_NODES = [
    {
        'id': 'start',
        'type': 'trigger',
        'config': {
            'label': 'Run manually · PR #',
            'sub': 'Manual · pr_number',
            'ic': '▶',
            'cfg': {'trigger': 'manual.pr'},
        },
    },
    {
        'id': 'fetch',
        'type': 'read',
        'config': {
            'label': 'Fetch review comments',
            'sub': 'GitHub · pr.comments',
            'ic': '👁',
            'cfg': {'integration': 'github', 'capability': 'pr.comments'},
        },
    },
    {
        'id': 'classify',
        'type': 'llm',
        'config': {
            'label': 'Classify comments',
            'sub': 'invalid / critical / major / minor',
            'ic': '⚖',
            'cfg': {
                'options': '["invalid", "critical", "major", "minor"]',
                'items': '{{ fetch.comments }}',
                'context': '{{ fetch.diff }}',
                'instructions': _FIX_CLASSIFY_INSTRUCTIONS,
            },
        },
    },
    {
        'id': 'fix',
        'type': 'launch_run',
        # harness 'quick_fix': comment-fixes default to the lean crew — the node
        # override beats the project harness on this run only.
        'config': {
            'label': 'Build fix (staging)',
            'sub': 'runner · fix in place → {{ fetch.head_branch }}',
            'ic': '🤖',
            'cfg': {
                'objective': _FIX_OBJECTIVE,
                'delivery': '{"mode": "branch", "base_branch": "{{ fetch.head_branch }}"}',
                'harness': 'quick_fix',
            },
        },
    },
    {
        'id': 'gate',
        'type': 'gate',
        'config': {
            'label': 'Review the fix',
            'sub': 'approve before acting',
            'ic': '🧑‍⚖️',
            'cfg': {},
        },
    },
    {
        'id': 'land',
        'type': 'action',
        'config': {
            'label': 'Land fix on PR',
            'sub': 'GitHub · land_fix',
            'ic': '🐙',
            'cfg': {'integration': 'github', 'capability': 'land_fix'},
        },
    },
    {
        'id': 'reply',
        'type': 'action',
        'config': {
            'label': 'Reply · addressed',
            'sub': 'GitHub · reply_comment',
            'ic': '↩',
            'cfg': {'integration': 'github', 'capability': 'reply_comment'},
        },
    },
    {
        'id': 'replygate',
        'type': 'gate',
        'config': {
            'label': 'Review replies',
            'sub': 'approve proposed replies',
            'ic': '🧑‍⚖️',
            'cfg': {},
        },
    },
    {
        'id': 'replyinvalid',
        'type': 'action',
        # on_failure=continue: a total invalid-reply post failure (transient GitHub
        # outage) must NOT fail the run before the human reviews the built fix diff.
        'config': {
            'label': 'Reply · not actionable',
            'sub': 'GitHub · reply_comment',
            'ic': '↩',
            'cfg': {
                'integration': 'github',
                'capability': 'reply_comment',
                'source': 'approved_proposals',
                'on_failure': 'continue',
            },
        },
    },
]
_FIX_EDGES = [
    {'source': 'start', 'target': 'fetch'},
    {'source': 'fetch', 'target': 'classify'},
    {'source': 'classify', 'target': 'replygate', 'branch': 'invalid'},
    {'source': 'replygate', 'target': 'replyinvalid'},
    {'source': 'classify', 'target': 'fix', 'branch': 'critical'},
    {'source': 'classify', 'target': 'fix', 'branch': 'major'},
    {'source': 'classify', 'target': 'fix', 'branch': 'minor'},
    {'source': 'fix', 'target': 'gate'},
    {'source': 'gate', 'target': 'land'},
    {'source': 'land', 'target': 'reply'},
]
