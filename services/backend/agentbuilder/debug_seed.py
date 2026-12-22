"""The "Debug a report" default graph: investigate, then ask, then fix.

Pure module-level data. A LEAF: imports nothing, so the parent can read it with no chance
of a cycle (same contract as `default_workflows_pointer.py` / `default_workflows_pr_review.py`).

WHAT IT RUNS ON. `read_file` and `list_files` are the CATALOG tools it holds; the project's
own sources arrive through `use_project_sources`, which every seeded agent step ships ON.
It reads code and asks the connected servers, forms a diagnosis, and asks a human before
anything is written.

THE GATE IS THE POINT. `debuggate` sits between the diagnosis and the coding run, so
nothing in this graph can change a line without a human saying yes. The diagnosis is what
the gate shows, so the human decides with the finding in front of them.

THE TRIGGER ID IS `incident`, NOT `start`: a distinct id keeps a trigger-binding remap
visible when these steps are stamped into another graph.
"""

DEBUG_LANE_KEY = 'debug_report'

#: The trigger key a hand-run fires. A free string matched by `_trigger_key` — there is no
#: enum to extend and no migration to write (same as `POINTER_TRIGGER`). An alert source
#: attaches here later without touching the graph.
DEBUG_TRIGGER = 'manual'

_INVESTIGATE_INSTRUCTIONS = (
    'Something is reported broken. Find the ROOT CAUSE and report it — you are not '
    'fixing anything here, and nothing you say writes code.\n'
    'Work from EVIDENCE before opinion: start from whatever the tools can actually show '
    'you, and read code to confirm or kill a hypothesis rather than to form one.\n'
    'A finding is a failure scenario with concrete inputs, not a category. Say which '
    'file and line you believe is responsible, and say how sure you are.\n'
    'If there is something you could not look at, SAY SO and say why — a diagnosis built '
    'on part of the picture must not read like one built on all of it. Never present a '
    'guess as a finding, and never invent a file, a line or an error you did not see.\n'
    'Write it to be READ: a one-line headline naming the cause, then a few short lines. '
    'A wall of text in a thread is not thoroughness, and the layout is composed for you '
    'from the fields — so no markup, and no restating one field inside another.'
)

_DIAGNOSIS_OBJECTIVE = (
    'Fix the root cause described here:\n\n{{ investigate.output }}\n\n'
    'Add the test that fails before the fix and passes after it. If the diagnosis turns '
    'out to be wrong once you are in the code, STOP and say so rather than changing '
    'something else that looks related.'
)

# label/sub/ic live on `config` alongside `cfg` — the same shape the canvas saves — so a
# materialized definition renders identically to one built in the builder.
_DEBUG_NODES = [
    {
        'id': 'incident',
        'type': 'trigger',
        'config': {
            'label': 'Something broke',
            'sub': 'Manual',
            'ic': '🐛',
            'cfg': {'trigger': DEBUG_TRIGGER},
        },
    },
    # NO `model` KEY: `_nodes_for_seed` fills every model-less agent node with the best-tier
    # default, so a diagnosis a human is about to act on runs on the strong model.
    {
        'id': 'investigate',
        'type': 'agent',
        'config': {
            'label': 'Investigate',
            'sub': 'reads the code · reports what it found',
            'ic': '🔍',
            # The whole trigger payload, a bare root: a hand-run trigger publishes no fixed
            # field, and an unbound input would follow whatever step sits before this one.
            'cfg': {
                'input': '{{ incident }}',
                'tools': '["read_file","list_files"]',
                'use_project_sources': 'true',
                # THE OUTPUT CONTRACT, as the skill that declares it. A seeding
                # instruction, not node config: materialization resolves the NAME to this
                # project's own row and strips the key, so the canvas never round-trips it.
                '_seed_skill': 'Postmortem',
                'instructions': _INVESTIGATE_INSTRUCTIONS,
                # A failed investigation still reaches the gate's failure edge.
                'on_failure': 'continue',
            },
        },
    },
    {
        'id': 'debuggate',
        'type': 'gate',
        'config': {
            'label': 'Approve the fix',
            'sub': 'human approves the diagnosis',
            'ic': '🧑‍⚖️',
            # `on_failure` with NO failure edge out: the gate binds `{{ investigate.output }}`,
            # which a routed failure does not carry. Continuing settles the run `handled`;
            # nothing follows, because a failed gate has approved nothing.
            'cfg': {
                'require_approval': 'true',
                'input': '{{ investigate.output }}',
                'on_failure': 'continue',
            },
        },
    },
    {
        'id': 'debugfix',
        'type': 'launch_run',
        'config': {
            'label': 'Fix it',
            'sub': 'runner · opens a PR',
            'ic': '🤖',
            'cfg': {
                'objective': _DIAGNOSIS_OBJECTIVE,
                'harness': 'quick_fix',
            },
        },
    },
]

# LINEAR, and every step before the gate spends nothing that cannot be undone.
#
# A soft-failing step's edge is declared TWICE: when a node emits a branch, an unlabelled
# edge is not followed, so `on_failure: 'continue'` needs its own `failure` edge to reach
# the next step.
_DEBUG_EDGES = [
    {'source': 'incident', 'target': 'investigate'},
    {'source': 'investigate', 'target': 'debuggate'},
    {'source': 'investigate', 'target': 'debuggate', 'branch': 'failure'},
    {'source': 'debuggate', 'target': 'debugfix'},
]
