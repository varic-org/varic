"""Codex CLI runtime adapter (Slice 8, docs/private/QM_SLICE_8_CODEX.md). MERGED DARK:
nothing routes here until the C1 go/no-go spike and the D12 parity gate pass;
a missing binary is a clean 'runtime unavailable', never a crash.

Transport: per-call `codex exec --json` — deliberately NOT qm's app-server
(OpenAI marks it "experimental… not supported for production workloads";
QM_SLICE_8_CODEX.md §3). Event shapes verified against the official docs
(2026-08-05, adversarial pass): thread.started / turn.started / item.* /
turn.completed{usage:{input_tokens, cached_input_tokens, output_tokens,
reasoning_output_tokens}} / turn.failed. NO dollar cost anywhere in the events —
cost is DERIVED at this seam from usage x catalog pricing (SD-3), which is why
OpenAI catalog rows carry a `pricing` block.

Ported from qm's codex-harness (MIT, verified against their production adapter):
the env jail (HOME + CODEX_HOME inside a throwaway dir, minimal passthrough),
the auth recipe (auth.json {"auth_mode": "apikey"} written 0600 into the jailed
CODEX_HOME — the key never enters the process env), and the failure-regex
taxonomy seed. The spike (infra/scripts/spike_codex.py) finishes the taxonomy
from a forced-failure corpus and answers C1–C3 before any exposure.

Known repo-side discovery gap the jail does NOT cover (verified): AGENTS.md has
no documented kill-switch and project .codex/config.toml has no project-layer
suppressor. Mitigation pending C1: `-c` outranks the project layer, so security-
relevant keys are pinned per invocation below; if C1 finds a leak we cannot
suppress, Codex ships internal/trusted-repos only (QM_SLICE_8_CODEX.md §4).
"""

import json
import os
import re
import shutil
import subprocess

try:
    from .. import model_catalog_gen as _catalog
    from .. import runtime as _runtime
    from . import supervise
except ImportError:
    import model_catalog_gen as _catalog
    import runtime as _runtime
    from runtime import supervise

RuntimeResult = _runtime.RuntimeResult

# Union of the CATALOG's codex ladders, not a hardcoded copy — a catalog edit
# that adds a level cannot be silently dropped here (FB-19). Used by build_cmd
# only as the FALLBACK for uncataloged model ids; cataloged models gate on their
# own row's ladder. Anything outside the set still degrades to "no flag", never
# a crash (the silent-degrade contract in main.py's _harness_to_config).
_EFFORT_LEVELS = frozenset(
    level
    for m in _catalog.MODEL_CATALOG
    if m.get('dialect') == 'codex'
    for level in m.get('reasoning_levels') or ()
)

PROFILE = _runtime.RuntimeProfile(
    id='codex',
    control_transport='cli-jsonl',
    # 'cost-reporting' is deliberately ABSENT — the events carry tokens only;
    # cost_usd on results here is seam-derived, and callers who care about the
    # difference can probe the profile. 'images' is declared as of 2026-09-05:
    # C3's proof ran — `codex exec -i` (proven on 0.144.5; current pin in cli_versions.env),
    # real API key, model gpt-5.6-terra (a catalog row), read a generated red/blue PNG correctly
    # ("Main color: red; top-left corner square: blue.", 11,251 tokens). The
    # catalog rows declare `images` in the same change, so all three answers
    # (row, profile, codex_call's spill) agree the other way now.
    # 'llm-proxy': `openai_base_url` in the jailed config.toml moves codex (the env var does
    # NOT, on 0.144.5) and the job token rides auth.json like any key (R435).
    capabilities=frozenset({'tool-restriction', 'reasoning-effort', 'images', 'llm-proxy'}),
)

# codex features every turn switches off: a fresh CODEX_HOME otherwise git-clones the plugin
# marketplace in the background (the clone outlives the turn, seen on 0.156.1), and the model
# gets only the tools varic grants. A copy of llm_core's (lockstep test).
CODEX_OFF = (
    'plugins',
    'remote_plugin',
    'apps',
    'browser_use',
    'computer_use',
    'in_app_browser',
    'tool_suggest',
    'skill_search',
    'multi_agent',
    'image_generation',
    'goals',
)

