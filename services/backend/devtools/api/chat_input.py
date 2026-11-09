"""Attachment validation, transcript folding and turn artifacts.

Lifted verbatim out of `api.py`, which re-exports everything defined here. Shared
names are read as `api.<name>` - one address per helper, and never a by-value
import, so a test that patches it on `devtools.api` reaches the real call site.
"""

import base64
import re

from ninja.errors import HttpError

from llm_core import uploads

from .. import api, chat_store
from ..models import DevToolsAttachment, DevToolsMessage, RunSession


def _resolve_stream_or_409(project, stream_id):
    """_resolve_stream, but a stream_id that exists and is CLOSED raises 409 instead of
    silently degrading to General. Conversation-create paths use this so a shipped stream
    refuses new chats explicitly. Unknown ids still degrade to General (None)."""
    stream = api._resolve_stream(project, stream_id)
    if (
        stream is None
        and stream_id
        and RunSession.objects.filter(
            id=stream_id,
            project=project,
            auto_close=False,
            status=RunSession.Status.CLOSED,
        ).exists()
    ):
        raise HttpError(409, api._STREAM_NEW_CHAT_DETAIL)
    return stream


def _retried_row(conversation, data):
    """The conversation's unanswered message when this turn re-sends it word for word: Retry
    after a failed turn answers the stored message, never a copy of it (R137). None for
    anything else, attachments included -- Retry never re-sends those."""
    if data.attachments:
        return None
    last = conversation.messages.exclude(role='error').order_by('timestamp', 'pk').last()
    if (
        last is None
        or last.role != DevToolsMessage.Role.USER
        or last.content.strip() != data.message.strip()
        or last.attachments.exists()
    ):
        return None
    return last


# ── Chat attachments (parity 5.2) ────────────────────────────────────────────
# Mirrors services/orchestrator/chat.py: two-phase validation (validate ALL, then
# persist), bytes kept OUT of messages.content so no later turn re-sends them, and
# the same friendly error codes.
#
# THE CAPS ARE THE DESKTOP'S SINCE PHASE 5: 6 files × 5 MiB, one number on both planes.
# They used to be 2 MiB / 2.5 MiB here for a real reason — the whole turn arrives as one
# JSON body and Django rejects a body over DATA_UPLOAD_MAX_MEMORY_SIZE before ninja ever
# parses it, so a cap local could honour and cloud could not was a cap that lied. The
# decision reversed which of the two moves: base64 costs 4/3, so six 5 MiB files is 40 MB
# of body, and `config/settings.py` raises the ceiling to sit ABOVE that rather than under
# it. The ceiling is still the outer wall and this is still the contract; they simply agree
# now. A person who can attach 5 MB on the desktop can attach 5 MB on the web.
_MAX_ATTACHMENTS = 6


_MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024  # 5 MiB decoded per attachment


_MAX_TOTAL_ATTACHMENT_BYTES = 15 * 1024 * 1024  # 15 MiB decoded across one turn


_MAX_TEXT_ATTACHMENT_CHARS = 20_000  # text/log folded into the block, truncated


_DATA_URI_RE = re.compile(r'^data:[^;,]*;base64,', re.IGNORECASE)


_ATTACHMENT_ERRORS = {
    'too_many_attachments': f'Too many attachments (max {_MAX_ATTACHMENTS}).',
    'attachment_too_large': f'An attachment is too large (max {_MAX_ATTACHMENT_BYTES // (1024 * 1024)} MB).',
    'attachments_too_large_total': 'Attachments are too large together (max 15 MB total).',
    'bad_attachment': 'An attachment could not be read.',
    'bad_kind': 'An attachment has an unsupported type.',
    'empty_attachment': 'An attachment is empty.',
    'attachment_not_stored': 'An attachment could not be stored. Try again.',
}


def _truncate_text_middle(text: str, limit: int) -> str:
    """Head+tail keep, middle dropped with a marker — a huge log still gives the
    model its start (context) and end (the likely error).

    ONE IMPLEMENTATION with the desktop since Phase 5 (`llm_core.uploads.truncate_middle`):
    the cap on an extracted 400-page PDF has to be the cap on a pasted log.
    """
    return uploads.truncate_middle(text, limit)


