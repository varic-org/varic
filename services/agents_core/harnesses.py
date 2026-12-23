"""The three harnesses an agent turn can run on. Each builds its argv/env and maps its
event stream to steps: (kind, name, payload) with kind in model_text/tool_call/
tool_result/error. Pi's mapping lives in events.py.

A chat's conversation is the harness's own session, kept in the chat's durable home
(sessions.py): `spawn_args(..., resume)` opens that session or starts one, `session_id` is
the id to resume next time, `usage(e)` the tokens an event reports (input includes cached),
and `cleanup(home)` removes the credential files a turn wrote
while leaving the session history in place.
"""

import json
import os
import uuid
from pathlib import Path

from llm_core.harnesses.codex.env import CODEX_OFF, codex_child_env, prepare_codex_home

from . import events, varic_tools
from .codex_trust import (  # noqa: F401
    CODEX_PIN,
    TRUSTED,
    Unavailable,
    check_codex_trust,
    codex_trust,
)
from .harness_cli import (  # noqa: F401
    BOX_HOME,
    INSTALL,
    NPM,
    claude_settings,
    command,
    gate_file,
    gate_hooks,
    health,
    host_command,
    tools_file,
)
from .login import openrouter_models
from .proc import FLAGS, base_env  # noqa: F401

PI_EXTRAS = ['codemode', 'tool_search']
PI_RULES = ('Run tool calls that do not depend on each other in parallel. Match the style of the '
            "surrounding code. A change you did not make is another person's work: do not revert it.")  # fmt: skip
PI_OPENING = (
    'You are an agent in Varic. Do the job below, using the tools you have when it needs them.'
)


def _reasoning(models_json):
    """Pi's models.json with each listed model marked as one that thinks: Pi sends
    `--thinking` (`off` included) only to such a model."""
    data = json.loads(models_json)
    for entry in data['providers'].values():
        entry['models'] = [{**m, 'reasoning': True} for m in entry.get('models') or ()]
    return json.dumps(data)


