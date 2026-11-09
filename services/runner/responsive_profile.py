# MIRROR — source of truth is services/rulebook_core/responsive_profile.py; edit there,
# re-copy here. Everything below the marker line is byte-identical to the core file
# (guarded by devtools/test_responsive_profile_mirror.py::ResponsiveProfileMirrorTest). The
# runner keeps a byte-copy because it deploys STANDALONE (cloud boxes ship only
# services/runner; it can't import rulebook_core there). Orchestrator + backend import
# the core module directly (Phase E dedup, docs/private/CLICKABLE_TWIN_PLAN.md).
# ── mirror begins below this line ──
"""Responsive idiom-conformance profile — the POLICY half (code-owned).

Council synthesis (docs/private/RESPONSIVE_PREVIEW_PLAN.md §"Conforming to the customer repo's
responsive idiom"): the LLM auditor DETECTS the styling stack + responsive mechanism +
breakpoints (config/deps are near-unfakeable); a static, code-owned map converts the detected
STACK → the responsive_method. The LLM must NEVER emit the method — the gate/build depend on it
being deterministic. Confidence is first-class; the un-verifiable idioms DECLINE honestly.

v1 is SOFT-ENFORCEMENT + DETECT-AND-DECLINE: no hard gate here (fast-follow). This module is
pure (no I/O, no Django) so it unit-tests offline and both backends share it byte-for-byte.
"""

import re

# Confidence is a 3-level enum. Ordering lets us floor/ceiling it.
CONFIDENCE_ORDER = {'LOW': 0, 'MEDIUM': 1, 'HIGH': 2}

# Responsive MECHANISM axis (bughunter Attack 4): a repo expresses "responsive" as CSS toggles,
# a component swap (<MobileNav>/<DesktopNav>), container queries, or RN-Web Platform branching.
# Only css-toggle is auto-generatable in v1.
VALID_MECHANISMS = {'css-toggle', 'component-swap', 'container-query', 'rn-platform'}

# The static stack → policy map. `responsive_method` is CODE-OWNED (never the LLM's).
# `ceiling_confidence` caps a PARSED confidence (a stack can't be more certain than this even if the
# LLM over-claims — bespoke's LOW ceiling floors any hallucinated HIGH). `default_confidence` is the
# stack's reliability tier (informational); note a MISSING/garbage confidence does NOT use it — it
# floors to LOW and declines (fail-safe, bughunter F1). `mechanism_default` is display-only fallback,
# NEVER used to compute in_scope (an undetected mechanism declines).
STACK_MAP = {
    'tailwind': {
        'responsive_method': 'tailwind-breakpoint-classes',
        'default_confidence': 'HIGH',
        'ceiling_confidence': 'HIGH',
        'mechanism_default': 'css-toggle',
    },
    'shadcn': {
        'responsive_method': 'tailwind-breakpoint-classes',
        'default_confidence': 'HIGH',
        'ceiling_confidence': 'HIGH',
        'mechanism_default': 'css-toggle',
    },
    'css-modules': {
        'responsive_method': 'css-media-queries',
        'default_confidence': 'MEDIUM',
        'ceiling_confidence': 'HIGH',
        'mechanism_default': 'css-toggle',
    },
    'css-in-js': {
        'responsive_method': 'theme-media-helper',
        'default_confidence': 'MEDIUM',
        'ceiling_confidence': 'HIGH',
        'mechanism_default': 'css-toggle',
    },
    'component-lib': {
        'responsive_method': 'responsive-props',
        'default_confidence': 'MEDIUM',
        'ceiling_confidence': 'MEDIUM',
        'mechanism_default': 'css-toggle',
    },
    'vanilla': {
        'responsive_method': 'css-media-queries',
        'default_confidence': 'MEDIUM',
        'ceiling_confidence': 'MEDIUM',
        'mechanism_default': 'css-toggle',
    },
    'bespoke-ds': {
        'responsive_method': 'unknown',
        'default_confidence': 'LOW',
        'ceiling_confidence': 'LOW',
        'mechanism_default': 'component-swap',
    },
}

