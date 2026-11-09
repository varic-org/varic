"""`CodexRunner` — the Runner-contract driver: what to run, and on whose credential.

The class only; the module docstring that explains WHY it is shaped this way (frozen
signatures, credential law, streaming honesty) stays on `codex_runner`, which is
still the family's import surface. Everything the family binds is reached through
`codex_ns.cx` — see that module's docstring.

The SUBPROCESS half — `_call` and `_timeout`, the one loop both public methods share —
moved to `codex_spawn.CodexSpawnMixin` when this file crossed the 500-line ceiling. The
split is at the seam the file already drew: what to run, and running it.
"""

import json

from .ns import cx
from .spawn import CodexSpawnMixin


class CodexRunner(CodexSpawnMixin):
    """Drives `codex exec --json` for one turn. `project` (the store.Project) is
    bound at construction — the frozen signatures leave no argument slot for it.
    `effort` (FB-19 round 2) rides the same seam for the same reason: get_runner
    validates it against the model's catalog ladder before construction, so a
    non-None value here is always one the model accepts.

    `turn_ceiling_s` (live chat pipe): wall-clock ceiling on ONE run_turn. None
    (every non-chat consumer) keeps the historical unbounded behavior.

    `tool_results` (live chat pipe): the SAME opt-in the Claude runner takes, and
    it rides the constructor for the same frozen-signature reason. Here it gates
    exactly one thing — the `cap_notice` frame the runaway stop emits — because
    that is the only reserved chat-name this driver's own loop can produce. The
    gate is not optional: `cap_notice` is chat vocabulary, and preview's
    agent-edit collector appends every (name, arg) it is handed. (The image-drop
    `tool_result` in `_compose` is deliberately NOT gated: preview is its
    intended audience — that is what C4 fixed.)"""

    def __init__(self, project=None, effort=None, turn_ceiling_s=None, tool_results=False):
        self._project = project
        self._effort = effort
        self._turn_ceiling_s = turn_ceiling_s
        self._tool_results = tool_results

    def run_turn(
        self,
        prompt,
        system,
        model,
        project_root,
        tool_call_cap,
        cap_message,
        on_status,
        on_delta,
        oauth_token=None,
        attachments=None,
        allow_edits=False,
        sources=None,
        database=None,
        outputs=None,
    ):
        """Agentic turn on codex's NATIVE tool loop, bounded by --sandbox
        (read-only for chat/rulebook; workspace-write without network for the
        preview edit turn). Deliberately NO stall detector, matching the Claude
        path: agentic turns are legitimately long and item.started activity gives
        liveness — a stall bound would kill live work, not hung work. The only
        time bound is the constructor's turn_ceiling_s (chat arms it; everyone
        else stays unbounded).

        `on_delta` fires once per completed agent_message round (module
        docstring: real events only, never fabricated token deltas).
        `tool_call_cap` is advisory + a hard runaway stop, weaker than Claude's
        per-call deny; see _call.

        `sources` (GENERAL_CHAT_SPLIT Phase 2b): the turn's `SourcesRuntime`. codex cannot
        be handed an in-process tool server, so it is handed an MCP one — varic's own stdio
        proxy, mounted for this turn only and calling back into THIS runtime. The mount is
        in `_call`, beside the argv it becomes and the teardown that removes it.

        `database` (GENERAL_CHAT_SPLIT Phase 3): the project's connected DATABASES, as
        `integrations.database.chat_tool.Databases`. It rides the SAME socket as the
        catalog — varic's own tools travel one channel — and every query runs in the
        parent, so the read-only transaction, its rollback and the turn's account stay on
        this side exactly as the sources do."""
        if oauth_token:
            cx._warn_once(
                'oauth_token',
                'CodexRunner ignores oauth_token — it is a '
                'Claude credential, dropped (codex means codex)',
            )
        composed, image_blocks = self._compose(system, prompt, attachments, model, on_status)
        # The cap as a budget INSTRUCTION — the strongest thing codex's
        # non-interactive exec offers. cap_message MUST be framed as conditional:
        # it is written for Claude's deny hook, in the past tense, delivered at
        # call cap+1 ("You have reached the maximum number of tool calls. Output
        # the final rulebook now."). Welded into the INITIAL prompt verbatim,
        # codex obeyed it at call zero — the live scan answered in 11s with a
        # 455-char stub and no exploration, while the identical prompt WITHOUT
        # the cap message explored with 12 commands and produced a real 10.5k
        # rulebook. The model wasn't lazy; the prompt told it it was done.
        advisory = f'\n\n[tool budget] Use at most {tool_call_cap} tool/shell calls, then answer.'
        if cap_message:
            advisory += (
                ' Only if you actually hit that limit, follow this instruction: ' + cap_message
            )
        if allow_edits:
            sandbox_args = [
                '--sandbox',
                'workspace-write',
                '-c',
                'sandbox_workspace_write.network_access=false',
            ]
        else:
            sandbox_args = ['--sandbox', 'read-only']
        if project_root:
            sandbox_args += ['-C', project_root]
        return self._call(
            model=model,
            prompt=composed + advisory,
            images=image_blocks,
            sandbox_args=sandbox_args,
            workdir=project_root or None,
            total_s=self._turn_ceiling_s,
            tool_call_cap=tool_call_cap,
            on_status=on_status,
            on_delta=on_delta,
            on_progress=None,
            completion=False,
            sources=sources,
            database=database,
            outputs=outputs,
        )

    def run_completion(
        self,
        prompt,
        system,
        model,
        oauth_token=None,
        attachments=None,
        on_progress=None,
        auth_mode='subscription',
        *,
        on_status=None,
    ):
        """Tool-free completion (shell feature off, read-only sandbox). TOTAL
        ceiling only, deliberately NO stall bound: codex emits NOTHING between
        turn.started and the final item.completed on a tool-free run, so a
        stall detector can never re-arm and becomes a disguised total cap that
        kills live generations (the exact Step-0 spike bug agent_sdk's
        COMPLETION_STALL_S comment documents). `auth_mode` keeps the positional
        slot; codex ignores it (there is no hedge path here).

        `on_status` is the image-drop channel. It was documented here as "present for
        signature parity and unused" on the strength of a spill this driver was doing
        against the model's own declared capabilities (C3) — it is now a live
        announcement channel."""
        if oauth_token:
            cx._warn_once(
                'oauth_token',
                'CodexRunner ignores oauth_token — it is a '
                'Claude credential, dropped (codex means codex)',
            )
        composed, image_blocks = self._compose(system, prompt, attachments, model, on_status)
        return self._call(
            model=model,
            prompt=composed,
            images=image_blocks,
            sandbox_args=['--sandbox', 'read-only', '-c', 'features.shell_tool=false'],
            workdir=None,
            total_s=cx.agent_sdk.COMPLETION_TOTAL_S,
            tool_call_cap=None,
            on_status=None,
            on_progress=on_progress,
            completion=True,
        )

    # ── prompt/attachment shaping ────────────────────────────────────────────
    def _compose(self, system, prompt, attachments, model, on_status=None):
        """(full_prompt_text, image_blocks). `codex exec` has no system-prompt
        flag, so `system` is prepended as a delimited preamble. Attachments are
        the Claude path's content blocks (_prepare_attachments' shapes): text
        blocks inline into the prompt; image blocks return for -i spilling ONLY
        when this model's catalog row declares `images` AND their media type has
        a known file extension.

        C3 — THE REPO USED TO GIVE THREE ANSWERS FOR ONE MODEL. `runtime_codex`'s
        profile declares codex image-blind, the runner GATES on that declaration
        (`mark_assets._harness_sees_images` skips the whole screenshot rail), and
        every codex catalog row carries an empty `capabilities` list — while this
        driver spilled every block to `-i` regardless. Two planes disagreed about
        one model, so whether a user's screenshot was seen depended on which
        surface they used, and nothing anywhere said so.

        The declaration wins, and the drop is LOUD. Proving `-i` works on the pinned CLI is the
        other half of this decision and needs a real credentialed run; when that
        evidence exists, adding `images` to the codex rows in
        `services/model_catalog.json` turns the spill back on with no edit here.

        TWO DROPS, TWO REASONS, NEVER MERGED. A row without `images` and a block
        whose media type has no known extension are different facts and the user
        gets told which one happened. The second used to be no drop at all: the
        spill defaulted to `.png` for anything the table missed, and codex sniffs
        the attachment by FILENAME — so a .heic or .avif (nothing upstream of here
        validates the type; `chat_attach` checks kind, decode and size only) was
        written as att-N.png and handed over as a corrupt PNG, silently. An unknown
        type has nothing honest to write, so it is refused out loud instead. Two
        branches, one set of words.
        """
        parts = []
        if system:
            parts.append(
                '=== SYSTEM INSTRUCTIONS (harness, not user) ===\n'
                + system
                + '\n=== END SYSTEM INSTRUCTIONS ==='
            )
        parts.append(prompt or '')
        images = []
        for block in attachments or []:
            if block.get('type') == 'text':
                parts.append(block.get('text') or '')
            elif block.get('type') == 'image':
                images.append(block)
        sendable = []
        if images and 'images' in cx._catalog.capabilities(model or ''):
            unknown = []
            for block in images:
                media = (block.get('source') or {}).get('media_type') or ''
                (sendable if media in cx._IMAGE_EXT_BY_TYPE else unknown).append(block)
            if unknown:
                self._announce_drop(
                    f'{len(unknown)} image attachment(s) were not sent — '
                    f'unrecognized image type (no known file extension to write).',
                    on_status,
                    parts,
                )
        elif images:
            self._announce_drop(
                f'{len(images)} image attachment(s) were not sent — image input '
                f'is not supported on this model’s runtime.',
                on_status,
                parts,
            )
        return '\n\n'.join(p for p in parts if p), sendable

    def _announce_drop(self, note, on_status, parts):
        """One drop, three audiences: the log, the user, and the model itself."""
        cx._log.warning('CodexRunner dropped image attachment(s): %s', note)
        if on_status is not None:
            # 'tool_result' is chat's RESERVED verbatim-text channel — any other
            # name renders as "Using <name>…", i.e. the notice would arrive
            # looking like a tool call and saying nothing. Deliberate.
            on_status('tool_result', {'text': note})
        # The model is told too, so its answer cannot silently pretend to have
        # seen the picture.
        parts.append(f'[harness note] {note}')

    # ── credential ───────────────────────────────────────────────────────────
    def _resolve_auth(self):
        """The project's codex_auth blob, or '' for the ambient dev escape hatch
        — the SAME opt-in the Claude path uses (VARIC_ALLOW_AMBIENT_AUTH). No
        blob and no opt-in raises: a project runs on its OWN credential or it
        does not run. There is no fallback to any other provider's key."""
        auth_json = (getattr(self._project, 'codex_auth', '') or '').strip()
        if auth_json:
            return auth_json
        # A plain OpenAI API key is a first-class codex credential too: the jail's
        # auth.json takes {"OPENAI_API_KEY": ...} and the pinned CLI runs on it —
        # proven by a real `codex exec` run 2026-09-05. Without this, a local project
        # holding the SAME key that drives cloud and the owned loop was refused on
        # every local codex CLI stage (extract, consul votes, ...) — the asymmetry a
        # product-level E2E surfaced the same day.
        api_key = (
            (getattr(self._project, 'provider_keys', None) or {}).get('openai') or ''
        ).strip()
        if api_key:
            return json.dumps({'OPENAI_API_KEY': api_key})
        if cx.agent_sdk._allow_ambient():
            cx._warn_once(
                'ambient',
                'CodexRunner: no project Codex credential — '
                "using this machine's own ~/.codex login "
                '(VARIC_ALLOW_AMBIENT_AUTH, development only)',
            )
            return ''
        raise cx.agent_sdk.NoProjectCredential(
            'this project has no Codex connection — connect one in the project, '
            "or set VARIC_ALLOW_AMBIENT_AUTH=1 to use this machine's own "
            '~/.codex login (development only)'
        )