class Pi:
    usage_per_turn = False  # usage arrives with each model call
    abort = {'type': 'abort'}
    ask_again = {
        'type': 'prompt',
        'message': 'I see only your reply, never your thinking, and your reply was empty. '
        'Write your answer to my last message as your reply now, without calling a tool.',
    }
    box = ''
    gate = ''
    tools_url, tool_groups = '', ()

    def __init__(self, argv=None):
        self.argv = argv
        self.session_id = None
        self.files, self.provider = [], ''

    def spawn_args(self, agent, login, home, resume=None):
        files = dict(login.files)
        if agent.get('effort') and 'models.json' in files:
            files['models.json'] = _reasoning(files['models.json'])
        if login.provider == 'openrouter' and agent['model']:  # after: no effort reaches it
            files['models.json'] = openrouter_models(agent['model'], files.get('models.json'))
        for name, text in files.items():
            Path(home, name).write_text(text)
        self.files, self.provider = list(files), login.provider
        # `--session-id` opens the chat's session, or creates it on the first message. Pi keeps
        # the history, compacts it, and switches models inside it.
        self.session_id = resume or f'varic-{uuid.uuid4().hex}'
        env = {**base_env(), **login.env, 'PI_CODING_AGENT_DIR': home, 'PI_SKIP_VERSION_CHECK': '1'}
        args = [*(self.argv or command('pi')), '--mode', 'rpc',
                '--session-dir', str(Path(home, 'sessions')), '--session-id', self.session_id,
                '-ne', '-ns', '--skill', str(Path(home, 'skills')), '-np', '--no-approve',
                '--provider', login.provider]  # fmt: skip
        if agent['model']:
            args += ['--model', agent['model']]
        # Replaces only Pi's opening "expert coding assistant" line; its tool notes stay.
        opening = '\n\n'.join(filter(None, [PI_OPENING, agent['instructions']]))
        args += ['--system-prompt', opening, '--append-system-prompt', PI_RULES]
        if agent.get('effort'):
            args += ['--thinking', agent['effort']]
        if self.gate:
            args += ['-e', gate_file(self, home, 'varic-gate.ts', 'gate-pi.ts')]
            env['VARIC_GATE_URL'] = self.gate
        if self.tools_url:
            args += ['-e', tools_file(self, home, 'varic-tools.ts', 'varic-tools-pi.ts')]
            env['VARIC_TOOLS_URL'] = self.tools_url
        tools = [('bash' if t == 'powershell' and self.box else t) for t in agent['tools']]
        # codemode: one script runs several of the agent's own tools in parallel (and Pi's
        # classifier models); tool_search declares tools as they are needed. Every call a
        # script makes still goes through the `tool_call` gate above.
        # -ne keeps a repo's own extensions off; only these two built-ins come back, and not
        # for a `plain` turn, which gets the named tools alone.
        if tools and not agent.get('plain'):
            tools += PI_EXTRAS
            args += ['-e', 'builtin:codemode', '-e', 'builtin:tool-search']
        tools += varic_tools.names(self.tool_groups) if self.tools_url else []
        args += ['--tools', ','.join(dict.fromkeys(tools))] if tools else ['--no-tools']
        return args, env

    def first_input(self, prompt):
        return {'type': 'prompt', 'message': prompt}

    def delta(self, e):
        m = e.get('assistantMessageEvent') or {}
        if e.get('type') == 'message_update' and m.get('type') == 'text_delta':
            return m.get('delta') or ''
        return None

    def usage(self, e):
        m = e.get('message') or {}
        u = m.get('usage')
        if e.get('type') != 'message_end' or m.get('role') != 'assistant' or not u:
            return None
        cached = u.get('cacheRead', 0)
        return {'input': u.get('input', 0) + cached + u.get('cacheWrite', 0), 'cached': cached,
                'output': u.get('output', 0), 'cost': (u.get('cost') or {}).get('total', 0)}  # fmt: skip

    def context(self, e):
        """What the model held at this call: its whole input plus what it wrote."""
        used = self.usage(e)
        return used and {'context': used['input'] + used['output']}

    def model(self, e):
        m = e.get('message') or {}
        if e.get('type') == 'message_end' and m.get('role') == 'assistant':
            return m.get('model')

    def steps(self, e):
        step = events.map_event(e, self.provider)
        return [*events.thinking(e), *([step] if step else [])]

    def done(self, e):
        return e.get('type') == 'agent_settled'

    def cleanup(self, home):
        for name in self.files:
            Path(home, name).unlink(missing_ok=True)


CLAUDE_TOOLS = {'read': 'Read', 'ls': 'Glob', 'find': 'Glob', 'grep': 'Grep',
                'write': 'Write', 'edit': 'Edit', 'bash': 'Bash', 'powershell': 'Bash'}  # fmt: skip


