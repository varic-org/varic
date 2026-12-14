"""A chat turn against the window of the model picked for it: the history it sends, how full
that window is (`context`), and the one retry when a server says the request did not fit.

Every path looks the window up the same way (`chat_vendor_rounds.vendor_window`) — the
model's own server, the catalog, a gateway's listing — once per turn, and the history is
built against it with the turn's own instructions and tools counted, so a smaller model
picked mid-chat is sent a smaller history.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_chat_context
"""

import json

from llm_core import budget

from . import (
    api,
    chat_compress,
    chat_vendor_rounds,
    chat_workspace,
    model_catalog_gen,
    provider_models,
    subscription_llm,
)

#: Said while the history is summarised before the answer (a status line, like a tool's).
COMPRESSING = 'Compressing the conversation…'


def resolve(project, workspace, picked: str):
    """`(model, window)` for `picked` ('' = the default) as a turn would run it."""
    model = (
        api._resolve_chat_model(picked, project)
        if project is not None
        else chat_workspace.resolve_model(picked, workspace)
    )
    where = {} if project is not None else {'workspace': workspace}
    vendor = chat_vendor_rounds.vendor_provider(project, model)
    if vendor:
        model = chat_vendor_rounds.vendor_chat_model(model, vendor)
    return model, chat_vendor_rounds.vendor_window(project, model, **where)


def label(model: str) -> str:
    """The name the model picker shows: the catalog's, a gateway listing's, else the id
    without its provider prefix."""
    if model in model_catalog_gen._BY_ID:
        return model_catalog_gen.model_name(model)
    row = provider_models.listed(model)
    if row:
        return row['name']
    return model_catalog_gen.vendor_model(model).removeprefix(model_catalog_gen.ENDPOINT_PREFIX)


def _overhead_guess(conversation) -> int:
    """The instructions and tools of a chat that has no measured reply yet."""
    from .prompts import assemble_system_prompt, assemble_workspace_prompt

    if conversation.project_id is None:
        return budget.estimate(assemble_workspace_prompt())
    # No repo is read for a guess: the project's tree is left out, its rules are not.
    prompt = assemble_system_prompt(project_root=None, general=conversation.stream_id is None)
    return budget.estimate(prompt, *api.CHAT_TOOL_DEFINITIONS)


def _last_answer(rows):
    return next((i for i in range(len(rows) - 1, -1, -1) if rows[i].role == 'assistant'), None)


def overhead_of(conversation, rows=None) -> int:
    """The instructions and tools the conversation's last reply carried, else a guess."""
    rows = chat_compress.rows(conversation) if rows is None else rows
    last = _last_answer(rows)
    return (last is not None and rows[last].prompt_overhead) or _overhead_guess(conversation)


def context(conversation, model, window, overhead=None):
    """`(context, plan)`: how full `model`'s window would be on the next send, as a whole prompt. The last
    answer's own measure (its first round: instructions, tools, history) when the server gave
    one for this model and nothing was summarised since, plus what was said after it; else
    an estimate of the history plus `overhead` (the turn's instructions and tools; the last
    answer's, or a guess, when not given)."""
    rows = chat_compress.rows(conversation)
    last = _last_answer(rows)
    answer = rows[last] if last is not None else None
    if overhead is None:
        overhead = overhead_of(conversation, rows)
    plan = chat_compress.Plan(conversation, window, overhead)
    at = chat_compress.compressed_at(conversation)
    pending = plan.compressed and answer is not None and at is not None and at > answer.timestamp
    if answer is not None and answer.context_tokens and answer.model_used == model and not pending:
        used = answer.context_tokens + budget.estimate(*(m.content for m in rows[last:]))
    else:
        used = plan.tokens + overhead
    return {
        'used': used,
        'window': window if plan.sizing['window_known'] else None,
        'threshold': plan.sizing['threshold'],
        'model': model,
        'model_label': label(model),
        'compressed': plan.compressed,
        'compressed_pending': pending,
        'can_compress': plan.can_compress,
        'compress_block': _block(plan, used),
    }, plan


def _block(plan, used):
    """Why Compress now cannot run: None when it can; 'minimal' when the history is already
    summarised or the instructions and tools fill the room (nothing more folds on this
    model); 'short' when there is simply too little said yet."""
    if plan.can_compress:
        return None
    return 'minimal' if plan.compressed or used >= plan.sizing['threshold'] else 'short'


def measured(conversation, model, window, overhead) -> dict | None:
    """`context` for a finished turn's done frame; None when it cannot be worked out, so the
    answer, already saved, is still delivered."""
    try:
        return context(conversation, model, window, overhead)[0]
    except Exception:
        api.logger.exception('chat context unavailable for conversation %s', conversation.id)
        return None


def transcript(conversation) -> dict | None:
    """`context` for the conversation's own model, for its transcript; None when it cannot
    be worked out here — the chat still opens, and the turn itself will say what is wrong."""
    try:
        model, window = resolve(conversation.project, conversation.workspace, conversation.model)
        return context(conversation, model, window)[0]
    except Exception:
        api.logger.exception('chat context unavailable for conversation %s', conversation.id)
        return None


