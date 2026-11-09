"""The per-host variation points of the resolver core.

Same move as `preview_core/seams.py`: `typing.Protocol`, satisfied STRUCTURALLY (duck
typing, no registration), so this package imports no Django, no FastAPI, no HTTP client and
makes no filesystem assumption of its own.

There are four, and the split is deliberate:

  RepoTools  — the agent SEARCHES the repo; it is never handed a pre-selected file list.
               BUILDING_SMART_FEATURES R4: our own decision layer was given eight files and
               a validator that dropped anything outside them, and it answered "I'm not
               sure" about two files it had named in its own reasoning. A handout is a bet
               placed before the question was known. So the seam is grep/read/list — verbs,
               not a payload.
  ModelRunner — ONE stateless turn. The loop, the tool dispatch, the budget and the
               backtracking all live in `resolve.py`, on THIS side of the seam, because
               that is the part that has to be deterministic to test. The host supplies
               transport only (Agent SDK subprocess on desktop, metered anthropic on web).
  VerdictSink — where the typed verdict goes. A DB row on the hosts, a list in tests.
  ShotStore  — the crop PIXELS behind an asset id the packet named. Separate from the
               packet because a packet is submitted BEFORE its crops upload (the ingest cap
               is 1 MiB), so the packet's own delivery flag is a claim made too early and
               never corrected; the store answers the same question from the place that
               knows. Optional: a host that has no pictures passes nothing and the loop
               runs exactly as it did.

What is NOT a seam, on purpose: confidence. Memo §3.1 — a resolver that grades its own
confidence inside the same agent turn that produced the answer has the defect
`preview_core/verify_gate.py` names, "else a wrong prediction validates itself". Banding is
computed in `evidence.py` from repo facts the library gathered itself, and the model's
self-report may only ever downgrade it.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class GrepHit:
    path: str
    line: int
    text: str


class RepoTools(Protocol):
    """Read-only access to ONE checkout of the customer's repo at the target branch.

    Every path is repo-relative and forward-slashed. Implementations must refuse to escape
    the checkout root — that is a real boundary (a model-authored path), not an internal
    contract, so it is validated rather than trusted."""

    def grep(self, pattern: str, *, glob: str | None = None, limit: int = 60) -> list[GrepHit]:
        """Regex search. Returns at most `limit` hits, in a STABLE order (path, line)."""
        ...

    def read_file(self, path: str, *, start: int = 1, end: int | None = None) -> str:
        """1-indexed inclusive line slice. Raises FileNotFoundError when absent."""
        ...

    def list_dir(self, path: str = '') -> list[str]:
        """Sorted entry names; directories carry a trailing '/'."""
        ...

    def exists(self, path: str) -> bool: ...


@dataclass(frozen=True)
class ToolCall:
    name: str
    args: dict
    call_id: str = ''


@dataclass(frozen=True)
class ModelReply:
    """One turn from the model: prose plus zero or more tool calls."""

    text: str = ''
    calls: tuple[ToolCall, ...] = ()


@dataclass
class Turn:
    """One transcript entry. `role` is 'user' | 'assistant' | 'tool'."""

    role: str
    text: str = ''
    calls: tuple[ToolCall, ...] = ()
    tool_name: str = ''
    tool_result: str = ''
    #: Pictures that ride WITH `text`, for a host whose transport can carry them. A runner
    #: that cannot must say so in the turn it renders rather than dropping them silently —
    #: an agent told nothing about a missing screenshot reasons as if none was taken.
    images: tuple['Shot', ...] = ()


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    schema: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Shot:
    """One screenshot the agent may LOOK at. Raw bytes — the host encodes for its wire.

    `media_type` is the SNIFFED type from the host's store, never the one the client
    declared: these pixels came off a customer's page through a browser we do not control,
    and a PNG announced as WebP is a 400 from whichever API is asked to look at it.
    """

    asset_id: str
    media_type: str
    data: bytes

    def __repr__(self) -> str:
        # Never let a repr dump a megabyte of image into a log line or a test failure.
        return f'Shot({self.asset_id!r}, {self.media_type!r}, {len(self.data)} bytes)'


class ShotStore(Protocol):
    """The pixels behind an asset id the packet declared, or None.

    THE STORE IS THE TRUTH ABOUT DELIVERY, not the packet. A crop rides the packet as a
    ~200-byte reference and its bytes are uploaded afterwards, so the packet's own
    `delivery` field records what was true at SUBMIT time and is never corrected. Asking
    the store "do you have these bytes" is the same question, answered from the place that
    would know. `None` means no image — for any reason, and the caller need not care which.
    """

    def fetch(self, asset_id: str) -> 'Shot | None': ...


class ModelRunner(Protocol):
    """Run ONE turn and return what the model said and which tools it wants called.

    Stateless by contract: the whole transcript is passed every time, so a host may be a
    single-shot CLI subprocess, a blocking SDK call, or a cached API session. Raises on
    transport failure; retries belong inside the implementation."""

    def run_turn(
        self, *, system: str, transcript: Sequence[Turn], tools: Sequence[ToolSpec]
    ) -> ModelReply: ...


class VerdictSink(Protocol):
    """Record one typed verdict. Hosts write a row; tests append to a list."""

    def record(self, verdict) -> None: ...
