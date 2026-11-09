"""Section 1 of the system prompt: the project's own `system-architecture.md`.

Read from the checkout's `.claude/` directory, from a git ref, or replaced by the
placeholder — the three answers `assemble_system_prompt` chooses between.
"""

from pathlib import Path

from .ns import prompts

# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _get_claude_dir(project_root: Path | None = None) -> Path:
    """Return the .claude directory path."""
    root = project_root or prompts._get_project_root()
    return root / '.claude'


def _arch_placeholder() -> str:
    """The section-1 stand-in when no system-architecture.md is available (absent file or
    no connected repo). Project context is simply omitted — the chat still runs."""
    return (
        '# System Architecture\n\n'
        '[system-architecture.md not found — run from the project root '
        'or ensure .claude/system-architecture.md exists.]\n'
    )


def _read_system_architecture(project_root: Path | None = None) -> str:
    """Read system-architecture.md from the .claude directory.

    Returns the file content, or a placeholder message when the file is not
    found (so assemble_system_prompt() remains callable even in environments
    where the .claude directory is absent).
    """
    claude_dir = prompts._get_claude_dir(project_root)
    arch_path = claude_dir / 'system-architecture.md'

    if not arch_path.exists():
        # Absence is EXPECTED for fresh/customer repos — these varic-convention .claude/
        # docs are per-project and most repos don't ship them. Info-level, never a scary
        # warning: the chat degrades to the placeholder (project context just omitted).
        prompts.logger.info(
            'system-architecture.md not present at %s (expected for repos without '
            '.claude/ convention docs); using placeholder',
            arch_path,
        )
        return prompts._arch_placeholder()

    try:
        content = arch_path.read_text(encoding='utf-8')
        prompts.logger.debug('Loaded system-architecture.md (%d chars)', len(content))
        return content
    except Exception as exc:
        prompts.logger.error('Could not read system-architecture.md: %s', exc)
        return f'# System Architecture\n\n[error reading system-architecture.md: {exc}]\n'


def _ref_system_architecture(scope) -> str:
    """`.claude/system-architecture.md` as committed on the ref, or the placeholder."""
    if scope.state == scope.UNAVAILABLE:
        return prompts._arch_placeholder()
    kind, text, _ = prompts.refscope.read_text(scope, '.claude/system-architecture.md', 200_000)
    return text if kind == 'ok' and text.strip() else prompts._arch_placeholder()
