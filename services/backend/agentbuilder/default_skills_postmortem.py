"""The debug lane's default skill: the output contract an investigating step is held to.

A LEAF, split out of `default_skills.py` when that file crossed the 500-line ceiling — and
split HERE rather than anywhere else because this is a domain seam, not a line count. Every
other default skill in that file is a REVIEW rubric: what to look for in a diff and how to
report it as findings. This one is a diagnosis contract for a step that reads a running
system, and the two have nothing to say to each other.

The VALUES of `not_reached` are written by `llm_core.sources.facts.with_facts`, not by the model —
see the note on the shape below.
"""

#: THE DEBUG LANE'S OUTPUT CONTRACT (`DEBUG_LANE_PLAN.md` §4/§7). Five fields, and two of
#: them are the honesty of the whole feature:
#:
#:   - `not_reached` is REQUIRED. A source that could not be asked has to appear somewhere
#:     structural, or a diagnosis built on three of four systems reads exactly like one
#:     built on four. It is declared here so the field exists and the model is told about
#:     it; the VALUES are written by the resolver, not the model, because a model cannot
#:     know a connection was turned off in Integrations.
#:   - `confidence` has two values and no third. `confirmed` is the only one a reader
#:     treats as settled, and it is capped to `plausible` whenever `not_reached` is
#:     non-empty — the structural fact outranks the model's self-assessment.
#:
#: `suspected_files` is `file:line` strings rather than a container, so the coding step's
#: objective can bind it directly and a human reading the gate card can search for it.
#:
#: `headline` was added after a human read the first real thread. The lane posted
#: `diagnosis` verbatim — 250 words in one paragraph, twice, because the after-the-fix reply
#: repeated it above the pull-request link. A reader needs ONE line to know what broke, and
#: after the fix that line is the entire message. Deriving it here (first sentence, truncated)
#: was the alternative and it is strictly worse: the first sentence of a paragraph is where a
#: model sets up its explanation, not where it states its conclusion.
_POSTMORTEM_SHAPE = [
    'headline:text',
    'diagnosis:text',
    'confidence:confirmed|plausible',
    'evidence:text[]',
    'suspected_files:text[]',
    'not_reached:text[]',
]

POSTMORTEM_SKILL = {
    'name': 'Postmortem',
    'returns': _POSTMORTEM_SHAPE,
    'description': 'Root-cause a report from evidence, and say what could not be checked.',
    'body': (
        '# Postmortem\n\n'
        'Find the ROOT CAUSE of what was reported. You are not fixing anything here, '
        'and nothing you write changes code — a human reads this and decides.\n\n'
        '## Work from evidence, not from plausibility\n'
        '- Start with whatever your sources can actually show you: when it started, how '
        'many times, which release, which host. Then read code to CONFIRM or KILL a '
        'hypothesis, never to invent one.\n'
        '- Correlate. A deploy time that matches an error onset is worth more than any '
        'amount of reading, and it is the thing only the sources can give you.\n'
        '- Name the source beside each piece of evidence, so the reader can go and look '
        'at the same thing you did.\n\n'
        '## What a finding is\n'
        'A failure scenario with concrete inputs — *"a basket with no items reaches '
        'compute_total, which indexes items[0]"* — not a category like "input '
        'validation". Say which file and line you believe is responsible.\n\n'
        '## Write it to be read in a thread\n'
        'Someone reads this in a chat channel, on a phone, deciding whether to approve a '
        'change to the code. Length is not thoroughness — a wall of text is where a real '
        'finding goes to die.\n'
        '- `headline`: ONE sentence, 15 words or fewer, naming the CAUSE rather than the '
        'symptom — *"orders INSERT fails: the idempotency key outgrew its column"*, not '
        '*"checkout is broken"*. It is read first, and once the fix is up it is the only '
        'line anyone sees.\n'
        '- `diagnosis`: explain the headline in at most four SHORT lines, one idea per '
        'line, with a newline between them. Do not restate the headline and do not retell '
        'the evidence — it has its own field, and repeating it there is exactly what makes '
        'a message unreadable.\n'
        '- `evidence` and `suspected_files`: one line each, no numbering and no markup — '
        'they are laid out as bullets for you. Name the source in parentheses at the end.\n'
        '- Do not write a "could not check" line anywhere. That list is filled in from the '
        'connections themselves and added to the reply for you.\n\n'
        '## Confidence, and what you could not check\n'
        '- `confirmed` means you saw the failing path, not that the story hangs '
        'together. If you are reasoning from correlation, that is `plausible`.\n'
        '- If a source could not be asked, SAY WHAT YOU COULD NOT CHECK. A diagnosis '
        'built on part of the picture must not read like one built on all of it.\n'
        '- Never present a guess as a finding, and never name a file, a line or an '
        'error you did not actually see.'
    ),
}


# ---------------------------------------------------------------------------
# Superseded shipped versions
# ---------------------------------------------------------------------------
# The v1 contract, VERBATIM, so `is_unedited` still recognises a project that holds it and
# `seed_skills --refresh` (cloud) / the next look (local) can upgrade it. Two halves,
# because v2 changed both: a project keeping either the old prose or the old five-field
# shape is UNEDITED and must receive the fix. Dropping a string from here makes every
# project still holding it look customized, and refresh then skips it forever — which is
# the whole reason `headline` needed this: the shape check made every existing row, on both
# planes, unreachable the moment the shape grew.
_V1_SHAPE = [
    'diagnosis:text',
    'confidence:confirmed|plausible',
    'evidence:text[]',
    'suspected_files:text[]',
    'not_reached:text[]',
]

_V1_BODY = (
    '# Postmortem\n\n'
    'Find the ROOT CAUSE of what was reported. You are not fixing anything here, '
    'and nothing you write changes code — a human reads this and decides.\n\n'
    '## Work from evidence, not from plausibility\n'
    '- Start with whatever your sources can actually show you: when it started, how '
    'many times, which release, which host. Then read code to CONFIRM or KILL a '
    'hypothesis, never to invent one.\n'
    '- Correlate. A deploy time that matches an error onset is worth more than any '
    'amount of reading, and it is the thing only the sources can give you.\n'
    '- Name the source beside each piece of evidence, so the reader can go and look '
    'at the same thing you did.\n\n'
    '## What a finding is\n'
    'A failure scenario with concrete inputs — *"a basket with no items reaches '
    'compute_total, which indexes items[0]"* — not a category like "input '
    'validation". Say which file and line you believe is responsible.\n\n'
    '## Confidence, and what you could not check\n'
    '- `confirmed` means you saw the failing path, not that the story hangs '
    'together. If you are reasoning from correlation, that is `plausible`.\n'
    '- If a source could not be asked, SAY WHAT YOU COULD NOT CHECK. A diagnosis '
    'built on part of the picture must not read like one built on all of it.\n'
    '- Never present a guess as a finding, and never name a file, a line or an '
    'error you did not actually see.'
)

#: Keyed by skill name, the way the parent module's `_LEGACY_BODIES` is — this leaf owns
#: its own history, because the parent sits four lines under the 500-line ceiling.
POSTMORTEM_LEGACY_BODIES = {'Postmortem': [_V1_BODY]}
POSTMORTEM_LEGACY_RETURNS = {'Postmortem': [_V1_SHAPE]}
