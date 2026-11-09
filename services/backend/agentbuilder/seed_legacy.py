"""What an UNEDITED seeded agent step can still look like — every cfg a seed's agent node
has ever shipped as, so the sources-switch upgrade recognises a row from any of them.

A LEAF: imports nothing but the standard library, read only by
`default_workflows._upgrade_seeded_agent_steps`. Mirror of `default_skills_legacy.py`, and
for the same reason: an upgrade may only touch a node the user has not edited, and "has
not edited" can only mean "still holds something WE shipped". The first cut compared
against the current seed minus the switch — and this very PR also rewrote `respond`'s
brief, so every real `respond` row on uat differed by the instructions and was skipped:
an upgrade that reached zero rows. The variants below are read out of git
(`git show <sha>:<path>`) and pinned VERBATIM; never delete one, because deleting it turns
"unedited" into "customized" for every project still holding it.

THE FIRST LINE OF THIS DOCSTRING IS SLIGHTLY WRONG, AND THE CORRECTION IS THE POINT. What
has to be pinned is not every cfg a seed has SHIPPED as — it is EVERY CFG THE UPGRADE CAN
LEAVE A ROW HOLDING, which is a strictly larger set. When a release changes one key, this
pass recognises the row on that key and then rewrites the cfg WHOLE to the template of that
moment; a release that changes a DIFFERENT key next meets a row pairing the first release's
new value with the second's old one — a hybrid no single release ever published. Not
theoretical: on 2026-09-14 #705 changed `tools` alone, and the brief change behind it
matched neither the current template nor any pin, freezing every project that had run an
upgrade in between.

SO THE RULE FOR THE NEXT PERSON. Before changing a seeded step's cfg, ask what OTHER key a
release has changed on that step since the value you are replacing shipped. If any has, the
shape to pin is THE PREVIOUS TEMPLATE WITH YOUR KEY'S OLD VALUE — not the release that
introduced it. There is a test for the one hybrid we know about, on both planes; there is
deliberately no general machinery for it, and the reasoning against inventing some is
recorded beside that test in `test_default_workflows_2.py`.

Keyed seed_key → node id → the cfg AS THE TEMPLATE HAD IT (no `model` where the template
named none, `_seed_skill` where it asked for one): the upgrade materializes each variant for
the project it is judging, exactly as the seed itself is materialized, before comparing.
Only nodes whose id is in the CURRENT seed are listed — the local Slack lane's pre-stamp
`investigate` id has no current twin and cannot be upgraded into one.
(KEEP IN LOCKSTEP with orchestrator/workflow_seeds_legacy.py: every local variant is one of
these — `agentbuilder/test_seed_lockstep.py` checks the inclusion.)
"""

import json

#: Tool ids a later seed ADDED to a step's `tools` list. `_ADDITIVE_KEYS` cannot express
#: this: the `tools` KEY is not new — every step that has one has always had one — what a
#: row predating `list_files` differs by is one entry INSIDE the list.
#:
#: THE TIE-BREAK IS STATED RATHER THAN HIDDEN, because it is a worse trade here than for the
#: additive keys. `tools` is a control the canvas DRAWS, so "the stored list is the current
#: one minus this id" has two byte-identical causes: a row older than the id, and a human who
#: unticked it. Nothing in the cfg separates them, and `customized` cannot either — it flips
#: on any save of a default, pressing Activate included. The older row wins the tie, so an
#: untick of exactly this id with nothing else changed comes back. Every OTHER edited list is
#: left alone: an emptied one, a reordered one, one holding a tool we never shipped. The
#: choice is which failure a person can see — a checkbox that reappears is visible and can be
#: argued with; a project silently frozen without the tool is the defect this exists to fix.
#: (KEEP IN LOCKSTEP with orchestrator/workflow_seeds_legacy.py — the lockstep suite reads
#: this tuple out of both files.)
_ADDITIVE_TOOLS = ('list_files',)


def tools_before(cfg):
    """`cfg` with the additive tool ids taken back out of `tools` — the same step as it
    shipped before they existed — or None if it holds none of them.

    `separators` is `JSON.stringify`'s, which is what the canvas writes and what the seeds
    are spelled as: a space after the comma would make every derived baseline miss by a byte.
    A `tools` that will not parse is not a shape we ever shipped, so it yields nothing rather
    than raising — this runs on every workflow-list request, over rows the API accepts."""
    raw = cfg.get('tools')
    try:
        ids = json.loads(raw) if isinstance(raw, str) else []
    except ValueError:
        return None
    if not isinstance(ids, list):
        return None
    kept = [t for t in ids if t not in _ADDITIVE_TOOLS]
    if kept == ids:
        return None
    return {**cfg, 'tools': json.dumps(kept, separators=(',', ':'))}


