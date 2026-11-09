"""Django adapter for the product-intent knowledge base (§2.4 of
docs/private/VERTICALS_TO_KNOWLEDGE_PLAN.md).

The KB carries what only the maintainer knows: what the product is, who uses it, scale,
business constraints, deliberate non-goals. Codebase conventions belong in the rulebook;
"how to boot the app" belongs in the run recipe. KB entries assert INTENT, never mechanics.

The storage-free half — the renderer, the two caps, the blessed filter, the cap message —
lives in `knowledge_core` (services/knowledge_core/), so the local orchestrator's SQLite
store runs the SAME logic instead of a drifting copy. That is the arrangement lessons_core
already uses for the ReasoningBank, and the reason is identical: two adapters computing
"the block" two ways is exactly the drift this feature cannot afford, because the block is
injected into three prompts on two stacks.

What stays here is exactly the ORM: querysets, projections to plain dicts, counting.

The caps are the anti-vertical-rot clause (council amendment 3) and they are CODE, not
prose. Verticals died because a human-curated context surface with no ceiling rots into
stale noise nobody notices is stale. Both limits therefore fail LOUDLY — the 31st entry is
refused with guidance (see the API), and an over-budget render says so inside the prompt.
"""

from knowledge_core import (  # noqa: F401 — public re-exports; this module's API is the adapter's
    BLANK_TEXT_MESSAGE,
    CAP_MESSAGE,
    CAP_MESSAGE_RESTORE,
    INJECTED_TEXT_CAP,
    KB_MAX_ENTRIES,
    KB_MAX_INJECT_CHARS,
    LONG_TEXT_MESSAGE,
    NOT_FOUND_MESSAGE,
    TEXT_MAX_CHARS,
    cap_reached,
    injected_ids,
    injected_stamp,
    normalize_entry_text,
    render_knowledge,
)

# Aliased re-export, and it needs its OWN noqa: the block above carries one, but this is a
# separate statement, so ruff's F401 autofix deleted it on the day the linter was introduced
# and took the devtools.tests.test_knowledge_* family's import with it.
from knowledge_core import HEADER as KB_HEADING  # noqa: F401 — public re-export


def _row(entry) -> dict:
    """Project a ProjectKnowledge onto the plain-dict row contract knowledge_core reads."""
    return {'id': entry.id, 'text': entry.text, 'status': entry.status, 'position': entry.position}


def render_knowledge_block(rows) -> tuple[str, list]:
    """(block, injected_ids) from plain rows — the pair every injection surface needs.

    The ids are the ids whose text actually reached the block, never the ids that merely
    existed: they are stamped as RunJob.injected_context, and a provenance field that
    records availability rather than injection is the shadow-mode bug wearing a new hat.
    """
    return render_knowledge(rows), injected_ids(rows)


# injected_stamp + INJECTED_TEXT_CAP are RE-EXPORTED from knowledge_core above, not
# reimplemented here. This module used to carry a byte-equivalent copy; two copies of the
# provenance rule is the same drift the renderer moved out of this file to prevent, and the
# copy would have gone stale the first time the stamp's shape changed on one stack only.


def project_injected_stamp(project) -> tuple[str, dict]:
    """injected_stamp for a project — what the claim path calls."""
    return injected_stamp(knowledge_rows(project))


def knowledge_rows(project) -> list:
    """Every entry of a project as renderer rows. knowledge_core owns the blessed filter
    and the ordering, so this deliberately does NOT pre-filter — one definition of
    "what gets injected", in the module both stacks share."""
    from .models import ProjectKnowledge

    return [_row(e) for e in ProjectKnowledge.objects.filter(project=project)]


def project_knowledge_block(project) -> tuple[str, list]:
    """(block, injected_ids) for a project. The one entry point all three injection
    surfaces call, so the three are byte-identical by construction."""
    return render_knowledge_block(knowledge_rows(project))


def live_entry_count(project) -> int:
    """Entries that count against KB_MAX_ENTRIES. Retired entries are excluded — they
    inject nothing, and counting them would make the guidance ("retire an entry first")
    a lie."""
    from .models import ProjectKnowledge

    return (
        ProjectKnowledge.objects.filter(project=project)
        .exclude(status=ProjectKnowledge.Status.RETIRED)
        .count()
    )
