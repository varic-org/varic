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
Only nodes whose id is in the CURRENT seed are listed.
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


# `investigate`, as it shipped before the brief asked for a headline.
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
