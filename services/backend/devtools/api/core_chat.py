"""Transcript folding and the chat system prompt.

Lifted verbatim out of `api.py`, which re-exports everything defined here. Shared
names are read as `api.<name>` - one address per helper, and never a by-value
import, so a test that patches it on `devtools.api` reaches the real call site.
"""

from ninja.errors import HttpError

# The shared, storage-free plan layer (fences + the runner handoff block). Imported under an
# underscore alias at module scope because the module-level constants below are built from
# it; the function-local `import plans_core` calls further down predate this and still read
# fine as local imports.
import plans_core as _plans_core


def _summarise(project, system: str, prompt: str, model: str = '', workspace=None) -> str:
    """One tool-free summary on the conversation's own vendor at its cheap tier (the
    project default's when the conversation names none), paid the way the project pays
    that vendor (`utility_llm`). A GPT chat summarises on GPT even when a Claude key sits
    beside it: the summary follows the selection, never whichever key happens to exist. With
    no project, the workspace chat's default and keys."""
    from .. import utility_llm

    chosen = utility_llm.model_at(project, 'cheap', model, workspace)
    return utility_llm.asker(project, chosen, 'chat', workspace)(system, prompt, 1024).text


def _why(exc) -> str:
    """A failed summary's reason for the log: our own refusal in its own words (no key, both
    subscription turns taken), anything else by class -- a vendor's text can quote a request."""
    return str(exc) if isinstance(exc, HttpError) else type(exc).__name__


def _build_messages_list(conversation, window=None, **sizing) -> list[dict]:
    """The history to send a model with `window` (None = unknown), summarised as that window
    needs (`chat_compress.build`: `overhead`, `force`, `keep`, `heed`)."""
    from .. import chat_compress

    return chat_compress.build(conversation, window, **sizing)


_CHAT_SYSTEM_PROMPT_FALLBACK = (
    'You are a helpful assistant for this varic project. varic is a copilot for an '
    'organization: it answers questions about the connected codebase, plans work, runs '
    'agents and workflows, and turns tickets into pull requests.'
)


def build_system_prompt() -> str:
    from django.conf import settings

    claude_root = settings.BASE_DIR / '.claude'
    parts = []
    for filename in ('chat-instructions.md', 'system-architecture.md', 'codebase-manifest.md'):
        path = claude_root / filename
        try:
            parts.append(path.read_text(encoding='utf-8', errors='replace'))
        except FileNotFoundError:
            pass
    return '\n\n---\n\n'.join(parts) if parts else _CHAT_SYSTEM_PROMPT_FALLBACK


QUESTIONS_FOLD_HEADER = _plans_core.QUESTIONS_FOLD_HEADER


ANSWERS_FOLD_BLOCK = _plans_core.ANSWERS_FOLD_BLOCK


UNANSWERED_FOLD_NOTE = _plans_core.UNANSWERED_FOLD_NOTE


# The modes this build knows (CHAT_MODES_V1_PLAN §2), on this computer and on a cloud
# project alike. A mode is PERMISSION-shaped, never persona-shaped — it changes what the
# turn may DO and what it must OUTPUT. Both are read-only for free: chat registers no edit
# tool at all (CHAT_TOOL_DEFINITIONS is read_file + grep_code); `review` adds one more
# read tool, for its own turn only (`chat_review`).
CHAT_MODES = frozenset({'plan', 'review'})
