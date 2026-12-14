"""How much of a chat's history the model is sent, and the summary that stands in for the rest.

A chat is sized against the window of the model picked for THIS turn (`budget.chat_sizing`),
counting the whole prompt: the turn's instructions and tools plus the history. Under the
threshold the history goes word for word. Over it, everything but the newest part is folded
into one stored summary, and a later fold continues from that summary. Nothing is ever
deleted: a model with room for the whole history is sent all of it again.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_chat_compress
"""

from datetime import datetime

from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from llm_core import budget

from . import api
from .models import DevToolsConversation, DevToolsMessage

SUMMARY_LEAD = '[Summary of our conversation so far]:\n'
SUMMARY_ACK = 'Understood, I have the full context from our earlier discussion.'
SUMMARY_SYSTEM = (
    'Summarize this planning conversation into concise bullet points. '
    'Preserve: key decisions made, technical choices, deferred items and reasons, '
    'what is being built. Be specific — include names, numbers, file paths.'
)
#: Room left in each summary request for its own framing words.
_FRAMING = 64
#: Less older history than this (or this share of the window) is not worth a summary: the
#: send goes as it is, and a real refusal for length still folds it (`chat_context.retrying`).
FOLD_MIN = 1_000
FOLD_MIN_FRAC = 0.05
#: The refusals when a chat cannot be made to fit the model. Plain words only: the chat's
#: error sanitizer drops a sentence naming the units a model counts in.
TOO_LONG = (
    'This conversation no longer fits this model, even summarised. Start a new chat, or '
    'pick a model with a larger context window.'
)
NO_ROOM_FOR_INSTRUCTIONS = (
    "This model's context window is too small for this chat's instructions and tools. "
    'Pick a model with a larger context window.'
)
MESSAGE_TOO_LONG = (
    "This message is too long for this model's context window. Shorten it, or pick a "
    'model with a larger context window.'
)

ATTACHMENT_TOO_LARGE = (
    "This attachment is too large for this model's context window. Attach a smaller file, "
    'or pick a model with a larger context window.'
)
#: The turn's own reading (what its tools brought back) outgrew the window mid-answer.
READING_TOO_LARGE = (
    "What this answer had to read grew too large for this model's context window. Ask a "
    'narrower question, or pick a model with a larger context window.'
)
NOT_SUMMARISED = 'The conversation could not be summarised just now. Try again in a moment.'

_ROLE_LABELS = {
    'dev-consul': '**[Dev Consul]**\n\n',
    'success': '**[System]** ',
    'system': '**[System]** ',
}


class Overflow(HttpError):
    def __init__(self, sentence=TOO_LONG):
        super().__init__(400, sentence)


def sizing(window, overhead=0):
    """The chat's own sizing (a seam the suite narrows)."""
    return budget.chat_sizing(window, overhead)


def rows(conversation) -> list:
    # A refused turn's failure row is for the reader, never for the model or a summary.
    qs = DevToolsMessage.objects.filter(conversation=conversation).exclude(role='error')
    return list(qs.order_by('timestamp'))


def as_messages(rows) -> list[dict]:
    """Rows as the model reads them: anything not the person's is the assistant's side,
    labelled, and consecutive turns on one side are merged into one."""
    out: list[dict] = []
    for m in rows:
        role = 'user' if m.role == 'user' else 'assistant'
        content = _ROLE_LABELS.get(m.role, '') + m.content
        if out and out[-1]['role'] == role:
            out[-1]['content'] += '\n\n' + content
        else:
            out.append({'role': role, 'content': content})
    return out


def _prefix(summary) -> list[dict]:
    return [
        {'role': 'user', 'content': SUMMARY_LEAD + summary},
        {'role': 'assistant', 'content': SUMMARY_ACK},
    ]


def _count(messages) -> int:
    return budget.estimate(*(m['content'] for m in messages))


def _cut(tail, keep, squeeze=False) -> int:
    """Where the word-for-word part of `tail` starts: the newest exchanges that fit in `keep`,
    always starting on a message of the person's, and never fewer than the last exchange (plus
    the question still waiting for its answer). `keep` 0, or a prompt over the threshold
    (`squeeze`), may fold everything but that waiting question: size wins over keeping the
    last exchange, so the answer is never left without room. 0 = nothing older to fold."""
    starts = [i for i, m in enumerate(tail) if m.role == 'user' and i > 0]
    bounds = [0, *starts, len(tail)]
    waiting = bool(tail) and tail[-1].role == 'user'
    least = 1 if keep == 0 or squeeze or not waiting else 2
    kept = total = 0
    for lo, hi in reversed(list(zip(bounds, bounds[1:], strict=False))):
        size = budget.estimate(*(m.content for m in tail[lo:hi]))
        if kept >= least and total + size > keep:
            return hi
        kept, total = kept + 1, total + size
    return 0


