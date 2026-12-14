"""The pi runtime: tickets on the user's own server (D2, docs/private/ANY_MODEL_PLAN.md) and
on a hosted vendor pi reaches (`HOSTED_SERVERS`: Gemini, OpenRouter).

Two catalog dialects run here, on the pinned pi CLI (`@earendil-works/pi-coding-agent`,
AGENT_PI_VERSION in infra/scripts/cli_versions.env) -- the same CLI agents run on:
`endpoint` (`endpoint/<name>`, a model on a server the project connected) and `pi` (a hosted
vendor's model, its key the project's own, `main.run_model` building the same server shape).

Transport: `pi -p --mode json`, the prompt on stdin (an argv entry is capped at 128 KiB on
Linux), one JSON event per line (docs/json.md of the pinned CLI). The per-token
`message_update` / `tool_execution_update` deltas are progress, never collected. The answer is the assistant's
`message_end` events; a run whose last assistant message ended `stopReason: error` failed, even
on exit 0 (pi exits 0 after it gives up retrying -- recorded in
tests/fixtures/pi_1_0_2_unreachable.jsonl).

Credential: the server rides a `models.json` in the jailed PI_CODING_AGENT_DIR, its key in the
child env as VARIC_ENDPOINT_KEY (`apiKey: "$VARIC_ENDPOINT_KEY"`, never in the file). The
control plane hands the runner `endpoint = {base_url, token, wire}` with `base_url` already the
base pi dials on that wire (`credentials_core.urlguard.agent_url`, the helper the agent check
and `agents_core.login.endpoint` use); under a box it is Varic's relay and `token` a job token.
Nothing ambient is read: -ne/-ns/-np, --no-approve and PI_OFFLINE keep the user's own pi
config, the repo's .pi files, extensions and update checks out.
"""

import json
import os
import shutil
import subprocess

try:
    from .. import creds as _creds
    from .. import model_catalog_gen as _catalog
    from .. import runtime as _runtime
    from . import degenerate, supervise
    from .codex import derive_cost_usd
except ImportError:  # imported flat from services/runner/
    import creds as _creds
    import model_catalog_gen as _catalog
    import runtime as _runtime
    from runtime import degenerate, supervise
    from runtime.codex import derive_cost_usd

RuntimeResult = _runtime.RuntimeResult

# 'tool-restriction': `--tools <allowlist>` / `--no-tools` (`_tools_args`).
# 'llm-proxy': the base URL is ours to write into models.json, so a box job dials the relay.
# 'stdin-prompt': `pi -p` with no message argument reads the prompt from a piped stdin
# (recorded on 1.0.2: tests/fixtures/pi_1_0_2_read_only.jsonl).
_CAPS = frozenset({'tool-restriction', 'llm-proxy', 'stdin-prompt'})
#: The catalog's dialect for a model on the project's own server (`dialect_for`).
PROFILE = _runtime.RuntimeProfile(id='endpoint', control_transport='cli-jsonl', capabilities=_CAPS)
#: The catalog's dialect for a hosted vendor's model run on pi. 'images': pi's read tool hands
#: the model an image file when models.json gives the model `input: ["text", "image"]`
#: (`models_json`, from the catalog row). Proven 2026-11-05 on 1.0.2 with gemini-3.6-flash: it
#: read a red/blue PNG correctly; without the field pi omits the image ("Current model does not
#: support images"). A model on the project's own server has no row, so `endpoint` declares none.
HOSTED_PROFILE = _runtime.RuntimeProfile(
    id='pi', control_transport='cli-jsonl', capabilities=_CAPS | {'images'}
)