# "varic in Slack" `respond`, b9376394..0ff441e3 (before the CONNECTED REPO rule)
_RESPOND_V1 = (
    'You are varic, replying in a Slack thread. The DATA is the thread; the @varic '
    'request leads it. If it is a clear question you can answer from the thread, answer '
    'concisely. If it is a debugging question, give your best diagnosis from the context '
    'and offer to open a PR if they confirm. If it is too vague to act on, ask ONE '
    'specific clarifying question (which repo, which file, what should change). You '
    'cannot see the codebase — answer only from the thread, never invent facts. Keep it '
    'short and Slack-friendly.'
)

# `respond`, 4eabfec1..d1d746fa (CONNECTED REPO rule; still volunteered a diagnosis)
_RESPOND_V2 = (
    'You are varic, replying in a Slack thread. The DATA is the thread; the @varic '
    'request leads it. If it is a clear question you can answer from the thread, answer '
    'concisely. If it is a debugging question, give your best diagnosis from the context '
    'and offer to open a PR if they confirm. If it is too vague to act on, ask ONE '
    'specific clarifying question (which file, what should change). If the DATA starts '
    "with 'CONNECTED REPO: <name>', that IS the repo in question — answer about it and "
    "never ask 'which repo'. You cannot see the code itself, so for content questions "
    "say what you'd need to look at and offer to open a PR. Answer only from the thread, "
    'never invent facts. Keep it short and Slack-friendly.'
)

# `respond`, 7939a0e2..715c9dde (the diagnosis sentence removed by the debug lane, R324)
_RESPOND_V3 = (
    'You are varic, replying in a Slack thread. The DATA is the thread; the @varic '
    'request leads it. If it is a clear question you can answer from the thread, answer '
    'concisely. If it is too vague to act on, ask ONE specific clarifying question '
    "(which file, what should change). If the DATA starts with 'CONNECTED REPO: <name>', "
    "that IS the repo in question — answer about it and never ask 'which repo'. You "
    "cannot see the code itself, so for content questions say what you'd need to look at "
    'and offer to open a PR. Answer only from the thread, never invent facts. Keep it '
    'short and Slack-friendly.'
)

# `summarize`, b9376394..4eabfec1 (before attachments)
_SUMMARIZE_V1 = (
    'Turn this Slack thread into a crisp, self-contained coding task for an autonomous '
    'engineer. The DATA is the thread; the @varic request leads it. Output ONLY the '
    'objective — what to change and clear acceptance criteria, in a few sentences. If '
    'the thread lacks the detail needed to act safely, reply with exactly: INSUFFICIENT '
    'CONTEXT — <one line on what is missing>.'
)

# `investigate` / `dar_investigate`, d7e70fd1..0997c562 (before "Write it to be READ", 715c9dde)
_INVESTIGATE_V1 = (
    'Something is reported broken. Find the ROOT CAUSE and report it — you are not '
    'fixing anything here, and nothing you say writes code.\nWork from EVIDENCE before '
    'opinion: start from whatever the tools can actually show you, and read code to '
    'confirm or kill a hypothesis rather than to form one.\nA finding is a failure '
    'scenario with concrete inputs, not a category. Say which file and line you believe '
    'is responsible, and say how sure you are.\nIf there is something you could not look '
    'at, SAY SO and say why — a diagnosis built on part of the picture must not read '
    'like one built on all of it. Never present a guess as a finding, and never invent a '
    'file, a line or an error you did not see.'
)

# `respond`, 0021f5b6 (the sources switch; still hedged "when `read_file` is among your
# tools", still one register, still no output contract — OWNED_MCP_CLIENT_PLAN PR-4)
_RESPOND_V4 = (
    'You are varic, replying in a Slack thread. The DATA is the thread; the @varic '
    'request leads it. If it is a clear question you can answer, answer concisely. '
    'If it is too vague to act '
    'on, ask ONE specific clarifying question (which file, what should change). If '
    "the DATA starts with 'CONNECTED REPO: <name>', that IS the repo in question — "
    "answer about it and never ask 'which repo'. You can ask the project's connected "
    'sources, and read the repo when `read_file` is among your tools: answer from the '
    "thread and from what the tools return, and say 'not checked' for anything you "
    'could not reach. Never invent facts. Keep it short and Slack-friendly.'
)

