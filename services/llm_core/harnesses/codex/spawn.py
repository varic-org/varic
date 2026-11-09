"""The codex SUBPROCESS loop — spawn, stream, teardown — as a mixin on `CodexRunner`.

Split out of `codex_call.py` under the 500-line ratchet (it reached 522 when C3 wrote down
why the image spill is now gated), at the seam the file already drew for itself: everything
above it decides WHAT to run (the two public turn shapes, prompt/attachment shaping, the
credential), and everything here runs it. There is exactly one process loop and both public
methods share it, so this is one domain, not half a list.

A MIXIN rather than free functions because these are methods on a class whose public
signatures are frozen by a parity contract (`tests/test_codex_runner_contract.py`); a base
class keeps `self._project` / `self._effort` / `self._turn_ceiling_s` resolving exactly as
they did in the single class body, so the diff reads "code moved" and nothing else.

LEAF, by the rulebook's rule: it imports nothing from its own family except the late-bound
view. `codex_call` imports THIS module by value — a base class has to be resolved when the
class statement runs — and that direction is safe: `codex_runner` imports `codex_call`,
`codex_call` imports this, this imports only `codex_ns`.

Every module-level name it touches (`subprocess`, `tempfile`, `os`, `time`, `queue`,
`threading`, `shutil`, `base64`, `agent_sdk`, `codex_env`, the event helpers) is reached
through `cx`, the late-bound view of `codex_runner`. That is not style: the suites patch
through the parent (`mock.patch.object(codex_runner.subprocess, 'Popen', ...)`,
`mock.patch.object(codex_runner.codex_env, 'prepare_codex_home', ...)`, and
`agent_sdk.COMPLETION_TOTAL_S` rebound by assignment in `test_preview_timeout`), and a
by-value import here would freeze those names — the test would keep passing while pinning
nothing, which is how 5 of the first 12 splits in this repo went wrong.
"""

from .env import CODEX_OFF
from .ns import cx

# Filename extension per image media type, for the `-i` spill. Codex reads the type
# off the NAME, so this table is correctness, not tidiness. Mirrors the runner's
# mark_assets._EXT_BY_TYPE. Lives here with its one
# consumer, `_call`.
#
# There is deliberately NO .png fallback:
# `_compose` announce-drops a type that is not in here, so an unknown one never
# reaches the spill. Guessing `.png` handed codex non-PNG bytes under a .png name —
# a corrupt attachment it answers about anyway, with nobody told.
_IMAGE_EXT_BY_TYPE = {
    'image/png': '.png',
    'image/jpeg': '.jpg',
    'image/webp': '.webp',
    'image/gif': '.gif',
}


#: How long one call into a runtime that owns its tools may take: a cold image build, or a
#: permission card waiting on the person.
OWNED_TOOL_TIMEOUT_S = 3600