#: The wire -> pi's API name for it (`agents_core.login.PI_API`, plus Google's own).
PI_API = {
    'messages': 'anthropic-messages',
    'chat-completions': 'openai-completions',
    'google': 'google-generative-ai',
}
#: Where pi's google-generative-ai API is served; the relay's google base ends the same way.
GOOGLE_BASE_URL = 'https://generativelanguage.googleapis.com/v1beta'
#: The hosted vendors pi runs, by provider: (the vendor's own base URL, the wire it is spoken
#: to on -- a `PI_API` key, whether its answers state what each call cost while pi states
#: none: then pi dials it through `llm_core.passthrough`, which adds them up). Under a box the
#: base is Varic's relay instead, the rest the same. One with no row has no route on this
#: runner: its run is refused by name, and its key is sent to no other vendor's address.
HOSTED_SERVERS = {
    'google': (GOOGLE_BASE_URL, 'google', False),
    'openrouter': ('https://openrouter.ai/api/v1', 'chat-completions', True),
}
#: Set in the child env of a run whose calls are tallied (`child_env`, read by `PiRuntime.run`).
TALLY = 'VARIC_TALLY_COST'
#: The line `PiRuntime.run` adds to a tallied run's own: what the answers said it cost.
COST_EVENT = 'varic_gateway_cost'
NO_ROUTE = (
    '{model} is a model on {provider}, which ticket runs cannot reach yet — choose another '
    'in Settings → AI. No other model is run in its place.'
)
#: The seam's claude-shaped tool names -> pi's own.
PI_TOOLS = {
    'Read': ('read',),
    'Grep': ('grep',),
    'Glob': ('find', 'ls'),
    'Bash': ('bash',),
    'Edit': ('edit',),
    'Write': ('write',),
}
#: Env a jailed (tool-free) pi child keeps.
PASSTHROUGH = ('PATH', 'LANG', 'LC_ALL', 'SSL_CERT_FILE', 'SSL_CERT_DIR', 'NODE_EXTRA_CA_CERTS')
PASSTHROUGH += ('HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY')
#: What pi's grep and find tools run. pi looks in its agent dir's bin/ first, then PATH, and
#: under PI_OFFLINE never downloads them: every plane stages the pinned copies beside pi.
HELPERS = ('rg', 'fd')
#: Lines that are a delta of something a later line restates whole.
_PROGRESS = ('"type":"message_update"', '"type":"tool_execution_update"')
#: Every vendor key pi reads from the env: none may reach it.
_FOREIGN = ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_OAUTH_TOKEN')
_FOREIGN += ('OPENAI_API_KEY', 'GEMINI_API_KEY', 'OPENROUTER_API_KEY', 'CLAUDE_CODE_OAUTH_TOKEN')
_FOREIGN += ('GOOGLE_GENERATIVE_AI_API_KEY', 'GOOGLE_API_KEY', 'GOOGLE_APPLICATION_CREDENTIALS')


def server_from(creds) -> dict:
    """The project's server as the control plane handed it over, {} when it sent none."""
    server = (creds or {}).get('endpoint')
    return server if isinstance(server, dict) and server.get('base_url') else {}


def hosted_server(creds, provider: str) -> dict | None:
    """Where a hosted vendor's model is served and the key it is called with: the vendor's own
    address, or under a box Varic's relay and a job token. None for a vendor with no address."""
    if provider not in HOSTED_SERVERS:
        return None
    base_url, wire, tally = HOSTED_SERVERS[provider]
    relay = ((creds or {}).get('llm_base_urls') or {}).get(provider)
    token = _creds.provider_key_from(creds, provider)
    server = {'base_url': relay or base_url, 'token': token, 'wire': wire}
    return {**server, 'tally': True} if tally else server


def models_json(server: dict, model: str) -> dict:
    """pi's provider `endpoint` for this one model: where it is, on which wire, and the key
    as an env reference."""
    entry = {'id': bare(model)}
    window = (server.get('windows') or {}).get(bare(model))
    if window:
        entry['contextWindow'] = int(window)
    if 'images' in _catalog.capabilities(model):
        entry['input'] = ['text', 'image']
    return {
        'providers': {
            'endpoint': {
                'baseUrl': server['base_url'],
                'api': PI_API.get(server.get('wire') or '', PI_API['chat-completions']),
                'apiKey': '$VARIC_ENDPOINT_KEY',
                'models': [entry],
            }
        }
    }


