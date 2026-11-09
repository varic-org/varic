"""Claude Code runtime adapter (Slice 1, docs/private/QM_SLICE_1_RUNTIME_SEAM.md).

The current runner behaviour moved behind the seam VERBATIM — flag construction,
streaming echo, timeout semantics, metric extraction and result classification are
byte-for-byte what the 11 spawn sites in main.py did inline. Zero behaviour change
is the point: this file is verifiable against existing runs.

Two execution modes, preserving the two shapes the call sites actually had:
  - stream mode (Popen): echo each line to stdout as it arrives (the journal tee
    in main.py captures it), collect lines, then wait(timeout). NOTE the loop
    blocks on readline until EOF — wait's timeout only bites after stdout closes.
    That is today's semantics; do not "fix" it here.
  - capture mode (subprocess.run): no echo, hard timeout kills the child.

subprocess is always used via attribute lookup (subprocess.Popen / subprocess.run)
so existing tests that patch `runner.main.subprocess.*` — the same module object —
keep intercepting spawns made here.
"""

import json
import re
import shutil
import subprocess

try:
    from .. import auth_detect as _auth_detect
    from .. import model_catalog_gen as _catalog
    from .. import runtime as _runtime  # noqa: F401  # imported as runner.runtime.claude
    from . import supervise
except ImportError:  # imported flat from services/runner/
    import auth_detect as _auth_detect
    import model_catalog_gen as _catalog
    import runtime as _runtime
    from runtime import supervise

RuntimeResult = _runtime.RuntimeResult

# Union of the CATALOG's claude ladders — the FALLBACK accept-set for
# uncataloged model ids only; cataloged models gate on their own row's ladder
# in build_cmd (FB-19 round 2: the claude CLI has a real `--effort` flag with
# per-model acceptance — mirror of runtime_codex._EFFORT_LEVELS).
_EFFORT_LEVELS = frozenset(
    level
    for m in _catalog.MODEL_CATALOG
    if m.get('dialect') == 'claude'
    for level in m.get('reasoning_levels') or ()
)

PROFILE = _runtime.RuntimeProfile(
    id='claude',
    control_transport='cli-stream-json',
    # 'reasoning-effort' restored (FB-19 round 2): the claude CLI supports
    # `--effort <level>` per call; which levels a MODEL accepts lives on its
    # catalog row's reasoning_levels — the profile flag only says the runtime
    # can carry one.
    # 'llm-proxy': the CLI honours ANTHROPIC_BASE_URL (passed through the jail), so a box
    # job reaches its model through Varic with a job token (R435).
    # 'stdin-prompt': `claude -p` with no prompt argument reads it from stdin.
    capabilities=frozenset(
        {
            'tool-restriction',
            'cost-reporting',
            'images',
            'fast-mode',
            'reasoning-effort',
            'llm-proxy',
            'stdin-prompt',
        }
    ),
)


def extract_run_metrics(text: str) -> dict:
    """Pull cost/turns/token counts from a claude stream-json run's `result` event.
    Pure parsing of the API's own usage numbers — no model call involved.
    (Moved verbatim from main._extract_run_metrics.)"""
    result_line = ''
    for line in text.splitlines():
        if '"type":"result"' in line:
            result_line = line
            break

    def _num(pat, cast):
        m = re.search(pat, result_line)
        if not m:
            return None
        try:
            return cast(m.group(1))
        except ValueError:
            return None

    return {
        'cost_usd': _num(r'"total_cost_usd":([0-9.]+)', float) or 0.0,
        'turns': _num(r'"num_turns":(\d+)', int),
        'input_tokens': _num(r'"input_tokens":(\d+)', int),
        'output_tokens': _num(r'"output_tokens":(\d+)', int),
        'cache_read': _num(r'"cache_read_input_tokens":(\d+)', int),
        'cache_write': _num(r'"cache_creation_input_tokens":(\d+)', int),
    }


