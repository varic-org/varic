import base64
import csv
import http.server
import json
import subprocess
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from agents_core import proxy, sandbox
from agents_core.harnesses import Claude, Codex, Pi
from agents_core.login import Login, from_key

KEY = 'sk-or-real-secret-key'
AGENT = {'model': 'm', 'instructions': '', 'effort': '', 'tools': ['read', 'ls'],
         'workdir': r'C:\work\todo', 'network': True}  # fmt: skip


class Rt:
    bin, name = 'docker', 'docker'


def mounts(argv):
    return [next(csv.reader([v])) for f, v in zip(argv, argv[1:], strict=False) if f == '--mount']


def jwt(exp):
    body = base64.urlsafe_b64encode(json.dumps({'exp': exp}).encode()).decode().rstrip('=')
    return f'h.{body}.s'


class BoxTests(unittest.TestCase):
    def open(self, login, internet=True, **kw):
        def net(rt, tag, on):
            return sandbox.relay_names(on)[0]

        with patch.object(sandbox, 'runtime', return_value=Rt()), \
                patch.object(sandbox, 'has_image', return_value=True), \
                patch.object(sandbox, 'relay', side_effect=net):  # fmt: skip
            return sandbox.open_box(login, internet, **kw)

    def wrap(self, box, agent, harness_cls, name='pi'):
        home = tempfile.mkdtemp()
        harness = harness_cls([name])
        harness.box = box.url
        args, env = harness.spawn_args(agent, box.login, home)
        return box.wrap(args, {**env, **box.login.env}, agent, home, 'n')

    def test_the_real_key_never_enters_the_box(self):
        box = self.open(Login('pi', 'openrouter', {'OPENROUTER_API_KEY': KEY}))
        try:
            argv, env = self.wrap(box, AGENT, Pi)
            self.assertNotIn(KEY, json.dumps([argv, env]))
            self.assertEqual(env['OPENROUTER_API_KEY'], box.token)
            self.assertIn('type=bind,source=C:\\work\\todo,target=/work/app,readonly', argv)
            self.assertIn('/agent/home/sessions', argv)
            models = json.loads(box.login.files['models.json'])
            self.assertEqual(models['providers']['openrouter']['baseUrl'], box.url)
            self.assertTrue(box.url.startswith('http://varic-proxy:8080/'))
            self.assertEqual(proxy.TOKENS[box.token][1], {'Authorization': f'Bearer {KEY}'})
        finally:
            box.close()
        self.assertNotIn(box.token, proxy.TOKENS)

    def test_the_memory_folder_is_mounted_and_its_paths_become_box_paths(self):
        box = self.open(Login('pi', 'openrouter', {'OPENROUTER_API_KEY': KEY}))
        mem = '/w/agents/3/memory'
        try:
            bare, _ = self.wrap(box, AGENT, Pi)
            self.assertFalse([a for a in bare if mem in a])
            argv, _ = self.wrap(box, {**AGENT, 'memory': mem}, Pi)
            self.assertIn(f'type=bind,source={mem},target=/agent/memory,readonly', argv)
            self.assertEqual(len([a for a in argv if f'source={mem}/skills,' in a]), 2)
            agent = {**AGENT, 'memory': mem, 'instructions': f'Notes: {mem}/MEMORY.md'}
            argv, _ = self.wrap(box, agent, Pi)
            prompt = argv[argv.index('--system-prompt') + 1]
            self.assertTrue(prompt.endswith('Notes: /agent/memory/MEMORY.md'))
            argv, _ = self.wrap(box, {**AGENT, 'memory': '/w/a,b/memory'}, Pi)
            self.assertIn('type=bind,"source=/w/a,b/memory",target=/agent/memory,readonly', argv)
        finally:
            box.close()

    def test_a_json_argument_stays_json_and_its_paths_become_box_paths(self):
        # The gate rides in as `--settings '{"hooks": ... "node \\"<path>\\""}'`. Turning its
        # escape backslashes into slashes made it invalid JSON, and claude refused every
        # sandboxed turn that had a gate ("Invalid JSON provided to --settings").
        box = self.open(Login('claude', 'anthropic', {'ANTHROPIC_API_KEY': KEY}))
        try:
            home = tempfile.mkdtemp()
            harness = Claude(['claude'])
            harness.box, harness.gate = box.url, 'http://gate'
            args, env = harness.spawn_args(AGENT, box.login, home)
            settings = args[args.index('--settings') + 1]
            self.assertIn('\\"', settings)
            argv, _ = box.wrap(args, {**env, **box.login.env}, AGENT, home, 'n')
            swapped = json.loads(argv[argv.index('--settings') + 1])
            hook = swapped['hooks']['PreToolUse'][0]['hooks'][0]['command']
            self.assertEqual(hook, 'node "/agent/home/varic-gate.js"')
        finally:
            box.close()

    def test_a_comma_in_the_work_folder_reaches_docker_as_one_path(self):
        box = self.open(Login('pi', 'openrouter', {'OPENROUTER_API_KEY': KEY}))
        try:
            argv, _ = self.wrap(box, {**AGENT, 'workdir': r'C:\work\a,"b"'}, Pi)
        finally:
            box.close()
        self.assertIn(['type=bind', r'source=C:\work\a,"b"', 'target=/work/app', 'readonly'],
                      mounts(argv))  # fmt: skip

    def test_a_review_gets_its_work_folder_readonly_even_with_write_tools(self):
        box = self.open(Login('pi', 'openrouter', {'OPENROUTER_API_KEY': KEY}))
        agent = {**AGENT, 'tools': ['read', 'write']}
        try:
            writable, _ = self.wrap(box, agent, Pi)
            self.assertIn('type=bind,source=C:\\work\\todo,target=/work/app', writable)
            reviewing, _ = self.wrap(box, {**agent, 'review': True}, Pi)
            self.assertIn('type=bind,source=C:\\work\\todo,target=/work/app,readonly', reviewing)
        finally:
            box.close()

    def test_a_box_keeps_its_own_home_and_lets_claude_run_as_root(self):
        box = self.open(Login('pi', 'openrouter', {'OPENROUTER_API_KEY': KEY}))
        try:
            with patch.dict('os.environ', {'HOME': '/Users/me'}):
                argv, env = self.wrap(box, AGENT, Pi)
            pairs = [argv[i + 1] for i, a in enumerate(argv) if a == '--env']
            self.assertNotIn('HOME', pairs)
            self.assertIn('HOME=/tmp/home', pairs)
            self.assertIn('IS_SANDBOX=1', pairs)
        finally:
            box.close()

    def test_a_box_has_no_route_but_its_relay(self):
        login = Login('pi', 'openrouter', {'OPENROUTER_API_KEY': KEY})

        def nets(argv):
            return [argv[i + 1] for i, a in enumerate(argv) if a == '--network']

        for internet, network in ((on, sandbox.relay_names(on)[0]) for on in (False, True)):
            box = self.open(login, internet)
            try:
                argv, _ = self.wrap(box, {**AGENT, 'network': internet}, Pi)
            finally:
                box.close()
            self.assertEqual(nets(argv), [network])
            self.assertEqual('HTTPS_PROXY=http://varic-proxy:8080' in argv, internet)

    def test_codex_uses_the_proxy_provider_and_no_codex_sandbox(self):
        box = self.open(Login('codex', 'openai', {'OPENAI_API_KEY': KEY}))
        try:
            argv, _ = self.wrap(box, {**AGENT, 'tools': ['read', 'edit']}, Codex, 'codex')
            self.assertIn(f'model_providers.varic.base_url="{box.url}"', argv)
            self.assertIn('sandbox_mode="danger-full-access"', argv)
            self.assertNotIn(KEY, json.dumps(argv))
        finally:
            box.close()

    def test_a_job_token_on_varics_relay_is_forwarded_there_never_to_the_vendor(self):
        relay = 'https://varic.test/llm/anthropic'
        box = self.open(from_key('anthropic', 'vjt_job', base_url=relay))
        try:
            self.assertEqual(proxy.TOKENS[box.token], (relay, {'x-api-key': 'vjt_job'}))
            self.assertEqual(box.login.env['ANTHROPIC_BASE_URL'], box.url)
        finally:
            box.close()

    def test_codex_outside_a_sandbox_dials_the_relay_on_its_job_token(self):
        relay = 'https://varic.test/llm/openai/v1'
        argv, env = Codex(['codex']).spawn_args(
            AGENT, from_key('openai', 'vjt_job', base_url=relay), tempfile.mkdtemp()
        )
        self.assertIn(f'model_providers.varic.base_url="{relay}"', argv)
        self.assertEqual(env['VARIC_TURN_TOKEN'], 'vjt_job')

    def test_git_in_the_box_reads_the_checkout_as_the_host_does(self):
        repo = tempfile.mkdtemp()
        subprocess.run(['git', 'init', '-q', repo], check=True)
        subprocess.run(['git', '-C', repo, 'config', 'core.autocrlf', 'input'], check=True)
        self.assertEqual(sandbox._git_config(repo, 'core.autocrlf'), 'input')
        box = self.open(Login('pi', 'openrouter', {'OPENROUTER_API_KEY': KEY}))
        try:
            with patch.object(sandbox, '_git_config', return_value='true') as read:
                argv, _ = self.wrap(box, AGENT, Pi)
            with patch.object(sandbox, '_git_config', return_value=''):
                bare, _ = self.wrap(box, AGENT, Pi)
        finally:
            box.close()
        read.assert_called_with(AGENT['workdir'], 'core.autocrlf')
        self.assertIn('GIT_CONFIG_KEY_0=core.autocrlf', argv)
        self.assertIn('GIT_CONFIG_VALUE_0=true', argv)
        self.assertFalse([a for a in bare if a.startswith('GIT_CONFIG')])

    def test_git_in_the_box_gets_the_github_token_by_name_only_with_internet(self):
        agent = {**AGENT, 'git_token': 'ghs_secret'}
        for internet in (True, False):
            box = self.open(Login('pi', 'openrouter', {'OPENROUTER_API_KEY': KEY}), internet)
            try:
                with patch.object(sandbox, '_git_config', return_value='true'):
                    argv, env = self.wrap(box, agent, Pi)
            finally:
                box.close()
            self.assertNotIn('ghs_secret', ' '.join(argv))
            self.assertEqual(env.get('VARIC_GITHUB_TOKEN'), 'ghs_secret' if internet else None)
            self.assertEqual('VARIC_GITHUB_TOKEN' in argv, internet)
            if internet:
                self.assertIn('GIT_CONFIG_COUNT=2', argv)
                self.assertIn(f'GIT_CONFIG_KEY_1={sandbox.GIT_HELPER_KEY}', argv)
            else:
                self.assertIn('GIT_CONFIG_COUNT=1', argv)

    def test_the_box_user_has_a_name(self):
        box = self.open(Login('pi', 'openrouter', {'OPENROUTER_API_KEY': KEY}))
        run = tempfile.mkdtemp()
        try:
            with patch.object(sandbox.os, 'getuid', create=True, return_value=996), \
                    patch.object(sandbox.os, 'getgid', create=True, return_value=996), \
                    patch.object(sandbox, 'RUN_DIR', sandbox.Path(run, 'r')):  # fmt: skip
                argv, _ = self.wrap(box, AGENT, Pi)
        finally:
            box.close()
        passwd = sandbox.Path(run, 'r', 'passwd')
        self.assertIn('996:996', argv)
        self.assertIn(f'type=bind,source={passwd},target=/etc/passwd,readonly', argv)
        self.assertIn('agent:x:996:996:agent:/tmp/home:/bin/bash', passwd.read_text())

    def test_subscriptions_go_through_the_proxy_too(self):
        claude = self.open(Login('claude', 'anthropic', {'CLAUDE_CODE_OAUTH_TOKEN': 'oat-real'}))
        self.assertEqual(claude.login.env['CLAUDE_CODE_OAUTH_TOKEN'], claude.token)
        self.assertEqual(proxy.TOKENS[claude.token][1], {'Authorization': 'Bearer oat-real'})
        claude.close()
        auth = {'tokens': {'access_token': jwt(time.time() + 3600), 'account_id': 'acct'}}
        codex = self.open(Login('codex', 'openai', files={'auth.json': json.dumps(auth)}))
        self.assertEqual(proxy.TOKENS[codex.token][0], 'https://chatgpt.com/backend-api/codex')
        self.assertEqual(proxy.TOKENS[codex.token][1]['chatgpt-account-id'], 'acct')
        self.assertEqual(codex.login.files, {})
        codex.close()

    def test_a_stale_chatgpt_sign_in_runs_on_the_host_only_unrequired_and_says_so(self):
        auth = {'tokens': {'access_token': jwt(time.time() + 60), 'account_id': 'acct'}}
        login, notes = Login('codex', 'openai', files={'auth.json': json.dumps(auth)}), []
        self.assertIsNone(self.open(login, note=notes.append))
        self.assertEqual(notes, ['Ran on this computer: the ChatGPT sign-in is about to expire, '
                                 'and codex renews it here.'])  # fmt: skip
        with self.assertRaisesRegex(
            sandbox.Unavailable, 'sign in again in AI providers, or turn off'
        ):
            self.open(login, required=True)
        with patch.object(sandbox, 'ON_BOX', True), self.assertRaises(sandbox.Unavailable):
            self.open(login)

    def test_no_other_codex_login_falls_back_to_the_host(self):
        api_key = {'auth_mode': 'apikey', 'OPENAI_API_KEY': KEY}  # codex login --with-api-key
        box = self.open(Login('codex', 'openai', files={'auth.json': json.dumps(api_key)}))
        self.assertEqual(proxy.TOKENS[box.token][1], {'Authorization': f'Bearer {KEY}'})
        box.close()
        for blob in ('{}', '[]', 'not json', json.dumps({'tokens': {'access_token': 'opaque'}}),
                     json.dumps({'tokens': 'x'}), json.dumps({'tokens': {'access_token': jwt('soon')}})):  # fmt: skip
            with self.subTest(blob=blob), \
                    self.assertRaisesRegex(sandbox.Unavailable, 'cannot read this ChatGPT sign-in'):  # fmt: skip
                self.open(Login('codex', 'openai', files={'auth.json': blob}))

    def test_pi_with_gemini_runs_in_the_box_through_the_proxy(self):
        box = self.open(Login('pi', 'google', {'GEMINI_API_KEY': KEY}))
        try:
            argv, env = self.wrap(box, AGENT, Pi)
            self.assertNotIn(KEY, json.dumps([argv, env]))
            self.assertEqual(env['GEMINI_API_KEY'], box.token)
            self.assertIn('GEMINI_API_KEY', argv)
            models = json.loads(box.login.files['models.json'])
            self.assertEqual(models['providers']['google']['baseUrl'], box.url)
            self.assertEqual(proxy.TOKENS[box.token], (
                'https://generativelanguage.googleapis.com/v1beta', {'x-goog-api-key': KEY}))  # fmt: skip
        finally:
            box.close()

    def test_a_sandbox_that_is_set_up_never_runs_a_turn_on_the_host(self):
        with self.assertRaisesRegex(
            sandbox.Unavailable,
            "Pi with xai can't run in the sandbox yet: "
            'turn off Run in a sandbox or pick another provider',
        ):
            self.open(Login('pi', 'xai', {'XAI_API_KEY': KEY}))

    def test_a_required_sandbox_fails_the_turn_without_a_runtime(self):
        login = Login('pi', 'openrouter', {'OPENROUTER_API_KEY': KEY})
        with patch.object(sandbox, 'runtime', return_value=None):
            self.assertIsNone(sandbox.open_box(login))
            with self.assertRaisesRegex(
                sandbox.Unavailable, 'Start Docker Desktop, or turn off Run'
            ):
                sandbox.open_box(login, required=True)
            with patch.object(sandbox, 'runtime', return_value=Rt()), \
                    patch.object(sandbox, 'has_image', return_value=False), \
                    patch.object(sandbox, '_old_images', return_value=[]), \
                    self.assertRaisesRegex(sandbox.Unavailable, 'Set up the sandbox on the Agents'):  # fmt: skip
                sandbox.open_box(login, required=True)
            with patch.object(sandbox, 'ON_BOX', True), \
                    self.assertRaisesRegex(sandbox.Unavailable, 'on this worker: no container'):  # fmt: skip
                sandbox.open_box(login)

    def test_a_turn_never_downloads_the_image_itself(self):
        login = Login('pi', 'openrouter', {'OPENROUTER_API_KEY': KEY})
        with patch.object(sandbox, 'runtime', return_value=Rt()), \
                patch.object(sandbox, 'has_image', return_value=False), \
                patch.object(sandbox, '_old_images', return_value=[]):  # fmt: skip
            self.assertIsNone(sandbox.open_box(login))

    def test_an_outdated_image_is_rebuilt_not_skipped(self):
        login, notes = Login('pi', 'openrouter', {'OPENROUTER_API_KEY': KEY}), []
        with patch.object(sandbox, 'runtime', return_value=Rt()), \
                patch.object(sandbox, 'has_image', return_value=False), \
                patch.object(sandbox, '_old_images', return_value=['varic-agent:old']), \
                patch.object(sandbox, 'image') as build, \
                patch.object(sandbox, 'relay', return_value='varic-agents-net'):  # fmt: skip
            box = sandbox.open_box(login, note=notes.append)
        box.close()
        build.assert_called_once()
        self.assertIn('Updating the sandbox', notes[0])


