"""resolver_core — mark on a live page -> a line of source code.

A plain Python LIBRARY, the same shape as `preview_core`: no Django, no FastAPI, no HTTP
client, no service. Its host-specific variation points are `typing.Protocol` seams in
`seams.py` (RepoTools / ModelRunner / VerdictSink / ShotStore), which is what makes it
testable against a REAL model with no stack — `docs/BUILDING_SMART_FEATURES.md` R1.

The boundary (architecture memo §3.2): given a packet and a repo checkout, return ranked
candidate locations with confidence and evidence. It does not open a PR, does not know what
a WorkflowRun is, and does not construct its own model client.

Modules:
  seams.py           — the four Protocols. Everything host-specific goes through them.
  packet.py          — the packet envelope -> dataclasses, defensively (open payloads)
  packet_target.py   — the TargetPacket half of the same, leaf
  evidence.py        — evidence CLASSES (plan OQ-1): objective banding; the model may only
                       ever downgrade. Pure and deterministic — testable with no model.
  resolve.py         — the loop: one agent, repo tools, backtracking, a step budget
  resolve_prompt.py  — what the agent is told (facts and verbs, never a file handout)
  resolve_tools.py   — the tool menu and its dispatch
  verdict.py         — the TYPED verdict record (memo §3.4: prose is not a training set)
  repo_fs.py         — an optional stdlib RepoTools over a checkout on disk
  model_claude_cli.py— an optional ModelRunner over the `claude` CLI (real-model tier)

Tests, and what they are worth:
  test_packet.py / test_evidence.py / test_resolve.py — DETERMINISTIC tier, fake model.
      Proves PLUMBING ONLY. Never quote it as evidence that resolution works.
  test_real_model.py — REAL-MODEL tier, opt-in (RESOLVER_CORE_REAL_MODEL=1). The only tier
      that is evidence about the feature.

Run: PYTHONPATH=services python -m unittest discover -s services/resolver_core -t services
"""

from .evidence import CLASS_A, CLASS_B, CLASS_C, Assessment, classify, gather_signals
from .packet import Entry, Packet, parse_packet
from .resolve import Resolution, resolve_entry, resolve_packet
from .seams import Shot
from .verdict import Candidate, CodeLocation, ResolutionVerdict

__all__ = [
    'Assessment',
    'CLASS_A',
    'CLASS_B',
    'CLASS_C',
    'Candidate',
    'CodeLocation',
    'Entry',
    'Packet',
    'Resolution',
    'ResolutionVerdict',
    'Shot',
    'classify',
    'gather_signals',
    'parse_packet',
    'resolve_entry',
    'resolve_packet',
]