def bare(model: str) -> str:
    """The id the server knows: the `endpoint/` namespace off (what follows is the server's
    own id, `openai/gpt-oss-20b` included), else a typed `<provider>/` prefix off -- ONE: an
    `openrouter/anthropic/x` is `anthropic/x` to OpenRouter."""
    model = model or ''
    if model.startswith(_catalog.ENDPOINT_PREFIX):
        return model.removeprefix(_catalog.ENDPOINT_PREFIX)
    return _catalog.vendor_model(model)


def child_env(source: dict, jail: str, server: dict, model: str, *, full_tools: bool) -> dict:
    """The pi child's env, its agent dir in `jail`. `full_tools` is the agent loop: the real
    HOME stays for git, and only the vendor keys are cut."""
    home = os.path.join(jail, 'pi')
    os.makedirs(home, exist_ok=True)
    with open(os.path.join(home, 'models.json'), 'w', encoding='utf-8') as f:
        json.dump(models_json(server, model), f)
    if full_tools:
        env = {k: v for k, v in source.items() if k not in _FOREIGN}
    else:
        env = {k: source[k] for k in PASSTHROUGH if source.get(k) is not None}
        env.update(HOME=jail, TMPDIR=jail)
    env.update(
        PI_CODING_AGENT_DIR=home,
        PI_SKIP_VERSION_CHECK='1',
        PI_OFFLINE='1',
        # A server started without a key wants none; pi still needs a value to resolve.
        VARIC_ENDPOINT_KEY=server.get('token') or 'none',
        NO_COLOR='1',
        TERM='dumb',
    )
    if server.get('tally'):
        env[TALLY] = '1'
    return env


def _keep(line: str) -> bool:
    return not any(p in line[:40] for p in _PROGRESS)


def _delta(line: str):
    """The text a delta line adds, for the stuck-model watch: None when a message starts."""
    head = line[:40]
    if '"type":"message_start"' in head:
        return None
    if '"type":"message_update"' not in head:
        return ''
    try:
        event = json.loads(line).get('assistantMessageEvent') or {}
    except (ValueError, AttributeError):
        return ''
    piece = event.get('delta')
    return piece if isinstance(piece, str) else ''


def _tools_args(tools) -> list:
    if tools is None:
        return []
    names = [n for t in tools.split(',') if t.strip() for n in PI_TOOLS.get(t.strip(), ())]
    return ['--tools', ','.join(dict.fromkeys(names))] if names else ['--no-tools']


def _events(lines):
    for line in lines or []:
        line = line.strip()
        if not line.startswith('{'):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def _assistant_ends(lines):
    for e in _events(lines):
        m = e.get('message') or {}
        if e.get('type') == 'message_end' and m.get('role') == 'assistant':
            yield m


def _text(message) -> str:
    return ''.join(
        c.get('text') or '' for c in message.get('content') or [] if c.get('type') == 'text'
    )


def extract_pi_text(lines) -> str:
    return '\n'.join(t for t in map(_text, _assistant_ends(lines)) if t).strip()


def extract_pi_usage(lines) -> dict:
    usage = {'input_tokens': 0, 'output_tokens': 0, 'cache_read': 0, 'cache_write': 0}
    turns = 0
    for m in _assistant_ends(lines):
        u = m.get('usage') or {}
        turns += 1
        usage['input_tokens'] += int(u.get('input') or 0) + int(u.get('cacheRead') or 0)
        usage['output_tokens'] += int(u.get('output') or 0)
        usage['cache_read'] += int(u.get('cacheRead') or 0)
        usage['cache_write'] += int(u.get('cacheWrite') or 0)
    return {'usage': usage, 'turns': turns}


