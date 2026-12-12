"""DEPRECATED (2026-12-11) — superseded by the Slack helper agent (`devtools.agents_slack`).

No longer in `default_workflows.DEFAULT_WORKFLOWS`: never materialized into a project, an
existing row is hidden and never fires. Kept only until the module is removed.

The "varic in Slack" default workflow — the seed graph, split out of default_workflows.

Materialization, the `kind='default'` contract and the get-or-create rule all live in
`default_workflows`; this module is only the graph that workflow ships as. It is
re-exported from there, so every existing importer keeps working unchanged.

The Slack graph: an app_mention fires slack.mention → ONE acknowledgement, before
anything is classified → the generic single-shot classify node routes into one of five
lanes (clarify FIRST, so the engine's low-confidence salvage = "ask, don't spend"):

    clarify / question   → one `respond` agent → Slack reply (no code, no spend)
    debug                → investigate → diagnosis in the thread → APPROVAL gate → run
    fix / build          → summarize → APPROVAL gate → run → PR reply
"""

# The debug lane's two prose constants are the STANDALONE DEFAULT'S OWN, imported rather
# than copied, so the lane PR-7 stamps and the lane hand-authored here cannot drift. The
# local twin cannot import them and carries byte-checked literals instead —
# `agentbuilder/test_seed_lockstep.py` compares the two.
from .debug_seed import _INVESTIGATE_INSTRUCTIONS as _DEBUG_INSTRUCTIONS  # noqa: F401

SLACK_MENTION_KEY = 'slack_mention'

_CLASSIFY_INSTRUCTIONS = (
    "The DATA is a Slack thread; the user's @varic request leads it. Route it into "
    'exactly one lane:\n'
    '- clarify: too vague or under-specified to act on safely (missing which repo, '
    'which file, or what should change). When you are not sure, choose clarify.\n'
    '- question: a question you could answer from the thread (no code change).\n'
    '- debug: asking why something is broken / to investigate.\n'
    '- fix: a specific change to an existing problem in the code.\n'
    '- build: build a new feature or capability.'
)

_RESPOND_INSTRUCTIONS = (
    'You are varic, replying in a Slack thread. The DATA is the thread; the @varic '
    'request leads it. If it is a clear question you can answer, answer it. If it is too '
    'vague to act on, ask ONE specific clarifying question (which file, what should '
    "change). If the DATA starts with 'CONNECTED REPO: <name>', that IS the repo in "
    "question — answer about it and never ask 'which repo'. Read the repo and ask the "
    "project's connected sources: answer from the thread and from what the tools return, "
    "and say 'not checked' for anything you could not reach. Never invent facts.\n"
    'A line marked YOU (varic, earlier) is your own previous reply in this thread. Build '
    'on it: a follow-up is asking for the next thing, not for that answer again.\n'
    'WRITE THE ANSWER FOR SOMEONE WHO DOES NOT READ CODE. `answer` is the whole reply for '
    'a reader who has never opened this repo — the same facts in ordinary words, not '
    'vaguer ones. No file paths, no function or class names, no status codes, no metric '
    'names: "about a quarter of checkouts are failing", never "~25% of POST /checkout '
    'calls return 500". A few short lines, no markup, and no apology for what you left '
    'out — it is one click away.\n'
    'UNLESS THEY ASKED FOR THE TECHNICAL ONE. When the REQUEST itself asks for depth — '
    '"technical details", the file names, the code, how it actually works — `answer` IS '
    'the technical answer: the files, the functions, the identifiers, the numbers, and '
    'how you know each one. The plain rule is for a channel that did not ask; it was '
    'never a rule against answering the question that was asked. Judge the REQUEST and '
    'not the thread — one technical ask does not make every later reply technical.\n'
    '`technical` is that same answer written for the engineer who will fix it: name the '
    'files, the functions, the identifiers and the numbers, and say how you know each '
    'one. It is offered by a button, so never refer to it from `answer`.'
)

_SUMMARIZE_INSTRUCTIONS = (
    'Turn this Slack thread into a crisp, self-contained coding task for an '
    'autonomous engineer. The DATA is the thread; the @varic request leads it. '
    'Output ONLY the objective — what to change and clear acceptance criteria, in a '
    'few sentences. If a screenshot or mockup is attached, base the objective on what '
    'it shows. If the thread lacks the detail needed to act safely, reply with '
    'exactly: INSUFFICIENT CONTEXT — <one line on what is missing>.'
)