class ProxyTests(unittest.TestCase):
    def test_swaps_the_token_for_the_real_key_and_refuses_unknown_tokens(self):
        seen = {}

        class Upstream(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen['path'], seen['auth'] = self.path, self.headers.get('Authorization')
                if self.headers.get_all('x-goog-api-key'):
                    seen['goog'] = self.headers.get_all('x-goog-api-key')
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                self.wfile.write(b'data: hi\n\n')

            def log_message(self, *a):
                pass

        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Upstream)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        upstream = f'http://127.0.0.1:{server.server_port}/v1'
        token = proxy.register(upstream, {'Authorization': 'Bearer real'})
        try:
            r = httpx.post(proxy.url(token, '127.0.0.1') + '/chat/completions', json={'x': 1},
                           headers={'Authorization': f'Bearer {token}'})  # fmt: skip
            self.assertEqual((r.status_code, r.text), (200, 'data: hi\n\n'))
            self.assertEqual(seen, {'path': '/v1/chat/completions', 'auth': 'Bearer real'})
            proxy.TOKENS[token] = (upstream, {'x-goog-api-key': 'real'})
            httpx.post(proxy.url(token, '127.0.0.1') + '/m', json={},
                       headers={'X-Goog-Api-Key': token})  # fmt: skip
            self.assertEqual(seen['goog'], ['real'])
        finally:
            proxy.revoke(token)
            server.shutdown()
            server.server_close()
        self.assertEqual(httpx.post(proxy.url(token, '127.0.0.1') + '/x').status_code, 404)