def failure(lines, who: str = 'your server') -> str:
    """Why the run failed, read off its own events, '' when it did not: its last assistant
    message ended in an error, pi's last retry gave up, or no assistant message ended at all.
    A retry that recovered is not a failure. A stream with no JSON at all is the CLI refusing
    before it started (a bad flag, a models.json it rejected): its own words."""
    last, retry, any_event = None, None, False
    for e in _events(lines):
        any_event = True
        m = e.get('message') or {}
        if e.get('type') == 'message_end' and m.get('role') == 'assistant':
            last = m
        elif e.get('type') == 'auto_retry_end':
            retry = e
    if not any_event:
        return ''.join(lines or []).strip()[-500:] or 'pi printed nothing'
    if retry is not None and retry.get('success') is False:
        return f'{who}: {retry.get("finalError") or "pi gave up retrying the server"}'
    if last is None:
        return f'{who}: pi ended without an answer from it'
    if last.get('stopReason') in ('error', 'aborted'):
        return f'{who}: {last.get("errorMessage") or last["stopReason"]}'
    return ''


class PiRuntime:
    def __init__(self, binary: str = 'pi', profile=PROFILE):
        self.binary = binary
        self.profile = profile
        self.who = 'your server' if profile is PROFILE else 'the model vendor'

    def classify_stream_failure(self, lines):
        """The runner's taxonomy: a server that refused or never answered is infra -- the
        agent did not run -- and the message says what the server said."""
        why = _creds.redact(failure(lines, self.who))
        return ('infra', why) if why else ('', '')

    @staticmethod
    def assistant_text(lines):
        return extract_pi_text(lines)

    def metrics(self, lines, model=None):
        got = extract_pi_usage(lines)
        # None, never 0.0, on the user's own server: a run on their hardware is not "free"
        # by our pricing, it is unpriced. A hosted model is priced off its catalog row.
        cost = None if self.profile is PROFILE else derive_cost_usd(model, got['usage'])
        for e in _events(lines):
            if e.get('type') == COST_EVENT:  # what the answers said, or None: unpriced
                cost = e.get('cost_usd')
        return {'cost_usd': cost, 'turns': got['turns'], **got['usage']}

    def _binary(self) -> str:
        """The box's pinned copy (`VARIC_PI_BIN`, the agent CLIs') where it exists, else PATH
        (the desktop app puts its bundled pi there)."""
        pinned = os.environ.get('VARIC_PI_BIN') or ''
        return pinned if pinned and os.path.exists(pinned) else self.binary

    def available(self) -> bool:
        return shutil.which(self._binary()) is not None

    def build_cmd(self, *, model, tools=None, system_prompt_append=None) -> list:
        """The argv: no message in it. The prompt goes on stdin."""
        cmd = [self._binary(), '-p', '--mode', 'json', '--no-session']
        # No extensions, skills, prompt templates or project-local .pi files: the run is
        # the agent loop over the checkout and nothing the repo or the machine adds to it.
        cmd += ['-ne', '-ns', '-np', '--no-approve', '--provider', 'endpoint']
        cmd += ['--model', bare(model), *_tools_args(tools)]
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
        output=None,  # noqa: ARG002 -- pi has one machine-readable output, json
        timeout=None,
        stdin_input=None,
        ambient_flag=None,  # noqa: ARG002 -- claude dialect: -ne/-ns/-np are pi's own
        system_prompt_append=None,
        skip_permissions=True,
        stream=True,
    ) -> RuntimeResult:
        """Same seam as the other adapters. `prompt` and `stdin_input` are one message on
        stdin. `skip_permissions=False` is a caller that wants no tool used: pi asks nothing,
        so it gets none. `timeout` is wall-clock: the whole process group is killed at it,
        and so is a model stuck repeating itself (`degenerate`), seconds into the loop.
        `env` comes from `child_env`."""
        if not self.available():
            raise OSError(
                f"'{self._binary()}' not found on PATH -- the pi runtime, which runs Gemini, "
                'OpenRouter and models on your own server, is unavailable on this machine'
            )
        if env and env.get('PI_CODING_AGENT_DIR'):
            link_helpers(shutil.which(self._binary()), env['PI_CODING_AGENT_DIR'])
        message = '\n\n'.join(p for p in (prompt, stdin_input) if p)
        if tools is None and not skip_permissions:
            tools = ''
        cmd = self.build_cmd(model=model, tools=tools, system_prompt_append=system_prompt_append)
        real_key = (env or {}).get('VARIC_ENDPOINT_KEY') or ''
        tap, env = _tap(env) if (env or {}).get(TALLY) else (None, env)
        if cwd and env is not None:
            env = {**env, 'PWD': cwd}
        spawn = {'env': env, 'cwd': cwd, 'start_new_session': True}
        try:
            if stream:
                lines, proc = supervise.stream(
                    cmd,
                    timeout=timeout,
                    deadline_kill=True,
                    what='the pi CLI',
                    keep=_keep,
                    watch=degenerate.Watch(_delta),
                    input=message,
                    **spawn,
                )
                code = proc.returncode
            else:
                lines, code = _capture(cmd, message, timeout, spawn)
        finally:
            billed = _passthrough().tally(tap) if tap else None
            if tap:
                _passthrough().revoke(tap)
        if tap:
            lines = [*lines, json.dumps({'type': COST_EVENT, 'cost_usd': billed}) + '\n']
        why = failure(lines, self.who)
        if code:
            why = f'pi exited {code}: {why or "".join(lines).strip()[-500:]}'
        why = _creds.redact(why, [real_key, (env or {}).get('VARIC_ENDPOINT_KEY') or ''])
        got = extract_pi_usage(lines)
        return RuntimeResult(
            lines=lines,
            exit_code=code if code is not None else -1,
            usage=got['usage'],
            turns=got['turns'],
            cost_usd=self.metrics(lines, model)['cost_usd'],
            status='error' if why else 'ok',
            error_kind='infra' if why else '',
            error_message=why,
        )


