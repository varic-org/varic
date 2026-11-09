"""The built-in harness ROWS, as the cloud plane stores them.

WHY THIS FILE EXISTS. These rows were only ever written by data migrations (0075, 0083,
0086). A data migration is a ONE-SHOT: once `django_migrations` records it as applied,
`migrate` will never write those rows again. So a deployment that LOST them could not be
repaired by any supported path — `create_harness` hard-codes `is_builtin=False`,
`update_harness` refuses a builtin outright, and reversing to 0072 would take fourteen schema
migrations down with it. That is not a hypothetical: uat lost every row on 2026-09-25 and the
list had to be reconstructed from the migration source and re-inserted with hand-written SQL,
while every cloud project showed an empty harness library and could not run.

This module is the live table; `manage.py seed_harnesses` applies it, idempotently, as often
as needed. Losing the rows is now a command, not an incident.

THE MIGRATIONS DO NOT IMPORT IT, and must not. A data migration has to keep describing the
world as it was on the day it ran — importing live code makes an old migration change meaning
underneath you, and the rollback it promises stops being the rollback it performs. 0075, 0083
and 0086 keep their own frozen copies. This file says what the world should look like NOW.
The two agree today by inspection, and tomorrow because `HarnessParityTest` compares this
table to what the orchestrator resolves for the same ids.

WHY THE VENDOR ROWS CARRY EXPLICIT IDS. 0083 seeded placeholder Claude ids on the theory that
every read path re-resolves per vendor. That is true on desktop and false here: cloud's
`_harness_config` returns these columns RAW, so codex and gemini projects were handed Claude
ids at claim. 0086 replaced them with each vendor's own ids and accepted the known cost — a
catalog move now needs a data migration. Keep that property: a vendor row names its OWN
vendor's models.
"""

#: Persona pins per row. Split out because three rows share the Claude crew verbatim and a
#: copy that drifts in one of them is exactly the wrong-vendor bug 0086 was written to fix.
_CLAUDE_CREW = {
    'sherlock': 'claude-sonnet-4-6',
    'bughunter': 'claude-sonnet-4-6',
    'architect': 'claude-opus-4-8',
    'auditor': 'claude-sonnet-4-6',
}

#: The two-vendor crews: Claude maps and arbitrates, and the per-ticket review is NOT pinned,
#: so it runs on the row's own review model -- the other vendor, which is what "Claude
#: writes, X reviews" says. Pinning the bughunter to Claude here (as 0086 did, until 0143)
#: left the review model reviewing nothing: the runner prefers a persona's pin.
_CLAUDE_LEADS = {k: v for k, v in _CLAUDE_CREW.items() if k != 'bughunter'}

#: Every built-in, in the order a fresh database should hold them — which is the order the
#: migrations created them in, because `DevToolsHarness.Meta.ordering` is `created_at` and the
#: list endpoint sorts `-is_builtin, created_at`. A reseed onto an empty table must therefore
#: preserve this order or the picker silently reshuffles; `seed_harnesses` does that by
#: stamping `created_at` from this list's index, never from `now()`.
BUILTIN_HARNESSES = [
    {
        # Not in LISTED_BUILTIN_IDS: no human picks it. The comment-fix workflow stamps it
        # per ticket, so it must exist even though it is never offered.
        'id': 'quick_fix',
        'name': 'Quick Fix',
        'description': 'Sonnet writes, Sonnet reviews. No extra passes.',
        'worker_model': 'claude-sonnet-4-6',
        'review_model': 'claude-sonnet-4-6',
        'worker_effort': None,
        'review_effort': None,
        'premap_enabled': False,
        'arch_review_enabled': False,
        'agent_models': {},
    },
    {
        'id': 'claude',
        'name': 'Claude',
        'description': '',
        'worker_model': 'claude-sonnet-4-6',
        'review_model': 'claude-opus-4-8',
        'worker_effort': 'medium',
        'review_effort': 'high',
        'premap_enabled': True,
        'arch_review_enabled': True,
        'agent_models': dict(_CLAUDE_CREW),
    },
    {
        'id': 'codex',
        'name': 'ChatGPT',
        'description': '',
        'worker_model': 'gpt-5.6-terra',
        'review_model': 'gpt-5.6-sol',
        'worker_effort': 'medium',
        'review_effort': 'high',
        'premap_enabled': True,
        'arch_review_enabled': True,
        'agent_models': {
            'sherlock': 'gpt-5.6-terra',
            'bughunter': 'gpt-5.6-terra',
            'architect': 'gpt-5.6-sol',
            'auditor': 'gpt-5.6-terra',
        },
    },
    {
        'id': 'gemini',
        'name': 'Gemini',
        'description': '',
        'worker_model': 'gemini-3.6-flash',
        'review_model': 'gemini-3.1-pro-preview',
        # Gemini has no reasoning ladder in the catalog, so the FB-19 rule stores NULL rather
        # than a level the model does not accept.
        'worker_effort': None,
        'review_effort': None,
        'premap_enabled': True,
        'arch_review_enabled': True,
        'agent_models': {
            'sherlock': 'gemini-3.6-flash',
            'bughunter': 'gemini-3.6-flash',
            'architect': 'gemini-3.1-pro-preview',
            'auditor': 'gemini-3.6-flash',
        },
    },
    {
        'id': 'claude_codex',
        'name': 'Claude + ChatGPT',
        'description': 'Claude writes, ChatGPT reviews.',
        'worker_model': 'claude-sonnet-4-6',
        'review_model': 'gpt-5.6-sol',
        'worker_effort': 'medium',
        'review_effort': 'high',
        'premap_enabled': True,
        'arch_review_enabled': True,
        'agent_models': dict(_CLAUDE_LEADS),
    },
    {
        'id': 'claude_gemini',
        'name': 'Claude + Gemini',
        'description': 'Claude writes, Gemini reviews.',
        'worker_model': 'claude-sonnet-4-6',
        'review_model': 'gemini-3.1-pro-preview',
        'worker_effort': 'medium',
        'review_effort': None,
        'premap_enabled': True,
        'arch_review_enabled': True,
        'agent_models': dict(_CLAUDE_LEADS),
    },
    {
        'id': 'claude_codex_gemini',
        'name': 'Claude + ChatGPT + Gemini',
        'description': 'Claude writes, ChatGPT hunts bugs and reviews, Gemini maps, Claude arbitrates.',
        'worker_model': 'claude-sonnet-4-6',
        'review_model': 'gpt-5.6-sol',
        'worker_effort': 'medium',
        'review_effort': 'high',
        'premap_enabled': True,
        'arch_review_enabled': True,
        'agent_models': {
            'sherlock': 'gemini-3.6-flash',
            'bughunter': 'gpt-5.6-terra',
            'architect': 'claude-opus-4-8',
            'auditor': 'claude-sonnet-4-6',
        },
    },
]

#: The ids, for callers that only need to ask "is this one of ours".
BUILTIN_IDS = tuple(h['id'] for h in BUILTIN_HARNESSES)


def builtin_by_id(harness_id):
    """The row for `harness_id`, or None. Returns a COPY — callers mutate rows freely
    (the resolver re-points models on them), and handing out the module-level dict would
    let one request's resolution leak into the next."""
    for row in BUILTIN_HARNESSES:
        if row['id'] == harness_id:
            out = dict(row)
            out['agent_models'] = dict(row['agent_models'])
            return out
    return None
