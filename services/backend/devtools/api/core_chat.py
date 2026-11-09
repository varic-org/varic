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
from llm_core import budget

from .. import api
from ..models import DevToolsMessage

_TOKEN_THRESHOLD = 12_000


_KEEP_EXCHANGES = 3


def _count_tokens(messages: list[dict]) -> int:
    return budget.estimate(*(m['content'] for m in messages))


def _threshold(window) -> int:
    """When to compact: the fixed threshold, or half the model's window if that is
    smaller — a 4,096-token server compacts at 2,048, not at 12,000 (D12). No window
    means the threshold is unchanged."""
    chars = budget.history_chars(window)
    return (
        _TOKEN_THRESHOLD
        if chars is None
        else min(_TOKEN_THRESHOLD, chars // budget.CHARS_PER_TOKEN)
    )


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


def _build_messages_list(conversation, window=None) -> list[dict]:
    """Build the messages list to send to Claude.

    Reuses the stored compact_summary up to the breakpoint, then appends live
    messages after it. Triggers a fresh Haiku compaction when the live tail
    exceeds the threshold (`_threshold(window)`), updating the breakpoint in DB so the
    next call reuses the new summary without recomputing.
    """
    # A refused turn's failure row is for the reader, never for the model or a summary.
    qs = DevToolsMessage.objects.filter(conversation=conversation).exclude(role='error')
    qs = qs.order_by('timestamp')
    if conversation.compact_through_id:
        through_ts = conversation.compact_through.timestamp
        qs = qs.filter(timestamp__gt=through_ts)

    live = list(qs)
    if not live:
        return []

    # Build existing summary prefix (reused from DB)
    prefix: list[dict] = []
    if conversation.compact_summary:
        prefix = [
            {
                'role': 'user',
                'content': f'[Summary of our conversation so far]:\n{conversation.compact_summary}',
            },
            {
                'role': 'assistant',
                'content': 'Understood, I have the full context from our earlier discussion.',
            },
        ]

    _ROLE_LABELS = {
        'dev-consul': '**[Dev Consul]**\n\n',
        'success': '**[System]** ',
        'system': '**[System]** ',
    }
    live_dicts: list[dict] = []
    for m in live:
        if m.role == 'error':
            continue  # errors are UI-only; don't confuse Claude
        api_role = 'user' if m.role == 'user' else 'assistant'
        content = _ROLE_LABELS.get(m.role, '') + m.content
        if live_dicts and live_dicts[-1]['role'] == api_role:
            # merge consecutive same-role messages (e.g. assistant + dev-consul)
            live_dicts[-1]['content'] += '\n\n' + content
        else:
            live_dicts.append({'role': api_role, 'content': content})

    if _count_tokens(live_dicts) <= _threshold(window):
        return prefix + live_dicts

    # ── Compaction needed ────────────────────────────────────────────────────
    # The last message is the new user message (no reply yet).
    # Group everything before it into complete user+assistant pairs.
    history, new_user_msg = live[:-1], live[-1]

    # Treat dev-consul/success/system as assistant-side for pairing purposes.
    def _is_user(m) -> bool:
        return m.role == 'user'

    pairs: list[tuple] = []
    i = 0
    while i + 1 < len(history):
        if _is_user(history[i]) and not _is_user(history[i + 1]):
            pairs.append((history[i], history[i + 1]))
            i += 2
        else:
            i += 1

    if len(pairs) <= _KEEP_EXCHANGES:
        # Not enough complete exchanges to compact cleanly — send as-is
        return prefix + live_dicts

    to_compact = pairs[:-_KEEP_EXCHANGES]
    to_keep = pairs[-_KEEP_EXCHANGES:]

    # Build compaction prompt
    parts = []
    if conversation.compact_summary:
        parts.append(f'Existing summary:\n{conversation.compact_summary}\n\n')
    parts.append('New exchanges to incorporate:\n\n')
    for u, a in to_compact:
        parts.append(f'User: {u.content}\nAssistant: {a.content}\n\n')

    try:
        new_summary = _summarise(
            conversation.project,
            'Summarize this planning conversation into concise bullet points. '
            'Preserve: key decisions made, technical choices, deferred items and reasons, '
            'what is being built. Be specific — include names, numbers, file paths.',
            ''.join(parts) + '\nProduce the summary now.',
            model=conversation.model,
            workspace=conversation.workspace if conversation.project_id is None else None,
        )
        if not (new_summary or '').strip():
            raise ValueError('the model returned an empty summary')
    except Exception as exc:
        api.logger.error(
            'Compaction failed for conversation %s (%s) — sending full history',
            conversation.id,
            _why(exc),
        )
        return prefix + live_dicts

    last_compacted_msg = to_compact[-1][1]  # last assistant msg in compacted range
    conversation.compact_summary = new_summary
    conversation.compact_through_id = last_compacted_msg.id
    conversation.compaction_log = (conversation.compaction_log or []) + [
        {'through_id': str(last_compacted_msg.id), 'summary': new_summary}
    ]
    conversation.save(
        update_fields=['compact_summary', 'compact_through_id', 'compaction_log', 'updated_at']
    )

    new_prefix = [
        {'role': 'user', 'content': f'[Summary of our conversation so far]:\n{new_summary}'},
        {
            'role': 'assistant',
            'content': 'Understood, I have the full context from our earlier discussion.',
        },
    ]
    kept = []
    for u, a in to_keep:
        kept.append({'role': u.role, 'content': u.content})
        kept.append({'role': a.role, 'content': a.content})
    kept.append({'role': new_user_msg.role, 'content': new_user_msg.content})

    return new_prefix + kept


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
