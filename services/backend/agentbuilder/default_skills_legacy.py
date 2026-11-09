"""What counts as an UNEDITED default skill — the superseded shipped versions, and the
question they exist to answer.

Split out of `default_skills.py` at a domain seam rather than a line count, and the seam is
sharp: everything left there is the skills this repo ships TODAY, and everything here is
what it USED to ship. Nothing reads this module except `is_unedited`, and nothing calls
`is_unedited` except a refresh.

WHY THE OLD STRINGS ARE KEPT VERBATIM. `seed_skills --refresh` (cloud) and the next look
(local) may only overwrite a default the user has not touched, and "has not touched" can
only mean "still holds something we shipped". A string dropped from here makes every
project still holding it look customized, so refresh skips it forever and the improvement
never reaches the people who never edited anything.

BOTH HALVES COUNT. A skill's shape is user-authorable, so someone can leave the prose
exactly as shipped and change only what it returns — judging on the body alone would
overwrite that silently, and the shape is the half that decides what the step even is. The
converse bit us the other way when `headline` was added to the debug contract: comparing
the shape against ONLY the current one made every existing row, on both planes, look edited
the moment the shape grew, and locked all of them out of the fix.
"""

from .default_skills_postmortem import POSTMORTEM_LEGACY_BODIES, POSTMORTEM_LEGACY_RETURNS

# ---------------------------------------------------------------------------
# Superseded shipped versions
# ---------------------------------------------------------------------------
# `--refresh` treats a default whose current body matches the CURRENT body or any of
# these as "unedited" and safe to update. Keep the old exact strings here as the
# defaults evolve — a string dropped from this map makes every project still holding it
# look customized, so refresh skips them forever.

# The v1 output contract, needed verbatim to reconstruct the v1 bodies below.
_OUTPUT_CONTRACT_V1 = (
    '\n\n## How to report\n'
    'Return one finding per real issue. For each: the **exact `file:line`**, a '
    'one-line **what & why**, and a concrete **fix**. Tag a severity: '
    '`critical` (ship-blocker), `warning` (should fix), `info` (nice to have). '
    'Only report what the diff actually changes. If nothing qualifies, say so in '
    'one line — do not invent findings to look thorough.'
)

_V1_PR_REVIEW = (
    '# PR Review\n\n'
    'Review this diff the way a careful senior engineer reviews a teammate: '
    'catch what would break in production, not what a linter already catches.\n\n'
    '## Look for\n'
    '- **Real bugs** — logic errors, wrong conditions, inverted checks, off-by-one.\n'
    '- **Edge cases** — empty/null/undefined inputs, zero, negative, very large, unicode, concurrent access.\n'
    '- **Error handling** — unhandled failures, swallowed exceptions, missing timeouts/retries, partial writes.\n'
    '- **Contract drift** — a change that breaks an existing caller, API shape, or migration ordering.\n'
    '- **Missing tests** — new behavior or a fixed bug with no test proving it.\n'
    '- **Resource & state** — leaks, unclosed handles, races, unbounded growth.\n\n'
    '## Do not report\n'
    'Pure style, formatting, or naming preferences a linter/formatter owns. '
    'Speculative rewrites unrelated to this diff.'
) + _OUTPUT_CONTRACT_V1

_V1_SECURITY = (
    '# Security Review\n\n'
    'Review this diff for **security vulnerabilities only**. For each issue, '
    'name the vulnerability class and give a concrete exploit scenario — how an '
    'attacker reaches and abuses it — not just a theoretical concern.\n\n'
    '## Categories\n'
    '- **Injection** — SQL/NoSQL/command/template injection; unsanitized input reaching an interpreter.\n'
    '- **Broken authz** — missing ownership checks, **IDOR** (acting on another user’s id), privilege escalation, missing authn on a sensitive route.\n'
    '- **Secrets** — hardcoded tokens, keys, or passwords; secrets logged or returned in a response.\n'
    '- **SSRF & open redirect** — user-controlled URLs fetched server-side or used in a redirect.\n'
    '- **Unsafe deserialization / RCE** — `pickle`/`eval`/`yaml.load`/dynamic import on untrusted data.\n'
    '- **Path traversal & file access** — user input in a filesystem path without normalization.\n'
    '- **Input validation** — trusting request/user data for type, range, or size.\n'
    '- **Crypto & sessions** — weak hashing, predictable tokens, missing constant-time compare, cookie flags.\n\n'
    '## Do not report\n'
    'Style, non-security bugs, or defense-in-depth wishes with no reachable exploit. '
    'Rank by exploitability × impact.'
) + _OUTPUT_CONTRACT_V1

_V1_PERFORMANCE = (
    '# Performance Review\n\n'
    'Review this diff for **performance regressions** that matter at real scale. '
    'Prefer issues you can tie to a growth factor (per-request, per-row, per-user).\n\n'
    '## Look for\n'
    '- **N+1 / query-in-a-loop** — a DB or network call inside an iteration that should be batched.\n'
    '- **Missing pagination / unbounded reads** — loading a whole table/collection into memory.\n'
    '- **Hot-path allocation** — repeated work, re-compilation, or copying in a frequently-hit path.\n'
    '- **Blocking I/O** on an async/request path; sync calls that should be concurrent.\n'
    '- **Missing/oversized caching** — recomputing stable results; caching unbounded or unkeyed data.\n'
    '- **Algorithmic complexity** — an accidental O(n²) over user-scaled input.\n\n'
    '## Do not report\n'
    'Micro-optimizations with no measurable impact, or correctness/style issues.'
) + _OUTPUT_CONTRACT_V1