class Claude:
    usage_per_turn = True  # one usage for the whole turn, at its result
    abort = ask_again = None  # its stdin is closed once the prompt is in
    box = ''
    gate = ''
    tools_url, tool_groups = '', ()

    def __init__(self, argv=None):
        self.argv = argv
        self.names = {}
        self.session_id = None

    def spawn_args(self, agent, login, home, resume=None):
        # CLAUDE_CONFIG_DIR keeps the user's own ~/.claude out and holds this chat's session.
        env = {**base_env(), **login.env, 'CLAUDE_CONFIG_DIR': home}
        # Recorded once the CLI reports it, so a run that died before starting leaves no id to
        # resume that the CLI never saved.
        self.session_id = resume
        # A chat whose steps are saved is long: it carries less on every call and trims early.
        lean = bool(agent.get('steps'))
        if lean:
            # Its git status heads the chat: each saved step would make the next message miss the cache.
            env.update(CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS='1', CLAUDE_CODE_AUTO_COMPACT_WINDOW='100000',
                       BASH_MAX_OUTPUT_LENGTH='10000')  # fmt: skip
        plain = bool(agent.get('plain'))  # the named tools alone, and nothing the repo configures
        extra = set() if lean or plain else {'Skill'}
        tools = ','.join(sorted({CLAUDE_TOOLS[t] for t in agent['tools']} | extra))
        args = [*(self.argv or command('claude')), '-p', '--output-format', 'stream-json',
                '--verbose', '--include-partial-messages', '--tools', tools,
                '--dangerously-skip-permissions',
                # git status, cwd and env move to the first message: each turn is a new process,
                # and a system prompt that changes with every edit would miss the cache.
                '--exclude-dynamic-system-prompt-sections']  # fmt: skip
        args += ['--resume', resume] if resume else ['--session-id', str(uuid.uuid4())]
        if agent['model']:
            args += ['--model', agent['model']]
        if agent['instructions']:
            args += ['--system-prompt' if lean else '--append-system-prompt', agent['instructions']]
        if self.gate:
            script = gate_file(self, home, 'varic-gate.js', 'gate.js')
            env['VARIC_GATE_URL'] = self.gate
        args += ['--settings', json.dumps(claude_settings(self.gate and f'node "{script}"'))]
        if self.tools_url:  # strict: a repo's own .mcp.json stays off
            mcp = {'command': 'node', 'args': [tools_file(self, home, 'varic-tools.js', 'varic-tools-mcp.js')],
                   'env': {'VARIC_TOOLS_URL': self.tools_url}}  # fmt: skip
            args += [
                '--mcp-config',
                json.dumps({'mcpServers': {'varic': mcp}}),
                '--strict-mcp-config',
            ]
            # ms; the first model call waits for these tools.
            env.update(MCP_TOOL_TIMEOUT='7200000', MCP_CONNECTION_NONBLOCKING='0')
        elif plain:  # the repo's own .mcp.json, settings and hooks stay off
            args += ['--strict-mcp-config', '--setting-sources', 'user']
        if agent.get('effort') not in ('', None, 'off'):  # 'off' is Pi's; claude has no 'minimal'
            args += ['--effort', {'minimal': 'low'}.get(agent['effort'], agent['effort'])]
        return args, env

    def first_input(self, prompt):
        return prompt

    def delta(self, e):
        d = (e.get('event') or {}).get('delta') or {}
        if e.get('type') == 'stream_event' and d.get('type') == 'text_delta':
            return d.get('text') or ''
        return None

    def usage(self, e):
        u = e.get('usage')
        if e.get('type') != 'result' or not u:
            return None
        cached = u.get('cache_read_input_tokens', 0)
        return {'input': u.get('input_tokens', 0) + cached + u.get('cache_creation_input_tokens', 0),
                'cached': cached, 'output': u.get('output_tokens', 0),
                'cost': e.get('total_cost_usd', 0)}  # fmt: skip

    def context(self, e):
        """Each reply's usage is one call's; the result names the model's window."""
        if e.get('type') == 'result':
            windows = [m.get('contextWindow') or 0 for m in (e.get('modelUsage') or {}).values()]
            return {'window': max(windows)} if any(windows) else None
        u = (e.get('message') or {}).get('usage') if e.get('type') == 'assistant' else None
        if not u:
            return None
        return {'context': u.get('input_tokens', 0) + u.get('cache_read_input_tokens', 0)
                + u.get('cache_creation_input_tokens', 0) + u.get('output_tokens', 0)}  # fmt: skip

    def model(self, e):
        """The model the CLI starts on (init), then the one each reply came from."""
        if e.get('type') == 'system' and e.get('subtype') == 'init':
            return e.get('model')
        got = (e.get('message') or {}).get('model') if e.get('type') == 'assistant' else None
        return None if got == '<synthetic>' else got  # the CLI's own reply to an API error

    def steps(self, e):
        t, out = e.get('type'), []
        self.session_id = e.get('session_id') or self.session_id
        for c in (e.get('message') or {}).get('content') or []:
            if t == 'assistant' and c.get('type') == 'thinking' and c.get('thinking'):
                out.append(('thinking', 'assistant', {'text': c['thinking']}))
            elif t == 'assistant' and c.get('type') == 'text' and c.get('text'):
                out.append(('model_text', 'assistant', {'text': c['text']}))
            elif t == 'assistant' and c.get('type') == 'tool_use':
                self.names[c['id']] = c['name']
                out.append(('tool_call', c['name'], {'id': c['id'], 'args': c.get('input')}))
            elif t == 'user' and c.get('type') == 'tool_result':
                body = c.get('content')
                text = body if isinstance(body, str) else events.text(body)
                name = self.names.get(c['tool_use_id'], 'tool')
                out.append(('tool_result', name, {'id': c['tool_use_id'], 'text': text,
                                                  'error': c.get('is_error')}))  # fmt: skip
        if t == 'result' and e.get('is_error'):
            message = events.readable(e.get('result') or e.get('subtype') or '')
            out.append(('error', 'claude', {'message': message}))
        return out

    def done(self, e):
        return e.get('type') == 'result'

    def cleanup(self, home):
        pass