# The idioms v1 can auto-generate + (later) gate. Everything else DECLINES.
RELIABLE_STACKS = {'tailwind', 'shadcn', 'css-modules', 'css-in-js', 'component-lib', 'vanilla'}

# Stacks that write EXPLICIT breakpoint values (raw @media / theme media helper) — without the
# real config values a generated media query would switch at the wrong width (council Attack-3).
# So an in-scope decision for these REQUIRES parsed breakpoints. Tailwind/shadcn use named classes
# (md:/lg:) and component-lib uses lib tokens, so they don't hard-require an explicit value here.
NEEDS_BREAKPOINTS = {'css-modules', 'css-in-js', 'vanilla'}

# LLM-emitted stack labels are normalized to the canonical slugs above (perception is fuzzy; the
# policy map is exact). An unrecognized/absent stack → bespoke-ds (LOW, out of scope) by construction.
_STACK_ALIASES = [
    ('shadcn', ('shadcn', 'shadcn/ui', 'shadcn ui')),
    ('tailwind', ('tailwind', 'tailwindcss', 'tailwind css')),
    ('css-modules', ('css-modules', 'css module', 'css modules', '.module.css', 'module.css')),
    (
        'css-in-js',
        (
            'css-in-js',
            'css in js',
            'styled-components',
            'styled components',
            'emotion',
            'stitches',
            'vanilla-extract',
            'linaria',
            'goober',
        ),
    ),
    (
        'component-lib',
        (
            'component-lib',
            'chakra',
            'chakra ui',
            'chakra-ui',
            'mui',
            'material-ui',
            'material ui',
            'mantine',
            'antd',
            'ant design',
            'radix',
        ),
    ),
    (
        'vanilla',
        ('vanilla', 'plain css', 'global css', 'global.css', 'vanilla css', 'sass', 'scss', 'less'),
    ),
    (
        'bespoke-ds',
        (
            'bespoke',
            'custom design system',
            'in-house',
            'inhouse',
            'wrapper',
            'proprietary',
            'homegrown',
        ),
    ),
]


def normalize_stack(raw) -> str:
    """Map a fuzzy LLM stack label to a canonical slug. Unknown/empty → 'bespoke-ds' (the safe,
    out-of-scope bucket — we never guess a reliable idiom from an unrecognized name)."""
    s = (raw or '').strip().lower()
    if not s:
        return 'bespoke-ds'
    for slug, aliases in _STACK_ALIASES:
        if any(a in s for a in aliases):
            return slug
    return 'bespoke-ds'


def normalize_mechanism(raw) -> str | None:
    """AFFIRMATIVE parse: return a valid mechanism slug, or None when the field is absent or
    unrecognized. It MUST NOT default to a stack mechanism — the in_scope boundary is the ONLY
    safety net (no hard gate yet), so an undetected mechanism has to fail SAFE (decline), never
    silently become css-toggle (bughunter Attack-4: soft-instructs Tailwind classes into a
    component-swap repo). The caller declines on None."""
    s = (raw or '').strip().lower().replace('_', '-').replace(' ', '-')
    aliases = {
        'css-toggle': 'css-toggle',
        'css': 'css-toggle',
        'media-query': 'css-toggle',
        'media-queries': 'css-toggle',
        'breakpoint-classes': 'css-toggle',
        'component-swap': 'component-swap',
        'component-switch': 'component-swap',
        'conditional-render': 'component-swap',
        'usebreakpoint': 'component-swap',
        'container-query': 'container-query',
        'container-queries': 'container-query',
        'rn-platform': 'rn-platform',
        'react-native': 'rn-platform',
        'platform': 'rn-platform',
    }
    if s in aliases:
        return aliases[s]
    if s in VALID_MECHANISMS:
        return s
    return None


