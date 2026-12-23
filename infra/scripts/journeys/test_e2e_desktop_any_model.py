"""Journey: a project on this computer that does NOT run on Claude, end to end (ANY_MODEL_PLAN
slice 10): ChatGPT on codex, and Gemini and the user's own server on pi, the server on
either of its wires.

One run per AI, all through the app's own routes, as a person goes:

    a project with no AI chosen     -> the checklist asks for one; Run and Set up refuse by name
    choose the AI (Settings → AI) -> the checklist asks for THAT vendor's key (or Test server)
    connect it                      -> the checklist is done
    Set up                          -> the app's box agent runs setup on that AI, verified
    a ticket, Run                   -> the real runner runs it on that AI, `done`, a branch left
    turn the rulebook on            -> the box agent scans the folder on that AI, `ready`

NO MODEL RUNS. `codex` and `pi` on PATH are `e2e_desktop_vendor_stub.py`; `pi`
dials the journey's fake server (`fake_servers_harness.OverHttp`), the server the project
connected and tested. The pre-map and a Gemini setup run on Varic's own HTTP loop on the
project's key, so OpenAI and Google are fakes on loopback too. The scan is one turn of the
project's own CLI.
`claude` on PATH only writes down that it was started: nothing here may
start it, and the project's stored Claude token is never what pays.

    python -m unittest infra.scripts.journeys.test_e2e_desktop_any_model -v
"""

import glob
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

import _desktop_stack as stack  # noqa: E402
from _journey_case import BUDGET_S, TICKET, DesktopJourney  # noqa: E402
from _platform import WIN, write_cli  # noqa: E402

sys.path.insert(0, os.path.join(stack.REPO_ROOT, 'services'))
import e2e_desktop_setup as setup_kit  # noqa: E402 -- the app's box agent as a child
import e2e_desktop_sse as sse  # noqa: E402
import e2e_kit  # noqa: E402

from credentials_core.checks import fake_servers_harness as fsh  # noqa: E402

VENDOR_STUB = os.path.join(stack.SCRIPTS, 'e2e_desktop_vendor_stub.py')
NO_MODEL = 'No AI chosen for this project'
KEYS = {'openai': 'sk-e2e-FAKE-openai-own', 'google': 'e2e-FAKE-gemini-own'}
SERVED, SERVER_KEY = 'stub-model', 'tok-e2e-own-server'
#: The words the stubbed CLIs (or, for pi, the fake server) answer a scan and a setup with.
RULEBOOK = '## tests\n\n### location\n\nTests live beside the code. Evidence: README.md'
RUNBOOK = (
    '# How to run\n\nRead the README.\n\n```setup-result\n'
    '{"end_check": [{"kind": "file_exists", "path": "README.md"}]}\n```'
)
NOTE_CLAUDE = (
    'import json, os, sys\n'
    'out = os.environ.get("E2E_STUB_DIR", "")\n'
    'if out:\n'
    '    json.dump({"argv": sys.argv[1:]}, open(os.path.join(out, f"claude-{os.getpid()}.json"), "w"))\n'
    'sys.exit(3)\n'
)


PREMAP = 'CODEBASE MAP\n\nThe change belongs in calc.'


def kind_of(said):
    """Which read-only stage, or setup, a request to a vendor is -- '' for anything else."""
    if 'pre-mapping the codebase' in said:
        return 'premap'
    return 'scan' if '<<<RULEBOOK>>>' in said else 'setup' if 'setup-result' in said else ''


def answer_for(kind):
    return {'scan': f'<<<RULEBOOK>>>\n{RULEBOOK}\n<<<END>>>', 'setup': RUNBOOK}.get(kind, PREMAP)


class OwnServer:
    """The user's model server: `FakeServer` for the connect and Test server, and the answer a
    scan or a setup is waiting for when one asks -- on the one wire it speaks."""

    def __init__(self, wire):
        self.fake = fsh.FakeServer(models=(SERVED,), key=SERVER_KEY, messages=wire == 'messages',
                                   chat=wire != 'messages')  # fmt: skip
        self.wire, self.asked = wire, []

    def __call__(self, request):
        path = request.url.path
        chat = path.endswith('/chat/completions')
        if request.method == 'POST' and (chat or path.endswith('/messages')):
            body = json.loads(request.content or b'{}')
            kind = kind_of(json.dumps(body))
            served = self.fake.chat if chat else self.fake.messages
            if kind and served and body.get('model') == SERVED:
                self.asked.append((kind, path))
                text = answer_for(kind)
                if body.get('stream'):
                    sse_body = ''.join(fsh._sse(text, [], chat, body)).encode()
                    return fsh.httpx.Response(
                        200, headers={'content-type': 'text/event-stream'}, content=sse_body
                    )
                return fsh.httpx.Response(200, json=fsh._reply(text, [], chat, body))
        return self.fake(request)