def _compressed_window(conversation) -> int:
    log = conversation.compaction_log or []
    return int((log[-1].get('window') if log else 0) or 0)


def compressed_at(conversation):
    """When the newest summary was written, or None (none, or written before it was dated)."""
    log = conversation.compaction_log or []
    at = log[-1].get('at') if log and conversation.compact_summary else None
    return datetime.fromisoformat(at) if at else None


class Plan:
    """What a send to a model with `window` would carry, read without changing anything;
    `overhead` is the turn's instructions and tools.

    The stored state is the summary and the messages after its through point. The FULL
    history goes instead (`restored`) when it fills under `RESTORE_FRAC` of the allowance
    and this window is larger than the one the summary was written for — a summary written
    for this very window (or one asked for by hand) stays."""

    def __init__(self, conversation, window, overhead=0, restore=True):
        self.sizing = sizing(window, overhead)
        cap = self.sizing['history_cap']
        self.rows = rows(conversation)
        self.summary = conversation.compact_summary or ''
        through = conversation.compact_through if conversation.compact_through_id else None
        self.through = through
        self.tail = [m for m in self.rows if through is None or m.timestamp > through.timestamp]
        self.raw = _count(as_messages(self.rows))
        self.restorable = (
            bool(self.summary)
            and self.sizing['window_used'] > _compressed_window(conversation)
            and self.raw <= cap * budget.RESTORE_FRAC
        )
        self.restored = restore and self.restorable
        if self.restored or not self.summary:
            self.messages = as_messages(self.rows)
        else:
            self.messages = _prefix(self.summary) + as_messages(self.tail)
        self.tokens = _count(self.messages)
        self.over = self.tokens > cap
        self.cut = _cut(self.tail, self.sizing['keep_recent'], squeeze=self.over)
        least = max(FOLD_MIN, int(self.sizing['window_used'] * FOLD_MIN_FRAC))
        self.worth = budget.estimate(*(m.content for m in self.tail[: self.cut])) >= least

    @property
    def compressed(self) -> bool:
        return bool(self.summary) and not self.restored

    @property
    def can_compress(self) -> bool:
        """Something older to fold — or a restored history that its summary would shorten."""
        return self.cut > 0 or self.restored

    @property
    def folds(self) -> bool:
        """Whether a send folds older messages into the summary (asking a model): only when
        there is enough older history for a summary to make a difference, and the
        instructions and tools leave the history some room. When they fill the compression
        point alone, no summary can bring the prompt under it: the history goes as it is and
        the server's own refusal, if any, is summarised and asked again (`retrying`)."""
        return self.over and self.cut > 0 and self.worth and self.sizing['history_cap'] > 0


def refusal(plan) -> str:
    """The sentence for a chat that cannot be made to fit, saying which part is too big: the
    waiting message when it alone leaves no room, before instructions too big for the room."""
    cap, window = plan.sizing['history_cap'], plan.sizing['window_used']
    overhead = plan.sizing['threshold'] - cap
    if overhead >= window:
        return NO_ROOM_FOR_INSTRUCTIONS
    last = plan.rows[-1] if plan.rows else None
    room = cap if cap > 0 else window - overhead
    if last is not None and last.role == 'user' and budget.estimate(last.content) >= room:
        return MESSAGE_TOO_LONG
    if cap <= 0:
        return NO_ROOM_FOR_INSTRUCTIONS
    return MESSAGE_TOO_LONG if len(plan.rows) == 1 else TOO_LONG


def build(
    conversation, window, *, overhead=0, force=False, keep=None, heed=None, must=False
) -> list:
    """The history to send a model with `window`, folding older messages into the stored
    summary when the whole prompt is over the threshold (or `force`d). `keep` overrides how
    much stays word for word (0 = only the waiting question). A summary that fails sends the
    full history, as before, unless that cannot fit the window at all — then `Overflow`.
    `heed` is called between summary requests, so a stop lands between them."""
    plan = Plan(conversation, window, overhead, restore=not force)
    if not plan.tail:
        return []
    if plan.sizing['window_known'] and overhead >= plan.sizing['window_used']:
        raise Overflow(NO_ROOM_FOR_INSTRUCTIONS)
    if not (plan.folds or force):
        return plan.messages
    cut = plan.cut if keep is None else _cut(plan.tail, keep)
    if cut == 0:
        if force and plan.restorable and plan.through is not None:
            # Asked for by hand: the stored summary stands for this window from now on.
            _save(conversation, plan.summary, plan.through, plan.through, plan.sizing)
        return plan.messages
    from .api import core_chat

    try:
        summary = _fold_twice(conversation, plan.summary, plan.tail[:cut], heed)
    except Exception as exc:
        api.logger.error(
            'Compaction failed for conversation %s (%s) — sending full history',
            conversation.id,
            core_chat._why(exc),
        )
        if must:  # a send already refused for length: the full history is no answer
            raise Overflow(NOT_SUMMARISED) from exc
        if plan.sizing['window_known'] and plan.tokens + overhead > plan.sizing['window_used']:
            sentence = refusal(plan)
            raise Overflow(NOT_SUMMARISED if sentence == TOO_LONG else sentence) from exc
        return plan.messages
    if not _save(conversation, summary, plan.tail[cut - 1], plan.through, plan.sizing):
        return Plan(conversation, window, overhead).messages  # another fold got there first
    return _prefix(summary) + as_messages(plan.tail[cut:])


