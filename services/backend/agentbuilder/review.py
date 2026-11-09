"""Review layer (M3).

Turns a diff + instructions into a structured review (a one-line diagnosis + a
list of findings). Two pieces:

  - the Reviewer seam (a callable protocol) so the model call is injectable — the
    engine and tests pass a fake; production passes ClaudeReviewer.
  - fresh, agent-tailored prompts with selectable profiles (normal / security /
    performance). "security review" vs "normal review" is just a different
    profile — same agent, different instructions (the genericity bet).

These are deliberately model-agnostic dataclasses + a Protocol; nothing here
imports anthropic at module load, so the layer is import-safe and testable
without a key.

WHERE THE CODE IS. This module keeps the family's import surface — it re-exports every
name it used to bind, the definitions AND the imports, so no call site changed — and the
implementation lives in flat `review_*` siblings:

  - `review_diff`   — ONE unified-diff walk: which `(path, line)` pairs may be anchored,
                      and how the diff is numbered for the model. The family's LEAF.
  - `review_parse`  — the output contract (`Finding`, `ReviewResult`, the `Reviewer`
                      seam) and the tolerant parser that fills it. Also a LEAF.
  - `review_github` — verdict vocabulary, severity icons, inline-vs-summary routing and
                      the suggestion fences: findings + a diff -> ONE review payload.
  - `review_prompt` — the profiles, the system prompt stating the JSON contract, and the
                      user turn carrying the numbered diff.
  - `review_claude` — the metered `anthropic.Anthropic` transport. BACKEND ONLY: see its
                      own docstring, and `test_review_lockstep.py` for the pin that holds
                      the local mirror to exactly this one omission.

No sibling is reached through a late-bound `*_ns` view, and that is deliberate rather than
an omission: NOTHING in either tree patches a name on this module or on any sibling, and no
name here is ever rebound (there is not one `global` in the family) — every reader imports
the name and calls it. A view would be ceremony pinning nothing. The day a suite starts
patching one of these names, add one.
"""

from __future__ import annotations

import json  # noqa: F401  (re-exported: the original module bound it)
import re  # noqa: F401  (re-exported: the original module bound it)
from dataclasses import dataclass, field  # noqa: F401  (re-exported: as above)
from typing import Protocol  # noqa: F401  (re-exported: as above)

from .review_claude import ClaudeReviewer  # noqa: F401  (BACKEND ONLY)
from .review_diff import (  # noqa: F401  (re-exported: reached as review.*)
    _walk_diff,
    render_numbered_diff,
    reviewable_lines,
)
from .review_github import (  # noqa: F401  (re-exported: reached as review.*)
    _OUTSIDE_HEADING,
    _SEV_ICON,
    VALID_VERDICTS,
    VERDICT_EVENT,
    _comment_body,
    _field,
    _suggestion_block,
    build_review,
    normalize_verdict,
    suggest_verdict,
)
from .review_parse import (  # noqa: F401  (re-exported: reached as review.*)
    Finding,
    Reviewer,
    ReviewResult,
    _as_line,
    _as_text,
    _json_span,
    _snippet,
    parse_review,
)
from .review_prompt import (  # noqa: F401  (re-exported: reached as review.*)
    _DIFF_LIMIT,
    _SYSTEM,
    DEFAULT_PROFILE,
    PROFILES,
    build_prompt,
    instructions_for,
)