class OpenAI:
    """OpenAI's API for a ChatGPT project's pre-map and scan, which run on Varic's own loop
    (not on codex): the answer each is waiting for, on the project's own key."""

    def __init__(self):
        self.asked = []  # (kind, key)

    def __call__(self, request):
        if request.method == 'POST' and request.url.path.endswith('/chat/completions'):
            body = json.loads(request.content or b'{}')
            kind = kind_of(json.dumps(body))
            key = (request.headers.get('authorization') or '').removeprefix('Bearer ')
            self.asked.append((kind, key))
            text = answer_for(kind)
            if body.get('stream'):
                sse_body = ''.join(fsh._sse(text, [], True, body)).encode()
                return fsh.httpx.Response(
                    200, headers={'content-type': 'text/event-stream'}, content=sse_body
                )
            return fsh.httpx.Response(200, json=fsh._reply(text, [], True, body))
        return fsh.httpx.Response(404, json={'error': {'message': 'not found'}})


class Google:
    """Google's API for a Gemini setup, pre-map and scan, which run on Varic's own loop (not on
    pi): the answer each is waiting for, on the project's own key."""

    def __init__(self):
        self.keys, self.asked = [], []

    def __call__(self, request):
        if request.method == 'POST' and request.url.path.endswith(':generateContent'):
            key = request.headers.get('x-goog-api-key')
            kind = kind_of((request.content or b'').decode('utf-8', 'replace'))
            self.keys.append(key)
            self.asked.append((kind, key))
            part = {'text': answer_for(kind)}
            return fsh.httpx.Response(200, json={
                'candidates': [{'content': {'role': 'model', 'parts': [part]}, 'finishReason': 'STOP'}],
                'usageMetadata': {'promptTokenCount': 1, 'candidatesTokenCount': 1},
            })  # fmt: skip
        return fsh.httpx.Response(404, json={'error': {'message': 'not found'}})


