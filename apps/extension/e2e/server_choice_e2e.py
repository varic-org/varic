"""R730 in a real Chromium: a fresh install points at NO server and asks for one; it refuses
what is not a Varic server, talks to the chosen server only, and Disconnect goes back to
asking.

Four stand-in servers, all loopback so a LOCAL build may choose them (production builds take
https only):
  :9100  another Varic server, never chosen — records every request it gets, and its
         connect page tries to hand over a token
  :9101  a Varic server serving extension contract 1, with an /extension/connect page that
         posts a token the way the real one does — records every request
  :9102  a site that is not Varic
  :9103  a Varic server too old for this extension (contract 0)

Build first (a development build grants loopback servers at install, so no Chrome prompt):

    VARIC_ENV=local npm run build --prefix apps/extension
    python apps/extension/e2e/server_choice_e2e.py

The panel is opened as a tab (browser_e2e.py explains why the docked frame cannot be driven).
"""

import json
import pathlib
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from playwright.sync_api import sync_playwright

EXT = str(pathlib.Path('apps/extension/dist').resolve())
PROFILE = '/tmp/varic-server-choice-e2e'
SEEN = {9100: [], 9101: [], 9102: [], 9103: []}
CONNECT_PAGE = """<!doctype html><title>connect</title><script>
window.addEventListener('message', (e) => { if (e.data && e.data.source === 'varic-extension-connected') document.title = 'connected' })
setTimeout(() => window.postMessage({source:'varic-extension-connect', token:'TOKEN', account:'ACCOUNT'}, location.origin), 600)
</script>"""
ok, fail = [], []


def check(name, cond, detail=''):
    (ok if cond else fail).append(name)
    print(('  PASS  ' if cond else '  FAIL  ') + name + (f'\n          {detail}' if detail else ''))


