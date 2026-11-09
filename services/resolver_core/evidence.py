"""Evidence classes — plan OQ-1, the load-bearing design decision of the resolver.

The rejected design is "ask the model how confident it is". Self-reported confidence is
routinely miscalibrated, and memo §3.1 names the deeper defect: a resolver that grades its
own answer inside the turn that produced it is a wrong prediction validating itself.

So confidence is banded by EVIDENCE CLASS, which is objective, computed HERE from the
packet plus facts this library greps out of the repo itself, and the model's self-report
may only ever DOWNGRADE:

  Class A (exact)  — a DevTools capture with a readable rule, a test-id hit, or a
                     sourcemap/_debugSource hit           => apply silently
  Class B (strong) — a unique text match, or a single unambiguous element
                                                           => apply AND emit "check me"
  Class C (weak)   — region/draw ink, or text matching in more than one place
                                                           => ask, never guess

`classify()` is PURE and deterministic given (entry, targets, signals), so the whole band
system is testable with no model in the room at all. `gather_signals()` is the only part
that touches the repo, and it too is deterministic: fixed probes, fixed limits, stable
order.
"""

import re
from dataclasses import dataclass, field

from .packet import DEVTOOLS

CLASS_A = 'A'
CLASS_B = 'B'
CLASS_C = 'C'

# Strength order. Higher rank = weaker evidence, so "downgrade" is `max`.
_RANK = {CLASS_A: 0, CLASS_B: 1, CLASS_C: 2}

BAND_ACTION = {
    CLASS_A: 'apply_silently',
    CLASS_B: 'apply_with_note',
    CLASS_C: 'ask',
}

# Enough characters that a text probe is a signal rather than a coincidence. "Team" in a
# repo is noise; "Team plan" is a lead.
MIN_TEXT_PROBE = 4
# Where source lives. Keeps a test-id probe from counting its own build output as a hit.
#
# `.mdx` is here and PLAIN `.md` is deliberately NOT. MDX renders JSX, so a string in one is a
# real rival location for a marked element. A `.md` file renders no UI at all — it is prose —
# and counting it cost a real demo: "AI-powered voice interview practice" appears once in the
# app and once in that repo's PRODUCT_VISION.md, so a genuinely unique string was banded
# "matches in 2 places — weak" and skipped rather than applied. Any repo with a README that
# quotes its own copy would hit this, which is most of them.
SOURCE_GLOB = r'\.(tsx?|jsx?|vue|svelte|html|py|rb|erb|php|astro|mdx)$'


@dataclass
class RepoSignals:
    """Facts the LIBRARY established about the repo. Not the model's opinion."""

    testid: str = ''
    testid_hits: int = 0
    framework_file: str = ''
    framework_file_exists: bool = False
    text_probe: str = ''
    text_hits: int = 0
    has_readable_rule: bool = False
    unambiguous_element: bool = False
    target_count: int = 0
    is_ink: bool = False
    #: Why the repo view the counts above were taken over is INCOMPLETE, '' when it is whole.
    #: A hit count is a claim about the whole repo; over a partial view it is a floor, and a
    #: floor may not be read as "exactly once".
    blind_spot: str = ''

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class Assessment:
    evidence_class: str = CLASS_C
    reasons: list = field(default_factory=list)
    model_report: str | None = None
    downgraded: bool = False

    @property
    def action(self) -> str:
        return BAND_ACTION[self.evidence_class]

    @property
    def must_ask(self) -> bool:
        return self.evidence_class == CLASS_C


def weaker(left: str, right: str) -> str:
    return left if _RANK.get(left, 2) >= _RANK.get(right, 2) else right


def _probe_text(target) -> str:
    """The literal string worth grepping for, or '' when there isn't one.

    Own text beats full text: full text drags in every descendant's copy, which finds the
    page, not the element."""
    text = (target.text_own or '').strip()
    if len(text) < MIN_TEXT_PROBE or target.text_truncated:
        return ''
    return ' '.join(text.split())


def _unambiguous(target) -> bool:
    """One element the packet can name without counting siblings."""
    if target.element_id or target.testid or target.css_stable:
        return True
    return bool(target.aria_role and target.aria_name)


def gather_signals(entry, targets, repo) -> RepoSignals:
    """Probe the repo for the three exact-evidence hooks. Deterministic and cheap: at most
    three greps per entry, fixed limits, no model involved."""
    signals = RepoSignals(target_count=len(targets), is_ink=entry.is_ink)
    if entry.mode == DEVTOOLS:
        # The evidence that a rule WAS read is the diff itself: a DevTools capture only
        # produces authored declarations when it could read the rule they came from. Asking
        # the TARGET instead looked in the wrong place — `matched_rules` describes what the
        # element matched at pick time, and on a page whose only cross-origin sheet is a
        # webfont it is exactly one unreadable entry. So a capture that had read every rule
        # on the page scored "no exact evidence" and was skipped, on the one signal that is
        # supposed to be class A.
        declarations = entry.intent.get('declarations')
        read_the_rule = bool(entry.intent.get('selector')) and bool(declarations)
        signals.has_readable_rule = read_the_rule or any(t.has_readable_rule for t in targets)
    signals.unambiguous_element = len(targets) == 1 and _unambiguous(targets[0])

    for target in targets:
        if not signals.testid and target.testid:
            signals.testid = target.testid
            signals.testid_hits = _count(repo, re.escape(target.testid))
        hint = target.framework
        if not signals.framework_file and hint and hint.file:
            signals.framework_file = hint.file
            signals.framework_file_exists = _exists(repo, hint.file)
        if not signals.text_probe:
            probe = _probe_text(target)
            if probe:
                signals.text_probe = probe
                signals.text_hits = _count(repo, re.escape(probe))
    if signals.testid or signals.text_probe:
        signals.blind_spot = _blind_spot(repo)
    return signals


