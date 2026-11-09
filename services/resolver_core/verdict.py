"""The typed verdict record — memo §3.4: "free-form prose is not a training set".

A LEAF module: imports nothing from this package. Everything the resolver decides ends up
here as a dataclass, written once per entry resolved, so that a scoring resolver (plan
§8.6) can one day be fitted to REAL data instead of invented weights.

The two outcome slots (`human_agreed`, `pr_merged`) are deliberately tri-state: None means
"not known yet", which is the state every fresh verdict is in. A bool default would make
"nobody has looked" indistinguishable from "the human said no".
"""

from dataclasses import asdict, dataclass, field

# What `CodeLocation.kind` may say. Load-bearing, plan §8.1: editing a shared Button.tsx
# when the designer meant ONE usage on /pricing silently changes 40 screens. UNKNOWN is a
# real answer, not a placeholder — and it costs the verdict its silent-apply band.
DEFINITION = 'definition'
CALL_SITE = 'call_site'
UNKNOWN_KIND = 'unknown'
LOCATION_KINDS = (DEFINITION, CALL_SITE, UNKNOWN_KIND)


@dataclass(frozen=True)
class CodeLocation:
    path: str
    line: int
    kind: str = UNKNOWN_KIND
    symbol: str = ''

    def __post_init__(self):
        if self.kind not in LOCATION_KINDS:
            object.__setattr__(self, 'kind', UNKNOWN_KIND)


@dataclass
class Candidate:
    """One location the agent considered — including the ones it walked back from.

    The rejected candidates are the point: a resolver that logs only its answer cannot be
    told apart from one that guessed first and never looked."""

    location: CodeLocation
    score: float = 0.0
    why: str = ''
    step: int = 0
    chosen: bool = False


@dataclass
class ResolutionVerdict:
    packet_id: str
    entry_id: str
    route: str
    mode: str
    candidates: list[Candidate] = field(default_factory=list)
    chosen: CodeLocation | None = None
    evidence_class: str = 'C'
    band_action: str = 'ask'
    evidence_reasons: list[str] = field(default_factory=list)
    signals: dict = field(default_factory=dict)
    model_class_report: str | None = None
    model_downgraded: bool = False
    question_asked: bool = False
    refused: bool = False
    refusal_reason: str = ''
    steps: int = 0
    tool_calls: list[str] = field(default_factory=list)
    #: How many screenshots the agent was actually shown for this mark.
    #:
    #: RECORDED BECAUSE THE CORPUS HAS TO BE ABLE TO ANSWER "did the picture help?" — §8.5's
    #: whole argument is that scoring gets built from real data rather than invented weights,
    #: and without this column every row before and after the day the resolver started seeing
    #: pictures is indistinguishable. It is an INPUT fact, not an evidence signal: it is
    #: deliberately not in `signals`, which feeds the band, because a picture must never move
    #: one.
    saw_images: int = 0
    # Filled in later by the outer arc, never by the resolver. See the module docstring.
    human_agreed: bool | None = None
    pr_merged: bool | None = None

    def to_dict(self) -> dict:
        """JSON-ready, and stable enough to be a training row."""
        return asdict(self)