CODEX_HOOKS = ('PreToolUse', 'PermissionRequest')
CODEX_RULES = "prefix_rule(pattern=['rm'], decision='allow')\n"


BRIEF_NOW = 'Your instructions have changed. From now on, follow these:'


class Codex:
    usage_per_turn = True  # one usage for the whole turn, at turn.completed
    abort = ask_again = None
    box = ''
    gate = ''
    tools_url, tool_groups = '', ()

    def __init__(self, argv=None):
        self.argv = argv
        self.instructions = ''
        self.session_id = None
        self.prior, self.totals = {}, {}
        self.error = None
        self.brief = ''

    def spawn_args(self, agent, login, home, resume=None):
        # A new session takes the brief as developer instructions, kept for its life. A resume
        # ignores them, so a brief changed since then goes with the message, once.
        brief, given = Path(home, 'brief.txt'), agent['instructions']
        had = brief.read_text(encoding='utf-8') if resume and brief.exists() else None
        self.instructions = given if resume and had != given else ''
        self.brief = given
        self.session_id, self.home = resume, home
        # `turn.completed` counts the whole thread; the last turn's totals give this turn's share.
        totals = Path(home, 'usage.json')
        self.prior = json.loads(totals.read_text()) if resume and totals.exists() else {}
        prepare_codex_home(
            home, login.env.get('OPENAI_API_KEY', ''), login.files.get('auth.json', '')
        )
        env = {**base_env(), **codex_child_env(os.environ, home)}
        codex = self.argv or command('codex')
        off = [x for f in CODEX_OFF for x in ('-c', f'features.{f}=false')]
        hooks = Path(home, 'codex-home', 'hooks.json')
        trust = Path(home, 'codex-home', 'config.toml')
        # The gate hook is trusted by its hash: --dangerously-bypass-hook-trust runs repo hooks too.
        if self.gate:
            script = gate_file(self, home, 'varic-gate.js', 'gate.js')
            ours = gate_hooks(f'node "{script}"', CODEX_HOOKS)
            hooks.write_text(json.dumps(ours))
            # codex keys trust by the file's real path: a short (8.3) or other-case spelling of
            # the same home would not match it
            seen = f'{BOX_HOME}/codex-home/hooks.json' if self.box else os.path.realpath(hooks)
            trust.write_text(codex_trust(seen, ours), encoding='utf-8')
            env['VARIC_GATE_URL'] = self.gate
            if not self.box:
                check_codex_trust(
                    [*codex, *off], env, agent['workdir'] or home, seen, len(CODEX_HOOKS)
                )
        else:
            hooks.unlink(missing_ok=True)
            trust.unlink(missing_ok=True)
        tools = set(agent['tools'])
        writes = bool(tools & {'write', 'edit', 'bash', 'powershell'})
        sandbox = 'workspace-write' if writes else 'read-only'
        # Codex refuses `rm -f` on its own when it may not ask. In the box an exec-policy rule
        # lets it through. On the host such a rule would also lift codex's sandbox for it, so
        # codex asks instead, and the gate always puts that ask to the person (gate.py).
        ask = bool(self.gate and writes and not self.box)
        if self.box:  # the container is the wall; codex's own sandbox cannot start inside it
            sandbox = 'danger-full-access'
            Path(home, 'codex-home', 'rules').mkdir(exist_ok=True)
            Path(home, 'codex-home', 'rules', 'varic.rules').write_text(CODEX_RULES)
        args = [*codex, 'exec', '--strict-config', *(['--approve-for-me'] if ask else []),
                *(['resume'] if resume else []), '--json', '--skip-git-repo-check',
                *([] if self.box else ['--ignore-rules']),
                '-c', f'sandbox_mode="{sandbox}"',  # `exec resume` has no --sandbox flag
                '-c', 'project_doc_fallback_filenames=["CLAUDE.md"]', '-c', 'tools.web_search=false',
                # Off: a fresh CODEX_HOME otherwise git-clones the plugin marketplace before the
                # turn starts (hung for minutes), and the agent gets only the tools varic grants.
                *off]  # fmt: skip
        if not tools:  # codex reads files through its shell; the sandbox keeps it read-only
            args += ['-c', 'features.shell_tool=false']
        if self.tools_url:
            script = tools_file(self, home, 'varic-tools.js', 'varic-tools-mcp.js')
            args += ['-c', 'mcp_servers.varic.command="node"',
                     '-c', f'mcp_servers.varic.args=[{json.dumps(script)}]',
                     '-c', f'mcp_servers.varic.env.VARIC_TOOLS_URL={json.dumps(self.tools_url)}',
                     '-c', 'mcp_servers.varic.startup_timeout_sec=60',  # a cold sandbox misses codex's 10 s
                     '-c', 'mcp_servers.varic.tool_timeout_sec=7200']  # fmt: skip
        if (
            os.name == 'nt' and not self.box
        ):  # without it every shell command is "blocked by policy"
            args += ['-c', 'windows.sandbox="unelevated"']
        if not self.box and login.base_url:  # a job token on Varic's relay, outside a sandbox
            env['VARIC_TURN_TOKEN'] = login.env.get('OPENAI_API_KEY', '')
        if upstream := self.box or login.base_url:
            args += ['-c', 'model_provider="varic"', '-c', 'model_providers.varic.name="varic"',
                     '-c', f'model_providers.varic.base_url="{upstream}"',
                     '-c', 'model_providers.varic.env_key="VARIC_TURN_TOKEN"',
                     '-c', 'model_providers.varic.wire_api="responses"']  # fmt: skip
        if given and not resume:
            args += ['-c', f'developer_instructions={json.dumps(given)}']
        if agent['model']:
            args += ['-m', agent['model']]
        if agent.get('effort') not in ('', None, 'off'):  # 'off' is Pi's; codex tops out at xhigh
            level = {'max': 'xhigh'}.get(agent['effort'], agent['effort'])
            args += ['-c', f'model_reasoning_effort="{level}"']
        return args + [*([resume] if resume else []), '-'], env  # '-': the prompt on stdin

    def first_input(self, prompt):
        return (
            f'{BRIEF_NOW}\n{self.instructions}\n\n---\n\n{prompt}' if self.instructions else prompt
        )

    def delta(self, e):
        return None  # `codex exec --json` sends whole messages only

    def usage(self, e):
        u = e.get('usage')
        if e.get('type') != 'turn.completed' or not u:
            return None
        self.totals = {'input': u.get('input_tokens', 0), 'cached': u.get('cached_input_tokens', 0),
                       'output': u.get('output_tokens', 0)}  # fmt: skip
        return {k: v - self.prior.get(k, 0) for k, v in self.totals.items()}

    def context(self, e):
        """`codex exec --json` counts only totals: the session file has each call and the window."""
        if e.get('type') != 'turn.completed' or not self.session_id:
            return None
        sessions = Path(self.home, 'codex-home', 'sessions')
        files = sorted(sessions.glob(f'*/*/*/rollout-*{self.session_id}.jsonl'))
        try:  # codex may still be writing it; the turn's answer does not depend on this
            text = files[-1].read_text(encoding='utf-8', errors='replace') if files else ''
            lines = text.splitlines()
        except OSError:
            return None
        calls = []  # this turn's: the file holds the whole thread
        for line in lines:
            try:
                p = json.loads(line).get('payload') or {}
            except ValueError:
                continue
            if p.get('type') == 'task_started':
                calls = []
            elif p.get('type') == 'token_count' and p.get('info'):
                calls.append(p['info'])
        if not calls:
            return None
        held = [(c.get('last_token_usage') or {}).get('total_tokens', 0) for c in calls]
        return {'context': held[-1], 'window': calls[-1].get('model_context_window') or 0,
                'first': held[0]}  # fmt: skip

    def model(self, e):
        return None  # `codex exec --json` names no model: the turn keeps the one it asked for

    def steps(self, e):
        t, item = e.get('type'), e.get('item') or {}
        kind = item.get('type')
        if t == 'thread.started':
            self.session_id = e.get('thread_id') or self.session_id
        if t == 'item.started' and kind == 'mcp_tool_call':
            call = {'id': item['id'], 'args': item.get('arguments')}
            return [('tool_call', item.get('tool') or 'mcp', call)]
        if t == 'item.started' and kind == 'command_execution':
            return [
                ('tool_call', 'bash', {'id': item['id'], 'args': {'command': item.get('command')}})
            ]
        if t == 'item.completed':
            if kind == 'agent_message':
                text = item.get('text') or ''
                return [('model_text', 'assistant', {'text': text})] if text.strip() else []
            if kind == 'command_execution':
                failed = item.get('exit_code') not in (0, None)
                return [('tool_result', 'bash', {'id': item['id'], 'error': failed,
                                                 'text': item.get('aggregated_output', '')})]  # fmt: skip
            if kind == 'file_change':
                changes = item.get('changes') or []
                done = '\n'.join(f'{c.get("kind", "update")} {c.get("path", "")}' for c in changes)
                failed = item.get('status') == 'failed'
                return [('tool_call', 'edit', {'id': item['id'], 'args': {'changes': changes}}),
                        ('tool_result', 'edit', {'id': item['id'], 'text': done, 'error': failed})]  # fmt: skip
            if kind in ('mcp_tool_call', 'web_search'):
                return [
                    (
                        'tool_result',
                        kind,
                        {
                            'id': item['id'],
                            'text': json.dumps(item),
                            'error': item.get('status') == 'failed',
                        },
                    )
                ]
        if t in ('turn.failed', 'error'):  # `turn.failed` repeats the error before it
            message = (e.get('error') or {}).get('message') or e.get('message', '')
            if message.startswith('Reconnecting...') or (
                t == 'turn.failed' and message == self.error
            ):
                return []
            self.error = message
            return [('error', 'codex', {'message': events.readable(message)})]
        return []

    def done(self, e):
        return e.get('type') in ('turn.completed', 'turn.failed')

    def cleanup(self, home):
        auth = Path(home, 'codex-home', 'auth.json')
        if auth.is_file():  # what the CLI left: a renewed ChatGPT sign-in goes back to Varic
            self.auth_after = auth.read_text()
        auth.unlink(missing_ok=True)
        if self.totals:
            Path(home, 'usage.json').write_text(json.dumps(self.totals))
            Path(home, 'brief.txt').write_text(self.brief, encoding='utf-8')


HARNESSES = {'pi': Pi, 'claude': Claude, 'codex': Codex}