# `summarize`, 4eabfec1..0021f5b6 (attachments; unchanged since, and unchanged by the
# answers-for-humans pass — only its `tools` key moved, which is why it is pinned at all)
_SUMMARIZE_V2 = (
    'Turn this Slack thread into a crisp, self-contained coding task for an '
    'autonomous engineer. The DATA is the thread; the @varic request leads it. '
    'Output ONLY the objective — what to change and clear acceptance criteria, in a '
    'few sentences. If a screenshot or mockup is attached, base the objective on what '
    'it shows. If the thread lacks the detail needed to act safely, reply with '
    'exactly: INSUFFICIENT CONTEXT — <one line on what is missing>.'
)

# `respond`, 024309d1..39c34b46 (the two-register answer, before the request was allowed
# to outrank the plain-words rule). UNCONDITIONAL, and it outranked the user: "@varic can
# you give technical details" came back as the plain answer again, near-verbatim, because
# the ask arrives as DATA and this arrives as INSTRUCTION.
_RESPOND_V5 = (
    'You are varic, replying in a Slack thread. The DATA is the thread; the @varic '
    'request leads it. If it is a clear question you can answer, answer it. If it is too '
    'vague to act on, ask ONE specific clarifying question (which file, what should '
    "change). If the DATA starts with 'CONNECTED REPO: <name>', that IS the repo in "
    "question — answer about it and never ask 'which repo'. Read the repo and ask the "
    "project's connected sources: answer from the thread and from what the tools return, "
    "and say 'not checked' for anything you could not reach. Never invent facts.\n"
    'WRITE THE ANSWER FOR SOMEONE WHO DOES NOT READ CODE. `answer` is the whole reply for '
    'a reader who has never opened this repo — the same facts in ordinary words, not '
    'vaguer ones. No file paths, no function or class names, no status codes, no metric '
    'names: "about a quarter of checkouts are failing", never "~25% of POST /checkout '
    'calls return 500". A few short lines, no markup, and no apology for what you left '
    'out — it is one click away.\n'
    '`technical` is that same answer written for the engineer who will fix it: name the '
    'files, the functions, the identifiers and the numbers, and say how you know each '
    'one. Nobody sees it unless they ask, so never refer to it from `answer`.'
)

#: Every Claude id or short alias an agent step was written with -> the tier it now says. A
#: seeded step still holding one is from before tiers (migration 0019 rewrote the rows it
#: found; an older app can still write one after it), judged as if it held the tier.
RETIRED_SEED_MODELS = {
    **dict.fromkeys(('haiku', 'claude-haiku-4-5', 'claude-haiku-4-5-20251001'), 'tier:cheap'),
    **dict.fromkeys(('sonnet', 'claude-sonnet-4-5', 'claude-sonnet-4-6'), 'tier:mid'),
    **dict.fromkeys(
        (
            'opus',
            'claude-opus-4-5',
            'claude-opus-4-6',
            'claude-opus-4-7',
            'claude-opus-4-8',
            'fable',
        ),
        'tier:best',
    ),
}


def retiered(cfg: dict) -> dict:
    model = cfg.get('model')
    return {**cfg, 'model': RETIRED_SEED_MODELS[model]} if model in RETIRED_SEED_MODELS else cfg


