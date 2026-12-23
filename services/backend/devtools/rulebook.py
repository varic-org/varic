"""Deterministic Markdown render of a ProjectRulebook's rules.

Source of truth is the DB; CODEBASE_RULEBOOK.md is a rendered export (same precedent
the DB row is the source, the .md a rendered export). Render is idempotent: identical system_md and
user_md produce identical bytes, hence an identical sha256 content address.
"""

import hashlib

from django.utils import timezone

from .responsive_profile import render_responsive_rule

_EMPTY = '# Codebase Rulebook\n\n_No rules defined yet._\n'


def render_rulebook(project_rulebook) -> tuple[str, str]:
    """Render the rulebook's markdown from system_md and user_md fields.

    Returns (markdown_text, sha256_hexdigest). Concatenates system_md and user_md
    with a Markdown separator. Empty both → placeholder. When a responsive_profile is
    present, appends the code-owned conformance/decline rule the coding worker reads.
    """
    if not project_rulebook.system_md and not project_rulebook.user_md:
        text = _EMPTY
    elif project_rulebook.system_md and project_rulebook.user_md:
        text = project_rulebook.system_md + '\n\n---\n\n' + project_rulebook.user_md
    elif project_rulebook.system_md:
        text = project_rulebook.system_md
    else:
        text = project_rulebook.user_md
    responsive = render_responsive_rule(getattr(project_rulebook, 'responsive_profile', None))
    if responsive:
        # Append even to the empty placeholder — a responsive decline/conformance rule is a real
        # instruction the worker must read regardless of whether other sections were scanned.
        text = (
            (text.rstrip('\n') if text != _EMPTY else '# Codebase Rulebook')
            + '\n\n'
            + responsive
            + '\n'
        )
    return text, hashlib.sha256(text.encode('utf-8')).hexdigest()


def render_and_cache(project_rulebook) -> tuple[str, str]:
    """Render and persist the export onto the ProjectRulebook (export_cache/hash/rendered_at).

    Call after EVERY rule mutation (an owner's edit, a scan's result) so the export
    a reader is served (`api/rulebook.py`) is never stale."""
    text, digest = render_rulebook(project_rulebook)
    project_rulebook.export_cache = text
    project_rulebook.export_hash = digest
    project_rulebook.export_rendered_at = timezone.now()
    project_rulebook.save(update_fields=['export_cache', 'export_hash', 'export_rendered_at'])
    return text, digest