def classify_result_event(lines: list) -> tuple:
    """Classify the claude CLI's terminal `result` event into (error_kind, error_message).
    Returns ('', '') on a clean finish or when no result event is present.

    Scans from the END and requires the parsed event's type to actually be 'result':
    an assistant/tool event whose TEXT merely contains '"type":"result"' must not be
    mistaken for the terminal event, and when several result events appear (in-session
    retries) the LAST one is the authoritative outcome.
    (Moved verbatim from main._classify_result_event.)"""
    event = None
    for line in reversed(lines):
        if '"type":"result"' not in line:
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict) and parsed.get('type') == 'result':
            event = parsed
            break
    if event is None:
        return '', ''

    if not event.get('is_error'):
        return '', ''

    result_text = str(event.get('result') or '')
    api_status = event.get('api_error_status')

    # Older CLIs may omit api_error_status — an is_error with auth-looking result
    # text classifies the same as an explicit 401/403.
    auth_like = api_status in (401, 403) or bool(
        re.search(
            r'invalid[^.]{0,30}key|expired[^.]{0,30}key|authentication[_ ]?(failed|error)|unauthorized',
            result_text,
            re.IGNORECASE,
        )
    )
    status_part = f' ({api_status})' if api_status else ''

    if auth_like:
        return 'infra', (
            f'Anthropic rejected the API key{status_part} — fix the key in '
            f'project settings. CLI said: {result_text[:300]}'
        )
    http_part = f' (HTTP {api_status})' if api_status else ''
    return 'infra', f'Claude CLI run failed{http_part}: {result_text[:300]}'


def _reply_and_tool_use(lines: list) -> tuple:
    """(the assistant's own prose, whether the stream called a tool) out of one claude run.

    The prose is the terminal `result` string when the CLI reported one — that IS the
    answer — and falls back to the joined assistant text items when it did not, so a stream
    cut short before its result event is still readable."""
    texts, result, tool_used = [], '', False
    for line in lines or []:
        try:
            evt = json.loads(line)
        except (TypeError, ValueError):
            continue
        if not isinstance(evt, dict):
            continue
        if evt.get('type') == 'result' and isinstance(evt.get('result'), str):
            result = evt['result']
        msg = evt.get('message')
        content = msg.get('content') if isinstance(msg, dict) else None
        for item in content if isinstance(content, list) else ():
            if not isinstance(item, dict):
                continue
            if item.get('type') == 'tool_use':
                tool_used = True
            elif item.get('type') == 'text' and isinstance(item.get('text'), str):
                texts.append(item['text'])
    return (result or '\n'.join(texts)).strip(), tool_used