@unittest.skipIf(WIN, 'the runner and the box agent do not run on Windows')
class TestE2EDesktopAnyModel(DesktopJourney):
    def setUp(self):
        super().setUp()
        S = self.S
        for cli in ('codex', 'pi'):
            write_cli(S['binhome'], cli, S['py'], VENDOR_STUB,
                      {'E2E_STUB_AS': cli, 'E2E_STUB_DIR': S['stub_dir']})  # fmt: skip
        note = os.path.join(S['tmp'], 'note_claude.py')
        with open(note, 'w') as f:
            f.write(NOTE_CLAUDE)
        write_cli(S['binhome'], 'claude', S['py'], note, {'E2E_STUB_DIR': S['stub_dir']})
        # A unix socket's path has a ~104-byte ceiling on macOS, and a turn on a CLI that owns
        # its tools binds one under TMPDIR (`stdio_proxy`): the journey's own nested temp dir
        # is too deep for it, where the app's TMPDIR is not. The children get a short one.
        short = tempfile.mkdtemp(prefix='vj', dir='/tmp')
        self.addCleanup(shutil.rmtree, short, True)
        S['clean']['TMPDIR'] = short
        # The shared boot chooses Claude on a stored subscription (the classic journey's
        # project). This one starts with nothing chosen and nothing connected.
        self.ok('PATCH', f'/projects/{self.pid}/', {'harness_id': '', 'model_access': 'api_key'})
        self.ok('PUT', f'/projects/{self.pid}/credentials/', {'clear': ['subscription']})
        self.agent = None
        self.addCleanup(lambda: self.agent and self.agent.end())

    # -- the four AIs ---------------------------------------------------------------------
    def test_every_ai_runs_end_to_end(self):
        """One journey per AI, each on a fresh stack (R596 names this one test)."""
        cells = {
            'chatgpt_on_codex': self.chatgpt,
            'gemini_on_pi': self.gemini,
            'own_server_on_chat_completions': lambda: self.assertEqual(
                self.own_server('chat-completions'), {'/v1/chat/completions'}),
            'own_server_on_messages': lambda: self.assertEqual(
                self.own_server('messages'), {'/v1/messages'}),
        }  # fmt: skip
        for i, (name, cell) in enumerate(cells.items()):
            if i:
                self.doCleanups()
                self.setUp()
            with self.subTest(name):
                cell()

    def chatgpt(self):
        openai = OpenAI()
        with fsh.OverHttp(openai) as http:
            self.S['clean']['VARIC_OPENAI_BASE_URL'] = http.url
            try:
                self.journey('openai', choose=lambda: self.choose_builtin('codex', 'openai'),
                             cli='codex', asks='Connect OpenAI', title='OpenAI')  # fmt: skip
            finally:
                self.S['clean'].pop('VARIC_OPENAI_BASE_URL', None)
        self.assertEqual({key for _, key in openai.asked}, {KEYS['openai']}, openai.asked)

    def gemini(self):
        google = Google()
        with fsh.OverHttp(google) as http:
            self.S['clean']['VARIC_GOOGLE_BASE_URL'] = http.url
            try:
                self.journey('google', choose=lambda: self.choose_builtin('gemini', 'google'),
                             cli='pi', asks='Connect Google Gemini', title='Google Gemini')  # fmt: skip
            finally:
                self.S['clean'].pop('VARIC_GOOGLE_BASE_URL', None)
        self.assertIn('setup', {k for k, _ in google.asked}, google.asked)
        self.assertEqual(set(google.keys), {KEYS['google']}, google.keys)

    def own_server(self, wire):
        server = OwnServer(wire)
        with fsh.OverHttp(server) as http:
            self.server = server
            self.journey('endpoint', choose=lambda: self.choose_server(http.url), cli='pi',
                         asks='Connect your server', title='Your server')  # fmt: skip
        self.assertEqual({k for k, _ in server.asked}, {'setup', 'scan'}, server.asked)
        dialled = [n['dialled'] for n in self.notes('pi')]
        asked = {p for _, p in server.asked}
        self.assertTrue(dialled and all(d['url'].endswith(tuple(asked)) for d in dialled), dialled)
        return asked

    # -- one person's way through ---------------------------------------------------------
    def journey(self, provider, *, choose, cli, asks, title):
        nothing = self.credentials_step()
        self.assertEqual(nothing['title'], 'Choose this project’s AI', nothing)
        ticket = self.ok('POST', '/tickets/', {'type': 'feature', **TICKET})
        status, refused = self.api('POST', f'/tickets/{ticket["id"]}/run/')
        self.assertEqual(status, 409, refused)
        self.assertIn(NO_MODEL, str(refused))

        connect = choose()
        before = self.credentials_step()
        self.assertEqual((before['state'], before['title']), ('todo', asks), before)
        connect()
        after = self.credentials_step()
        self.assertEqual((after['state'], after['title']), ('done', title), after)
        self.assertNotIn('Claude', json.dumps(self.readiness()))

        self.set_up()
        setups = [n for n in self.notes(cli) if n['kind'] == 'setup']
        if cli != 'pi':  # a server and Gemini are set up over Varic's own loop, not pi
            self.assertTrue(setups, f'setup never started {cli}{self.evidence()}')
            self.assertOwnKey(setups, provider)

        terminal = self.run_to_terminal(ticket['id'])
        self.assertEqual(terminal, 'done', f'{self.ticket_status(ticket["id"])}{self.evidence()}')
        job = [b for b in self.branches() if b != 'main']
        self.assertEqual(len(job), 1, job)
        self.assertIn(f'{cli} stub commit', self.git('log', '--oneline', job[0]))
        work = [n for n in self.notes(cli) if n['kind'] == 'work']
        self.assertTrue(work, self.evidence())
        self.assertOwnKey(work, provider)

        rulebook = self.scan()
        self.assertIn('Tests live beside the code', rulebook.get('system_md') or '', rulebook)
        # The scan is one turn of the project's own CLI, in the person's folder, on its key.
        scans = [n for n in self.notes(cli) if n['kind'] == 'scan']
        self.assertTrue(scans, f'the scan never started {cli}{self.evidence()}')
        self.assertEqual({os.path.realpath(n['cwd']) for n in scans},
                         {os.path.realpath(self.S['repo'])})  # fmt: skip
        self.assertOwnKey(scans, provider, by_agent=True)
        self.assertEqual(self.notes('claude'), [], 'claude was started for a project not on it')

    # -- the steps --------------------------------------------------------------------------
    def choose_builtin(self, harness_id, provider):
        """Settings → AI: pick the built-in; the connect is Settings → AI providers."""
        self.ok('PATCH', f'/projects/{self.pid}/', {'harness_id': harness_id})
        return lambda: self.ok('PUT', f'/projects/{self.pid}/credentials/',
                               {'provider_keys': {provider: KEYS[provider]}})  # fmt: skip

    def choose_server(self, url):
        """Settings → AI → My model: connect, Test server; then the My model harness on it."""
        self.ok('PATCH', f'/projects/{self.pid}/', {'model_access': 'api_key'})
        harness = self.web.call('POST', '/api/devtools/harnesses/', {
            'name': f'My model · {SERVED}', 'worker_model': f'endpoint/{SERVED}',
            'review_model': f'endpoint/{SERVED}',
            'agent_models': {a: f'endpoint/{SERVED}'
                             for a in ('sherlock', 'bughunter', 'architect', 'auditor')},
        })  # fmt: skip
        self.ok('PATCH', f'/projects/{self.pid}/', {'harness_id': harness['id']})

        def connect():
            body = {'base_url': url, 'token': SERVER_KEY}
            api = _Api(self.web, self)
            run_id, page = e2e_kit.tested_server(api, self.pid, body)
            self.assertEqual((page.get('state'), page.get('blocking')), ('done', []), page)
            self.ok('PUT', f'/projects/{self.pid}/endpoint/', {**body, 'check_run_id': run_id})

        return connect

    def set_up(self):
        self.ok('PATCH', f'/projects/{self.pid}/', {'setup_enabled': True})
        status, rows = setup_kit.mint(self.S['origin'], self.S['env']['VARIC_HOST_TOKEN'])
        self.assertEqual(status, 200, rows)
        self.agent = setup_kit.Agent(self.S['py'], self.S['origin'], self.S['clean'],
                                     self.S['binhome'], os.path.join(self.S['tmp'], 'agent'),
                                     os.path.join(self.S['tmp'], 'agent.log'),
                                     kinds='setup,agents,rulebook_scan')  # fmt: skip
        self.agent.start(rows[0]['token'])
        # Set up, as the How to run tab presses it. The agent may not have polled yet: the
        # press is then queued (202) and starts on its own when it does.
        run, _ = sse.press_setup(self.web, self.pid)
        self.assertIn(run.status, (200, 202), run.detail)
        if run.status == 200:
            run.until(lambda f: f.get('event') == 'done' or f.get('kind') in ('done', 'error'),
                      BUDGET_S)  # fmt: skip

        def finished():
            step = next(s for s in self.readiness()['steps'] if s['key'] == 'setup')
            return step if step['state'] in ('done', 'failed') else None

        step = stack.poll(finished, BUDGET_S) or {}
        self.assertEqual(step.get('state'), 'done', f'{step}\n{self._agent_log()}')
        status = self.ok('GET', '/setup/status/')
        self.assertIn('# How to run', status.get('runbook') or '', status)

    def scan(self):
        self.ok('PATCH', f'/projects/{self.pid}/', {'rulebook_enabled': True})

        def ready():
            status, rb = self.api('GET', f'/projects/{self.pid}/rulebook/')
            return rb if status == 200 and rb.get('scan_state') in ('ready', 'failed') else None

        rb = stack.poll(ready, BUDGET_S, self.agent.proc) or {}
        self.assertEqual(rb.get('scan_state'), 'ready', f'{rb}{self.evidence()}')
        return rb

    # -- what is read back ----------------------------------------------------------------
    def readiness(self):
        return self.ok('GET', f'/projects/{self.pid}/readiness/')

    def credentials_step(self):
        return next(s for s in self.readiness()['steps'] if s['key'] == 'credentials')

    def notes(self, cli):
        out = []
        for path in sorted(glob.glob(os.path.join(self.S['stub_dir'], f'{cli}-*.json'))):
            with open(path) as f:
                out.append(json.load(f))
        return out

    def assertOwnKey(self, notes, provider, by_agent=False):
        """Every start held the project's own credential for this AI, and no Claude one. A start
        by the agent engine gives pi a Gemini key as Google's own variable."""
        for n in notes:
            cred = n['credential']
            if provider == 'openai':
                self.assertEqual(
                    cred.get('auth.json') or cred.get('OPENAI_API_KEY'), KEYS['openai'], n
                )
            elif provider == 'google' and by_agent:
                self.assertEqual(cred.get('GEMINI_API_KEY'), KEYS['google'], n)
            elif provider == 'google':
                self.assertEqual(cred.get('VARIC_ENDPOINT_KEY'), KEYS['google'], n)
                self.assertNotIn('GEMINI_API_KEY', cred, n)
            else:
                self.assertEqual(cred.get('VARIC_ENDPOINT_KEY'), SERVER_KEY, n)
            self.assertNotIn('ANTHROPIC_API_KEY', cred, n)
            self.assertNotIn('CLAUDE_CODE_OAUTH_TOKEN', cred, n)

    def _agent_log(self):
        try:
            with open(os.path.join(self.S['tmp'], 'agent.log')) as f:
                return f.read()[-3000:]
        except OSError:
            return '(no agent log)'


class _Api:
    """`e2e_kit.tested_server` speaks `(status, body)` on a devtools path."""

    def __init__(self, web, case):
        self.web, self.case = web, case

    def call(self, method, path, body=None):
        return self.web.try_call(method, f'/api/devtools{path}', body)


if __name__ == '__main__':
    unittest.main()