LEGACY_AGENT_CFGS = {
    'slack_mention': {
        'respond': [
            {'input': '{{ start.text }}', 'model': 'tier:mid', 'instructions': _RESPOND_V1},
            {'input': '{{ start.text }}', 'model': 'tier:mid', 'instructions': _RESPOND_V2},
            {
                'input': '{{ start.text }}',
                'model': 'tier:mid',
                'images': '{{ start.images }}',
                'instructions': _RESPOND_V2,
            },
            {
                'input': '{{ start.text }}',
                'model': 'tier:mid',
                'images': '{{ start.images }}',
                'instructions': _RESPOND_V3,
            },
            {
                'input': '{{ start.text }}',
                'model': 'tier:mid',
                'images': '{{ start.images }}',
                'use_project_sources': 'true',
                'instructions': _RESPOND_V4,
            },
            # V5 TWICE, with and without `on_failure`. `_ADDITIVE_KEYS` strips that key
            # from the CURRENT template's baseline only — a pinned variant is matched
            # literally — so a row that stopped at #698 and one that reached 39c34b46 are
            # two different stored shapes of the same unedited step.
            {
                'input': '{{ start.text }}',
                'model': 'tier:mid',
                'images': '{{ start.images }}',
                'tools': '["read_file"]',
                'use_project_sources': 'true',
                '_seed_skill': 'Answer in a thread',
                'instructions': _RESPOND_V5,
            },
            {
                'input': '{{ start.text }}',
                'model': 'tier:mid',
                'images': '{{ start.images }}',
                'tools': '["read_file"]',
                'use_project_sources': 'true',
                '_seed_skill': 'Answer in a thread',
                'instructions': _RESPOND_V5,
                'on_failure': 'continue',
            },
            # …AND A THIRD TIME WITH TODAY'S TOOLS. This one is not a release — it is what
            # a release LEFT BEHIND. #705 changed `tools` and nothing else, recognised every
            # `respond` row through the derived `tools_before` baseline, and rewrote each one
            # WHOLE to the template of that moment. The fleet therefore holds today's tool
            # list beside the brief that shipped alongside it, which is a pairing no single
            # release ever published — so "every cfg a seed has shipped as" does not describe
            # it, and the next change to the brief matched nothing. See the module docstring:
            # the question this file answers is what the UPGRADE can leave a row holding.
            {
                'input': '{{ start.text }}',
                'model': 'tier:mid',
                'images': '{{ start.images }}',
                'tools': '["read_file","list_files"]',
                'use_project_sources': 'true',
                '_seed_skill': 'Answer in a thread',
                'instructions': _RESPOND_V5,
                'on_failure': 'continue',
            },
        ],
        'summarize': [
            {'input': '{{ start.text }}', 'model': 'tier:mid', 'instructions': _SUMMARIZE_V1},
            {
                'input': '{{ start.text }}',
                'model': 'tier:mid',
                'images': '{{ start.images }}',
                'use_project_sources': 'true',
                'instructions': _SUMMARIZE_V2,
            },
        ],
        'dar_investigate': [
            {
                'input': '{{ start }}',
                'tools': '["read_file"]',
                '_seed_skill': 'Postmortem',
                'instructions': _INVESTIGATE_V1,
            },
        ],
    },
    # The review-panel steps that GAINED `read_file`, as they shipped right up to it.
    # The three LENSES are deliberately absent: they run through the review layer, which
    # cannot offer tools, so their cfg did not change and a pin for them would be dead
    # weight that reads like coverage. `skills: '[]'` is what the template writes and
    # materialization fills it from `_seed_skill` exactly as it does for the current seed,
    # so the comparison is like for like.
    # (KEEP IN LOCKSTEP with the other plane's legacy module.)
    'pr_review': {
        'group': [
            {
                'skills': '[]',
                '_seed_skill': 'Group related files',
                'use_project_sources': 'true',
                'input': '{{ read }}',
                'hydrate_from': 'files.path',
            },
        ],
        'agree': [
            {
                'skills': '[]',
                '_seed_skill': 'Mark agreements',
                'use_project_sources': 'true',
                'run_mode': 'all',
            },
        ],
        'refute': [
            {
                'skills': '[]',
                '_seed_skill': 'Refute the finding',
                'use_project_sources': 'true',
                'input': '{{ agree.findings }}',
                'merge_into_item': 'true',
            },
        ],
        'summary': [
            {
                'skills': '[]',
                '_seed_skill': 'Write the review summary',
                'use_project_sources': 'true',
                'input': '{{ keep.items }}',
                'run_mode': 'all',
            },
        ],
    },
    'debug_report': {
        'investigate': [
            {'tools': '["read_file"]', 'instructions': _INVESTIGATE_V1},
            {'input': '{{ incident }}', 'tools': '["read_file"]', 'instructions': _INVESTIGATE_V1},
            {
                'input': '{{ incident }}',
                'tools': '["read_file"]',
                '_seed_skill': 'Postmortem',
                'instructions': _INVESTIGATE_V1,
            },
        ],
    },
}

# The WIRING history — every edge list the Slack card has shipped as, and the node
# configs that went with the ones the seed no longer has — is its own leaf
# (`seed_legacy_graphs.py`): a different question, and the two together would put this
# module over the 500-line ceiling.