def classify_worker_result_event(lines: list) -> tuple:
    """`classify_result_event` PLUS the 401 the CLI answered with instead of raising.

    Wired at ONE caller — main._classify_stream_failure's claude branch — because that is
    the one place whose question is "did the agent really run?". The CLI exits 0 on a dead
    credential, `is_error` is false, and the refusal arrives as the assistant's answer, so
    the shared classifier calls that stream clean (correctly, for what it reads) and
    `_parse_worker_result` reports the ticket BLOCKED with `agent: no changes produced`.
    The board says the agent looked and found nothing to do. It never ran.

    THE GUARDS: zero `tool_use` events AND no `<<<RESULT>>>` marker ⇒ may classify; either
    one present ⇒ suppress. Same shape as `tool_calls > 0` in the other service's
    `turn_result` and as `review_gate`'s `<<<ISSUES>>>` suppressor — protocol evidence,
    suppress-only, unforgeable by a dead credential whose refusal IS the whole reply and
    which therefore emits neither. It is what makes a false positive harmless BY
    CONSTRUCTION: the destructive branch downstream (`_parse_worker_result` refusing
    commit-on-behalf, leaving the agent's edits on disk for `_reset_tree()` to destroy)
    requires Write/Edit calls to have happened, and those ARE `tool_use` events. The one
    branch that can lose work is the one where the sniff is disarmed. It is suppress-only
    for the TEXT sniff alone: an explicit `is_error` + 401 is not a judgement call and still
    wins, which is coverage test_worker_result.py already has.

    WHY THE MARKER TOO, when the tool guard already covers the destructive branch. It does
    — a dirty tree with zero `tool_use` is not producible — but the NON-destructive false
    positive is not free either. A worker that legitimately did nothing (`BLOCKED`, or an
    already-satisfied ticket) and whose prose happens to LEAD with auth vocabulary made
    zero tool calls, so the sniff was armed, and a false 'infra' makes
    `_retry_blocked_ticket` fail-fast (`main.py:2996`) — spending both retries of a doable
    ticket on a diagnosis nobody checked, which is the failure the retry ladder exists to
    prevent. `_extract_marker_json` computes exactly this evidence one frame up.

    'infra', never 'auth': `_parse_worker_result` tests `== 'infra'` and rewrites anything
    else to ('agent', 'no changes produced'), DISCARDING the message. The codex and pi
    branches of the same seam already fold to 'infra' for exactly this reason. The
    distinction survives in the message, which is where they keep it too."""
    kind, message = classify_result_event(lines)
    if kind:
        return kind, message
    reply, tool_used = _reply_and_tool_use(lines)
    if tool_used or '<<<RESULT>>>' in reply or not _auth_detect.detect_auth_failure(reply):
        return '', ''
    return 'infra', (
        'the model answered with a credential failure instead of doing the work — '
        f'reconnect this project’s sign-in for this model. It said: {reply[:200]}'
    )


def extract_claude_text(lines: list) -> str:
    """The assistant's TEXT out of `--output-format stream-json`: every assistant message's
    text items, then the terminal `result` string unless it only repeats the last one (read
    twice, the fast path would apply its edits twice). '' when nothing parses, so a caller can
    fall back to the raw output."""
    texts, result = [], ''
    for line in ''.join(lines or []).splitlines():
        try:
            evt = json.loads(line.strip() or 'null')
        except ValueError:
            continue
        if not isinstance(evt, dict):
            continue
        msg = evt.get('message')
        content = msg.get('content') if isinstance(msg, dict) else None
        if isinstance(content, list):
            texts += [
                i['text']
                for i in content
                if isinstance(i, dict)
                and i.get('type') == 'text'
                and isinstance(i.get('text'), str)
            ]
        elif evt.get('type') == 'result' and isinstance(evt.get('result'), str):
            result = evt['result']
    if result and (not texts or texts[-1].strip() != result.strip()):
        texts.append(result)
    return '\n'.join(texts).strip()