class CodexSpawnMixin:
    """`CodexRunner`'s subprocess half. Never instantiated on its own."""

    # ── the one subprocess loop both public methods share ────────────────────
    def _call(
        self,
        *,
        model,
        prompt,
        images,
        sandbox_args,
        workdir,
        total_s,
        tool_call_cap,
        on_status,
        on_progress,
        completion,
        on_delta=None,
        sources=None,
        database=None,
        outputs=None,
    ):
        auth_json = self._resolve_auth()
        # varic's own stdio MCP server for THIS turn, or None. BEFORE the jail, because
        # `mount` raises for a workflow runtime (it says why) and a raise between the two
        # would leave a jail nobody removes.
        proxy = (
            cx.stdio_proxy.mount(sources, database, outputs)
            if sources is not None
            or (database is not None and database.any())
            or outputs is not None
            else None
        )
        jail = cx.tempfile.mkdtemp(prefix='varic-codex-')
        proc = None
        reader_thread = None
        try:
            if auth_json:
                cx.codex_env.prepare_codex_home(jail, auth_json=auth_json)
            env = cx.codex_env.codex_child_env(cx.os.environ, jail)
            # The mirrored allowlist passes OPENAI_BASE_URL through (the runner
            # side wants it), but here an ambient value on a shared box would
            # redirect the project's ChatGPT subscription credential to an
            # arbitrary endpoint — never inherit it into the orchestrator's child.
            env.pop('OPENAI_BASE_URL', None)
            if not auth_json:
                # Ambient dev mode: point at the developer's real login. A token
                # refresh lands in the real ~/.codex/auth.json, so no writeback.
                env['CODEX_HOME'] = cx.os.path.join(cx.os.path.expanduser('~'), '.codex')

            image_paths = []
            for i, block in enumerate(images):
                # The EXTENSION MUST MATCH THE BYTES: codex sniffs the attachment by
                # filename, so a JPEG written as att-0.png is a corrupt PNG to it. The
                # runner's own rail already maps media types to extensions
                # (mark_assets._EXT_BY_TYPE) — same table, same reason.
                #
                # A bare KeyError, not a guessed `.png` and not a raise with a message:
                # `_compose` only lets known types through, so an unknown one HERE is a
                # broken internal contract, not user input. Validating it twice would
                # invite the drop notice to rot (the branch that announces is the branch
                # that must decide).
                ext = cx._IMAGE_EXT_BY_TYPE[(block.get('source') or {}).get('media_type') or '']
                path = cx.os.path.join(jail, f'att-{i}{ext}')
                with open(path, 'wb') as f:
                    f.write(cx.base64.b64decode(block['source']['data']))
                image_paths.append(path)

            argv = [
                'codex',
                'exec',
                '--strict-config',
                '--json',
                '--skip-git-repo-check',
                '--ephemeral',
            ]
            argv += ['-m', cx._catalog.vendor_model(model)]
            argv += sandbox_args
            # Ambient-instruction suppression, same pins as runtime_codex.build_cmd:
            # a hostile repo's AGENTS.md steers the model (verified live); zeroing
            # the instruction budget + --ignore-rules is the mechanism that works.
            argv += [
                '-c',
                'project_doc_max_bytes=0',
                '--ignore-rules',
                '-c',
                'tools.web_search=false',
            ]
            argv += [x for f in CODEX_OFF for x in ('-c', f'features.{f}=false')]
            if proxy is not None:
                # PER-TURN `-c` OVERRIDES, never a config file. Writing the mount into
                # CODEX_HOME/config.toml would reach the person's own ~/.codex on the
                # ambient-auth path (where CODEX_HOME is their real one, not the jail), and
                # a source mount that outlives the turn is a source mount nobody asked for.
                # The values are JSON — a JSON string and a JSON array of strings are both
                # valid TOML — and they carry a path on disk and nothing else: the proxy is
                # varic's client, so no connection's token is on this command line.
                command = proxy.command
                argv += [
                    '-c',
                    f'mcp_servers.{cx.stdio_proxy.SERVER_NAME}.command={cx.json.dumps(command[0])}',
                    '-c',
                    f'mcp_servers.{cx.stdio_proxy.SERVER_NAME}.args={cx.json.dumps(command[1:])}',
                ]
            base_url = (getattr(self._project, 'base_urls', None) or {}).get('openai') or ''
            if base_url:
                # A box under Varic's LLM proxy (R435): the credential is a job token that is
                # good only there. As a `-c` override, never the OPENAI_BASE_URL env var:
                # codex 0.144.5 ignores that one and sent a job token to api.openai.com.
                argv += ['-c', f'openai_base_url={cx.json.dumps(base_url)}']
            if cx.stdio_proxy.owns_its_tools(sources):
                # A runtime that IS the turn's tool surface (setup's shell): codex's own
                # shell is switched off, so every command goes through that runtime's
                # classifier, permission cards and OS sandbox -- one it ran itself would
                # pass none of them. And a call may take as long as a build, or as long as
                # a person takes to answer a card, so the default tool timeout is lifted.
                argv += [
                    '-c',
                    'features.shell_tool=false',
                    '-c',
                    'features.unified_exec=false',
                    '-c',
                    f'mcp_servers.{cx.stdio_proxy.SERVER_NAME}.tool_timeout_sec={OWNED_TOOL_TIMEOUT_S}',
                    # `codex exec` has nobody to ask, so an MCP call waiting on its own
                    # approval prompt is cancelled ("user cancelled MCP tool call" -- seen
                    # live on 0.144.5). The yes belongs to the runtime behind the tool,
                    # which asks the person itself; codex's own prompt is pre-answered.
                    '-c',
                    f'mcp_servers.{cx.stdio_proxy.SERVER_NAME}.default_tools_approval_mode="approve"',
                ]
            # FB-19 round 2: per-turn reasoning effort, same wire shape as the
            # runner's runtime_codex. Already ladder-validated in get_runner.
            if self._effort:
                argv += ['-c', f'model_reasoning_effort="{self._effort}"']
            for p in image_paths:
                argv += ['-i', p]
            # The literal `--` is MANDATORY (CODEX_FACTS §2): -i/--image is
            # variadic and EATS the prompt as a second image path without it.
            # Text-only tests all pass without this; the first user screenshot
            # breaks. Never remove.
            argv += ['--', prompt]

            # stdin CLOSED always: an inherited stdin makes `codex exec` hang
            # waiting for piped input ("Reading additional input from stdin...").
            proc = cx.subprocess.Popen(
                argv,
                stdin=cx.subprocess.DEVNULL,
                stdout=cx.subprocess.PIPE,
                stderr=cx.subprocess.STDOUT,
                # encoding pinned: text=True alone follows the
                # locale, and a non-UTF-8 box would raise
                # UnicodeDecodeError inside the reader thread.
                text=True,
                encoding='utf-8',
                errors='replace',
                bufsize=1,
                env=env,
                cwd=workdir,
            )

            # Reader thread + queue so the consuming loop can enforce the total
            # ceiling with q.get(timeout=...) instead of blocking on a pipe read.
            q = cx.queue.Queue()

            reader_error = []

            def _read():
                # A reader failure must be DISTINGUISHABLE from clean EOF: with a
                # bare finally, a decode/IO error mid-stream truncated silently and
                # a successful paid run misreported as 'codex produced no output'.
                try:
                    for line in iter(proc.stdout.readline, ''):
                        q.put(line)
                except Exception as exc:  # noqa: BLE001 — surfaced below
                    reader_error.append(exc)
                finally:
                    q.put(None)

            reader_thread = cx.threading.Thread(target=_read, daemon=True)
            reader_thread.start()

            stream = cx.CodexStream()
            # Local usage report (Option A): {tally_key: count}, mirroring the Claude
            # path's tally — keys are codex's own vocabulary (apply_patch, web_search,
            # an mcp_tool_call's tool name, or run_command sub-classified into
            # run_command:read / run_command:write by classify_command below).
            tool_calls: dict[str, int] = {}
            # The CLI's own human-readable notices (stderr is merged into stdout)
            # — the only stdout text trustworthy enough to classify a failure.
            # JSONL lines carry item payloads that embed REPO CONTENT (a model's
            # grep/cat over the customer's code), and a repo that mentions
            # "billing"/"403" must never be misread as an expired sign-in.
            notices = []
            started = cx.time.monotonic()
            activity = 0
            last_chars = 0
            # cap 0 means NO tool calls tolerated (hard stop at the first),
            # never "unbounded" — `if tool_call_cap` inverted that for 0.
            hard_cap = (
                None
                if tool_call_cap is None
                else max(tool_call_cap * cx._CAP_RUNAWAY_MULTIPLIER, 1)
            )
            # total_s=None (run_turn) means UNBOUNDED, matching Claude's agentic
            # path — see run_turn/run_completion docstrings for the why.
            deadline = started + total_s if total_s else None
            while True:
                timeout = None
                if deadline is not None:
                    timeout = deadline - cx.time.monotonic()
                    if timeout <= 0:
                        raise self._timeout(proc, model, total_s, started)
                try:
                    line = q.get(timeout=timeout)
                except cx.queue.Empty:
                    raise self._timeout(proc, model, total_s, started)
                if line is None:
                    break
                if not line.lstrip().startswith('{'):
                    notices.append(line)
                for kind, payload in stream.feed(line):
                    if kind == 'status':
                        name, tool_input = payload
                        if name in ('run_command', 'apply_patch'):
                            activity += 1
                            if hard_cap is not None and activity > hard_cap:
                                # The final text only arrives at the END, so a
                                # mid-turn kill has no partial answer. Raising is
                                # the only honest outcome — returning '' would
                                # persist an empty assistant message.
                                proc.kill()
                                # ...and the trace says WHY, in the one vocabulary
                                # the chat pane already renders. Claude emits
                                # `cap_notice` when its per-call deny fires; codex
                                # has no deny channel, so this hard stop is the
                                # bound the user actually hit, and until now it
                                # produced no cap frame at all — a turn truncated
                                # by our own budget looked like a bare failure.
                                # `stopped_after` is what keeps the rendered
                                # sentence honest (chat_turn._tool_status_text):
                                # nothing was answered here. Gated on the chat
                                # opt-in for the same reason as agent_sdk's.
                                if self._tool_results and on_status is not None:
                                    on_status(
                                        'cap_notice',
                                        {'cap': tool_call_cap, 'stopped_after': activity},
                                    )
                                raise RuntimeError(
                                    f'codex exceeded the tool budget (cap '
                                    f'{tool_call_cap}; killed after {activity} '
                                    f'tool starts) — the cap is advisory-only '
                                    f'on codex, so the hard stop is the process '
                                    f'kill'
                                )
                        # Sub-classify run_command by its ACTUAL command (cat/grep/ls-shaped
                        # exploration vs everything else) — codex has no separate read tool,
                        # so without this every run_command tallies as "action" and a
                        # pure-exploration Codex turn misreports as 100% action. on_status
                        # below is UNCHANGED (still the bare 'run_command') — chat._tool_status_text
                        # switches on that exact name; only the TALLY key is sub-classified.
                        tally_name = (
                            cx.classify_command(tool_input.get('command', ''))
                            if name == 'run_command'
                            else name
                        )[: cx._TALLY_KEY_MAX]
                        tool_calls[tally_name] = tool_calls.get(tally_name, 0) + 1
                        if on_status is not None:
                            on_status(name, tool_input)
                    elif kind == 'message' and on_delta is not None:
                        # One completed agent_message = one round of codex's own
                        # loop — the honest delta granularity (module docstring).
                        # turn_text() '\n\n'-joins these same messages, so the
                        # deltas sum exactly to the returned text.
                        on_delta(payload)
                if on_progress is not None and stream.chars > last_chars:
                    last_chars = stream.chars
                    on_progress(cx.time.monotonic() - started, stream.chars)

            try:
                proc.wait(timeout=30)
            except cx.subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)

            # ONE VENDOR, ONE COPY, ONE VARIABLE. The error-event gate below and the
            # answer-body gate inside `turn_result` both raise `AuthExpired`, and all
            # three vendor constants are that same type — so two spellings here would
            # tell a Codex user to reconnect a Claude subscription on one path and not
            # the other, with nothing type-level able to see it.
            auth_copy = cx.agent_sdk.AUTH_EXPIRED_MESSAGE_CODEX
            if stream.failure or proc.returncode != 0:
                # Classify from TRUSTWORTHY text only: the turn.failed message,
                # else the CLI's own notices — NEVER the full transcript (repo
                # content in item payloads matches the auth regex). A death with
                # neither still names the exit code instead of guessing.
                kind, message = cx.codex_env.classify_codex_failure(
                    stream.failure
                    or ''.join(notices)
                    or f'codex exited with code {proc.returncode}'
                )
                if kind == 'auth':
                    # Codex-branded copy, raised as the shared type so every
                    # caller's isinstance(AuthExpired) branch (no-retry,
                    # friendly panel) works unchanged. Raw reason → local log.
                    cx._log.warning(
                        'codex run failed with an auth-shaped error (model=%s): %s',
                        model,
                        message[:300],
                    )
                    raise cx.agent_sdk.AuthExpired(auth_copy)
                raise RuntimeError(message)

            # A READER FAILURE INVALIDATES THE WHOLE TURN, not just an empty one. Nested
            # inside `if not text` it only fired when the stream died before any text arrived; a stream that
            # died HALFWAY, leaving real partial text and a clean exit, was returned as
            # SUCCESS. The user then got a truncated answer with nothing saying so —
            # exactly what the comment below says must never happen on a paid run.
            if reader_error:
                raise RuntimeError(f'codex output stream failed mid-read: {reader_error[0]!r}')
            text = stream.completion_text() if completion else stream.turn_text()
            if not text:
                # Empty text + clean exit is a defect, never an answer — a silent empty
                # TurnResult persists as a blank assistant message.
                raise RuntimeError('codex produced no output')
            tin, tout = stream.tokens()
            # Through `turn_result`, not `TurnResult`: the CLI does not raise on a dead
            # credential, it answers WITH the 401, and that seam is where the refusal is
            # noticed (and suppressed when the turn made real tool calls).
            return cx.agent_sdk.turn_result(
                [text], tin, tout, stream.cached_input(), tool_calls, auth_message=auth_copy
            )
        finally:
            # The proxy dies with the turn: its socket and the 0700 directory holding it are
            # removed here, on every path including failure, so a finished turn leaves no
            # door onto this project's sources.
            if proxy is not None:
                proxy.close()
            # Reap the subprocess and the reader whatever happened above.
            if proc is not None and proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait(timeout=5)
                except Exception:  # noqa: BLE001 — teardown is best-effort
                    pass
            if reader_thread is not None:
                reader_thread.join(timeout=5)
            if auth_json and self._project is not None:
                # Codex refreshes ChatGPT tokens by rewriting auth.json in place;
                # a refresh that dies with the throwaway jail signs the user out
                # in ~days. Persist the post-run blob back onto the project.
                after = cx.codex_env.codex_auth_after(jail)
                if after and after != auth_json:
                    self._project.codex_auth = after
            cx.shutil.rmtree(jail, ignore_errors=True)

    def _timeout(self, proc, model, total_s, started):
        """Kill + build the ceiling TimeoutError (the caller raises it). The copy
        deliberately does NOT claim "no output progress" — a tool-free codex run
        is silent by design, so lack of output is not evidence of a stall."""
        proc.kill()
        cx._log.warning(
            'codex run exceeded the total ceiling (model=%s): %.0fs elapsed',
            model,
            cx.time.monotonic() - started,
        )
        return TimeoutError(f'codex run exceeded the total ceiling ({total_s}s)')
