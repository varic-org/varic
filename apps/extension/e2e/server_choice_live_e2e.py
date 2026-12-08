"""R730 against a REAL Varic server: a production build of the extension starts with NO server,
connects to the one named here, signs in with a fresh throwaway account, makes authenticated
calls there and nowhere else, and Disconnect takes it back to asking.

server_choice_e2e.py proves the same flow against loopback stand-ins; this one proves it
against a deployed server, with the real /extension/connect page and real tokens.

NO CHROME PROMPT. The build grants every https site at install (build.mjs), so choosing a
server never stops on Chrome's "Allow access?" dialog — which Playwright could not press. This
test loads dist/ exactly as built, so a regression to a per-server prompt hangs the switch and
fails "the server is accepted and stored".

It creates an account on the server each run, so point it only at a server whose signup is open
and where test accounts are fine (a staging server, never production). The address and the
account's email are arguments, so no live hostname lives in the repo; `{stamp}` in the email is
replaced with the time, giving a fresh account per run.

    VARIC_ENV=production npm run build --prefix apps/extension
    PW_EXPERIMENTAL_SERVICE_WORKER_NETWORK_EVENTS=1 \
      python apps/extension/e2e/server_choice_live_e2e.py https://<staging host> 'you+ext-e2e-{stamp}@<your domain>'
"""

import pathlib
import shutil
import sys
import time

from playwright.sync_api import sync_playwright

if len(sys.argv) != 3 or '{stamp}' not in sys.argv[2]:
    raise SystemExit('usage: server_choice_live_e2e.py https://<staging host> <email with {stamp}>')
SERVER = sys.argv[1].rstrip('/')
SERVER_HOST = SERVER.split('//', 1)[1]
NOT_VARIC = 'https://example.com'
DIST = pathlib.Path('apps/extension/dist').resolve()
PROFILE = '/tmp/varic-server-choice-live-e2e'
STAMP = int(time.time())
EMAIL = sys.argv[2].replace('{stamp}', str(STAMP))
PASSWORD = f'E2e-{STAMP}-Xq9!long'
ok, fail = [], []
LOG = []  # (phase, method, url, status)
phase = ['start']


def check(name, cond, detail=''):
    (ok if cond else fail).append(name)
    print(
        ('  PASS  ' if cond else '  FAIL  ') + name + (f'\n          {detail}' if detail else ''),
        flush=True,
    )


