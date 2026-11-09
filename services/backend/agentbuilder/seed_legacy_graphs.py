"""What an UNEDITED seeded Slack GRAPH can still look like — every wiring the card has
shipped as, and the node configs that went with the ones it no longer has.

A LEAF: imports nothing. Sibling of the prose history in the legacy-cfg module, and split
from it because the two answer different questions — that one asks "is this STEP still
ours", this one asks "is this WIRING still ours" — and because between them they would put
the parent over the 500-line ceiling.

WHY A GRAPH NEEDS ITS OWN PIN. A cfg pin cannot carry a change that ADDS OR REMOVES a node,
and the acknowledgement is exactly that. `_upgrade_seeded_graph` therefore judges the EDGE
LIST: a row whose edges are byte-equal to a list below has never been re-wired by a human,
so the seed may bring it forward. One moved wire and the graph is theirs.

FIVE SHAPES, AND THEY ALL CONVERGE ON THE CURRENT ONE. These are default workflows — the
product's, not the user's — so a project still on the shape that shipped three weeks ago
should end up running what everyone else runs. V3 and V4 have no debug lane at all;
upgrading them adds it, and that is the intent rather than a side effect.

NEVER DELETE ONE. A shape dropped from here turns "unedited" into "customized" for every
project still holding it, and the upgrade skips them forever.

THE NODE CONFIGS are only the ones the graph pass actually judges: every NON-AGENT node
whose config changed, plus every node the current seed no longer has. Agent steps that are
still in the seed are deliberately absent — they are carried across untouched and judged
one at a time by `_upgrade_seeded_agent_steps`, so a step a human tuned survives a re-wire.
They are compared with the materialized keys (`model`, `skills`, `_seed_skill`) removed, so
a stored row that materialization filled still matches the template it came from.
"""

#: V1 (02eaf706) — the ack-era lane, and the shape that produced the 2026-09-14 silence:
#: `dar_investigate` had no failure twin, so an investigation that could not finish routed
#: nowhere. 23 edges. THIS IS THE ONE A LIVE PROJECT IS ALMOST CERTAINLY ON — the card was
#: re-seeded with `ack` on 2026-09-13 — and without it the no-silence fix reaches nobody who
#: already has the workflow.
_SLACK_EDGES_V1 = [
    {'source': 'start', 'target': 'ack'},
    {'source': 'ack', 'target': 'classify'},
    {'source': 'ack', 'target': 'classify', 'branch': 'failure'},
    {'source': 'classify', 'target': 'respond', 'branch': 'clarify'},
    {'source': 'classify', 'target': 'respond', 'branch': 'question'},
    {'source': 'respond', 'target': 'respondreply'},
    {'source': 'classify', 'target': 'ackdebug', 'branch': 'debug'},
    {'source': 'ackdebug', 'target': 'dar_investigate'},
    {'source': 'ackdebug', 'target': 'dar_investigate', 'branch': 'failure'},
    {'source': 'dar_investigate', 'target': 'dar_diagreply'},
    {'source': 'dar_diagreply', 'target': 'dar_debuggate'},
    {'source': 'dar_diagreply', 'target': 'dar_debuggate', 'branch': 'failure'},
    {'source': 'dar_debuggate', 'target': 'dar_debugfix'},
    {'source': 'dar_debugfix', 'target': 'dar_debugreply'},
    {'source': 'dar_debugfix', 'target': 'dar_debugreply', 'branch': 'failure'},
    {'source': 'classify', 'target': 'ackfix', 'branch': 'fix'},
    {'source': 'classify', 'target': 'ackfix', 'branch': 'build'},
    {'source': 'ackfix', 'target': 'summarize'},
    {'source': 'ackfix', 'target': 'summarize', 'branch': 'failure'},
    {'source': 'summarize', 'target': 'gate'},
    {'source': 'gate', 'target': 'fix'},
    {'source': 'fix', 'target': 'fixreply'},
    {'source': 'fix', 'target': 'fixreply', 'branch': 'failure'},
]

#: V2 (38ed9e59) — the `dar_`-prefixed debug lane — what shipped up to this change. 21 edges.
_SLACK_EDGES_V2 = [
    {'source': 'start', 'target': 'classify'},
    {'source': 'classify', 'target': 'respond', 'branch': 'clarify'},
    {'source': 'classify', 'target': 'respond', 'branch': 'question'},
    {'source': 'respond', 'target': 'respondreply'},
    {'source': 'classify', 'target': 'ackdebug', 'branch': 'debug'},
    {'source': 'ackdebug', 'target': 'dar_investigate'},
    {'source': 'ackdebug', 'target': 'dar_investigate', 'branch': 'failure'},
    {'source': 'dar_investigate', 'target': 'dar_diagreply'},
    {'source': 'dar_diagreply', 'target': 'dar_debuggate'},
    {'source': 'dar_diagreply', 'target': 'dar_debuggate', 'branch': 'failure'},
    {'source': 'dar_debuggate', 'target': 'dar_debugfix'},
    {'source': 'dar_debugfix', 'target': 'dar_debugreply'},
    {'source': 'dar_debugfix', 'target': 'dar_debugreply', 'branch': 'failure'},
    {'source': 'classify', 'target': 'ackfix', 'branch': 'fix'},
    {'source': 'classify', 'target': 'ackfix', 'branch': 'build'},
    {'source': 'ackfix', 'target': 'summarize'},
    {'source': 'ackfix', 'target': 'summarize', 'branch': 'failure'},
    {'source': 'summarize', 'target': 'gate'},
    {'source': 'gate', 'target': 'fix'},
    {'source': 'fix', 'target': 'fixreply'},
    {'source': 'fix', 'target': 'fixreply', 'branch': 'failure'},
]