def _floor(a: str, b: str) -> str:
    """The LOWER of two confidence levels (unknown → LOW)."""
    return a if CONFIDENCE_ORDER.get(a, 0) <= CONFIDENCE_ORDER.get(b, 0) else b


def normalize_confidence(raw) -> str | None:
    s = (raw or '').strip().upper()
    return s if s in CONFIDENCE_ORDER else None


def resolve_confidence(stack: str, detected) -> str:
    """Final confidence, fail-safe. A missing / garbage confidence floors to LOW (→ decline) — an
    UNDETECTED confidence must NOT be promoted by the stack default (bughunter F1). When the LLM
    DID emit a valid level, cap it at the stack ceiling (bespoke's LOW ceiling floors any over-claim;
    a low LLM read still lowers a reliable stack)."""
    parsed = normalize_confidence(detected)
    if parsed is None:
        return 'LOW'
    entry = STACK_MAP.get(stack, STACK_MAP['bespoke-ds'])
    return _floor(parsed, entry['ceiling_confidence'])


def has_breakpoints(breakpoints) -> bool:
    """True when the scan affirmatively read breakpoint values from config (not absent/'unknown')."""
    b = (breakpoints or '').strip().lower()
    return bool(b) and b != 'unknown'


def compute_in_scope(styling_stack: str, mechanism, confidence: str, breakpoints: str = '') -> bool:
    """The DECLINE boundary + the ONLY safety net (no hard gate yet), so it FAILS SAFE. Auto-generate
    ONLY when the mechanism was AFFIRMATIVELY parsed as css-toggle (mechanism is None when undetected
    → decline), confidence is AFFIRMATIVELY non-LOW (a missing/garbage confidence is floored to LOW
    upstream → decline), and the stack is reliable. Stacks that write explicit media queries also
    REQUIRE parsed breakpoints. component-swap / rn-platform / bespoke / undetected → decline."""
    if not (
        mechanism == 'css-toggle'
        and confidence in ('HIGH', 'MEDIUM')
        and styling_stack in RELIABLE_STACKS
    ):
        return False
    if styling_stack in NEEDS_BREAKPOINTS and not has_breakpoints(breakpoints):
        return False
    return True


def build_profile(detected: dict) -> dict | None:
    """Apply the static map to a parsed detection dict → the stored `responsive_profile`. Returns
    None (drop the rule) when the detection is UNEVIDENCED — a rule with no config/file citation
    proves nothing and must not silently shape a build. `detected` keys: styling_stack,
    responsive_mechanism, breakpoints, confidence, evidence."""
    if not isinstance(detected, dict):
        return None
    evidence = (detected.get('evidence') or '').strip()
    if not evidence or not (detected.get('styling_stack') or '').strip():
        return None  # drop unevidenced / stackless
    stack = normalize_stack(detected.get('styling_stack'))
    # AFFIRMATIVE parse — mechanism is None and confidence LOW when undetected, so in_scope fails
    # SAFE. The in_scope decision is made on the PARSED values, BEFORE any display backfill.
    parsed_mechanism = normalize_mechanism(detected.get('responsive_mechanism'))
    confidence = resolve_confidence(stack, detected.get('confidence'))
    breakpoints = (detected.get('breakpoints') or '').strip()
    in_scope = compute_in_scope(stack, parsed_mechanism, confidence, breakpoints)
    method = STACK_MAP.get(stack, STACK_MAP['bespoke-ds'])['responsive_method']
    return {
        'styling_stack': stack,
        # Display only ('unknown' when undetected) — never used to (re)compute in_scope above.
        'responsive_mechanism': parsed_mechanism or 'unknown',
        'responsive_method': method,  # code-owned, never the LLM's
        'breakpoints': breakpoints,
        'confidence': confidence,
        'evidence': evidence,
        'in_scope': in_scope,
    }