ext = str(DIST)
shutil.rmtree(PROFILE, ignore_errors=True)
with sync_playwright() as pw:
    ctx = pw.chromium.launch_persistent_context(
        PROFILE,
        headless=False,
        args=[
            f'--disable-extensions-except={ext}',
            f'--load-extension={ext}',
            '--no-first-run',
            '--no-default-browser-check',
        ],
    )
    ctx.on('response', lambda r: LOG.append((phase[0], r.request.method, r.url, r.status)))
    ctx.on('requestfailed', lambda r: LOG.append((phase[0], r.method, r.url, 'failed')))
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

        def session():
            return sw.evaluate('async () => chrome.storage.session.get(null)')

        def local():
            return sw.evaluate('async () => chrome.storage.local.get(null)')

        panel = ctx.new_page()
        panel.goto(f'chrome-extension://{ext_id}/panel/panel.html')
        panel.wait_for_selector('#suT, #serverBtn', timeout=10000)
        check(
            'a production build starts with no server: only the first-run screen',
            panel.query_selector('#suT') is not None and panel.query_selector('#serverBtn') is None,
            panel.inner_text('body')[:160],
        )
        check('and the address field starts empty', panel.input_value('#svIn') == '')

        def form_error():
            el = panel.query_selector('#svErr')
            return el.inner_text() if el else ''

        def connect(address):
            panel.fill('#svIn', address)
            panel.click('#svGo')
            panel.wait_for_timeout(4000)

        connect(f'http://{SERVER_HOST}')
        check(
            'plain http is refused (a production build takes https only)',
            'https' in form_error(),
            form_error(),
        )
        connect(NOT_VARIC)
        check(
            'a real site that is not Varic is refused',
            "isn't a Varic server" in form_error(),
            form_error(),
        )
        check('no refusal stored anything', 'varic_server' not in local(), str(local()))

        # A fresh throwaway account, signed in in this browser profile.
        web = ctx.new_page()
        web.goto(f'{SERVER}/login')
        web.wait_for_timeout(1500)
        res = web.evaluate(
            """async ([email, password]) => {
                await fetch('/api/devtools/csrf/', {credentials: 'include'})
                const csrf = () => (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || ''
                const post = async (path, body) => {
                  const r = await fetch(path, {method: 'POST', credentials: 'include',
                    headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrf()}, body: JSON.stringify(body)})
                  return [r.status, await r.text()]
                }
                return {signup: await post('/api/devtools/signup/', {email, password}),
                        login: await post('/api/devtools/login/', {email, password})}
            }""",
            [EMAIL, PASSWORD],
        )
        check(
            'a throwaway account signed up and logged in',
            res['signup'][0] == 200 and res['login'][0] == 200,
            str(res)[:300],
        )

        # With no server chosen yet, the server's own connect page must NOT hand over a token.
        web.goto(f'{SERVER}/extension/connect')
        web.wait_for_timeout(6000)
        check(
            'a token from a server that is not chosen is refused',
            'varic_extension_token' not in session(),
            str(list(session())),
        )

        phase[0] = 'after-switch'
        connect(SERVER)
        check(
            'the server is accepted and stored',
            local().get('varic_server') == {'origin': SERVER},
            f'{local()} err={form_error()}',
        )
        label = panel.inner_text('#serverHost')
        check('the header names the chosen server', label == SERVER_HOST, label)

        opened = []
        ctx.on('page', lambda p: opened.append(p))
        panel.click('#authBtn')
        deadline = time.time() + 30
        while time.time() < deadline and 'varic_extension_token' not in session():
            time.sleep(0.5)
        s = session()
        check(
            'signing in takes a real token from the chosen server',
            bool(s.get('varic_extension_token')),
            str(list(s)),
        )
        check(
            'the token is the throwaway account',
            s.get('varic_account') == EMAIL,
            str(s.get('varic_account')),
        )
        check(
            "sign-in went through the chosen server's /extension/connect",
            any(
                p.url.startswith(f'{SERVER}/extension/connect') for p in opened if not p.is_closed()
            ),
            str([p.url for p in opened if not p.is_closed()]),
        )

        site = ctx.new_page()
        site.goto(NOT_VARIC)
        site.wait_for_timeout(1500)
        panel.reload()
        panel.wait_for_timeout(5000)
        calls = [
            (m, u, st)
            for ph, m, u, st in LOG
            if ph == 'after-switch' and u.startswith(f'{SERVER}/api/devtools/extension/')
        ]
        check('the panel called the chosen server', len(calls) > 0, str(calls[:6]))
        # 404 on /extension/site/ is the honest answer for a site no project has claimed.
        check(
            'none of those calls was refused or errored',
            calls
            and all(isinstance(st, int) and (200 <= st < 300 or st == 404) for _, _, st in calls),
            str(calls[:10]),
        )
        direct = sw.evaluate(
            """async (base) => {
                 const t = (await chrome.storage.session.get('varic_extension_token')).varic_extension_token
                 return (await fetch(base + '/api/devtools/extension/projects/', {headers: {Authorization: 'Bearer ' + t}})).status
               }""",
            SERVER,
        )
        check('the chosen server honours the token (projects: 200)', direct == 200, str(direct))
        elsewhere = [
            (m, u, st)
            for ph, m, u, st in LOG
            if ph == 'after-switch' and '/api/devtools/extension/' in u and not u.startswith(SERVER)
        ]
        check('no extension call went to any other server', elsewhere == [], str(elsewhere))

        phase[0] = 'disconnect'
        panel.click('#serverBtn')
        panel.wait_for_selector('#svOff')
        panel.click('#svOff')
        panel.wait_for_timeout(2500)
        check('Disconnect forgets the server', 'varic_server' not in local(), str(local()))
        check(
            'and signs out of it',
            'varic_extension_token' not in session(),
            str(list(session())),
        )
        check(
            'and the panel asks for a server again',
            panel.query_selector('#suT') is not None,
            panel.inner_text('body')[:160],
        )
        panel.screenshot(path='/tmp/varic-server-choice-live-final.png')
        print(f'  info  account used: {EMAIL}')
    finally:
        ctx.close()

print(f'\n{len(ok)} passed, {len(fail)} failed')
raise SystemExit(1 if fail else 0)