# label/sub/ic live on `config` alongside `cfg` — the same shape the canvas saves —
# so a materialized definition renders identically to one built in the builder.
_SLACK_NODES = [
    {
        'id': 'start',
        'type': 'trigger',
        'config': {
            'label': '@varic in Slack',
            'sub': 'Slack · mention',
            'ic': '💬',
            'cfg': {'trigger': 'slack.mention'},
        },
    },
    # THE ACKNOWLEDGEMENT, and it is the first thing that happens: 👀 on the message that
    # asked, before anything is classified. A REACTION rather than a reply, because the
    # thread belongs to the people in it — "seen" is worth one second and no line. The two
    # lane messages further down stay exactly where they are: they promise something a
    # reaction cannot, that a change will be drafted and approved before anything is
    # written. The question and clarify lanes had neither, and went quiet for ~40 seconds.
    #
    # IT DEGRADES RATHER THAN BREAKING. `reactions:write` is a scope this app only started
    # asking for, so every workspace installed before it holds a token without it and Slack
    # answers `missing_scope`. That one error posts `fallback_body` instead — an old install
    # keeps acknowledging, a re-installed one starts reacting, and there is no flag and no
    # migration between them.
    #
    # `on_failure: 'continue'` plus the doubled edge below, because a node that emits a
    # branch is NOT followed by an unlabelled edge. It matters more here than anywhere: this
    # is the one step every lane passes through, so a single undeclared failure edge would
    # take all five down in silence.
    {
        'id': 'ack',
        'type': 'action',
        'config': {
            'label': 'React: seen it',
            'sub': 'Slack · 👀 on the message',
            'ic': '\U0001f440',
            'cfg': {
                'integration': 'slack',
                'capability': 'react',
                'channel': '{{ start.channel }}',
                # THE MESSAGE THAT ASKED, not `thread_ts`. In a long thread `thread_ts` is
                # the root — someone else's message, posted hours earlier — and marking it
                # would answer the wrong person.
                'ts': '{{ start.ts }}',
                'emoji': 'eyes',
                'fallback_body': "Looking into this. I'll come back with what I find, and "
                "I'll ask before I change any code.",
                'on_failure': 'continue',
            },
        },
    },
    {
        'id': 'classify',
        'type': 'llm',
        'config': {
            'label': 'What are they asking?',
            'sub': 'clarify / question / debug / fix / build',
            'ic': '⚖',
            'cfg': {
                'options': '["clarify", "question", "debug", "fix", "build"]',
                'input': '{{ start.text }}',
                'instructions': _CLASSIFY_INSTRUCTIONS,
            },
        },
    },
    {
        'id': 'respond',
        'type': 'agent',
        'config': {
            'label': 'Answer / clarify',
            'sub': 'plain answer · the detail behind a button',
            'ic': '🗣',
            'cfg': {
                # THE ONLY LANE THAT SEES VARIC'S OWN EARLIER REPLIES. `text` drops them, for
                # the reason `_compose_slack_text` states — an objective a coding run is built
                # from must not be built out of varic's last guess. That exclusion was applied
                # to all five lanes, so "@varic can you give technical details" arrived here
                # with nothing to add detail TO and the answerer re-derived its own first reply
                # almost verbatim. This binding is the answer-lane half of that fix; `classify`
                # and `summarize` keep `text`.
                'input': '{{ start.text_with_replies }}',
                'model': 'tier:mid',
                'images': '{{ start.images }}',
                # BOTH READ TOOLS, and the spelling is not free-form. CATALOG ORDER,
                # because `tool_catalog.known()` re-sorts the selection into it anyway —
                # writing `list_files` first here would read like a priority the runtime
                # does not honour, and "call this before read_file" belongs in the tool's
                # own description, where the model actually reads it. NO SPACE after the
                # comma, because that is what `JSON.stringify` writes (inspectorApply.ts):
                # a step opened and saved on the canvas must come back byte-identical, or
                # it looks edited to the upgrade pass forever after. Same string on every
                # repo-reading seed, both planes.
                'tools': '["read_file","list_files"]',
                'use_project_sources': 'true',
                # THE OUTPUT CONTRACT, and it is what makes ONE call produce both
                # registers. The plain half is posted; the technical half is persisted on
                # the NodeRun and revealed only to whoever presses the button. Asking a
                # second time would be the same answer bought twice.
                '_seed_skill': 'Answer in a thread',
                'instructions': _RESPOND_INSTRUCTIONS,
                # The debug lane's hole, on the answer lane. A DEGRADED answerer already
                # reached `respondreply` and posted the "couldn't put an answer together"
                # sentence; one that fails outright (a refused key, a shape it missed twice)
                # killed the run after the 👀 and said nothing.
                'on_failure': 'continue',
            },
        },
    },
    {
        'id': 'respondreply',
        'type': 'action',
        'config': {
            'label': 'Reply in thread',
            'sub': 'Slack · reply · plain, with the detail on a button',
            'ic': '↩',
            'cfg': {
                'integration': 'slack',
                'capability': 'reply',
                'channel': '{{ start.channel }}',
                'thread_ts': '{{ start.thread_ts }}',
                # THE FIELD ONLY, on the step that reveals it — no node id and no
                # `{{ binding }}`. A binding would splice the whole technical answer into
                # this node's config (and a missing field would fail the reply outright,
                # which is silence in a thread); a node id would be a cross-step reference
                # the canvas's copy-a-workflow transform would have to learn to rewrite.
                # The field is read off this step's own input — the answerer feeding it —
                # and re-published on this step's outputs, which is what the button points
                # at. `technical` is the second half of the answerer's output contract.
                'details_field': 'technical',
            },
        },
    },
    {
        'id': 'ackfix',
        'type': 'action',
        'config': {
            'label': 'Ack in thread',
            'sub': 'Slack · reply',
            'ic': '👀',
            'cfg': {
                'integration': 'slack',
                'capability': 'reply',
                'channel': '{{ start.channel }}',
                'thread_ts': '{{ start.thread_ts }}',
                'body': "On it — I'll draft a change for you to review and approve. 👀",
                'on_failure': 'continue',
            },
        },
    },
    {
        'id': 'summarize',
        'type': 'agent',
        'config': {
            'label': 'Draft the objective',
            'sub': 'thread → coding task',
            'ic': '📝',
            'cfg': {
                'input': '{{ start.text }}',
                'model': 'tier:mid',
                'images': '{{ start.images }}',
                'tools': '["read_file","list_files"]',
                'use_project_sources': 'true',
                'instructions': _SUMMARIZE_INSTRUCTIONS,
            },
        },
    },
    {
        'id': 'gate',
        'type': 'gate',
        'config': {
            'label': 'Approve before coding',
            'sub': 'human approves the run',
            'ic': '🧑‍⚖️',
            'cfg': {'require_approval': 'true', 'input': '{{ summarize.output }}'},
        },
    },
    {
        'id': 'fix',
        'type': 'launch_run',
        # on_failure=continue: if the run can't START (missing credentials, blocked),
        # route down the 'failure' edge so the thread still hears back — never silence.
        'config': {
            'label': 'Build it',
            'sub': 'runner · opens a PR',
            'ic': '🤖',
            'cfg': {
                'objective': '{{ summarize.output }}',
                'harness': 'quick_fix',
                'on_failure': 'continue',
            },
        },
    },
    {
        'id': 'fixreply',
        'type': 'action',
        'config': {
            'label': 'Post the PR link',
            'sub': 'Slack · reply',
            'ic': '↩',
            'cfg': {
                'integration': 'slack',
                'capability': 'reply',
                'channel': '{{ start.channel }}',
                'thread_ts': '{{ start.thread_ts }}',
            },
        },
    },
    # ── the debug lane (DEBUG_LANE_PLAN §3) ───────────────────────────────────
    # `ackdebug` is PARENT-OWNED and stays hand-authored: it says what this lane is about
    # to do, which the 👀 on arrival cannot. It is also the one step the standalone "Debug
    # a report" default cannot carry, because fired from an alert there is no thread to
    # acknowledge, and it is the step PR-7's stamp wires its copied nodes behind. The five
    # after it are that default's own steps, and PR-7 replaces them with a stamp of it —
    # which is why their prose is the SAME object the default uses rather than a paraphrase.
    {
        'id': 'ackdebug',
        'type': 'action',
        'config': {
            'label': 'Ack in thread',
            'sub': 'Slack · reply',
            'ic': '\U0001f440',
            'cfg': {
                'integration': 'slack',
                'capability': 'reply',
                'channel': '{{ start.channel }}',
                'thread_ts': '{{ start.thread_ts }}',
                'body': "Looking into it — I'll come back with what I find. \U0001f440",
                'on_failure': 'continue',
            },
        },
    },
    {
        'id': 'dar_investigate',
        'type': 'agent',
        'config': {
            'label': 'Investigate',
            'sub': 'reads the code · reports what it found',
            'ic': '\U0001f50d',
            'cfg': {
                # The WHOLE trigger payload, not `{{ start.text }}`, and not left unbound
                # either. Both alternatives were learned the hard way: a FIELD binding is
                # a bet on which trigger fired (the standalone default died on
                # `{{ incident.text }}`, because a hand-run publishes no `text`), and
                # UNBOUND auto-binds to the single predecessor — which here is `ackdebug`,
                # whose output is a Slack reply receipt rather than the thread.
                'input': '{{ start }}',
                'tools': '["read_file","list_files"]',
                'use_project_sources': 'true',
                # THE OUTPUT CONTRACT, and the lane is broken without it: the diagnosis
                # reply binds `{{ dar_investigate.confidence }}` and `{{ dar_investigate.not_reached }}`,
                # which only exist because the Postmortem skill declares them. Found by the
                # test that compares this lane against the standalone default it is a copy
                # of — the two had silently diverged on exactly the field that makes the
                # confidence cap and the unreached list possible.
                '_seed_skill': 'Postmortem',
                'instructions': _DEBUG_INSTRUCTIONS,
                # WITHOUT THIS, FIXING THE STUB ONLY MOVES THE SILENCE ONE NODE EARLIER.
                # Make a failed investigation fail HONESTLY and the run dies here instead of
                # at the reply — same empty thread, one step sooner. A failure has to reach
                # something that POSTS, or it has just been relocated.
                'on_failure': 'continue',
            },
        },
    },
    {
        'id': 'dar_diagreply',
        'type': 'action',
        'config': {
            'label': 'Reply with the diagnosis',
            'sub': 'Slack · reply',
            'ic': '\u2708',
            'cfg': {
                'integration': 'slack',
                'capability': 'reply',
                'channel': '{{ start.channel }}',
                'thread_ts': '{{ start.thread_ts }}',
                # NO `body`, AND THAT IS THE FIX. It was `{{ dar_investigate.report }}`:
                # composed in code, which was right, bound in the config, which was not. A
                # `{{ }}` in `body` resolves BEFORE the node runs, so the run where the
                # investigating step could not produce a `report` did not degrade to a worse
                # reply — the node never executed and the thread was told nothing at all
                # (uat, 2026-09-14). Unbound, `_slack_body` reads `report` first and has a
                # written sentence for every other shape, a routed failure included.
                #
                # `report` is the PLAIN half — headline, explanation, and what could not be
                # checked, which a person must be told without pressing anything. Confidence,
                # suspected files and evidence are `detail`, one click away, because a thread
                # full of file:line is one the non-engineers in it stop reading.
                'details_field': 'detail',
                'on_failure': 'continue',
            },
        },
    },
    {
        'id': 'dar_debuggate',
        'type': 'gate',
        'config': {
            'label': 'Approve the fix',
            'sub': 'human approves the diagnosis',
            'ic': '\U0001f9d1\u200d\u2696\ufe0f',
            # `on_failure` ON A GATE, and deliberately with NO failure edge out of it. The
            # gate binds `{{ dar_investigate.output }}`, which a ROUTED failure does not
            # carry, so its binding error used to call `_fail_run` and kill the run one step
            # after the thread had finally been told something. Continuing lets the run
            # settle `handled`; nothing follows, because the only thing after this gate is
            # the coding run and a gate that failed has approved nothing.
            'cfg': {
                'require_approval': 'true',
                'input': '{{ dar_investigate.output }}',
                'on_failure': 'continue',
            },
        },
    },
    {
        'id': 'dar_debugfix',
        'type': 'launch_run',
        'config': {
            'label': 'Fix it',
            'sub': 'runner · opens a PR',
            'ic': '\U0001f916',
            'cfg': {
                # THE DEFAULT'S OBJECTIVE WITH THE STAMP'S REWRITE APPLIED — a literal,
                # not the shared object the instructions are. It cannot be shared: it
                # CONTAINS a binding, and rewriting `{{ investigate.output }}` to name the
                # prefixed copy is precisely what the stamp does. A shared object would
                # have to be the un-rewritten one, and this step would bind a node id that
                # does not exist in this graph. `test_slack_debug_lane` pins the
                # relationship instead, so the two go red together rather than drifting.
                'objective': 'Fix the root cause described here:\n\n{{ dar_investigate.output }}\n\n'
                'Add the test that fails before the fix and passes after it. If the diagnosis turns '
                'out to be wrong once you are in the code, STOP and say so rather than changing '
                'something else that looks related.',
                'harness': 'quick_fix',
                'on_failure': 'continue',
            },
        },
    },
    {
        'id': 'dar_debugreply',
        'type': 'action',
        'config': {
            'label': 'Post the PR link',
            'sub': 'Slack · reply',
            'ic': '\u2708',
            'cfg': {
                'integration': 'slack',
                'capability': 'reply',
                'channel': '{{ start.channel }}',
                'thread_ts': '{{ start.thread_ts }}',
                # NO `body`, for the reason `dar_diagreply` has none: it bound
                # `{{ dar_debugfix.pr_url }}`, which does not exist on the very path this
                # step's own `failure` edge was added to serve — a coding run that could not
                # START publishes an error, not a URL, so the reply meant to report that
                # failure was killed by it. `_slack_body` has a line for each terminal
                # outcome: the PR link, the pushed branch, the failed run, the empty one.
                # The brevity survives; what is lost is the headline echo above the link,
                # and by then the diagnosis is already up the thread.
                'on_failure': 'continue',
            },
        },
    },
]