# ── scan-output parser (perception → dict) ───────────────────────────────────
# The auditor emits a `responsive` rule (a `### responsive` heading under `## Components / UI`)
# whose body carries machine-readable `Label: value` lines. N1 (bughunter): extraction is scoped
# to THAT rule's block, NOT a whole-document first-match — a stray `Stack:`/`Mechanism:` line in
# another section (e.g. "Project type & stack") must not hijack detection. Labels use the STRICT
# `Styling-stack:`/`Responsive-mechanism:` prefix (the affirmative-None fail-safe makes a missed
# bare label SAFE — decline — so we don't trade a benign miss for a contamination surface).

# The `### responsive` (or `## responsive`) rule block: from its heading up to the next heading/EOF.
_RESPONSIVE_BLOCK_RE = re.compile(
    r'^[ \t]*#{2,3}[ \t]+responsive\b.*?(?=^[ \t]*#{2,3}[ \t]|\Z)',
    re.IGNORECASE | re.MULTILINE | re.DOTALL,
)

_LABELS = {
    'styling_stack': re.compile(
        r'^\s*Styling[- ]stack\s*:\s*(.+?)\s*$', re.IGNORECASE | re.MULTILINE
    ),
    'responsive_mechanism': re.compile(
        r'^\s*Responsive[- ]mechanism\s*:\s*(.+?)\s*$', re.IGNORECASE | re.MULTILINE
    ),
    'breakpoints': re.compile(r'^\s*Breakpoints\s*:\s*(.+?)\s*$', re.IGNORECASE | re.MULTILINE),
    'confidence': re.compile(r'^\s*Confidence\s*:\s*(.+?)\s*$', re.IGNORECASE | re.MULTILINE),
    'evidence': re.compile(r'^\s*Evidence\s*:\s*(.+?)\s*$', re.IGNORECASE | re.MULTILINE),
}


def parse_scan_output(system_md: str) -> dict | None:
    """Extract the responsive detection labels from ONLY the `responsive` rule block of the scan
    markdown (N1: block-scoped so no other section can contaminate detection). Returns the raw
    detection dict, or None when there's no responsive block or no styling-stack label in it."""
    if not system_md:
        return None
    block_m = _RESPONSIVE_BLOCK_RE.search(system_md)
    if not block_m:
        return None
    block = block_m.group(0)
    out = {}
    for key, rx in _LABELS.items():
        m = rx.search(block)
        if m:
            out[key] = m.group(1).strip()
    if 'styling_stack' not in out:
        return None
    return out


def profile_from_scan(system_md: str) -> dict | None:
    """Convenience: parse the scan markdown → apply the policy map → the stored profile (or None)."""
    detected = parse_scan_output(system_md)
    return build_profile(detected) if detected else None


# ── render (profile → the rulebook conformance/decline text the coding worker reads) ──


def render_responsive_rule(profile: dict | None) -> str:
    """The soft-enforcement text appended to the injected rulebook. in_scope → a conformance rule
    naming the code-owned method + config breakpoints. out-of-scope → an honest DECLINE (do NOT
    auto-generate; needs manual/explicit direction). Empty string when there's no profile."""
    if not isinstance(profile, dict) or not profile.get('styling_stack'):
        return ''
    bp = (profile.get('breakpoints') or '').strip()
    bp_clause = (
        f'using breakpoints **{bp}**'
        if has_breakpoints(bp)
        else 'using the breakpoints defined in the repo config'
    )
    precedence = (
        ' If the ticket explicitly requests a different responsive method, follow the '
        'ticket — it overrides this profile.'
    )
    # Defensive .get() — a real profile (from build_profile) is always complete, but the rulebook
    # render is on the hot path and must never crash on a hand-crafted/partial profile dict.
    stack = profile.get('styling_stack', '')
    mech = profile.get('responsive_mechanism', 'unknown')
    conf = profile.get('confidence', '')
    evidence = profile.get('evidence', '')
    if profile.get('in_scope'):
        return (
            '## Responsive idiom\n\n'
            '### responsive-conformance\n\n'
            f"Write responsive code in this repo's existing idiom: **{profile.get('responsive_method', '')}** "
            f'(stack: {stack}, mechanism: {mech}), '
            f'{bp_clause}. Match the existing responsive code — do NOT introduce a different '
            f'mechanism (e.g. raw @media in a Tailwind repo, or Tailwind classes in a CSS-modules repo).'
            f'{precedence} (confidence: {conf}; evidence: {evidence})'
        )
    return (
        '## Responsive idiom\n\n'
        '### responsive-decline\n\n'
        f"This repo's responsive idiom (stack: {stack}, mechanism: "
        f'{mech}, confidence: {conf}) is one this tool '
        f'does NOT auto-generate yet. Do NOT invent responsive code or guess a breakpoint method — '
        f'if the ticket needs responsive work, surface that it requires manual implementation or an '
        f'explicit method choice from the user.{precedence} (evidence: {evidence})'
    )


