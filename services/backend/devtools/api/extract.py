"""Ticket extraction from a conversation.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from django.http import HttpResponse, StreamingHttpResponse
from ninja.errors import HttpError

from .. import api, conversation_access, extract_vendor, issue_keys
from ..models import DevToolsExtractedTicket
from ..schemas import (
    ExtractedTicket,
    ExtractSingleTicketRequest,
    ExtractSingleTicketResponse,
    ExtractTicketRequest,
)

router = api.router

# Every route here runs on `extract_vendor.resolve`: the conversation's own vendor, or the
# project default, resolved before any work so a refusal is a real 400.


@router.post('/chat/extract-ticket/', response=ExtractedTicket)
def extract_ticket(request, form: ExtractTicketRequest, project_id: int):
    project = api.get_project_or_404(request, project_id)
    # 1. Fetch conversation — 404 if not owned by calling user or not in project
    conversation = conversation_access.conversation_or_404(
        request.user, form.conversation_id, project=project, write=True
    )
    # Shipped-stream guard: extraction from a closed stream is blocked entirely.
    api._assert_conversation_writable(conversation)
    extract = extract_vendor.resolve(project, conversation.model)

    # 3. Build message history
    messages = list(conversation.messages.exclude(role='error').order_by('timestamp'))
    if not messages:
        raise HttpError(400, 'Conversation has no messages')
    messages_list = [{'role': m.role, 'content': m.content} for m in messages]
    # Claude requires the last message to be from the user.
    # Append a synthetic extraction request if the conversation ends with
    # an assistant turn (which is the normal case after a full chat exchange).
    if messages_list[-1]['role'] != 'user':
        messages_list.append(
            {
                'role': 'user',
                'content': 'Based on the discussion above, please extract the ticket now.',
            }
        )

    # 4. Call Claude with extraction prompt
    import json as json_module

    # §2.4 injection surface 1: product intent occupies the slot the deleted Domain Expert
    # block used to hold. Blessed entries only, always injected, capped by the renderer.
    system_prompt = api.TICKET_EXTRACTION_PROMPT + api._knowledge_prompt_suffix(project)
    highlighted_msgs = [m for m in messages if m.highlighted]
    if highlighted_msgs:
        highlighted_section = (
            '\n\n== HIGHLIGHTED MESSAGES (pay special attention) ==\n'
            'These messages were marked as high-priority signals by the user. '
            'Weight them heavily when determining the ticket scope, requirements, and acceptance criteria.\n\n'
            + '\n\n'.join(f'[{m.role.upper()}]: {m.content}' for m in highlighted_msgs)
            + '\n\n== END HIGHLIGHTED MESSAGES =='
        )
        system_prompt += highlighted_section
    try:
        raw = extract(system_prompt, messages_list, 1024).strip()
        # Strip markdown code fences if present
        if raw.startswith('```'):
            raw = raw.split('\n', 1)[1].rsplit('```', 1)[0].strip()
        data = json_module.loads(raw)
    except HttpError:
        raise  # a VendorRefused's named 400 — never launder it into the 502
    except Exception:
        raise HttpError(502, 'Failed to extract ticket from conversation')

    # 5. Validate required keys
    required = {'what_to_do', 'acceptance_criteria', 'prerequisites', 'notes'}
    missing = required - set(data.keys())
    if missing:
        raise HttpError(502, f'LLM response missing fields: {missing}')

    # 6. Return — do NOT create any ticket
    wtd = str(data['what_to_do'])
    ac = [str(c) for c in (data['acceptance_criteria'] or [])]
    return ExtractedTicket(
        what_to_do=wtd,
        acceptance_criteria=ac,
        prerequisites=[str(p) for p in (data['prerequisites'] or [])],
        notes=api._notes_with_spec_warnings(str(data.get('notes', '')), wtd, ac),
    )


@router.post('/chat/extract-tickets/', response=list[ExtractedTicket])
def extract_tickets(request, form: ExtractTicketRequest, project_id: int):
    """Extract ALL distinct work items from a conversation as small, atomic tickets."""
    project = api.get_project_or_404(request, project_id)
    conversation = conversation_access.conversation_or_404(
        request.user, form.conversation_id, project=project, write=True
    )
    # Shipped-stream guard: extraction from a closed stream is blocked entirely.
    api._assert_conversation_writable(conversation)
    extract = extract_vendor.resolve(project, conversation.model)

    # Use compaction-aware message list so extraction sees the real conversation
    messages_list = api._build_messages_list(
        conversation, window=extract_vendor.window(project, conversation.model)
    )
    if not messages_list:
        raise HttpError(400, 'Conversation has no messages')
    if messages_list[-1]['role'] != 'user':
        messages_list.append(
            {
                'role': 'user',
                'content': 'Based on our full discussion above, extract ALL distinct work items as small atomic tickets now.',
            }
        )

    import json as json_module

    # §2.4 injection surface 1 (blessed product intent) + §7 (the approved plan, when Build
    # named one) — one composer for both extraction routes so they cannot drift.
    system_prompt = api._extraction_system_prompt(
        project, conversation, form.plan_id, form.review_id
    )
    try:
        raw = extract(system_prompt, messages_list, 4096).strip()
        if raw.startswith('```'):
            raw = raw.split('\n', 1)[1].rsplit('```', 1)[0].strip()
        items = json_module.loads(raw)
        if isinstance(items, dict):
            items = [items]
    except HttpError:
        raise  # a VendorRefused's named 400 — never launder it into the 502
    except Exception:
        raise HttpError(502, 'Failed to extract tickets from conversation')

    keys = issue_keys.chat_keys(conversation)
    result = []
    for item in items:
        if not isinstance(item, dict):
            continue
        # Lenient: only `what_to_do` is required. The model routinely OMITS empty notes /
        # prerequisites / acceptance_criteria; the old "must have all 5 keys" gate dropped
        # those tickets — and when it dropped them all you got the mysterious, intermittent
        # "No valid tickets could be extracted." Default everything but what_to_do.
        wtd = str(item.get('what_to_do') or '').strip()
        if not wtd:
            continue
        ac = [str(c) for c in (item.get('acceptance_criteria') or [])]
        result.append(
            ExtractedTicket(
                what_to_do=wtd,
                acceptance_criteria=ac,
                prerequisites=[str(p) for p in (item.get('prerequisites') or [])],
                notes=api._notes_with_spec_warnings(str(item.get('notes', '')), wtd, ac),
                **issue_keys.draft_issue(conversation, keys, f'{wtd}\n{item.get("notes", "")}'),
            )
        )

    if not result:
        raise HttpError(
            502, 'No tickets found — the discussion may not have concrete work items yet.'
        )
    return result


@router.post('/chat/extract-tickets/stream/')
def extract_tickets_stream(request, form: ExtractTicketRequest, project_id: int):
    """Stream ticket extraction — SSE, done event carries parsed tickets list."""
    if not request.user.is_authenticated:
        return HttpResponse(status=401)
    project = api.get_project_or_404(request, project_id)
    conversation = conversation_access.conversation_or_404(
        request.user, form.conversation_id, project=project, write=True
    )
    # Shipped-stream guard: extraction from a closed stream is blocked entirely.
    # Both refusals land BEFORE the stream opens — a real 400, never an error frame.
    api._assert_conversation_writable(conversation)
    extract = extract_vendor.resolve(project, conversation.model)

    messages_list = api._build_messages_list(
        conversation, window=extract_vendor.window(project, conversation.model)
    )
    if not messages_list:
        raise HttpError(400, 'Conversation has no messages')
    if messages_list[-1]['role'] != 'user':
        messages_list.append(
            {
                'role': 'user',
                'content': 'Based on our full discussion above, extract ALL distinct work items as small atomic tickets now.',
            }
        )

    import json as json_module

    # §2.4 injection surface 1 + §7 (the approved plan) — mirror of the non-stream route.
    system_prompt = api._extraction_system_prompt(
        project, conversation, form.plan_id, form.review_id
    )
    # One-shot, resolved BEFORE the stream opens — so a refusal is a real 400, never an
    # error frame. The tickets arrive as one delta.
    try:
        full_text = extract(system_prompt, messages_list, 4096)
    except HttpError:
        raise
    except Exception:
        full_text = None

    def generate():
        if full_text is None:
            yield f'data: {json_module.dumps({"error": "Extraction failed. Please try again."})}\n\n'
            return
        yield f'data: {json_module.dumps({"delta": full_text})}\n\n'

        # Parse completed JSON
        try:
            raw = full_text.strip()
            if raw.startswith('```'):
                raw = raw.split('\n', 1)[1].rsplit('```', 1)[0].strip()
            items = json_module.loads(raw)
            if isinstance(items, dict):
                items = [items]
        except Exception:
            yield f'data: {json_module.dumps({"error": "Could not parse extracted tickets."})}\n\n'
            return

        keys = issue_keys.chat_keys(conversation)
        result = []
        for item in items:
            if not isinstance(item, dict):
                continue
            # Lenient: only `what_to_do` is required (see the non-stream extract above).
            wtd = str(item.get('what_to_do') or '').strip()
            if not wtd:
                continue
            ac = [str(c) for c in (item.get('acceptance_criteria') or [])]
            result.append(
                {
                    'what_to_do': wtd,
                    'acceptance_criteria': ac,
                    'prerequisites': [str(p) for p in (item.get('prerequisites') or [])],
                    'notes': api._notes_with_spec_warnings(str(item.get('notes', '')), wtd, ac),
                    **issue_keys.draft_issue(conversation, keys, f'{wtd}\n{item.get("notes", "")}'),
                }
            )

        if not result:
            yield f'data: {json_module.dumps({"error": "No tickets found — the discussion may not have concrete work items yet."})}\n\n'
            return

        yield f'data: {json_module.dumps({"done": True, "tickets": result})}\n\n'

    return StreamingHttpResponse(
        generate(),
        content_type='text/event-stream',
        headers={'X-Accel-Buffering': 'no', 'Cache-Control': 'no-cache'},
    )


@router.post('/chat/extract-single-ticket/', response=ExtractSingleTicketResponse)
def extract_single_ticket(request, form: ExtractSingleTicketRequest, project_id: int):
    """Extract one ticket from conversation_text, skipping already-converted tickets.

    Does NOT write any system message to the conversation — that happens only on
    formal ticket creation.  If Claude detects a duplicate, returns success=False
    with related_to and suggestion.  If new, persists a DevToolsExtractedTicket
    with status=draft and returns its id/title/ticket data.
    """
    import json as json_module

    project = api.get_project_or_404(request, project_id)

    # Shipped-stream guard: extraction from a closed stream is blocked entirely. This
    # endpoint takes conversation_text (no hard conversation fetch), so look the
    # conversation up defensively — malformed/unknown ids keep the current behavior.
    _conv = conversation_access.source_conversation(project, form.conversation_id, request.user)
    if _conv is not None:
        api._assert_conversation_writable(_conv)
    extract = extract_vendor.resolve(project, _conv.model if _conv is not None else '')

    # 1. Already-converted ticket titles and highlighted messages come from the chat the
    # caller may read (`_conv`) and nothing else: a bare id is never trusted.
    already_converted_titles = (
        list(
            DevToolsExtractedTicket.objects.filter(
                created_from_conversation_id=str(_conv.id),
                status=DevToolsExtractedTicket.Status.CONVERTED,
            ).values_list('title', flat=True)
        )
        if _conv is not None
        else []
    )

    if already_converted_titles:
        already_converted_block = '\n'.join(f'- {t}' for t in already_converted_titles)
    else:
        already_converted_block = '(none yet)'

    # 3. Build prompt and call Claude
    # §2.4 injection surface 1 (see extract_ticket): blessed product intent, always injected.
    system_prompt = api.EXTRACT_SINGLE_TICKET_PROMPT.format(
        already_converted=already_converted_block,
    ) + api._knowledge_prompt_suffix(project)
    highlighted_msgs = (
        list(_conv.messages.filter(highlighted=True).order_by('timestamp'))
        if _conv is not None
        else []
    )
    if highlighted_msgs:
        highlighted_section = (
            '\n\n== HIGHLIGHTED MESSAGES (pay special attention) ==\n'
            'These messages were marked as high-priority signals by the user. '
            'Weight them heavily when determining the ticket scope, requirements, and acceptance criteria.\n\n'
            + '\n\n'.join(f'[{m.role.upper()}]: {m.content}' for m in highlighted_msgs)
            + '\n\n== END HIGHLIGHTED MESSAGES =='
        )
        system_prompt += highlighted_section
    messages_list = [
        {
            'role': 'user',
            'content': (
                f'Here is the conversation excerpt to analyse:\n\n'
                f'{form.conversation_text}\n\n'
                f'Extract a single ticket from this text, or signal a duplicate if appropriate.'
            ),
        }
    ]

    try:
        raw = extract(system_prompt, messages_list, 1024).strip()
        if raw.startswith('```'):
            raw = raw.split('\n', 1)[1].rsplit('```', 1)[0].strip()
        data = json_module.loads(raw)
    except HttpError:
        raise  # a VendorRefused's named 400 — never launder it into the 502
    except Exception:
        api.logger.error(
            'extract_single_ticket: Claude API or JSON parse failed for conversation %s',
            form.conversation_id,
        )
        raise HttpError(502, 'Failed to extract ticket from conversation text')

    # 4. Duplicate branch
    if data.get('is_duplicate'):
        return ExtractSingleTicketResponse(
            success=False,
            is_duplicate=True,
            related_to=str(data.get('related_to', '')),
            suggestion=str(data.get('suggestion', '')),
        )

    # 5. New-ticket branch: validate required fields
    required = {'title', 'what_to_do', 'acceptance_criteria', 'prerequisites', 'notes'}
    missing = required - set(data.keys())
    if missing:
        raise HttpError(502, f'LLM response missing fields: {missing}')

    # 5b. Persist draft extracted ticket — no system message written here
    obj = DevToolsExtractedTicket.objects.create(
        type='feature',
        title=str(data['title'])[:200],
        what_to_do=str(data['what_to_do']),
        acceptance_criteria=[str(c) for c in (data.get('acceptance_criteria') or [])],
        prerequisites=[str(p) for p in (data.get('prerequisites') or [])],
        notes=str(data.get('notes', '')),
        status=DevToolsExtractedTicket.Status.DRAFT,
        created_from_conversation_id=form.conversation_id,
    )

    return ExtractSingleTicketResponse(
        success=True,
        is_duplicate=False,
        extracted_ticket_id=str(obj.id),
        title=obj.title,
        ticket=ExtractedTicket(
            what_to_do=obj.what_to_do,
            acceptance_criteria=obj.acceptance_criteria or [],
            prerequisites=obj.prerequisites or [],
            notes=api._notes_with_spec_warnings(
                obj.notes or '', obj.what_to_do, obj.acceptance_criteria or []
            ),
        ),
    )