def _dialect_for(model) -> str:
    """This turn's dialect, for `_prepare_attachments`.

    ONE spelling read by both chat routes, and it lives beside the only thing that uses it.
    `model_catalog_gen.dialect_for` answers 'claude' for an UNCATALOGUED id by documented
    design, which is right here too: an unknown id on this plane runs the Anthropic client
    (`core_harness`'s note), so it is the runtime that reads a PDF natively.
    """
    from .. import model_catalog_gen

    return model_catalog_gen.dialect_for(model)


def _prepare_attachments(project, conversation, message, attachments, dialect='') -> list:
    """Validate every attachment, THEN persist each and build this turn's content
    blocks. Two-phase so a rejected send writes nothing. Raises HttpError(400) with
    a human message — never a half-written turn plus an upstream error.

    THE BYTES GO TO DISK (`chat_store`), not to the `data` bytea column: one store for the
    files a person uploads and the files a turn writes, and the row holds a relative key.
    A write that fails is a 400 that has written NOTHING — the row is created only after
    the file lands, so there can be no row pointing at bytes that are not there.

    `dialect` is this turn's (`model_catalog_gen.dialect_for`), and it decides one thing:
    a PDF reaches `claude` as a native document block and every other dialect as the words
    `llm_core.uploads` extracted. It defaults to '' — the extracting path — so a caller
    that forgets cannot hand an Anthropic-only block to a runtime that will drop it.
    """
    if not attachments:
        return []

    def _reject(code):
        raise HttpError(400, _ATTACHMENT_ERRORS[code])

    if len(attachments) > _MAX_ATTACHMENTS:
        _reject('too_many_attachments')

    prepared = []
    total = 0
    for att in attachments:
        if att.kind not in (DevToolsAttachment.Kind.IMAGE, DevToolsAttachment.Kind.FILE):
            _reject('bad_kind')
        clean_b64 = _DATA_URI_RE.sub('', att.data_b64 or '', count=1)
        try:
            raw = base64.b64decode(clean_b64, validate=False)
        except Exception:
            _reject('bad_attachment')
        if not raw:
            _reject('empty_attachment')
        if len(raw) > _MAX_ATTACHMENT_BYTES:
            _reject('attachment_too_large')
        total += len(raw)
        if total > _MAX_TOTAL_ATTACHMENT_BYTES:
            _reject('attachments_too_large_total')
        prepared.append((att, raw, clean_b64))

    blocks = []
    for att, raw, clean_b64 in prepared:
        _store(project, conversation, message, att, raw)
        if att.kind == DevToolsAttachment.Kind.IMAGE:
            blocks.append(
                {
                    'type': 'image',
                    'source': {'type': 'base64', 'media_type': att.media_type, 'data': clean_b64},
                }
            )
            continue
        blocks.append(
            uploads.block(
                att.name, att.media_type, raw, clean_b64, dialect, _MAX_TEXT_ATTACHMENT_CHARS
            )
        )
    return blocks


def _store(project, conversation, message, att, raw: bytes) -> None:
    """One attachment: bytes on disk first, row second.

    THE ORDER IS THE GUARANTEE. `chat_store.put` is atomic (temp file renamed over the
    target), so the only two states are "no file and no row" and "file and row" — a row
    written first could survive a full disk and become a download link that 404s forever.
    """
    key = chat_store.key_for(conversation.project_id, workspace_id=conversation.workspace_id)
    try:
        chat_store.put(key, raw)
    except chat_store.ChatStoreError:
        api.logger.exception(
            '[chat] attachment storage failed for conversation %s', conversation.id
        )
        raise HttpError(400, _ATTACHMENT_ERRORS['attachment_not_stored'])
    DevToolsAttachment.objects.create(
        project=project,
        conversation=conversation,
        message=message,
        kind=att.kind,
        media_type=att.media_type,
        name=att.name,
        storage_key=key,
        size=len(raw),
    )