# ── HARD idiom-conformance gate (council synthesis: negative + syntactic, confidence-gated) ──
# After the runner generates code, grep the DIFF's ADDED lines for the presence of the WRONG idiom's
# signature per the stored profile → on a mismatch, BLOCK the run / route to human. This turns "we
# advised the LLM" into "we checked." It is NOT a semantic "is this right?" judge. Fires ONLY on
# in_scope + HIGH confidence + no explicit ticket method — the confidence gate is the release valve
# that keeps it off the messy repos where detection is weak.

# A breakpoint-prefixed utility TOKEN (md:flex, lg:w-1/2, sm:[...]). Boundary-anchored: the prefix
# must NOT be preceded by a word char or '.' — so a filepath/anchor like `docs/x.md:overview` or an
# import `"a.md:section"` does NOT match (bughunter F1).
_TAILWIND_BP_RE = re.compile(r'(?<![\w.])(?:sm|md|lg|xl|2xl):[a-z\[]')
# A genuine CLASS context on the same line — a Tailwind class token ONLY counts inside one of these,
# never in a comment / import / object-key / prose `md:` (bughunter F1: those wrongly blocked legit
# PRs). Covers HTML/JSX/Vue/Svelte `class=`/`className=`/`class:`, `el.classList`, the common
# class-string helpers (cn/clsx/classnames/cva/twMerge/twJoin), and a `tw` template literal.
_CLASS_CONTEXT_RE = re.compile(
    r'class(?:name)?\s*[=:]'
    r'|\bclasslist\b'
    r'|\b(?:cn|clsx|classnames|cva|twmerge|twjoin)\s*\('
    r'|\btw`',
    re.IGNORECASE,
)
# Raw responsive @media block — WIDTH/HEIGHT only (the responsive kind), classic `min/max-width` AND
# modern range syntax `(width >= 600px)` (F3). Non-width media features (@media print /
# prefers-color-scheme / hover / prefers-reduced-motion) are NOT flagged, so a legit non-responsive
# media query never fires.
_MEDIA_QUERY_SIG = re.compile(
    r'@media[^{;]*\(\s*'
    r'(?:(?:max|min)-(?:width|height)\b'  # classic: (min-width: 768px) / (max-height …)
    r'|(?:width|height)\s*[<>]=?)',  # range:   (width >= 600px) / (height < 400px)
    re.IGNORECASE,
)


def _has_tailwind_class(line: str) -> bool:
    """A Tailwind breakpoint utility class in a GENUINE class context (F1) — requires BOTH a
    class-context marker AND a boundary-anchored breakpoint token on the line. Never fires on a
    `.md:` comment/import, a `{md:auto}` object key, a `? sm : md` ternary, or bare prose `md:`."""
    return bool(_CLASS_CONTEXT_RE.search(line)) and bool(_TAILWIND_BP_RE.search(line))


def _has_raw_media(line: str) -> bool:
    return bool(_MEDIA_QUERY_SIG.search(line))


