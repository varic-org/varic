"""Run: PYTHONPATH=services python -m unittest agents_core.tests.test_agents_browser -v"""

import http.server
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from agents_core import browser, gate, turn, varic_tools
from agents_core.harnesses import Pi
from agents_core.login import Login
from agents_core.proc import Proc

HTML = b"""<!doctype html><h1>Browser fixture</h1>
<label>Name <input id="name"></label><button id="go">Go</button>
<p id="result"></p><a id="download" download="fixture.txt" href="data:text/plain,hello">Save</a>
<script>
document.querySelector('#name').onkeydown = event => {
  if (event.key === 'Enter') document.querySelector('#go').focus()
}
document.querySelector('#go').onclick = () => {
  document.querySelector('#result').textContent = 'Hello ' + document.querySelector('#name').value
  console.error('fixture error')
}
</script>"""


class BrowserTests(unittest.TestCase):
    def test_install_builds_only_for_a_cache_miss(self):
        runtime = object()
        with (
            patch.object(browser, 'ready', side_effect=[False, True]),
            patch.object(browser.sandbox, 'image', return_value='varic-agent:test'),
            patch.object(browser.sandbox, '_build') as build,
        ):
            browser.install(runtime)
            browser.install(runtime)
        build.assert_called_once()
        recipe = build.call_args.kwargs['recipe']
        self.assertTrue(recipe.startswith(b'FROM varic-agent:test\n'))
        self.assertIn(b'playwright install --with-deps chromium', recipe)

    def test_turn_lists_browser_only_in_a_ready_sandbox(self):
        for state in (None, 'installing', 'failed', 'ready'):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as home:
                sink = Mock()
                sink.cancelled.return_value = True
                approval = gate.Gate([], sink.step)
                try:
                    login = Login('pi', 'openrouter', {'OPENROUTER_API_KEY': 'test-key'})
                    box = Mock(
                        login=login, token='sandbox-token', rt=SimpleNamespace(name='docker')
                    )
                    box.wrap.return_value = ([], {})
                    harness = Pi()
                    agent = {'workdir': home, 'tools': ['read'], 'effort': '', 'model': '',
                             'instructions': ''}  # fmt: skip
                    if state:
                        agent['browser'] = {'state': state, 'message': f'Browser {state}'}
                    with (
                        patch.object(turn.sandbox, 'open_box', return_value=box),
                        patch.object(browser, 'ready', return_value=True),
                        patch.object(turn, 'Proc'),
                        patch.object(turn.proxy, 'url', return_value='http://proxy'),
                    ):
                        result = turn.run(agent, 'Hello', login, harness, home, sink,
                                          gate=approval.token)  # fmt: skip
                    self.assertEqual(result[0], 'cancelled', result)
                    self.assertEqual('browser' in varic_tools.names(harness.tool_groups),
                                     state == 'ready')  # fmt: skip
                    if state in ('installing', 'failed'):
                        sink.step.assert_any_call(
                            'status', 'browser', {'message': f'Browser {state}'}
                        )
                    box.close.assert_called_once()
                finally:
                    approval.close()

    @unittest.skipUnless(shutil.which('node') and os.environ.get('VARIC_TEST_BROWSER'),
                         'set VARIC_TEST_BROWSER with Playwright and Chromium available')  # fmt: skip
    def test_actions_against_a_local_page(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Type', 'text/html')
                self.end_headers()
                self.wfile.write(HTML)

            def log_message(self, *_):
                pass

        with http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with tempfile.TemporaryDirectory() as home:
                    env = {key: value for key, value in os.environ.items() if key != 'HTTPS_PROXY'}
                    script = shutil.copy(browser._SCRIPT, home)
                    proc = Proc(['node', script, home], env, home)
                    web = browser.TurnBrowser(SimpleNamespace(), home, home)
                    web.proc = proc

                    def call(action, **inputs):
                        return web.call('browser', {'action': action, **inputs}, None)

                    try:
                        url = f'http://127.0.0.1:{server.server_port}/'
                        self.assertEqual(call('open', url=url), url)
                        self.assertIn('heading "Browser fixture"', call('snapshot'))
                        call('type', selector='#name', text='Varic')
                        call('press', selector='#name', key='Enter')
                        call('press', key='Enter')
                        self.assertEqual(
                            call('wait_for_text', text='Hello Varic'), 'Text is visible.'
                        )
                        self.assertIn('fixture error', call('console_errors'))
                        self.assertTrue(
                            Path(call('screenshot')).read_bytes().startswith(b'\x89PNG')
                        )
                        call('click', selector='#download')
                        with self.assertRaisesRegex(ValueError, 'HTTP or HTTPS'):
                            call('open', url='file:///etc/passwd')
                    finally:
                        web.close()
                    self.assertEqual(proc.process.returncode, 0)
                    self.assertEqual(
                        [p.read_text() for p in Path(home).glob('download-*')], ['hello']
                    )
            finally:
                server.shutdown()
                worker.join()