#: V3 (0997c562) — the debug lane before the stamp renamed its steps (`investigate`, `debugdiag`…). 21 edges.
_SLACK_EDGES_V3 = [
    {'source': 'start', 'target': 'classify'},
    {'source': 'classify', 'target': 'respond', 'branch': 'clarify'},
    {'source': 'classify', 'target': 'respond', 'branch': 'question'},
    {'source': 'respond', 'target': 'respondreply'},
    {'source': 'classify', 'target': 'ackdebug', 'branch': 'debug'},
    {'source': 'ackdebug', 'target': 'investigate'},
    {'source': 'ackdebug', 'target': 'investigate', 'branch': 'failure'},
    {'source': 'investigate', 'target': 'debugdiag'},
    {'source': 'debugdiag', 'target': 'debuggate'},
    {'source': 'debugdiag', 'target': 'debuggate', 'branch': 'failure'},
    {'source': 'debuggate', 'target': 'debugfix'},
    {'source': 'debugfix', 'target': 'debugpr'},
    {'source': 'debugfix', 'target': 'debugpr', 'branch': 'failure'},
    {'source': 'classify', 'target': 'ackfix', 'branch': 'fix'},
    {'source': 'classify', 'target': 'ackfix', 'branch': 'build'},
    {'source': 'ackfix', 'target': 'summarize'},
    {'source': 'ackfix', 'target': 'summarize', 'branch': 'failure'},
    {'source': 'summarize', 'target': 'gate'},
    {'source': 'gate', 'target': 'fix'},
    {'source': 'fix', 'target': 'fixreply'},
    {'source': 'fix', 'target': 'fixreply', 'branch': 'failure'},
]

#: V4 (d7e70fd1) — before the debug lane existed: `debug` shared the answerer, ~3 weeks. 12 edges.
_SLACK_EDGES_V4 = [
    {'source': 'start', 'target': 'classify'},
    {'source': 'classify', 'target': 'respond', 'branch': 'clarify'},
    {'source': 'classify', 'target': 'respond', 'branch': 'question'},
    {'source': 'classify', 'target': 'respond', 'branch': 'debug'},
    {'source': 'respond', 'target': 'respondreply'},
    {'source': 'classify', 'target': 'ackfix', 'branch': 'fix'},
    {'source': 'classify', 'target': 'ackfix', 'branch': 'build'},
    {'source': 'ackfix', 'target': 'summarize'},
    {'source': 'summarize', 'target': 'gate'},
    {'source': 'gate', 'target': 'fix'},
    {'source': 'fix', 'target': 'fixreply'},
    {'source': 'fix', 'target': 'fixreply', 'branch': 'failure'},
]

#: V5 (b9376394) — the card's first ship — `ackfix` and `fix` had no failure twin. 11 edges.
_SLACK_EDGES_V5 = [
    {'source': 'start', 'target': 'classify'},
    {'source': 'classify', 'target': 'respond', 'branch': 'clarify'},
    {'source': 'classify', 'target': 'respond', 'branch': 'question'},
    {'source': 'classify', 'target': 'respond', 'branch': 'debug'},
    {'source': 'respond', 'target': 'respondreply'},
    {'source': 'classify', 'target': 'ackfix', 'branch': 'fix'},
    {'source': 'classify', 'target': 'ackfix', 'branch': 'build'},
    {'source': 'ackfix', 'target': 'summarize'},
    {'source': 'summarize', 'target': 'gate'},
    {'source': 'gate', 'target': 'fix'},
    {'source': 'fix', 'target': 'fixreply'},
]

LEGACY_EDGES = {
    'slack_mention': [
        _SLACK_EDGES_V1,
        _SLACK_EDGES_V2,
        _SLACK_EDGES_V3,
        _SLACK_EDGES_V4,
        _SLACK_EDGES_V5,
    ]
}