# The TWO answer lanes (clarify/question — cheap, no spend) are declared FIRST, then
# `debug`, which now spends one agent step and can reach a gated coding run, and the
# fix/build lanes last. Edge-declaration order is load-bearing — and the classifier's own
# low-confidence fallback is `options[0]`, so `clarify` stays first in BOTH lists.
#
# `debug` used to share one edge with clarify and question, all three landing on
# `respond`, whose brief said it could not see the code. That WAS the defect: the lane
# classified correctly and then answered from the thread alone.
#
# EVERY EDGE OUT OF A SOFT-FAILING STEP IS DECLARED TWICE — plain and on `failure`. When a
# node emits a branch, an unlabelled edge out of it is NOT followed, so without the pair a
# reply that could not post silently skips everything after it, including the human gate.
_SLACK_EDGES = [
    # THE ACK IS THE FIRST EDGE, ahead of the classifier. Nothing acknowledged a mention
    # until the classifier had already run, and two of the five lanes never acknowledged at
    # all — so asking varic a question bought ~40 seconds of silence and then an answer,
    # which reads, to the person who asked, exactly like being ignored.
    {'source': 'start', 'target': 'ack'},
    {'source': 'ack', 'target': 'classify'},
    {'source': 'ack', 'target': 'classify', 'branch': 'failure'},
    {'source': 'classify', 'target': 'respond', 'branch': 'clarify'},
    {'source': 'classify', 'target': 'respond', 'branch': 'question'},
    {'source': 'respond', 'target': 'respondreply'},
    # `respond` continues on failure, so this edge needs its `failure` twin or an answerer
    # that could not run skips its own reply and the question goes unanswered
    {'source': 'respond', 'target': 'respondreply', 'branch': 'failure'},
    {'source': 'classify', 'target': 'ackdebug', 'branch': 'debug'},
    {'source': 'ackdebug', 'target': 'dar_investigate'},
    {'source': 'ackdebug', 'target': 'dar_investigate', 'branch': 'failure'},
    {'source': 'dar_investigate', 'target': 'dar_diagreply'},
    # THE EDGE THE 2026-09-14 SILENCE NEEDED. `dar_investigate` continues on failure now, and
    # an unlabelled edge out of a node that emitted a branch is NOT followed — so without
    # this twin an investigation that failed would route to nothing and the thread, already
    # promised "I'll come back with what I find", would never hear back.
    {'source': 'dar_investigate', 'target': 'dar_diagreply', 'branch': 'failure'},
    {'source': 'dar_diagreply', 'target': 'dar_debuggate'},
    {'source': 'dar_diagreply', 'target': 'dar_debuggate', 'branch': 'failure'},
    {'source': 'dar_debuggate', 'target': 'dar_debugfix'},
    {'source': 'dar_debugfix', 'target': 'dar_debugreply'},
    {'source': 'dar_debugfix', 'target': 'dar_debugreply', 'branch': 'failure'},
    {'source': 'classify', 'target': 'ackfix', 'branch': 'fix'},
    {'source': 'classify', 'target': 'ackfix', 'branch': 'build'},
    {'source': 'ackfix', 'target': 'summarize'},
    # `ackfix` continues on failure, so this edge needs its `failure` twin or an ack that
    # could not post skips the whole fix lane in silence
    {'source': 'ackfix', 'target': 'summarize', 'branch': 'failure'},
    {'source': 'summarize', 'target': 'gate'},
    {'source': 'gate', 'target': 'fix'},
    {'source': 'fix', 'target': 'fixreply'},  # success → PR link
    {
        'source': 'fix',
        'target': 'fixreply',
        'branch': 'failure',
    },  # couldn't start → tell the thread
]