def stand_in(port):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype):
            data = body.encode()
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            SEEN[port].append(self.path)
            if port == 9102:
                return self._send(200, '<html>just a website</html>', 'text/html')
            if self.path == '/api/version/':
                body = {'version': '1.0.6', 'extension_contract': 1}
                if port == 9103:
                    body = {'version': '0.9.0', 'extension_contract': 0}
                return self._send(200, json.dumps(body), 'application/json')
            if self.path.startswith('/extension/connect') or self.path.startswith('/fake-connect'):
                token = 'tok-9101' if port == 9101 else 'tok-other'
                page = CONNECT_PAGE.replace('TOKEN', token).replace('ACCOUNT', f'ada@{port}')
                return self._send(200, page, 'text/html')
            return self._send(404, '{}', 'application/json')

        do_POST = do_GET

    srv = ThreadingHTTPServer(('127.0.0.1', port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


servers = [stand_in(p) for p in SEEN]


def session(sw):
    return sw.evaluate('async () => chrome.storage.session.get(null)')


def local(sw):
    return sw.evaluate('async () => chrome.storage.local.get(null)')


with sync_playwright() as pw:
    ctx = pw.chromium.launch_persistent_context(
        PROFILE,
        headless=False,
        args=[
            f'--disable-extensions-except={EXT}',
            f'--load-extension={EXT}',
            '--no-first-run',
            '--no-default-browser-check',
        ],
    )
    try:
        sw = None
        warm = ctx.new_page()
        warm.goto('about:blank')
        for _ in range(150):
            if ctx.service_workers:
                sw = ctx.service_workers[0]
                break
            time.sleep(0.2)
        warm.close()
        if sw is None:
            raise SystemExit('no service worker')
        ext_id = sw.url.split('/')[2]
        sw.evaluate(
            'async () => { await chrome.storage.local.clear(); await chrome.storage.session.remove(["varic_extension_token","varic_account"]) }'
        )

        panel = ctx.new_page()
        panel.goto(f'chrome-extension://{ext_id}/panel/panel.html')
        panel.wait_for_selector('#suT, #serverBtn', timeout=10000)
        check(
            'a fresh install shows only the first-run screen',
            panel.query_selector('#suT') is not None
            and panel.query_selector('#serverBtn') is None
            and panel.query_selector('#authBtn') is None,
            panel.inner_text('body')[:200],
        )
        check(
            'the address field starts empty: no server is suggested',
            panel.input_value('#svIn') == '',
            panel.input_value('#svIn'),
        )
        check(
            'a fresh install calls no server at all', all(v == [] for v in SEEN.values()), str(SEEN)
        )

        def form_error():
            el = panel.query_selector('#svErr')
            return el.inner_text() if el else ''

        def connect(address):
            panel.fill('#svIn', address)
            panel.click('#svGo')
            panel.wait_for_timeout(1500)

        connect('http://localhost:9102')
        check(
            'a site that is not Varic is refused, by name',
            "isn't a Varic server" in form_error(),
            form_error(),
        )
        connect('http://localhost:9103')
        check(
            'a server too old for this extension is refused, naming its version',
            '0.9.0' in form_error() and 'too old' in form_error(),
            form_error(),
        )
        connect('http://varic.example.com')
        check(
            'a plain-http remote address is refused before anything is asked',
            'https' in form_error(),
            form_error(),
        )
        check('nothing was stored by any refusal', 'varic_server' not in local(sw), str(local(sw)))

        for p in SEEN:
            SEEN[p].clear()
        connect('http://localhost:9101')
        panel.wait_for_timeout(1500)
        check(
            'the chosen server is stored',
            local(sw).get('varic_server') == {'origin': 'http://localhost:9101'},
            str(local(sw)),
        )
        label = panel.inner_text('#serverHost') if panel.query_selector('#serverHost') else ''
        check(
            'the panel reloaded into its screens, naming the server',
            label == 'localhost:9101',
            label,
        )

        # A token handed over by a page that is NOT the chosen server is refused...
        other = ctx.new_page()
        other.goto('http://localhost:9100/extension/connect')
        other.wait_for_timeout(1800)
        check(
            'a token from another Varic server is refused',
            'varic_extension_token' not in session(sw),
            str(session(sw)),
        )
        check(
            '...and that page is not told it connected', other.title() != 'connected', other.title()
        )
        other.close()

        # ...and the chosen server's own connect page is accepted.
        for p in SEEN:
            SEEN[p].clear()
        panel.click('#authBtn')
        deadline = time.time() + 15
        while time.time() < deadline and 'varic_extension_token' not in session(sw):
            time.sleep(0.3)
        s = session(sw)
        check(
            'signing in opens the chosen server and takes its token',
            s.get('varic_extension_token') == 'tok-9101',
            str(s),
        )
        check(
            'sign-in went to the chosen server',
            any(p.startswith('/extension/connect') for p in SEEN[9101]),
            str(SEEN[9101]),
        )

        panel.reload()
        panel.wait_for_timeout(2500)
        check(
            'nothing reached any other server',
            SEEN[9100] == [] and SEEN[9102] == [] and SEEN[9103] == [],
            str(SEEN),
        )
        check('the panel asked the chosen server', len(SEEN[9101]) > 0, str(SEEN[9101]))

        # Disconnect: forget the server, sign out, and ask again.
        panel.click('#serverBtn')
        panel.wait_for_selector('#svOff')
        check('the sheet offers no default to go back to', 'Back to' not in panel.inner_text('.sv'))
        panel.click('#svOff')
        panel.wait_for_timeout(1800)
        check('Disconnect forgets the server', 'varic_server' not in local(sw), str(local(sw)))
        check(
            'and signs out of it',
            'varic_extension_token' not in session(sw),
            str(session(sw).keys()),
        )
        check(
            'and the panel asks for a server again',
            panel.query_selector('#suT') is not None and panel.query_selector('#serverBtn') is None,
            panel.inner_text('body')[:200],
        )
        panel.screenshot(path='/tmp/varic-server-choice-final.png')
    finally:
        ctx.close()
        for s in servers:
            s.shutdown()

print(f'\n{len(ok)} passed, {len(fail)} failed')
raise SystemExit(1 if fail else 0)
