"""The "Varic Pointer" default graph — a Build from the Chrome extension, as a workflow.

Pure module-level data. A LEAF: imports nothing, so the parent can read it with no chance
of a cycle (same contract as `default_workflows_pr_review.py`).

THE LAST NODE IS THE ONLY ONE THAT WAITS. `await_tickets` — a GENERAL node, draggable from
the palette, that any graph queueing work can use — parks the run on the tickets
`queue_changes` made, so the run stays open until the runner opens the pull request and the
link lands in the run's own activity — the way every other lane's `launch_run` already
works. It is LAST because R187 forbids holding the rest of the graph behind the runner. A
build that queued nothing does not park at all.

FOUR STEPS BEHIND A TRIGGER, AND ONE OF THEM IS OPAQUE ON PURPOSE. The per-mark loop lives
inside `resolve_marks` — see `exec_extension.py`, which holds three of the four (the
fourth, `await_tickets`, is a GENERAL node and lives in `exec_launch.py`) — for why that
is a constraint of the engine and not a shortcut. That node is labelled as one step because
drawing a graph that *implies* a customer can rewire the evidence classes would be a lie:
the bands are computed in `resolver_core.evidence` from repo greps and clamped one-way
(`weaker` can only lower one), and no edge can express that. What a customer CAN steer is
which bands become code, and that knob is on `queue_changes` (`apply_bands`), a filter that
only ever removes work.

UNGATED. Every project has a repo, so this ships everywhere — as does every other default
now that "varic in Slack" lost its gate too (2026-09-02); `requires` no longer exists.

WHY NO NOTIFY NODE SHIPS IN IT. A Slack step would sit permanently red in the panel for
the majority of projects, which have no Slack connection. So the tail is left empty ON PURPOSE: it is the part a
customer edits, and `summary` is published as an output precisely so that adding
`action · slack · reply` with body `{{ report.summary }}` needs no code from us.

BOUND TO THE NODE THAT PUBLISHES IT — `report`, never `resolve`. `report_build` composes
that sentence; `resolve_marks` publishes `build_id`, `re_entered`, `ok`, `marks`, `pages`,
`reason` and `branch`, and none of them is a summary. A body bound to a key its node never
publishes does not fail — it renders BLANK, and nothing anywhere says why, which is the
worst shape a documented example can have. Hung after `deliver` rather than `report` it can
also name `{{ deliver.pr_url }}`, which is the thing the team is actually being told about.
`devtools.tests.test_extension_workflow.PointerTailIsEditableTests` pins that this actually works.
"""

POINTER_KEY = 'varic_pointer'

#: The trigger key an extension Build fires. A free string, matched by `_trigger_key` —
#: there is no enum to extend and no migration to write.
POINTER_TRIGGER = 'extension.build'

_POINTER_NODES = [
    {
        'id': 'start',
        'type': 'trigger',
        'config': {
            'label': 'A page was marked up',
            'sub': 'Extension · Build',
            'ic': '▶',
            'cfg': {'trigger': POINTER_TRIGGER},
        },
    },
    # `resolve_marks` sat between the trigger and `queue` until 2026-08-27 and has been
    # REMOVED (EVIDENCE_THROUGH_PLAN §2): the coding agent resolves, riding the evidence
    # objective `queue_changes` now writes, so a server-side resolver node would be a
    # second, weaker judge deciding whether the stronger agent may run. Saved graphs
    # that still hold the node keep running — it is registered as a passthrough.
    {
        'id': 'queue',
        'type': 'queue_changes',
        'config': {
            'label': 'Queue the marked changes',
            'sub': 'Varic · one evidence objective, one coding run',
            'ic': '🧾',
            'cfg': {},
        },
    },
    {
        'id': 'report',
        'type': 'report_build',
        'config': {
            'label': 'Write the audit body',
            'sub': 'Varic · PR description',
            'ic': '📝',
            'cfg': {},
        },
    },
    {
        'id': 'deliver',
        'type': 'await_tickets',
        'config': {
            'label': 'Wait for the pull request',
            'sub': 'Runner · tickets → PR',
            'ic': '🔗',
            'cfg': {},
        },
    },
]

# LINEAR. `ask_questions` sat between `queue` and `report` until 2026-08-25 and has been
# REMOVED (POINTER_REBUILD_PLAN §5.1): no client ever declared `answer_questions`, so every
# question it built was born undeliverable and every class-C mark ended as a skip anyway.
# `queue_changes` now stamps that skip itself, in the pass that declined the mark, so the
# graph is one node shorter and one fewer thing has to agree about a band set.
#
# STILL NOT ONE BINDING, including the new tail: `await_tickets` takes `ticket_ids` when a
# graph gives it some (`{{ queue.ticket_ids }}` — which is what makes it reusable outside
# this graph) and falls back to the queued tickets of the build_id already flowing through
# when it is left blank. So the default stays pure structure.
#
# NOT ONE NODE CARRIES A BINDING, and that is the point. `run_builder._translate`
# auto-binds each node's `input` to its single predecessor's whole output; the trigger's
# output IS the payload, which carries `build_id`, and every step returns `build_id` in
# turn. So the graph is pure STRUCTURE — a user who drags these four STEPS out of the
# palette (three under `🎯 Pointer`, plus `Wait for tickets` under `🧠 AI`, since it is not
# Pointer's) and chains them behind a trigger gets exactly this, with nothing to configure
# and nothing to mistype.
#
# It also means dropping a step cannot orphan the ones after it: remove `report` and
# `deliver` chains from `queue`, which still carries the id — and `await_tickets` with no
# `ticket_ids` bound still finds that build's queued tickets. (The example used to name
# `ask`, a node this graph no longer has.) That is what makes them reusable rather than
# pieces of one hard-coded graph.
_POINTER_EDGES = [
    {'source': 'start', 'target': 'queue'},
    {'source': 'queue', 'target': 'report'},
    {'source': 'report', 'target': 'deliver'},
]
