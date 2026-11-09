"""What the model is TOLD: the selectable review profiles ("security review" vs "normal
review" is a different profile, not a different agent), the system prompt that states the
JSON contract, and the user turn carrying the numbered diff.

The diff goes through `review_diff.render_numbered_diff`, so the numbers the model is
invited to cite are, by construction, the numbers `review_github` will accept as anchors.
"""

from __future__ import annotations

from .review_diff import render_numbered_diff

# --- review profiles (the "instructions") -----------------------------------

PROFILES: dict[str, str] = {
    'normal': (
        'Review this pull request diff for correctness and clarity. Flag real '
        'bugs, broken edge cases, missing error handling, and missing tests. '
        'Skip pure style nits.'
    ),
    'security': (
        'Review this pull request diff for SECURITY issues only: injection, '
        'broken authentication/authorization (incl. IDOR), hardcoded secrets, '
        'SSRF, unsafe deserialization, and unvalidated input. Cite the exact '
        'line. Do not report style or non-security bugs.'
    ),
    'performance': (
        'Review this pull request diff for PERFORMANCE issues: N+1 queries, '
        'unnecessary allocations, work in hot paths, and missing pagination or '
        'caching. Skip correctness and style.'
    ),
}

DEFAULT_PROFILE = 'normal'


def instructions_for(profile: str, extra: str = '') -> str:
    """Resolve a profile to its instruction text, with optional user additions."""
    base = PROFILES.get(profile, PROFILES[DEFAULT_PROFILE])
    return f'{base}\n\n{extra}'.strip() if extra else base


# --- prompt construction (shared by any concrete Reviewer) -------------------

# Budget for what the model is SHOWN, applied to the rendered (numbered) diff — not
# to the raw one. Numbering costs ~9 chars a line, so keeping the old 60k cap on the
# raw text would have quietly cut the reviewable code by roughly a quarter while the
# number in the source still read "60_000". Two deliberate changes: the cap now
# measures the actual payload, and it is raised to 80k (60k × the numbering overhead)
# so the same VOLUME OF CODE is reviewed as before. Worst case that is a few thousand
# extra input tokens on a call that already carries a whole PR.
_DIFF_LIMIT = 80_000

_SYSTEM = (
    'You are a precise code reviewer running headless. You are given a NUMBERED '
    'unified diff and review instructions. Return ONLY findings that match the '
    'instructions.\n\n'
    'THE DIFF FORMAT. Each file starts with a "### FILE: <path>" header. Each code '
    'row is "<line> <marker> <code>", where <line> is that line\'s number in the NEW '
    'version of the file and <marker> is "+" (added), "-" (removed — blank number, it '
    'has no line in the new file) or blank (unchanged context). The numbers are not '
    'part of the code; they exist so you can cite a line exactly.\n\n'
    'Respond with strict JSON: {"summary": str, "findings": [{"title": str, '
    '"body": str, "path": str|null, "line": int|null, "start_line": int|null, '
    '"severity": "info"|"warning"|"critical", "suggestion": str|null}]}.\n\n'
    'RULES.\n'
    '- "line" MUST be a number printed in the left column for that file, and "path" '
    'a path printed after "### FILE:". Never compute, infer or extrapolate a line '
    'number that is not printed — a citation to an unprinted line cannot be attached '
    'to the code and gets demoted to a footnote nobody acts on.\n'
    '- If the real problem lives outside this diff, set "path" and "line" to null and '
    'say where it is in the body. That is correct and expected; a wrong line number '
    'is not.\n'
    '- "title": one short imperative sentence, at most 80 characters, no trailing '
    'period. It is the first thing the reader sees.\n'
    '- "body": what is wrong and why it matters, in 1-3 sentences. No preamble, no '
    'restating the title.\n'
    '- "suggestion": OPTIONAL replacement code for the cited line(s). Include it ONLY '
    'if it is an exact, complete, drop-in replacement — real indentation, ready to '
    'commit unedited, no placeholders, no "...", no surrounding unchanged lines. It '
    'replaces line "line", or lines "start_line" through "line" when "start_line" is '
    'set. If you are not fully confident it is correct and complete, OMIT the field. '
    'A wrong suggestion is worse than none: the reader gets a one-click button that '
    'commits broken code.\n'
    '- "start_line": only for a replacement spanning several lines. It must be a '
    'printed number in the same file, lower than "line".\n'
    '- "summary": the overall verdict on this PR in 1-2 sentences. It is not a list '
    'of the findings — they are reported separately.\n'
    'If there is nothing to report, return an empty findings list with a summary '
    'saying so. No prose outside the JSON.'
)


def build_prompt(diff: str, instructions: str) -> str:
    """The user turn: instructions + the diff RENDERED WITH LINE NUMBERS.

    Handing over a raw diff made the model derive absolute line numbers from `@@`
    headers, and it derived them wrong often enough that file-specific findings kept
    landing in the summary instead of on the code. It now reads the numbers instead
    of computing them, and those numbers come from the same walk that decides which
    anchors are legal."""
    rendered = render_numbered_diff(diff)
    if len(rendered) > _DIFF_LIMIT:
        # Cut on a line boundary: half a rendered row is a line number attached to
        # the wrong code, which is worse than one fewer file.
        rendered = rendered[:_DIFF_LIMIT].rsplit('\n', 1)[0] + '\n\n[... diff truncated ...]'
    return (
        f'INSTRUCTIONS:\n{instructions}\n\n'
        f'DIFF:\n{rendered}\n\n'
        'Return the JSON described in the system prompt.'
    )