def _passthrough():
    """Imported where a run is tallied, so a runner that never runs one needs no httpx."""
    from llm_core import passthrough

    return passthrough


def _tap(env):
    """(token, env) for a run whose answers are tallied: pi's models.json points at the
    pass-through on 127.0.0.1, which forwards to the base it named with the real key; pi
    holds only the token."""
    path = os.path.join(env['PI_CODING_AGENT_DIR'], 'models.json')
    with open(path, encoding='utf-8') as f:
        doc = json.load(f)
    entry = doc['providers']['endpoint']
    auth = {'Authorization': f'Bearer {env["VARIC_ENDPOINT_KEY"]}'}
    token = _passthrough().register(entry['baseUrl'], auth, tally=True)
    entry['baseUrl'] = _passthrough().url(token, '127.0.0.1')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(doc, f)
    return token, {**env, 'VARIC_ENDPOINT_KEY': token}


def link_helpers(pi_path: str, agent_dir: str) -> None:
    """The rg and fd staged beside `pi_path`, linked into the jail's bin/ so the pinned copies
    win over whatever is on PATH (the box's runner PATH has none). Windows has no cheap
    symlink; there the desktop's pi dir is on PATH, which pi also searches."""
    if os.name == 'nt':
        return
    bin_dir = os.path.join(agent_dir, 'bin')
    for name in HELPERS:
        src, dst = os.path.join(os.path.dirname(pi_path), name), os.path.join(bin_dir, name)
        if os.path.exists(src) and not os.path.lexists(dst):
            os.makedirs(bin_dir, exist_ok=True)
            os.symlink(src, dst)


def _capture(cmd, message, timeout, spawn):
    """The non-streaming spawn, on the same wall clock: the group dies at `timeout`."""
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        **spawn,
    )
    try:
        out, _ = proc.communicate(message, timeout=timeout)
    except subprocess.TimeoutExpired:
        supervise.kill_tree(proc)
        proc.communicate()
        raise
    return [ln for ln in (out or '').splitlines(keepends=True) if _keep(ln)], proc.returncode


RUNTIME = PiRuntime()
HOSTED = PiRuntime(profile=HOSTED_PROFILE)
_runtime.register_runtime(RUNTIME)
_runtime.register_runtime(HOSTED)