# qm's CODEX_ENV_PASSTHROUGH minus the credential vars: auth travels as a file
# inside the jailed CODEX_HOME (below), never the env. OPENAI_BASE_URL stays for older
# builds; 0.144.5 ignores it, which is why a box job's base URL goes in config.toml.
CODEX_ENV_PASSTHROUGH = (
    'PATH',
    'TMPDIR',
    'LANG',
    'LC_ALL',
    'SSL_CERT_FILE',
    'SSL_CERT_DIR',
    'NODE_EXTRA_CA_CERTS',
    'HTTP_PROXY',
    'HTTPS_PROXY',
    'NO_PROXY',
    'ALL_PROXY',
    'OPENAI_BASE_URL',
)

# Terminal-failure pattern, ported from qm's CODEX_NON_RETRYABLE_PATTERN — the
# skeleton; the spike's forced-failure corpus is the spec that finishes it.
_NON_RETRYABLE = re.compile(
    r'\b40[123]\b|unauthoriz|forbidden|invalid[^.\n]{0,20}api key|'
    r'incorrect[^.\n]{0,20}api key|authentication[_ ]?(failed|error)|'
    r'missing bearer|missing api key|missing credentials|not logged in|'
    r'codex login|insufficient quota|exceeded your current quota|billing',
    re.IGNORECASE,
)


def codex_child_env(source: dict, jail: str) -> dict:
    env = {
        'HOME': jail,
        'CODEX_HOME': os.path.join(jail, 'codex-home'),
        'NO_COLOR': '1',
        'TERM': 'dumb',
    }
    for name in CODEX_ENV_PASSTHROUGH:
        if source.get(name) is not None:
            env[name] = source[name]
    return env


