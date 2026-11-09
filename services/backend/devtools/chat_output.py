"""A turn's FILE OUTPUT on the cloud plane — `write_output` → the attachments store
(GENERAL_CHAT_SPLIT_PLAN Phase 4, D3a — R412 proposal).

VERBATIM TWIN of `orchestrator/chat_attach.py::persist_turn_output` /
`store_turn_outputs`, and the two are read side by side: same public reference shape
(`id`, `kind`, `name`, `size`, `url`), same url, same rule that a file which would not
store is REPORTED rather than raised. What differs is only where the bytes go — here
`devtools/chat_store.py` under one root on the box, there a file under the orchestrator's
own data dir — and that difference is the whole reason these are two files.

WHY NOT IN `api/`: nothing here is a route. The upload half of this store is reached from
the chat routes, and this half is reached from the same routes' tool dispatch; a store
called from two places in `api/` is a store that ends up implemented twice.
"""

from llm_core import outputs as outputs_mod

from . import chat_store
from .models import DevToolsAttachment


def persist_turn_output(project, message, name, media_type, data) -> dict:
    """Store ONE file a turn wrote and return its download reference.

    STAMPED TO THE ASSISTANT MESSAGE, which is why this cannot run while the model is still
    talking: the reference has to ride the row so a reload finds it, exactly as R410 put the
    sources account on `DevToolsMessage.sources`. `message` is therefore the caller's, taken
    after the answer is persisted.

    `kind` is always FILE. An output is a download, never an inline image: `write_output`
    takes text, and the serve route hands every text type back as an attachment.

    The bytes go to DISK and the row keeps the key. Nothing here writes `data` — a new row
    with an empty bytea column is the shape this store is for.
    """
    if not outputs_mod.servable(media_type):
        # The tool refused this type to the model already; reaching here means a caller
        # bypassed it, and storing bytes the serve route will not hand back is a download
        # link that answers 200 with the wrong type forever.
        raise ValueError(f'{media_type} is not a media type this surface serves')
    att = DevToolsAttachment(
        project=project,
        conversation=message.conversation,
        message=message,
        kind=DevToolsAttachment.Kind.FILE,
        media_type=outputs_mod.clean_type(media_type),
        name=outputs_mod.clean_name(name),
        size=len(data),
    )
    # THE FILE FIRST, THEN THE ROW. A row whose file is missing is a download link that
    # 404s; a file whose row is missing is a byte nobody can reach, which the orphan sweep
    # a volume needs anyway would claim. So the order fails in the harmless direction.
    conv = message.conversation
    att.storage_key = chat_store.key_for(conv.project_id, att.id, workspace_id=conv.workspace_id)
    chat_store.put(att.storage_key, data)
    att.save()
    return reference(att)


def reference(att) -> dict:
    """One attachment as the turn's account and the transcript both carry it.

    ONE FUNCTION, so the done frame and `GET /conversations/{id}/messages/` cannot describe
    the same file differently — the url in particular, which carries `?project_id=` because
    the serve route is project-scoped and the frontend renders the string verbatim.
    """
    return {
        'id': str(att.id),
        'kind': att.kind,
        'media_type': att.media_type,
        'name': att.name,
        'size': att.size,
        'url': f'/api/devtools/attachments/{att.id}/'
        + (f'?project_id={att.project_id}' if att.project_id else ''),
    }


def store_turn_outputs(project, message, outputs, frame):
    """Persist everything `write_output` buffered, and give back the turn's account.

    RUN AFTER THE ASSISTANT MESSAGE, and it therefore rewrites the row's account: the
    account was saved with the message (so a reload has it) before these ids existed.
    One extra UPDATE per turn that wrote a file, and none for a turn that did not.

    A FILE THAT WOULD NOT STORE IS RECORDED, NOT RAISED. The model has already told the
    person the file exists; a full disk must come back as a named row in the account with
    its reason, never as a dead turn and never as a link that is simply absent. Twin of
    `orchestrator.chat_attach.store_turn_outputs`.
    """
    if outputs is None or not outputs.pending():
        return frame
    for name, media_type, data in outputs.pending():
        try:
            outputs.note_stored(persist_turn_output(project, message, name, media_type, data))
        except Exception as exc:  # noqa: BLE001 — the turn lives and the account says so
            outputs.note_failed(name, outputs_mod.store_failure(exc))
    files = outputs.files()
    if not files:
        return frame
    updated = {**(frame or {}), 'files': files}
    message.sources = updated
    message.save(update_fields=['sources'])
    return updated
