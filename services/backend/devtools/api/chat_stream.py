"""The streamed chat turn (POST /chat/stream/).

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

import json

from django.http import HttpResponse
from ninja.errors import HttpError

from integrations.database import chat_tool as chat_db
from llm_core import outputs as chat_out
from llm_core.catalog.pricing import compute_cost_usd
from llm_core.providers.base import VendorRefused, refuse_sdk

from .. import (
    api,
    chat_anthropic_rounds,
    chat_detach,
    chat_output,
    chat_projects,
    chat_review,
    chat_sources,
    chat_vendor_rounds,
    chat_workspace,
    conversation_access,
    provider_models,
    subscription_llm,
)
from ..models import DevToolsConversation, DevToolsMessage
from ..schemas import ChatRequest
from .members import _workspace_member_or_403

router = api.router


@router.post('/chat/stream/')
@chat_detach.arrives
def chat_stream(request, data: ChatRequest, project_id: int):
    if not request.user.is_authenticated:
        return HttpResponse(status=401)
    project = api.get_project_or_404(request, project_id)
    return _turn(request, data, project, project.workspace)


@router.post('/workspaces/{workspace_id}/chat/stream/')
@chat_detach.arrives
def workspace_chat_stream(request, workspace_id: int, data: ChatRequest):
    """A chat with no project, the workspace AI Chat (`chat_workspace`)."""
    if not request.user.is_authenticated:
        return HttpResponse(status=401)
    return _turn(request, data, None, _workspace_member_or_403(request, workspace_id).workspace)


def _turn(request, data, project, workspace):
    # WHO MAY POST, before anything else: a teammate's shared chat is read, never continued.
    conversation = None
    if data.conversation_id is not None:
        conversation = conversation_access.conversation_or_404(
            request.user, data.conversation_id, project=project, workspace=workspace, write=True
        )
        if project is None and conversation.project_id is not None:
            raise HttpError(404, conversation_access.NOT_FOUND)
        # Shipped-stream guard — BEFORE any message row is created or LLM work starts.
        api._assert_conversation_writable(conversation)
    # The workspace's chat reaches its own connections; a project's, the project's.
    where = {} if project is not None else {'workspace': workspace}
    # '' means "server, you decide" — resolved through the project's own provider
    # BEFORE the gates, so the gates judge the model that will actually run.
    stream_model = (
        api._resolve_chat_model(data.model, project)
        if project is not None
        else chat_workspace.resolve_model(data.model, workspace)
    )
    # P3b route B: the MODEL elects the provider that serves this turn — the same
    # question the desktop answers in `chat_vendor_loop.vendor_loop_serves` — so a GPT
    # or Gemini row runs the owned loop here whether or not the project is pinned (D5).
    # '' when nothing serves it (dialect on Anthropic, vendor unproven, surface dark),
    # and the turn falls back to the Anthropic path below.
    vendor = chat_vendor_rounds.vendor_provider(project, stream_model)
    # BEFORE any row is written: a model this surface can't run is a 400 with the
    # reason, never a half-written conversation plus a raw upstream error frame. A
    # served turn is admitted — `vendor` is what the gate needs to know that.
    api._assert_chat_model(stream_model, project, vendor)
    # A project on this computer that spends its Claude subscription: the turn runs on the
    # Claude CLI with that token (`subscription_llm`), never on an API key it did not
    # choose. None for every other turn, which is every hosted one. A turn it cannot make
    # now (nothing connected, no CLI, both turns taken) is refused once the message is
    # stored, below, so what the person typed is still there after a reload.
    sub = refused = None
    if not vendor:
        try:
            sub = (
                subscription_llm.elect(project, stream_model)
                if project is not None
                else chat_workspace.subscription(workspace, stream_model)
            )
        except HttpError as exc:
            refused = exc
    if vendor:
        # The vendor's own model, and the address + credential this project holds for it —
        # never Anthropic's, and for a server the user runs, `vendor_base_url` is the only
        # thing that makes the turn reach their box at all.
        stream_model = chat_vendor_rounds.vendor_chat_model(stream_model, vendor)
        vendor_base_url, vendor_key = chat_vendor_rounds.vendor_target(
            project, vendor, stream_model, **where
        )
    else:
        vendor_base_url, vendor_key = None, ''
    # A workspace chat with nothing to pay for it is refused BEFORE any row is written.
    workspace_key = (
        chat_workspace.claude_key(workspace) if project is None and not (vendor or sub) else ''
    )
    # Effort guard (FB-19 round 2) — pre-stream 400 on an off-ladder value,
    # never a mid-stream error frame; applied via extra_body inside generate().
    # Vendor rounds run reasoning-off (vendor_tools' recorded follow-up), so the
    # kwargs below ride the Anthropic calls only — the gate still fires either way.
    effort = api._clean_effort(stream_model, data.effort, 'chat')
    effort_kwargs = {'extra_body': {'output_config': {'effort': effort}}} if effort else {}
    # Mode guard (chat modes v1 §2) — same pre-stream discipline as the model and effort
    # guards above, and model-independent: an unknown mode is a 400 with the reason, never
    # a silent downgrade to an ordinary turn while the UI's chip claims Plan.
    mode = api._assert_chat_mode(data.mode)
    if project is None:
        chat_workspace.assert_mode(mode)
    # The composer's Sources picker (GENERAL_CHAT_SPLIT §2). Absent = every connection the
    # project has, `[]` = none, an id this project does not own = a 400 naming it — the
    # same pre-stream discipline as the three guards above, and before a conversation is
    # minted, a message stored or a source dialled.
    # Other projects ticked there (`project-<id>`, `chat_projects`) split off first.
    ticked, connection_ids = chat_projects.ticked(request.user, workspace, project, data.sources)
    sources_selected = chat_sources.selection(project, connection_ids, **where)
    # An armed Review reads its diff HERE or is refused here: before any row (`chat_review`).
    review = chat_review.arm(project, mode, data, vendor, stream_model)
    # The conversation keeps what the person CHOSE: '' (the default) is resolved per turn, so
    # the chat follows a later change of the project's AI. What ran is on each message
    # (`model_used`).
    chosen = (data.model or '').strip()
    if conversation is None:
        conversation = DevToolsConversation.objects.create(
            model=chosen,
            owner=request.user,
            workspace=workspace,
            project=project,
            stream=api._resolve_stream_or_409(project, data.stream_id) if project else None,
        )
    # One turn a conversation, and from here Stop can name this one (`chat_detach`).
    chat_detach.arrive(request.user, project, conversation.id, data.turn_key)

    if conversation.model != chosen:
        conversation.model = chosen
        conversation.save(update_fields=['model', 'updated_at'])

    user_message = api._retried_row(conversation, data) or DevToolsMessage.objects.create(
        conversation=conversation,
        role=DevToolsMessage.Role.USER,
        content=data.message,
    )
    if user_message.stopped:  # asked again: this turn is its answer now
        user_message.stopped = False
        user_message.save(update_fields=['stopped'])
    # Attachments BEFORE the StreamingHttpResponse, so a cap breach is a real 400
    # with the reason — never a mid-stream error frame (same pre-stream discipline
    # as the model and effort guards above).
    attachment_blocks = api._prepare_attachments(
        project,
        conversation,
        user_message,
        data.attachments,
        dialect=api._dialect_for(stream_model),
    )
    if refused is not None:
        return subscription_llm.kept(conversation, refused)

    # File I/O and DB lookups outside the generator so errors surface before
    # streaming starts. system_block is built here and closed over by generate().
    from ..prompts import assemble_system_prompt, assemble_workspace_prompt

    conv_id = str(conversation.id)
    # Where this turn reads code from, picked ONCE per request (closed over by generate()):
    # the clone, the project's box, or — box offline — a sentence with no network call.
    reader = chat_projects.reader(project, ticked)  # + the ticked projects' checkouts
    others = chat_projects.names(reader)
    # GENERAL OR A STREAM'S. The CONVERSATION's stream decides — it is what
    # `_resolve_stream_or_409` stamped at create time, and an existing conversation's own
    # stream must win over a request field that disagrees (the local twin's
    # `send_stream_id` rule). General chat gets the plain-answer rule; a stream's chat is
    # where a file path is the right answer and does not.
    # A project's own server that answers a tool call in words gets the prompt's NO-TOOLS
    # shape: the catalog is not described and the note is said once, inside the prompt —
    # a prompt that promised read_file to a model handed none got `{"path": …}` back as
    # the answer (measured 2026-10-17 on an MLX server).
    can = (
        chat_vendor_rounds.can_tool(project, vendor, **where, model=stream_model)
        if vendor
        else True
    )
    no_tools = not can
    system_prompt = (
        assemble_system_prompt(
            general=conversation.stream_id is None, reader=reader, tools=not no_tools
        )
        if project is not None
        else assemble_workspace_prompt()
    )

    compact_before = conversation.compact_through_id
    messages_list = api._build_messages_list(
        conversation,
        window=chat_vendor_rounds.vendor_window(project, stream_model, **where) if vendor else None,
    )
    # Plan substitution (§5) BEFORE the attachment fold, so it still matches on plain
    # strings: a message that owns a plan folds the plan's CURRENT bytes in place of its
    # stored content, so "continue planning" sees the document the human blessed rather
    # than the superseded draft the transcript still holds. Fold-time only — the persisted
    # message is never rewritten, which is exactly what makes Restore free.
    if project is not None:
        api._apply_plan_fold(messages_list, project, conversation)
    api._fold_attachment_blocks(messages_list, attachment_blocks)
    # The armed mode's instructions ride the TAIL of the newest user message — never the
    # cached system prefix (§6a). Last, so nothing can be appended after them.
    api._append_mode_tail(messages_list, mode, review)
    did_compact = conversation.compact_through_id != compact_before

    if vendor or sub:
        anthropic_key = ''
    elif project is None:
        anthropic_key = workspace_key
    else:
        anthropic_key = api._resolve_anthropic_key(project)
    # A LABEL BESIDE THE KEY, not folded into it. `_resolve_anthropic_key` is a seam four
    # test modules patch; widening it to hand back a tuple moved this call off that seam and
    # 400'd the attachment stream. `_anthropic_source` never raises — see its module.
    anthropic_source = '' if vendor or sub else api._anthropic_source(project)
    slot = None
    if sub:
        try:
            subscription_llm.refuse_unsayable(messages_list)
            # LAST before the stream: nothing after this line may refuse, or the slot leaks.
            slot = subscription_llm.reserve()
        except HttpError as exc:
            return subscription_llm.kept(conversation, exc)

    answered = None  # the row that ends this turn, its reply or its failure, once written

    def generate():
        nonlocal answered
        chunks = []
        tokens_input = tokens_output = key_cost = None
        # This turn's sources: dialled INSIDE the generator so the handshakes happen after
        # the response headers are out, and closed in the `finally` below on every path,
        # including a failed turn and a client that walks away mid-stream.
        runtime = None
        # None, not [], when the project has no connection at all. The difference is what
        # the reader sees:
        # `{'used': []}` says "you have sources and this turn consulted none", while an
        # ABSENT key says "this project has no sources at all" and renders nothing. The
        # local twin (`orchestrator/chat_turn.done_frame`) omits the key on that second
        # case, and a cloud project with no connections must not be the one plane that
        # tells people they consulted nothing they never had.
        sources_account = {'used': []} if chat_sources.has_any(project, **where) else None
        # The project's connected DATABASES for this turn (Phase 3, D2a): what
        # `query_database` may read, and the log of what it read, which is what lets the
        # done frame say a number came out of one. Built before the runtime because the
        # brief carries both halves and one function has to know both.
        databases = chat_sources.databases_for(project, sources_selected, **where)
        # THE FILES THIS TURN MAY HAND BACK (Phase 4, D3a). Built before the loop and
        # stored after the message, because `write_output` buffers and the row the bytes are
        # stamped to does not exist until the answer is persisted.
        outputs = chat_out.Outputs()

        try:
            runtime, sources_brief = chat_sources.for_turn(
                project,
                sources_selected,
                # The runtime's own events (`sources`, `sources_capped`, a server dropped
                # mid-turn). Chat has no trace to hang them on, so they go to the log —
                # what the PERSON sees is the brief and the done frame's `sources.used`.
                lambda event: api.logger.info('chat sources %s', event),
                database=databases,
                outputs=outputs,
                **where,
            )
            # The brief is DERIVED from the dialled runtime, never hand-built: the model is
            # told what it may ask, what it may not and why, and which tools were withheld
            # as this turn is read-only.
            turn_system = f'{system_prompt}\n\n{sources_brief}' if sources_brief else system_prompt
            if others:  # the ticked projects: names, repos, heads, and search-these-first
                turn_system = f'{turn_system}\n\n{reader.brief()}'
            chat_detach.heed()  # stopped while the sources were dialled: ask nothing
            # No project, no code: its databases, the file it hands back, and its sources.
            code_tools = chat_projects.turn_code_tools(
                project, others, api.CHAT_TOOL_DEFINITIONS, [chat_db.SPEC, chat_out.SPEC]
            )
            turn_tools = chat_sources.turn_tools(code_tools, runtime)
            if no_tools:
                # The project's own server said it cannot call tools: the turn still
                # answers, with none offered — the prompt above already says so.
                turn_tools = []
            turn_tools = chat_review.offered(turn_tools, review)
            # Single system block: the arch+tree+tools prompt (see the non-streaming chat
            # endpoint — the per-domain expert block is gone), plus the sources brief.
            system_block = [
                {'type': 'text', 'text': turn_system, 'cache_control': {'type': 'ephemeral'}}
            ]
            if sub:
                # The same turn on the Claude CLI: same tools through the same executor,
                # same frames. Its spend is the subscription's, so it carries no cost.
                final_text, tokens_input, tokens_output = yield from (
                    subscription_llm.run_rounds(
                        sub,
                        stream_model,
                        messages_list,
                        project=project,
                        system=turn_system,
                        reader=reader,
                        tools=turn_tools,
                        runtime=runtime,
                        database=databases,
                        outputs=outputs,
                        effort=effort or '',
                        slot=slot,
                        review=review,
                    )
                )
                chunks.append(final_text)
            elif vendor:
                # The vendor twin of the loop below (chat_vendor_rounds.run_rounds):
                # same tools, same executor, same cap and ceiling, same frames —
                # usage SUMMED across rounds, because a vendor turn's spend is all
                # of its rounds, not the last one.
                final_text, tokens_input, tokens_output = yield from (
                    chat_vendor_rounds.run_rounds(
                        vendor,
                        stream_model,
                        vendor_key,
                        messages_list,
                        system=turn_system,
                        reader=reader,
                        base_url=vendor_base_url,
                        window=chat_vendor_rounds.vendor_window(project, stream_model, **where),
                        effort=effort or '',
                        tools=turn_tools,
                        runtime=runtime,
                        database=databases,
                        outputs=outputs,
                        review=review,
                    )
                )
                chunks.append(final_text)
            else:
                final_text, tokens_input, tokens_output, key_cost = yield from (
                    chat_anthropic_rounds.run_rounds(
                        anthropic_key,
                        stream_model,
                        messages_list,
                        system_block=system_block,
                        turn_tools=turn_tools,
                        effort_kwargs=effort_kwargs,
                        reader=reader,
                        runtime=runtime,
                        databases=databases,
                        outputs=outputs,
                        review=review,
                    )
                )
                chunks.append(final_text)

        except Exception as exc:
            # A vendor's 4xx is its answer to THIS request (a key it refuses, a model id it
            # does not know): expected, and said to the person below. Anything else is ours.
            if isinstance(exc, VendorRefused) and 400 <= (exc.status or 0) < 500:
                api.logger.warning('Chat turn refused for conversation %s: %s', conv_id, exc)
            else:
                api.logger.exception('Chat streaming failed for conversation %s', conv_id)
            # A REFUSAL WE CAN NAME BEATS THE VENDOR'S OWN SENTENCE. Reaching into
            # `exc.body` yields Anthropic's wording verbatim, and for a dead key that is
            # "API key is invalid." — which never says WHICH key, so a reader cannot tell
            # whether to replace this project's credential or tell an operator the shared
            # one is revoked. `refuse_sdk` returns None for anything it cannot name
            # confidently, and then the vendor's own text is still the best we have.
            refusal = refuse_sdk('anthropic', exc, source=anthropic_source)
            if refusal is not None:
                msg = str(refusal)
            else:
                try:
                    msg = exc.body['error']['message']  # type: ignore[attr-defined]
                except Exception:
                    msg = str(exc) or 'AI service error'
            # Kept beside the question, as a refusal is (`subscription_llm.kept`): reopened, the
            # chat still shows why this turn has no answer. The model is never told it.
            answered = DevToolsMessage.objects.create(
                conversation=conversation, role='error', content=msg
            )
            # The conversation rides the error: a failed first turn made one, and Retry answers there.
            yield f'data: {json.dumps({"error": msg, "conversation_id": conv_id})}\n\n'
            return
        finally:
            # What was ACTUALLY consulted, read off the runtime before it is closed: a
            # server dropped mid-turn is not in it, and a turn with nothing selected
            # reports the empty list rather than nothing at all.
            sources_account = chat_sources.account(runtime, sources_account, databases, outputs)
            if others:  # the other projects it read, at which commit (`chat_projects`)
                sources_account = chat_projects.account(reader, sources_account)
            if runtime is not None:
                runtime.close()

        cost_usd = key_cost
        if vendor and tokens_input is not None and tokens_output is not None:
            cost_usd = compute_cost_usd(stream_model, tokens_input, tokens_output)

        chat_detach.heed()  # the last look: a stop after this line finds the reply saved
        assistant_msg = answered = DevToolsMessage.objects.create(
            conversation=conversation,
            role=DevToolsMessage.Role.ASSISTANT,
            content=''.join(chunks),
            tokens_input=tokens_input,
            tokens_output=tokens_output,
            cost_usd=cost_usd,
            model_used=stream_model,
            # The account rides the ROW as well as the frame: the frame is gone after a
            # refresh, and the conversation's selection cannot stand in for it (R410).
            sources=sources_account,
        )
        # The turn's own FILES, now that there is a message row to stamp them to. It
        # rewrites the account on the row, so the download survives a reload exactly as the
        # sources line does.
        sources_account = chat_output.store_turn_outputs(
            project, assistant_msg, outputs, sources_account
        )
        conversation.save(update_fields=['updated_at'])
        if vendor:  # answered: the picker's "Used before" (a gateway's models only)
            provider_models.record_stored(workspace, stream_model, request.user)
        done_frame = {
            'done': True,
            'message_id': str(assistant_msg.id),
            'conversation_id': conv_id,
            'compacted': did_compact,
            'tokens_input': assistant_msg.tokens_input,
            'tokens_output': assistant_msg.tokens_output,
            'cost_usd': float(assistant_msg.cost_usd)
            if assistant_msg.cost_usd is not None
            else None,
            'model_used': assistant_msg.model_used,
            # What the answer was allowed to consult — the honesty half of the picker:
            # `[]` when the person unticked everything, so "no sources" is visible rather
            # than indistinguishable from "the model never asked".
            **({'sources': sources_account} if sources_account is not None else {}),
        }
        # Plan artifacts, parsed only for an armed plan turn and appended LAST so every
        # pre-existing key of this frame keeps its position and its value — a client that
        # has never heard of plans reads a byte-identical frame. Mutually exclusive by
        # construction (see _artifacts_from_turn); absent entirely when there is neither.
        if mode == 'plan':
            plan_frame, questions = api._artifacts_from_turn(
                project, conversation, str(assistant_msg.id), assistant_msg.content
            )
            if plan_frame is not None:
                done_frame['plan'] = plan_frame
            elif questions is not None:
                done_frame['questions'] = questions
            miss = api._plan_miss(assistant_msg.content, plan_frame, questions)
            if miss:
                done_frame['shape_miss'] = {'mode': 'plan', 'reason': miss, 'model': stream_model}
        elif review is not None:
            done_frame.update(chat_review.artifacts(review, assistant_msg, stream_model))
        if 'shape_miss' in done_frame:
            # The frame is gone after a reload; the row keeps why no card came with it.
            assistant_msg.shape_miss = done_frame['shape_miss']
            assistant_msg.save(update_fields=['shape_miss'])
        yield f'data: {json.dumps(done_frame)}\n\n'

    def stoppable():
        # Stop on this computer raises `Stopped` or closes the turn; hosted, the aborted
        # request closes it. Either way, before the reply is written, the question keeps
        # that it was stopped.
        try:
            chat_detach.heed()  # stopped before its thread started: run nothing
            yield from generate()
        except (chat_detach.Stopped, GeneratorExit):
            if answered is None:
                user_message.stopped = True
                user_message.save(update_fields=['stopped'])
            raise

    # The subscription turn already says one delta a round; the two loops above replay.
    replayed = not sub and chat_detach.here(project)
    frames = api._round_deltas(stoppable()) if replayed else stoppable()
    # A turn on this computer: the turn runs to its end and is saved whether or not the
    # app is still reading (`chat_detach`). Everywhere else it ends with the request.
    return chat_detach.respond(frames, project=project, conversation=conv_id, slot=slot)