class RelayTests(unittest.TestCase):
    def test_turns_starting_together_start_one_relay(self):
        state, errors, started = {'net': False, 'relay': ''}, [], []

        def run(argv, **kw):
            time.sleep(0.02)
            if argv[1:3] == ['network', 'inspect']:
                return SimpleNamespace(returncode=0 if state['net'] else 1)
            if argv[1:3] == ['network', 'create']:
                if state['net']:
                    raise subprocess.CalledProcessError(1, argv)
                state['net'] = True
            if argv[1] == 'inspect':
                return SimpleNamespace(stdout=state['relay'], returncode=0)
            if argv[1] == 'rm':
                state['relay'] = ''
            if argv[1] == 'run':
                label = argv[argv.index('--label') + 1].split('=', 1)[1]
                state['relay'] = f'{label} true'
                started.append(label)
            return SimpleNamespace(returncode=0, stdout='')

        def turn():
            try:
                sandbox.relay(Rt(), 'img', True)
            except Exception as exc:
                errors.append(exc)

        with patch.object(sandbox, '_run', side_effect=run), \
                patch.object(sandbox.proxy, 'port', return_value=5555), \
                patch.object(sandbox.proxy, 'unix_socket'):  # fmt: skip
            threads = [threading.Thread(target=turn) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual((errors, len(started)), ([], 1))
        self.assertTrue(state['relay'].endswith(' true'))

    def test_two_agents_on_one_computer_never_touch_each_others_relay(self):
        up, removed = {}, []

        def run(argv, **kw):
            if argv[1] == 'inspect':
                return SimpleNamespace(stdout=up.get(argv[-1], ''), returncode=0)
            if argv[1] == 'rm':
                removed.extend([argv[-1]] if up.pop(argv[-1], '') else [])
            if argv[1] == 'run':
                label = argv[argv.index('--label') + 1].split('=', 1)[1]
                up[argv[argv.index('--name') + 1]] = f'{label} true'
            return SimpleNamespace(returncode=0, stdout='')

        networks = []
        with patch.object(sandbox, '_run', side_effect=run), \
                patch.object(sandbox.proxy, 'unix_socket'):  # fmt: skip
            for port, root in ((5555, '/d/box/1'), (6666, '/d/box/2'), (5555, '/d/box/1')):
                with patch.object(sandbox.proxy, 'port', return_value=port), \
                        patch.object(sandbox, 'RUN_DIR', sandbox.Path(root)):  # fmt: skip
                    networks.append(sandbox.relay(Rt(), 'img', True))
        self.assertEqual((removed, len(up), networks[0] == networks[2]), ([], 2, True))
        self.assertNotEqual(networks[0], networks[1])


class DetectTests(unittest.TestCase):
    def runtimes(self, up):
        def detect(run, candidates):
            return type('Rt', (), {'bin': candidates[0], 'name': candidates[0]})()

        with patch.object(sandbox.container, 'detect', side_effect=detect), \
                patch.object(sandbox, '_up', side_effect=lambda rt: rt.name in up):  # fmt: skip
            rt, running = sandbox.detect()
        return rt.name, running

    def test_the_running_runtime_wins_over_a_stopped_podman(self):
        self.assertEqual(self.runtimes({'docker'}), ('docker', True))
        self.assertEqual(self.runtimes({'podman'}), ('podman', True))

    def test_with_none_running_docker_is_the_one_setup_can_start(self):
        self.assertEqual(self.runtimes(set()), ('docker', False))


class ImageTests(unittest.TestCase):
    def test_the_build_feeds_the_dockerfile_and_reports_each_step(self):
        class Proc:
            def __init__(self, argv, **kw):
                self.stdin = type('In', (), {'write': fed.append, 'close': lambda s: None})()
                self.stdout = [
                    b'#1 [internal] load build definition\n',
                    b'#5 [2/3] RUN apt-get update\n',
                    b'#5 0.4 Get:1 http://deb.debian.org\n',
                    b'STEP 3/3: RUN npm install -g pi\n',
                ]

            def wait(self):
                return 0

            def kill(self):
                pass

        fed, steps = [], []
        with patch.object(sandbox, 'has_image', return_value=False), \
                patch.object(sandbox, '_old_images', return_value=[]), \
                patch.object(sandbox.subprocess, 'Popen', Proc):  # fmt: skip
            sandbox.image(Rt(), steps.append)
        self.assertEqual(fed, [sandbox.IMAGE_FILE.read_bytes()])
        self.assertEqual(steps, ['#5 [2/3] RUN apt-get update', 'STEP 3/3: RUN npm install -g pi'])