LEGACY_NODE_CONFIGS = {
    'slack_mention': {
        # The three NON-AGENT steps the no-silence change rewrote (2026-09-14), as they
        # shipped right up to it. Without these the graph pass refuses the whole row: every
        # non-agent node it holds must be one we shipped, and these three no longer are.
        'dar_diagreply': [
            {
                'label': 'Reply with the diagnosis',
                'sub': 'Slack · reply',
                'ic': '✈',
                'cfg': {
                    'integration': 'slack',
                    'capability': 'reply',
                    'channel': '{{ start.channel }}',
                    'thread_ts': '{{ start.thread_ts }}',
                    'body': '{{ dar_investigate.report }}',
                    'details_field': 'detail',
                    'on_failure': 'continue',
                },
            },
            {
                'label': 'Reply with the diagnosis',
                'sub': 'Slack · reply',
                'ic': '✈',
                'cfg': {
                    'integration': 'slack',
                    'capability': 'reply',
                    'channel': '{{ start.channel }}',
                    'thread_ts': '{{ start.thread_ts }}',
                    'body': '{{ dar_investigate.report }}',
                    'on_failure': 'continue',
                },
            },
        ],
        'dar_debuggate': [
            {
                'label': 'Approve the fix',
                'sub': 'human approves the diagnosis',
                'ic': '🧑\u200d⚖️',
                'cfg': {'require_approval': 'true', 'input': '{{ dar_investigate.output }}'},
            },
        ],
        'dar_debugreply': [
            {
                'label': 'Post the PR link',
                'sub': 'Slack · reply',
                'ic': '✈',
                'cfg': {
                    'integration': 'slack',
                    'capability': 'reply',
                    'channel': '{{ start.channel }}',
                    'thread_ts': '{{ start.thread_ts }}',
                    'body': '{{ dar_investigate.headline }}\n'
                    '\n'
                    'Fix is up for review: {{ dar_debugfix.pr_url }}',
                    'on_failure': 'continue',
                },
            },
        ],
        'debugdiag': [
            {
                'label': 'Reply with the diagnosis',
                'sub': 'Slack · reply',
                'ic': '✈',
                'cfg': {
                    'integration': 'slack',
                    'capability': 'reply',
                    'channel': '{{ start.channel }}',
                    'thread_ts': '{{ start.thread_ts }}',
                    'body': "Here's what I found ({{ investigate.confidence }}):\n"
                    '\n'
                    '{{ investigate.output }}\n'
                    '\n'
                    'Could not check: {{ investigate.not_reached }}',
                    'on_failure': 'continue',
                },
            },
        ],
        'debugfix': [
            {
                'label': 'Fix it',
                'sub': 'runner · opens a PR',
                'ic': '🤖',
                'cfg': {
                    'objective': 'Fix the root cause described here:\n'
                    '\n'
                    '{{ investigate.output }}\n'
                    '\n'
                    'Add the test that fails before the fix and passes after '
                    'it. If the diagnosis turns out to be wrong once you are '
                    'in the code, STOP and say so rather than changing '
                    'something else that looks related.',
                    'harness': 'quick_fix',
                    'on_failure': 'continue',
                },
            },
        ],
        'debuggate': [
            {
                'label': 'Approve the fix',
                'sub': 'human approves the diagnosis',
                'ic': '🧑\u200d⚖️',
                'cfg': {'require_approval': 'true', 'input': '{{ investigate.output }}'},
            },
        ],
        'debugpr': [
            {
                'label': 'Post the PR link',
                'sub': 'Slack · reply',
                'ic': '✈',
                'cfg': {
                    'integration': 'slack',
                    'capability': 'reply',
                    'channel': '{{ start.channel }}',
                    'thread_ts': '{{ start.thread_ts }}',
                    'body': 'Found it — {{ investigate.output }}\n'
                    '\n'
                    'Fix is up for review: {{ debugfix.pr_url }}',
                    'on_failure': 'continue',
                },
            },
        ],
        'fix': [
            {
                'label': 'Build it',
                'sub': 'runner · opens a PR',
                'ic': '🤖',
                'cfg': {'objective': '{{ summarize.output }}', 'harness': 'quick_fix'},
            },
        ],
        'investigate': [
            {
                'label': 'Investigate',
                'sub': 'reads the code · reports what it found',
                'ic': '🔍',
                'cfg': {
                    'input': '{{ start }}',
                    'tools': '["read_file"]',
                    'instructions': 'Something is reported broken. Find the ROOT CAUSE and '
                    'report it — you are not fixing anything here, and '
                    'nothing you say writes code.\n'
                    'Work from EVIDENCE before opinion: start from whatever '
                    'the tools can actually show you, and read code to '
                    'confirm or kill a hypothesis rather than to form one.\n'
                    'A finding is a failure scenario with concrete inputs, '
                    'not a category. Say which file and line you believe is '
                    'responsible, and say how sure you are.\n'
                    'If there is something you could not look at, SAY SO '
                    'and say why — a diagnosis built on part of the picture '
                    'must not read like one built on all of it. Never '
                    'present a guess as a finding, and never invent a file, '
                    'a line or an error you did not see.',
                },
            },
        ],
        'respondreply': [
            {
                'label': 'Reply in thread',
                'sub': 'Slack · reply',
                'ic': '↩',
                'cfg': {
                    'integration': 'slack',
                    'capability': 'reply',
                    'channel': '{{ start.channel }}',
                    'thread_ts': '{{ start.thread_ts }}',
                },
            },
        ],
    }
}