def prepare_codex_home(
    jail: str, openai_api_key: str = '', auth_json: str = '', base_url: str = ''
) -> str:
    """A fresh CODEX_HOME — which alone suppresses the user's ambient
    config.toml / auth.json / global AGENTS.md — with the run's credential in it.

    Two shapes, both landing as `auth.json` at 0600 because Codex reads its
    credential from a FILE:
      - auth_json: the WHOLE blob from `codex login` (the desktop ChatGPT
        sign-in). We lay back down exactly what we sealed — no transformation,
        which is why this fits Codex better than the Claude token flow.
      - openai_api_key: the cloud/API-key path, written in apikey mode.
    auth_json wins when both are present: an explicit sign-in beats a key.

    NOTE the refresh caveat (QM_SLICE_8_CODEX.md §5): a refresh that happens
    inside this throwaway home is discarded. Measured lazy, not per-run — and
    `codex_auth_after` lets the caller persist a refreshed blob back.

    `base_url` (a box job, R435) lands as `openai_base_url` in config.toml: codex 0.144.5
    ignores the OPENAI_BASE_URL env var, proven live by it sending the job token straight to
    api.openai.com."""
    codex_home = os.path.join(jail, 'codex-home')
    os.makedirs(codex_home, exist_ok=True)
    if base_url:
        with open(os.path.join(codex_home, 'config.toml'), 'w') as f:
            f.write(f'openai_base_url = {json.dumps(base_url)}\n')
    payload = None
    if auth_json and auth_json.strip():
        payload = auth_json
    elif openai_api_key:
        payload = json.dumps({'auth_mode': 'apikey', 'OPENAI_API_KEY': openai_api_key})
    if payload is not None:
        auth_path = os.path.join(codex_home, 'auth.json')
        fd = os.open(auth_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(payload)
    return codex_home


def codex_auth_after(jail: str) -> str:
    """The auth.json as it stands AFTER a run, or '' if unreadable. Codex
    rewrites it in place when it refreshes; handing this back to the sealer is
    what stops a refresh dying with the throwaway home."""
    try:
        with open(os.path.join(jail, 'codex-home', 'auth.json')) as f:
            return f.read()
    except OSError:
        return ''


# codex keeps the STATUS of a refused call and drops the vendor's sentence. Recorded from
# 0.144 against OpenAI's 429 `insufficient_quota` body: the whole stream says "exceeded
# retry limit, last status: 429 Too Many Requests", and gives up inside a second. So a
# spent key and a rate limit read the same here, and the sentence names both.
_STATUS_429 = re.compile(r'last status: 429|\b429 Too Many Requests', re.IGNORECASE)


def classify_codex_failure(text: str) -> tuple:
    tail = (text or '').strip()[-300:]
    if _NON_RETRYABLE.search(text or ''):
        return 'auth', f'Codex rejected the credentials/quota: {tail}'
    if _STATUS_429.search(text or ''):
        return 'infra', (
            'OpenAI answered 429: this key is rate-limited or has no quota left. Check '
            f'the plan and billing of the account behind the key. Codex said: {tail}'
        )
    return 'infra', f'Codex run failed: {tail}'


def extract_codex_usage(lines: list) -> dict:
    """usage from turn.completed events (verified shape); turns = count of them.
    cache_read = cached_input_tokens; codex reports no cache_write and NO cost."""
    usage = {'input_tokens': 0, 'output_tokens': 0, 'cache_read': 0, 'cache_write': 0}
    turns = 0
    failed_msg = ''
    saw_usage = False
    for line in lines:
        try:
            ev = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get('type') == 'turn.completed':
            turns += 1
            u = ev.get('usage') or {}
            if isinstance(u, dict) and u:
                saw_usage = True
                usage['input_tokens'] += int(u.get('input_tokens') or 0)
                usage['output_tokens'] += int(u.get('output_tokens') or 0)
                usage['cache_read'] += int(u.get('cached_input_tokens') or 0)
        elif ev.get('type') == 'turn.failed':
            err = ev.get('error') or {}
            failed_msg = str(err.get('message') or err or 'turn.failed')
    return {
        'usage': usage if saw_usage else {},
        'turns': turns or None,
        'failed_message': failed_msg,
    }


def extract_codex_text(lines: list) -> str:
    """Final agent text from item.completed agent_message items."""
    out = []
    for line in lines:
        try:
            ev = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(ev, dict) or ev.get('type') != 'item.completed':
            continue
        item = ev.get('item') or {}
        if item.get('type') == 'agent_message' and isinstance(item.get('text'), str):
            out.append(item['text'])
    return '\n'.join(out)


def derive_cost_usd(model_id: str, usage: dict) -> float:
    """SD-3: tokens x catalog $/MTok. None when the row carries no pricing or
    there is no usage — never a fabricated $0.00."""
    pricing = _catalog.pricing(model_id)
    if not pricing or not usage:
        return None
    per = lambda k: float(pricing.get(k) or 0.0) / 1_000_000  # noqa: E731
    # codex's `cached_input_tokens` is a SUBSET of `input_tokens` (its own
    # telemetry derives non_cached_input from the two), so the cached part must
    # be billed ONCE at the cache rate — charging input_tokens in full and then
    # cache_read again over-reports by ~3x at the cache rates we actually see,
    # and ~9x on a warm turn. Claude reports the two disjoint, which is
    # why only this adapter needs the subtraction.
    cache_read = usage.get('cache_read', 0)
    fresh_input = max(usage.get('input_tokens', 0) - cache_read, 0)
    cost = (
        fresh_input * per('input')
        + usage.get('output_tokens', 0) * per('output')
        + cache_read * per('cache_read')
        + usage.get('cache_write', 0) * per('cache_write')
    )
    return round(cost, 6) if cost else None


class CodexRuntime:
    profile = PROFILE

    @staticmethod
    def classify_stream_failure(lines):
        """The seam: ask the runtime, never the dialect id."""
        return classify_stream_failure(lines)

    @staticmethod
    def assistant_text(lines):
        return extract_codex_text(lines or [])

    @staticmethod
    def metrics(lines, model=None):
        """Codex emits OpenAI-shaped usage and no dollar figure: cost comes from the catalog."""
        got = extract_codex_usage(lines or [])
        usage = got.get('usage') or {}
        return {
            'cost_usd': derive_cost_usd(model, usage),  # None when unpriced
            'turns': got.get('turns'),
            **{
                k: usage.get(k)
                for k in ('input_tokens', 'output_tokens', 'cache_read', 'cache_write')
            },
        }

    def __init__(self, binary: str = 'codex'):
        self.binary = binary

    def available(self) -> bool:
        return shutil.which(self.binary) is not None

    def build_cmd(self, *, prompt, model=None, tools=None, effort=None) -> list:
        """tools mapping onto codex's knobs: None → native loop in a writable
        sandboxed worktree; '' → one-shot no-tools (read-only sandbox + shell
        feature off); any other allowlist string → read-only sandbox, shell on
        (explore-don't-mutate — claude tool names don't translate 1:1).
        Security-relevant keys are pinned via -c on EVERY call because -c
        outranks repo-level .codex/config.toml (the discovery gap, C1), and
        --strict-config makes a key the installed codex no longer knows fail the
        turn instead of being dropped (re-proven on 0.156.1).

        No approval flag: `codex exec` is non-interactive by design and 0.144.5
        rejects `--ask-for-approval` outright (spike finding, 2026-08-05) — the
        sandbox mode is the enforcement, not prompts."""
        cmd = [
            self.binary,
            'exec',
            '--strict-config',
            '--json',
            '--skip-git-repo-check',
            '--ephemeral',
        ]
        if model:
            cmd += ['-m', _catalog.vendor_model(model)]
        if tools == '':
            cmd += ['--sandbox', 'read-only', '-c', 'features.shell_tool=false']
        elif tools is not None:
            cmd += ['--sandbox', 'read-only']
        else:
            cmd += ['--sandbox', 'workspace-write']
        # AMBIENT-INSTRUCTION SUPPRESSION (C1, verified live 2026-08-05).
        # A hostile repo's AGENTS.md / AGENTS.override.md DOES steer the model:
        # baseline probe replied with the planted canary instead of the asked
        # "CLEAN". There is no documented kill-switch, but capping the combined
        # instruction budget to zero is the mechanism, and it verifiably works
        # (canary gone, correct reply). --ignore-rules additionally drops repo
        # `.rules` execpolicy files. Both ride -c/flags, which outrank the
        # project-level .codex/config.toml the jail cannot reach.
        cmd += ['-c', 'project_doc_max_bytes=0', '--ignore-rules', '-c', 'tools.web_search=false']
        cmd += [x for f in CODEX_OFF for x in ('-c', f'features.{f}=false')]
        # Per-model contract: a cataloged model's OWN ladder gates the flag —
        # another row's level must not leak onto this model's wire. The union
        # is only the fallback for uncataloged ids (silent-degrade, never crash).
        if model in _catalog.MODEL_IDS:
            allowed = set(_catalog.reasoning_levels(model))
        else:
            allowed = _EFFORT_LEVELS
        if effort in allowed:
            cmd += ['-c', f'model_reasoning_effort="{effort}"']
        cmd.append(prompt)
        return cmd

    def run(
        self,
        *,
        prompt=None,
        model=None,
        cwd=None,
        env=None,
        tools=None,
        output=None,
        timeout=None,
        stdin_input=None,
        ambient_flag=None,
        system_prompt_append=None,
        skip_permissions=True,
        effort=None,
        stream=True,
    ) -> RuntimeResult:
        """Same seam signature. claude-dialect args (ambient_flag,
        skip_permissions, output) are ignored by design. `env` must come from
        codex_child_env + prepare_codex_home — the jail is not optional."""
        if not self.available():
            raise OSError(
                f"'{self.binary}' not found on PATH — "
                f'the codex runtime is unavailable on this machine'
            )
        full_prompt = prompt or ''
        if system_prompt_append:
            # No verified system-prompt flag on `exec` (MULTI_RUNTIME §6 row) —
            # prepend until the C3 spike says otherwise.
            full_prompt = f'{system_prompt_append}\n\n{full_prompt}'
        cmd = self.build_cmd(prompt=full_prompt, model=model, tools=tools, effort=effort)
        if stream:
            lines, proc = supervise.stream(
                cmd,
                timeout=timeout,
                what='the codex CLI',
                stdin=subprocess.DEVNULL,
                env=env,
                cwd=cwd,
            )
        else:
            # stdin CLOSED unless we are feeding it: `codex exec` appends piped
            # stdin to the prompt as a <stdin> block, so an inherited stdin both
            # pollutes the prompt and can block a runner forever waiting on it
            # (observed live 2026-08-05: "Reading additional input from stdin...").
            done = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                env=env,
                cwd=cwd,
                timeout=timeout,
                **(
                    {'input': stdin_input}
                    if stdin_input is not None
                    else {'stdin': subprocess.DEVNULL}
                ),
            )
            lines = (done.stdout or '').splitlines(keepends=True)
            proc = done
        exit_code = proc.returncode
        parsed = extract_codex_usage(lines)
        error_kind, error_message = '', ''
        if parsed['failed_message'] or exit_code != 0:
            error_kind, error_message = classify_codex_failure(
                parsed['failed_message'] or ''.join(lines)
            )
        return RuntimeResult(
            lines=lines,
            exit_code=exit_code if exit_code is not None else -1,
            usage=parsed['usage'],
            turns=parsed['turns'],
            cost_usd=derive_cost_usd(model or '', parsed['usage']),
            status='error' if (error_kind or exit_code != 0) else 'ok',
            error_kind=error_kind,
            error_message=error_message,
        )