def action(plan) -> str:
    """What the next send to the plan's model does to the history."""
    if plan.folds:
        return 'compress'
    return 'restore' if plan.restored else 'none'


#: What one image or document block is taken to cost: its encoded bytes say nothing about
#: what the model counts, so they are never measured by length.
BLOCK_GUESS = 1_600


def _attached(blocks) -> int:
    """This turn's attachments as the model reads them: a file's words by their length, an
    image or a document at `BLOCK_GUESS` each."""
    return sum(
        budget.estimate(b['text']) if isinstance(b.get('text'), str) else BLOCK_GUESS
        for b in blocks or []
    )


def _status(text) -> str:
    return f'data: {json.dumps({"status": text})}\n\n'


class Fit:
    """One turn's history: built against `window` once the turn's instructions and tools are
    known (`prepare`), with the plan, attachment and mode folds; built again from the stored
    messages when the server refused it as too long (`rebuild`). A summary it asks for runs
    in the turn's subscription `slot`, never a second one."""

    def __init__(self, conversation, project, window, attachments, mode, review, slot=None):
        self.conversation, self.project, self.window = conversation, project, window
        self.folds = (attachments, mode, review)
        self.slot = slot
        self.measured: dict = {}
        self.overhead = 0
        self.attached = _attached(attachments)
        self.compacted = False
        self.messages: list = []

    def prepare(self, overhead):
        """Build the history (a generator: a status frame first when it will summarise). This
        turn's attachments count beside the instructions; one too large for the model's room
        on its own is refused, never answered by summarising the chat."""
        from . import chat_detach

        self.overhead = overhead
        sizing = chat_compress.sizing(self.window, overhead)
        room = sizing['window_used'] - overhead
        if sizing['window_known'] and room <= 0:
            raise chat_compress.Overflow(chat_compress.NO_ROOM_FOR_INSTRUCTIONS)
        cap = sizing['history_cap']
        if self.attached and self.attached >= (cap if cap > 0 else room):
            raise chat_compress.Overflow(chat_compress.ATTACHMENT_TOO_LARGE)
        if chat_compress.Plan(self.conversation, self.window, self.sent_overhead).folds:
            yield _status(COMPRESSING)
        self.messages = self.build(heed=chat_detach.heed)

    @property
    def sent_overhead(self) -> int:
        """What goes beside the history this turn: instructions, tools and attachments."""
        return self.overhead + self.attached

    def build(self, **force) -> list[dict]:
        before = self.conversation.compaction_log or []
        with subscription_llm.lending(self.slot):
            messages = api._build_messages_list(
                self.conversation, window=self.window, overhead=self.sent_overhead, **force
            )
        self.compacted = self.compacted or (self.conversation.compaction_log or []) != before
        attachments, mode, review = self.folds
        # The plan's current bytes before the attachment fold, which needs plain strings.
        if self.project is not None:
            api._apply_plan_fold(messages, self.project, self.conversation)
        api._fold_attachment_blocks(messages, attachments)
        api._append_mode_tail(messages, mode, review)
        return messages

    def rebuild(self) -> list[dict]:
        """The loops grow the list they were handed, so the retry starts from the stored
        messages, with everything but the waiting question summarised. `Overflow` with the
        sentence that fits when nothing more could be folded."""
        from . import chat_detach

        before = list(self.conversation.compaction_log or [])
        self.messages = self.build(force=True, keep=0, heed=chat_detach.heed, must=True)
        if (self.conversation.compaction_log or []) == before:
            raise chat_compress.Overflow(self.refusal())
        return self.messages

    def refusal(self) -> str:
        """Which part is too big; with everything older summarised and an attachment
        aboard, the attachment."""
        plan = chat_compress.Plan(self.conversation, self.window, self.sent_overhead)
        sentence = chat_compress.refusal(plan)
        if self.attached and sentence == chat_compress.TOO_LONG:
            return chat_compress.ATTACHMENT_TOO_LARGE
        return sentence


def retrying(fit, run, slot=None):
    """`run(messages)` (a generator) once; when the server says the request did not fit
    BEFORE any round was answered, summarise and run once more. A refusal after this turn's
    own tool work, or a second refusal, ends the turn in plain words. A subscription turn's
    `slot` stays held between the two attempts."""
    if slot is not None:
        slot.keep = True
    try:
        try:
            return (yield from run(fit.messages))
        except Exception as exc:
            if not budget.is_overflow(exc):
                raise
            if fit.measured.get('rounds'):
                raise chat_compress.Overflow(chat_compress.READING_TOO_LARGE) from exc
            api.logger.info('chat turn did not fit, summarising once: %s', fit.conversation.id)
        yield _status(COMPRESSING)
        messages = fit.rebuild()
    finally:
        if slot is not None:
            slot.keep = False
    try:
        return (yield from run(messages))
    except Exception as exc:
        if budget.is_overflow(exc):
            raise chat_compress.Overflow(fit.refusal()) from exc
        raise