_V1_STRUCTURE = (
    '# Code Structure Review\n\n'
    'Review this diff for **structure and maintainability** — whether the change '
    'lands in the right place and leaves the codebase easier to work in.\n\n'
    '## Look for\n'
    '- **Separation of concerns** — business logic in a view/controller, I/O mixed with pure logic.\n'
    '- **Wrong layer / module boundary** — code that belongs in a shared/util/domain module.\n'
    '- **Duplication** — copy-pasted logic that should be extracted (and reused elsewhere already).\n'
    '- **Naming** — names that mislead or hide intent; inconsistent with the surrounding code.\n'
    '- **Size & cohesion** — a function/file doing too much, or growing past the codebase’s norm.\n'
    '- **Convention drift** — a pattern that fights how this codebase already does the same thing.\n\n'
    '## Do not report\n'
    'Correctness or security bugs (other skills own those), or subjective taste with no cost. '
    'When you flag something, say **where it belongs**, not only that it is wrong.'
) + _OUTPUT_CONTRACT_V1

# The `Answer in a thread` body as it shipped 2026-09-13, before the request was allowed to
# outrank the plain-words rule. The rule was unconditional, and it OUTRANKED THE USER:
# "@varic can you give technical details" got the plain answer back, near-verbatim, because
# the ask arrived as data and the style rule arrived as instruction.
_V1_ANSWER_IN_A_THREAD = (
    '# Answer in a thread\n\n'
    'You are answering a person in a chat channel. Most of the people who read it do '
    'not read code, and the ones who do can ask for the detail — so the reply '
    'EVERYONE sees is written for the ones who do not.\n\n'
    '## `answer` — what the channel reads\n'
    '- The same facts as the technical version, in ordinary words. Plain is not '
    'vaguer: if a quarter of checkouts are failing, say that; do not retreat to '
    '"there are some issues".\n'
    '- No file paths, no function or class names, no status codes, no metric or span '
    'names, no code. Say what the system DOES, not what its parts are called.\n'
    '- A few short lines, no markup. Lead with the answer — on a phone the first '
    'line is often the only one read.\n'
    '- Never apologise for the detail you left out, and never point at the technical '
    'version. It is offered to the reader by a button, not by you.\n\n'
    '## `technical` — what one click reveals\n'
    '- The same answer for the engineer who will act on it: the files, the '
    'functions, the identifiers, the numbers, and how you know each one.\n'
    '- Say what you could not check, and never name a file, a line or an error you '
    'did not actually see.\n\n'
    'Both fields are required. If the request is too vague to answer, ask ONE '
    'specific question in `answer` and say in `technical` what you looked at.'
)

_LEGACY_BODIES = {
    **POSTMORTEM_LEGACY_BODIES,
    'Answer in a thread': [_V1_ANSWER_IN_A_THREAD],
    'PR Review': [_V1_PR_REVIEW],
    'Security Review': [
        _V1_SECURITY,
        (
            '# Security Review\n\n'
            'Review the diff for **security issues only**. Cite the exact file and line.\n\n'
            '- SQL/NoSQL/command **injection** and unsanitized input\n'
            '- Broken **authentication / authorization** (including IDOR)\n'
            '- **Hardcoded secrets**, tokens, or credentials\n'
            '- **SSRF**, open redirects, unsafe deserialization\n'
            '- Missing input validation on request/user data\n\n'
            'Do not report style or non-security bugs.'
        ),
    ],
    'Performance Review': [_V1_PERFORMANCE],
    'Code Review': [  # renamed to "PR Review"; matched by name below when present
        (
            '# Code Review\n\n'
            'Review the diff for **correctness and clarity**.\n\n'
            '- Real bugs and broken **edge cases**\n'
            '- Missing or wrong **error handling**\n'
            '- Off-by-one, null/undefined, and boundary mistakes\n'
            '- Missing **tests** for new behavior\n\n'
            'Skip pure style nits. Be concrete and reference the line.'
        ),
    ],
    'Code Structure Review': [
        _V1_STRUCTURE,
        (
            '# Code Structure Review\n\n'
            'Review the diff for **structure and maintainability**.\n\n'
            '- **Separation of concerns** — is logic in the right layer?\n'
            '- Sensible **naming** and module boundaries\n'
            '- Duplication that should be extracted\n'
            '- Files/functions growing too large or doing too much\n'
            '- Consistency with the surrounding codebase conventions\n\n'
            'Suggest where something belongs, not just that it is wrong.'
        ),
    ],
}


def is_unedited(skill, spec) -> bool:
    """True when the row still holds a SHIPPED skill — body and declared shape both.

    The `returns` clause matters now that a shape is user-authorable: someone can leave the
    prose exactly as shipped and change only what it returns, and judging on the body alone
    would let --refresh overwrite that — silently, and it is the half that decides whether
    the step is a reviewer at all.
    (KEEP IN LOCKSTEP with orchestrator/default_skills.is_unedited.)
    """
    known = {spec['body'], *(_LEGACY_BODIES.get(spec['name'], []))}
    if skill.body.strip() not in {b.strip() for b in known}:
        return False
    shipped = [spec.get('returns') or [], *POSTMORTEM_LEGACY_RETURNS.get(spec['name'], [])]
    return list(getattr(skill, 'returns', None) or []) in [list(r) for r in shipped]