RUNTIME = CodexRuntime()
_runtime.register_runtime(RUNTIME)


def classify_stream_failure(lines):
    """Did the agent really run? — read off a codex stream.

    Lifted out of main._classify_stream_failure (2026-09-06) so that no caller
    branches on a dialect id; the body below is unchanged.
    """
    failure, notices = '', []
    for ln in lines or []:
        t = (ln or '').strip()
        if not t.startswith('{'):
            if t:
                notices.append(t)
            continue
        try:
            ev = json.loads(t)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get('type') == 'turn.failed':
            err = ev.get('error')
            failure = (
                (err.get('message') if isinstance(err, dict) else str(err or ''))
                or failure
                or 'codex reported a failed turn'
            )
    # A FAILURE NEEDS EVIDENCE OF FAILURE. The first cut treated ANY stdout notice
    # as proof — and `codex exec` ALWAYS prints "Reading additional input from
    # stdin...", so every SUCCESSFUL codex run classified as 'infra'. That made
    # _parse_worker_result skip commit-on-behalf, discard edits codex had really
    # written to the worktree, and report "no file changes — already implemented or
    # no-op" on finished work. Caught on the first real ticket build; the
    # worktree was cleaned up afterwards, so the work was gone.
    #
    # Evidence is: a turn.failed event, or a notice that MATCHES the failure
    # pattern (auth/quota/billing/40x). Chatter is not evidence. The asymmetry is
    # deliberate — a false 'infra' silently destroys work, while a missed one only
    # yields a vaguer message on a path that had already failed anyway.
    if failure:
        # runtime_codex says 'auth'|'infra'; the runner's taxonomy folds both into
        # 'infra' (the agent never really ran) — the message keeps the distinction.
        return 'infra', classify_codex_failure(failure)[1]
    chatter = ' '.join(notices[-5:])
    if chatter and _NON_RETRYABLE.search(chatter):
        return 'infra', classify_codex_failure(chatter)[1]
    return '', ''  # nothing failure-shaped in the stream
