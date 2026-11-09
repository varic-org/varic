"""The "Debug a report" default graph — investigate, then ask, then fix.

Pure module-level data. A LEAF: imports nothing, so the parent can read it with no chance
of a cycle (same contract as `default_workflows_pointer.py` / `default_workflows_pr_review.py`).

WHY IT EXISTS SEPARATELY FROM THE SLACK LANE. The Slack graph already classifies an
`@varic` mention into a `debug` lane, and that lane USED TO dead-end at the one `respond`
agent, whose brief then said it could not see the code. Retargeting that lane (PR-2) and shipping
this workflow are two different products of the same six steps: this one is reachable with
no Slack at all — by hand today, from an alert later — and it is the DEFINITION the Slack
lane is later stamped from (`DEBUG_LANE_PLAN.md` §9 seam G), so the steps are written once.

CLOUD ONLY, and that is a decision rather than an omission (plan §6/D3). The spine this
workflow exists for — a step reaching the project's own sources — is cloud-only, because
Anthropic's Messages-API connector is server-side and needs no client, while the local
engine has neither that connector nor any inbound Slack path. A local twin would be a card
that can never do the thing the workflow is for. The three defaults local ships are
unchanged; `agentbuilder/test_seed_lockstep.py` compares the graphs both planes DO ship, and
this one is not among them.

WHAT IT RUNS ON. `read_file` is the one CATALOG tool it holds; the project's own sources
arrive through `use_project_sources`, which every seeded agent step ships ON
(OWNED_MCP_CLIENT_PLAN D3). It reads code and asks the connected servers, forms a
diagnosis, and asks a human before anything is written.

THE GATE IS THE POINT. `debuggate` sits between the diagnosis and the coding run, so
nothing in this graph can change a line without a human saying yes.

THE DIAGNOSIS IS POSTED BEFORE THE GATE, NOT ON A DECLINED BRANCH — and this is a
DEPARTURE from `DEBUG_LANE_PLAN.md` §3, which draws `declined → reply with diagnosis only`.
That edge cannot fire. Declining a gate is not a branch: `workflow/gate.py:76-85` settles
the RUN to REJECTED when no proposal is approved, and the executor never resumes, so every
node behind a `branch: 'declined'` edge would be unreachable — a lane drawn on the canvas
that silently does nothing, which is the exact defect this repo refuses everywhere else.
Posting the diagnosis first delivers what that lane existed to guarantee (*"a diagnosis is
worth sending even when nobody wants a pull request"*) and delivers it STRICTLY MORE OFTEN:
the finding reaches the thread whether the human approves, declines, or never answers. It
is also the order the mock's Slack thread already shows — the diagnosis lands at 2:07 and
the decision follows it — so the human is deciding with the finding in front of them
rather than being shown it only as a consolation.

THE TRIGGER ID IS `incident`, NOT `start`. Every other seed calls its trigger `start`,
including the Slack graph. That collision would make PR-7's trigger-binding remap a silent
no-op — `{{ start.channel }}` rewritten to `{{ start.channel }}` proves nothing and would
hide a broken transform. A distinct id makes the rewrite visible in the stamp report and
testable.

THE REPLY STEPS BIND THE TRIGGER ON PURPOSE. `{{ incident.channel }}` and
`{{ incident.thread_ts }}` are the two bindings the stamp remaps onto whatever trigger the
parent graph has. Run by hand, a `manual` trigger publishes neither, so the reply steps
have nowhere to post and say so at run time rather than posting into the void — which is
also what tells a user to pick a channel.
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
    # NO `model` KEY, and that is how it names the stronger one. `_nodes_for_seed` fills
    # every model-less agent node with run_builder's best-tier default, so this step lands
    # on the same model a seeded PR review does — one source of truth, and no string here
    # to go stale when the catalog moves. The Slack graph's lanes pin 'tier:mid'
    # explicitly for the opposite reason. A diagnosis a human is about to act on is not
    # the place to save money quietly; the cost shows up in the reported budget instead.
    {
        'id': 'investigate',
        'type': 'agent',
        'config': {
            'label': 'Investigate',
            'sub': 'reads the code · reports what it found',
            'ic': '🔍',
            # THE WHOLE TRIGGER PAYLOAD, a bare root and not a field — and both halves of
            # that were learned by running it. It said `{{ incident.text }}`, copied from
            # the Slack lane where the mention payload really does carry `text`; a hand-run
            # trigger publishes no such field, so the first real run died here with
            # `binding error: no field 'text' in 'incident.text'` while every unit test
            # stayed green, because they only ever checked the string was present. Leaving
            # it UNBOUND is not the answer either: unbound auto-binds the single
            # predecessor's whole output, which is the trigger HERE but becomes an ack step
            # the moment PR-7 stamps these nodes behind one, whose output is a reply
            # receipt. Explicit and field-free survives both.
            'cfg': {
                'input': '{{ incident }}',
                'tools': '["read_file","list_files"]',
                'use_project_sources': 'true',
                # THE OUTPUT CONTRACT, as the skill that declares it. A seeding
                # instruction, not node config: materialization resolves the NAME to this
                # project's own row and strips the key, so the canvas never round-trips it.
                '_seed_skill': 'Postmortem',
                'instructions': _INVESTIGATE_INSTRUCTIONS,
                # WITHOUT THIS, FIXING THE STUB ONLY MOVES THE SILENCE ONE NODE EARLIER.
                # An investigation that fails HONESTLY kills the run here instead of at the
                # reply — same empty thread, one step sooner. A failure has to reach
                # something that POSTS, or it has only been relocated.
                'on_failure': 'continue',
            },
        },
    },
    {
        'id': 'diagreply',
        'type': 'action',
        'config': {
            'label': 'Reply with the diagnosis',
            'sub': 'Slack · reply',
            'ic': '✈',
            'cfg': {
                'integration': 'slack',
                'capability': 'reply',
                'channel': '{{ incident.channel }}',
                'thread_ts': '{{ incident.thread_ts }}',
                # ONE FIELD, AND IT IS COMPOSED IN CODE (`debug_reply.report`). This was
                # three bindings spliced into a sentence, and the first real thread showed
                # what that produces: the model's whole `diagnosis` paragraph verbatim, then
                # the literal text `Could not check: []` — because `resolve_binding` only
                # SPLICES, so an empty list arrives as its Python repr and a section cannot
                # be left out when it has nothing in it. The evidence and the suspected
                # files, the two things the output contract exists to produce, never
                # appeared at all. What it could not check is still named, in words, and
                # still before the gate — now only when there is something to name.
                # NO `body`. It was `{{ investigate.report }}` — composed in code, which was
                # right, bound in the config, which was not. A `{{ }}` in `body` resolves
                # BEFORE the node runs, so the run where the investigating step could not
                # produce a `report` did not degrade to a worse reply: the node never
                # executed and the thread was told nothing (uat, 2026-09-14). Unbound, the
                # reply falls through to `_slack_body`, which reads `report` first and has a
                # written sentence for every other shape — a routed failure included.
                #
                # The engineering half — confidence, suspected files, evidence — behind a
                # "Show technical details" button instead of in the message. A FIELD NAME
                # and nothing else, so this value is byte-identical in the Slack lane that
                # copies this step: the stamp rewrites references to copied steps, and a
                # field name is not one.
                'details_field': 'detail',
                # on_failure=continue: a hand-run has no thread to post into, and that
                # must not stop the human ever seeing the gate. The step says it could
                # not post; the run carries on to the approval.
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
            # `on_failure` with NO failure edge out, deliberately. The gate binds
            # `{{ investigate.output }}`, which a ROUTED failure does not carry, so its
            # binding error used to kill the run one step after the thread had finally been
            # told something. Continuing settles the run `handled`; nothing follows, because
            # the only thing after this gate is the coding run and a failed gate has
            # approved nothing.
            'cfg': {
                'require_approval': 'true',
                'input': '{{ investigate.output }}',
                'on_failure': 'continue',
            },
        },
    },
    {
        'id': 'debugfix',
        # on_failure=continue, exactly as the Slack fix lane: if the run cannot START
        # (missing credentials, blocked) the 'failure' edge still reaches a reply, so the
        # person who approved it hears back instead of watching silence.
        'type': 'launch_run',
        'config': {
            'label': 'Fix it',
            'sub': 'runner · opens a PR',
            'ic': '🤖',
            'cfg': {
                'objective': _DIAGNOSIS_OBJECTIVE,
                'harness': 'quick_fix',
                'on_failure': 'continue',
            },
        },
    },
    {
        'id': 'debugreply',
        'type': 'action',
        'config': {
            'label': 'Post the PR link',
            'sub': 'Slack · reply',
            'ic': '✈',
            'cfg': {
                'integration': 'slack',
                'capability': 'reply',
                'channel': '{{ incident.channel }}',
                'thread_ts': '{{ incident.thread_ts }}',
                # NO `body`, for the reason `diagreply` has none: it bound
                # `{{ debugfix.pr_url }}`, which does not exist on the very path this step's
                # own `failure` edge was added to serve — a coding run that could not START
                # publishes an error, not a URL, so the reply that existed to report that
                # failure was killed by it. `_slack_body` reads the launch_run output and
                # has a line for each terminal outcome. The brevity survives; what is lost
                # is the headline echo, and by then the diagnosis is already up the thread.
                'on_failure': 'continue',
            },
        },
    },
]

# LINEAR, and every step before the gate spends nothing that cannot be undone.
#
# EVERY EDGE OUT OF A SOFT-FAILING STEP IS DECLARED TWICE, and that is not decoration.
# When a node emits a branch, an UNLABELLED edge is NOT followed — the executor says so
# in its own words on the skipped node: *"`diagreply` selected 'failure', so the edge
# labelled None was not followed"*. So `on_failure: 'continue'` alone does not continue
# anything; it converts a hard stop into a silent skip of everything downstream. The first
# real hand-run of this graph skipped the gate, the coding run and the reply for exactly
# that reason, and reported itself `handled`. The Slack fix lane already carries the
# remedy (`fix → fixreply` declared plain AND `branch: 'failure'`); both soft-failing
# steps here now do the same. A step whose failure is survivable must name the survivable
# route explicitly.
_DEBUG_EDGES = [
    {'source': 'incident', 'target': 'investigate'},
    {'source': 'investigate', 'target': 'diagreply'},
    # the investigation could not finish → SAY SO. Without this twin the failure routes
    # nowhere and the run ends having promised a finding it never delivered.
    {'source': 'investigate', 'target': 'diagreply', 'branch': 'failure'},
    # nowhere to post → the human is still asked. Skipping the gate because a reply
    # failed would drop the one step that exists to stop unreviewed code.
    {'source': 'diagreply', 'target': 'debuggate'},
    {'source': 'diagreply', 'target': 'debuggate', 'branch': 'failure'},
    {'source': 'debuggate', 'target': 'debugfix'},
    {'source': 'debugfix', 'target': 'debugreply'},
    # couldn't start → the thread still hears back, never silence
    {'source': 'debugfix', 'target': 'debugreply', 'branch': 'failure'},
]