def summary_window(conversation):
    """The window of the model that writes the summary: the chat's own at its cheap tier."""
    from . import chat_vendor_rounds, utility_llm

    workspace = conversation.workspace if conversation.project_id is None else None
    model = utility_llm.model_at(conversation.project, 'cheap', conversation.model, workspace)
    where = {} if conversation.project_id else {'workspace': workspace}
    return chat_vendor_rounds.vendor_window(conversation.project, model, **where)


def _fold_twice(conversation, summary, rows, heed=None) -> str:
    """`_fold`, asked once more when the first try fails: a busy or briefly failing model
    should not end the turn."""
    try:
        return _fold(conversation, summary, rows, heed)
    except Exception as exc:  # noqa: BLE001 -- the second try raises its own
        from .api import core_chat

        api.logger.warning('Summary failed once, asking again: %s', core_chat._why(exc))
        return _fold(conversation, summary, rows, heed)


def _fold(conversation, summary, rows, heed=None) -> str:
    """`summary` with `rows` folded in, asked in pieces that each fit the summarising
    model's own window: every piece is folded into the summary the last one returned."""
    room = budget.chat_sizing(summary_window(conversation))['history_cap']
    pending = [f'{"User" if m.role == "user" else "Assistant"}: {m.content}' for m in rows]
    while pending:
        if heed is not None:
            heed()
        free = max(room // 4, room - budget.estimate(SUMMARY_SYSTEM, summary) - _FRAMING)
        piece, pending = _take(pending, free * budget.CHARS_PER_TOKEN)
        summary = _ask(conversation, summary, piece)
    return summary


def _take(lines, chars):
    """As many whole lines as fit in `chars`; one line longer than that alone goes in parts."""
    taken, used = [], 0
    for i, line in enumerate(lines):
        if used + len(line) > chars:
            if not taken:
                return [line[:chars]], [line[chars:], *lines[i + 1 :]]
            return taken, lines[i:]
        taken.append(line)
        used += len(line) + 2
    return taken, []


def _ask(conversation, summary, piece) -> str:
    from .api import core_chat

    head = f'Existing summary:\n{summary}\n\n' if summary else ''
    said = core_chat._summarise(
        conversation.project,
        SUMMARY_SYSTEM,
        head
        + 'New exchanges to incorporate:\n\n'
        + '\n\n'.join(piece)
        + '\n\nProduce the summary now.',
        model=conversation.model,
        workspace=conversation.workspace if conversation.project_id is None else None,
    )
    if not (said or '').strip():
        raise ValueError('the model returned an empty summary')
    return said


def _save(conversation, summary, through, was, sizing) -> bool:
    """Store the fold, unless another one moved the through point since this one was planned
    (`was`): two folds racing must neither lose a log entry nor move the point backwards."""
    with transaction.atomic():
        row = DevToolsConversation.objects.select_for_update().get(pk=conversation.pk)
        if row.compact_through_id != getattr(was, 'id', None):
            conversation.refresh_from_db()
            return False
        row.compact_summary = summary
        row.compact_through_id = through.id
        entry = {
            'through_id': str(through.id),
            'summary': summary,
            'at': timezone.now().isoformat(),
            'window': sizing['window_used'],
        }
        log = list(row.compaction_log or [])
        # The same point again folds nothing new: it re-dates the entry, never adds a divider.
        row.compaction_log = (
            [*log[:-1], entry] if log and through.id == getattr(was, 'id', None) else [*log, entry]
        )
        row.save(
            update_fields=['compact_summary', 'compact_through_id', 'compaction_log', 'updated_at']
        )
    conversation.compact_summary = row.compact_summary
    conversation.compact_through_id = row.compact_through_id
    conversation.compaction_log = row.compaction_log
    return True