def _fold_attachment_blocks(messages_list: list, blocks: list) -> None:
    """Attach THIS turn's blocks to the trailing user message, in place. The last
    entry is always the message we just wrote (_build_messages_list); anything else
    means the transcript was rebuilt underneath us, and we leave it alone rather
    than staple images onto an assistant turn."""
    if not blocks or not messages_list or messages_list[-1]['role'] != 'user':
        return
    messages_list[-1]['content'] = [{'type': 'text', 'text': messages_list[-1]['content']}] + blocks


def _artifacts_from_turn(project, conversation, message_id: str, final_text: str):
    """What a finished PLAN turn produced: `(plan_frame, questions)`, at most one of them set.

    Cloud twin of orchestrator chat._artifacts_from_turn, same precedence and same reasons.

    The questions fence is parsed FIRST because it is the cheaper, side-effect-free half — an
    ask writes nothing (§4: no parking, no store, no endpoint; the transcript IS the state),
    while a plan materializes a row.

    PRECEDENCE: a turn that both asks and plans is incoherent — it claims the plan needed an
    answer it did not wait for. THE PLAN WINS (it is the thing the user can act on) and the
    questions are dropped with a log line. This is not a shape to support; it is one to
    notice.

    A malformed block on either side is NOT a failure: the message renders as ordinary prose
    — the fence's own text included, which is what makes a degraded ask visible rather than
    dead UI (R6) — and the reason is logged. Nothing here may raise: this runs AFTER the
    assistant message is persisted, and losing the answer because a document did not write
    is the data-loss hole §6 exists to close."""
    import plans_core
    from plans_core import infer as plans_infer

    from .. import plans as plans_mod

    payload, reason = plans_core.parse_questions_fence(final_text)
    if payload is None and reason != 'absent':
        api.logger.warning(
            '[plans] unusable questions fence (%s) — message %s renders as prose',
            reason,
            message_id,
        )

    meta, plan_reason = plans_core.parse_plan_fence(final_text)
    if meta is None and plan_reason == 'absent' and payload is None:
        # The plan without its block: written in full, the card plumbing left off. The
        # block is appended to the stored message so reload, restore and the card read it
        # exactly as if the model had written it.
        meta = plans_infer.infer_plan_meta(final_text)
        if meta is not None:
            final_text = f'{final_text.rstrip()}\n\n{plans_infer.plan_fence(meta)}'
            DevToolsMessage.objects.filter(id=message_id).update(content=final_text)
            api.logger.info('[plans] plan fence absent — inferred for message %s', message_id)
    plan_frame = None
    if meta is None:
        # A missing plan fence is CORRECT when the turn ended with a questions block — a turn
        # that asked is not a turn that failed to plan, and logging it as one trains everyone
        # to ignore the line that matters.
        if payload is None:
            api.logger.info(
                '[plans] no usable plan fence (%s) — message %s renders as prose',
                plan_reason,
                message_id,
            )
    else:
        try:
            plan = plans_mod.create_plan(
                project,
                conversation,
                message_id=message_id,
                title=meta['title'],
                content=plans_core.plan_body(final_text),
            )
            plan_frame = {
                'plan_id': plan.message_id,
                'title': plan.title,
                'revision': plan.revision,
                'degraded': False,
                'degraded_reason': None,
            }
        except Exception:  # noqa: BLE001 — the answer is already saved; the plan is not worth it
            api.logger.exception('[plans] plan write FAILED for message %s', message_id)

    if plan_frame is not None and payload is not None:
        api.logger.warning(
            '[plans] message %s carried BOTH a plan and questions — the plan '
            'wins, the questions are ignored',
            message_id,
        )
        payload = None
    return plan_frame, (payload['questions'] if payload is not None else None)


def _plan_miss(final_text: str, plan_frame, questions) -> str:
    """Why a Plan turn has no card (R287): the plan fence's parse reason when the turn
    produced neither a plan nor questions, '' otherwise. A plan that parsed (or was inferred)
    and only failed to WRITE is not a miss: telling the person the model answered in the
    wrong shape would be a false diagnosis."""
    import plans_core
    from plans_core import infer as plans_infer

    if plan_frame is not None or questions is not None:
        return ''
    meta, reason = plans_core.parse_plan_fence(final_text)
    if meta is not None or (reason == 'absent' and plans_infer.infer_plan_meta(final_text)):
        return ''
    return reason