# responsive_method → the WRONG-idiom checks (name, predicate) whose ADDED presence contradicts it.
_WRONG_SIGNATURES = {
    'tailwind-breakpoint-classes': [('raw @media query', _has_raw_media)],
    'css-media-queries': [('Tailwind breakpoint class', _has_tailwind_class)],
    'theme-media-helper': [
        ('raw @media query (not via the theme media helper)', _has_raw_media),
        ('Tailwind breakpoint class', _has_tailwind_class),
    ],
    'responsive-props': [
        ('raw @media query', _has_raw_media),
        ('Tailwind breakpoint class', _has_tailwind_class),
    ],
}

_METHOD_LABEL = {
    'tailwind-breakpoint-classes': 'Tailwind breakpoint utility classes (md:, lg:, …)',
    'css-media-queries': 'CSS @media queries',
    'theme-media-helper': "the theme's media helper (not raw @media)",
    'responsive-props': "the component library's responsive props",
}


def _added_lines(diff_text: str):
    """Yield the CONTENT of unified-diff ADDED lines (`+`, excluding the `+++` file header). Only
    added lines are checked — a wrong signature in a REMOVED (`-`) line must never fire."""
    for line in (diff_text or '').splitlines():
        if line.startswith('+') and not line.startswith('+++'):
            yield line[1:]


def check_idiom_conformance(diff_text, profile, ticket_requested_method=None) -> list:
    """Return conformance VIOLATIONS (list of dicts; empty = pass / no-op). SELF-GATING per the
    council: fires ONLY when the profile is `in_scope` AND `confidence == 'HIGH'` AND the ticket did
    NOT request an explicit method (precedence) AND the diff ADDS code carrying the WRONG idiom's
    signature. Conservative: only added lines, only clear signatures. Each violation:
    {method, expected, found, snippet}."""
    if not isinstance(profile, dict):
        return []
    if not profile.get('in_scope') or profile.get('confidence') != 'HIGH':
        return []
    if ticket_requested_method:
        return []  # an explicit ticket/user method overrides the profile (release valve)
    method = profile.get('responsive_method')
    wrong = _WRONG_SIGNATURES.get(method)
    if not wrong:
        return []
    violations = []
    for content in _added_lines(diff_text):
        for name, predicate in wrong:
            if predicate(content):
                violations.append(
                    {
                        'method': method,
                        'expected': _METHOD_LABEL.get(method, method),
                        'found': name,
                        'snippet': content.strip()[:160],
                    }
                )
                break  # one violation per line is enough
    return violations


def format_conformance_violation(v: dict) -> str:
    """A human/agent-readable fail string for the runner's fix→block ladder."""
    return (
        f"Wrong responsive idiom: added {v['found']}, but this repo's idiom is "
        f'{v["expected"]}. Rewrite the responsive code to use {v["expected"]}. '
        f'Offending line: {v["snippet"]}'
    )


# Explicit-request precedence (release valve): a ticket that names a responsive method overrides the
# profile → the gate no-ops. Conservative — a false positive only WEAKENS the gate (no-op), never a
# false block; so we match liberally on clear method language.
_TICKET_METHOD_PATTERNS = [
    r'\bmedia\s*quer',  # "use media queries"
    r'@media\b',
    r'\btailwind\b',  # a ticket that says to use Tailwind
    r'\bbreakpoint\s*class',
    r'\bresponsive\s*prop',
    r'\bcontainer\s*quer',
    r'\bstyled[- ]components\b',
]


def ticket_requests_responsive_method(text) -> str | None:
    """Best-effort detect an EXPLICIT responsive-method request in the ticket text → the gate defers
    to it (precedence). Returns the matched phrase, or None. Conservative-toward-no-op: a false
    positive only turns the gate OFF for that ticket (safe), never causes a false block."""
    s = (text or '').lower()
    for pattern in _TICKET_METHOD_PATTERNS:
        m = re.search(pattern, s)
        if m:
            return m.group(0)
    return None