class ClaudeRuntime:
    profile = PROFILE

    @staticmethod
    def classify_stream_failure(lines):
        """The seam: ask the runtime, never the dialect id."""
        return classify_stream_failure(lines)

    @staticmethod
    def assistant_text(lines):
        return extract_claude_text(lines)

    @staticmethod
    def metrics(lines, model=None):  # noqa: ARG004 -- the CLI reports its own dollars
        return extract_run_metrics(''.join(lines or []))

    def __init__(self, binary: str = 'claude'):
        self.binary = binary

    def available(self) -> bool:
        return shutil.which(self.binary) is not None

    def build_cmd(
        self,
        *,
        prompt=None,
        model=None,
        tools=None,
        output='stream-json',
        ambient_flag=None,
        system_prompt_append=None,
        skip_permissions=True,
        effort=None,
    ) -> list:
        """Argv for one claude call. Flag semantics preserved from the inline sites:
        tools=None → all tools; tools='' → none; tools='Read,Grep,Glob' → allowlist.
        prompt=None → the caller feeds the prompt on stdin (`claude -p` reads it).
        output: 'stream-json' (adds --verbose), 'text', or None (CLI default).
        effort (FB-19 round 2): `--effort <level>`, gated on the model's OWN
        catalog ladder — another row's level must not leak onto this model's
        wire; uncataloged ids fall back to the union of claude-dialect ladders.
        Off-ladder/unknown values silently degrade to no flag, never a crash
        (same contract as runtime_codex.build_cmd)."""
        cmd = [self.binary, '-p']
        if prompt is not None:
            cmd.append(prompt)
        if model:
            cmd += ['--model', _catalog.vendor_model(model)]
        if effort is not None:
            if model in _catalog.MODEL_IDS:
                allowed = set(_catalog.reasoning_levels(model))
            else:
                allowed = _EFFORT_LEVELS
            if effort in allowed:
                cmd += ['--effort', effort]
        if ambient_flag:
            cmd.append(ambient_flag)
        if tools is not None:
            cmd += ['--tools', tools]
        if output == 'stream-json':
            cmd += ['--output-format', 'stream-json', '--verbose']
        elif output:
            cmd += ['--output-format', output]
        if skip_permissions:
            cmd.append('--dangerously-skip-permissions')
        if system_prompt_append:
            cmd += ['--append-system-prompt', system_prompt_append]
        return cmd

    def run(
        self,
        *,
        prompt=None,
        model=None,
        cwd=None,
        env=None,
        tools=None,
        output='stream-json',
        timeout=None,
        stdin_input=None,
        ambient_flag=None,
        system_prompt_append=None,
        skip_permissions=True,
        effort=None,
        stream=True,
    ) -> RuntimeResult:
        """Execute one claude call. Exceptions propagate exactly as before the seam:
        subprocess.TimeoutExpired (child killed first), OSError from spawn — the
        call sites' existing handlers stay authoritative for what they mean."""
        cmd = self.build_cmd(
            prompt=prompt,
            model=model,
            tools=tools,
            output=output,
            ambient_flag=ambient_flag,
            system_prompt_append=system_prompt_append,
            skip_permissions=skip_permissions,
            effort=effort,
        )
        if stream:
            lines, proc = supervise.stream(
                cmd, timeout=timeout, what='the claude CLI', env=env, cwd=cwd
            )
            return self._result(lines, proc.returncode)
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            env=env,
            cwd=cwd,
            timeout=timeout,
            input=stdin_input,
        )
        return self._result((proc.stdout or '').splitlines(keepends=True), proc.returncode)

    def _result(self, lines: list, exit_code) -> RuntimeResult:
        text = ''.join(lines)
        metrics = extract_run_metrics(text)
        error_kind, error_message = classify_result_event(lines)
        cost = metrics.get('cost_usd')
        return RuntimeResult(
            lines=lines,
            exit_code=exit_code if exit_code is not None else -1,
            usage={
                'input_tokens': metrics.get('input_tokens'),
                'output_tokens': metrics.get('output_tokens'),
                'cache_read': metrics.get('cache_read'),
                'cache_write': metrics.get('cache_write'),
            },
            turns=metrics.get('turns'),
            # 0.0 from a subscription run means "not reported", which the seam
            # spells None; api-key runs report real (possibly fractional) dollars.
            cost_usd=cost if cost else None,
            status='error' if (error_kind or (exit_code or 0) != 0) else 'ok',
            error_kind=error_kind,
            error_message=error_message,
        )


RUNTIME = ClaudeRuntime()
_runtime.register_runtime(RUNTIME)


def classify_stream_failure(lines):
    """Did the agent really run? — read off a claude stream.

    Lifted out of main._classify_stream_failure (2026-09-06) so that no caller
    branches on a dialect id; the body below is unchanged.
    """
    # The WIDER classifier, here and nowhere else: this is the one caller whose
    # question is "did the agent really run?", and the CLI answers a dead credential
    # with the 401 instead of raising — a stream the shared constructor calls clean.
    return classify_worker_result_event(lines)