def _blind_spot(repo) -> str:
    """Why `_count`'s view of the repo was incomplete, or '' when it saw everything.

    Duck-typed rather than added to the `RepoTools` Protocol: most hosts have no notion of a
    file they cannot read, and a host that does not answer is behaving exactly as it does
    today. A host that RAISES is a different case — silence about completeness is not
    evidence of it, so an exception buys the same degrade a real hole does."""
    probe = getattr(repo, 'unreadable_files', None)
    if probe is None:
        return ''
    try:
        missed = probe(glob=SOURCE_GLOB)
    except Exception:
        return 'the repo probe could not say whether it read every source file'
    if not missed:
        return ''
    shown = ', '.join(missed[:3])
    more = f' (+{len(missed) - 3} more)' if len(missed) > 3 else ''
    return f'{len(missed)} source file(s) the repo probe could not read: {shown}{more}'


def _count(repo, pattern: str) -> int:
    try:
        return len(repo.grep(pattern, glob=SOURCE_GLOB, limit=40))
    except Exception:
        # A repo tool that fails is missing evidence, never an exception out of the
        # classifier: no signal must degrade to a weaker band, not to a crash.
        return 0


def _exists(repo, path: str) -> bool:
    try:
        return bool(repo.exists(path))
    except Exception:
        return False


def classify(entry, targets, signals: RepoSignals) -> Assessment:
    """PURE. (entry, targets, signals) -> band. No repo access, no model, no clock."""
    reasons: list = []
    grants: list = []

    if signals.has_readable_rule:
        grants.append(CLASS_A)
        reasons.append('devtools capture with a readable authored rule')
    # A count taken over a view with a hole in it is a FLOOR, never an occurrence count, so
    # neither uniqueness grant is available: "occurs exactly once in the repo" is a sentence
    # about the whole repo and the probe did not read the whole repo. The grants that never
    # used that view — a rule read off the capture, a sourcemap path that either exists or
    # does not — are untouched, so the degrade lands only on what actually rested on the hole.
    whole_view = not signals.blind_spot
    if signals.testid and signals.testid_hits == 1 and whole_view:
        grants.append(CLASS_A)
        reasons.append(f'test-id {signals.testid!r} occurs exactly once in the repo')
    if signals.framework_file_exists:
        grants.append(CLASS_A)
        reasons.append(f'sourcemap hint {signals.framework_file} exists in the repo')
    if signals.text_probe and signals.text_hits == 1 and whole_view:
        grants.append(CLASS_B)
        reasons.append(f'text {signals.text_probe!r} occurs exactly once in the repo')
    if signals.unambiguous_element:
        grants.append(CLASS_B)
        reasons.append('a single element the packet can name without counting siblings')

    if signals.testid and signals.testid_hits > 1:
        reasons.append(f'test-id {signals.testid!r} occurs {signals.testid_hits}x — not exact')
    if signals.text_probe and signals.text_hits > 1:
        reasons.append(f'text matches in {signals.text_hits} places — weak')
    if signals.blind_spot:
        reasons.append(f'incomplete repo view, so no count is exact: {signals.blind_spot}')

    band = min(grants, key=lambda c: _RANK[c]) if grants else CLASS_C
    if not grants:
        reasons.append('no exact or strong evidence found')

    # An element the DOM can name uniquely is not the same as code that can be located
    # uniquely: a shared component with one test id appears forty times in the repo, and
    # that is the "editing Button.tsx changed forty screens" failure. So a probe that came
    # back ambiguous caps the band, unless something EXACT was found as well.
    ambiguous = (signals.testid_hits > 1) or (signals.text_hits > 1)
    if ambiguous and CLASS_A not in grants:
        band = weaker(band, CLASS_C)
        reasons.append('a repo probe matched in several places — ask rather than pick one')

    if signals.is_ink:
        band = weaker(band, CLASS_C)
        reasons.append('region/draw ink: geometry, not an element — ask, never guess')
    if not targets:
        band = weaker(band, CLASS_C)
        reasons.append('entry names no resolvable target')

    return Assessment(evidence_class=band, reasons=reasons)


def apply_model_report(assessment: Assessment, reported: str | None) -> Assessment:
    """The model may push a change DOWN a class; it may never push one up (OQ-1).

    An unrecognised self-report is ignored rather than trusted — the band it could not name
    is not evidence about anything."""
    raw = (reported or '').strip()
    # The RAW self-report is logged, not a cleaned-up version of it: "very confident" is
    # itself the interesting datum when the band it produced turns out to be wrong.
    assessment.model_report = raw or None
    # EXACTLY one letter, never a prefix of prose. Reading `raw[:1]` turned "confident",
    # "certain" and "class B" into class C, so an exact answer became `must_ask` and the PR
    # recorded "model self-report downgraded the band to C" about evidence that was fine.
    # A model that cannot emit one letter has told us nothing, and "B (call site)" is
    # deliberately NOT parsed either: half-reading prose is the defect, not the length of it.
    letter = raw.upper()
    if letter not in _RANK:
        return assessment
    band = weaker(assessment.evidence_class, letter)
    if band != assessment.evidence_class:
        assessment.evidence_class = band
        assessment.downgraded = True
        assessment.reasons.append(f'model self-report downgraded the band to {band}')
    return assessment


def downgrade(assessment: Assessment, band: str, reason: str) -> Assessment:
    """Library-side downgrade (never an upgrade), e.g. an answer that cannot say whether it
    found a definition or a call site."""
    new = weaker(assessment.evidence_class, band)
    if new != assessment.evidence_class:
        assessment.evidence_class = new
        assessment.reasons.append(reason)
    return assessment
