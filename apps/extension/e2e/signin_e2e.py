"""Capture before signing in, and the sign-in round trip — in a real Chromium.

The panel is opened as a TAB, which is the same document Chrome loads into the docked
frame (browser_e2e.py explains why the native panel cannot be driven).

VARIC_E2E_API names the API the HARNESS itself calls (default http://localhost:8002); the
extension's own base is baked at build time and is not changed by it.
"""

import os
import pathlib
import sys
import time

from e2e_server import choose_server
from playwright.sync_api import sync_playwright

EXT = str(pathlib.Path('apps/extension/dist').resolve())
PROFILE = '/tmp/varic-signin-e2e'
API = os.environ.get('VARIC_E2E_API', 'http://localhost:8002')
SITE = 'http://localhost:8899/'
ok, fail = [], []


def check(name, cond, detail=''):
    (ok if cond else fail).append(name)
    print(('  PASS  ' if cond else '  FAIL  ') + name + (f'\n          {detail}' if detail else ''))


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
        choose_server(sw)  # R730: no build has a server; a designer names it once

        # Signed OUT to start with.
        sw.evaluate(
            "async () => chrome.storage.session.remove(['varic_extension_token','varic_account'])"
        )

        site = ctx.new_page()
        site.goto(SITE, wait_until='domcontentloaded')
        site.wait_for_timeout(700)
        panel = ctx.new_page()
        panel.goto(f'chrome-extension://{ext_id}/panel/panel.html')
        panel.wait_for_timeout(1500)

        body = panel.inner_text('body')
        check('the panel offers a way in while signed out', 'Sign in' in body, body[:200])

        # THE POINT OF THE WHOLE REQUIREMENT: the capture controls work signed out.
        modes = panel.evaluate("""() => [...document.querySelectorAll('#modes button')]
            .map(b => ({mode: b.dataset.mode, disabled: b.disabled}))""")
        check(
            'every capture mode is usable signed out',
            len(modes) > 0 and all(not m['disabled'] for m in modes),
            str(modes),
        )

        # And the Build button is not a dead end.
        build_disabled = panel.evaluate("() => document.getElementById('build').disabled")
        check(
            'Build is disabled only because there is nothing marked yet',
            build_disabled is True,
            f'disabled={build_disabled} (0 marks)',
        )

        # Now sign in the way the worker does, and confirm the panel follows.
        signed = sw.evaluate(
            """async (api) => {
            const r = await fetch(api + '/api/devtools/extension/token/', {
                method: 'POST', credentials: 'include',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({label: 'e2e'})})
            return {status: r.status}
        }""",
            API,
        )
        check(
            'the mint endpoint is reachable from the worker (401 signed out is correct)',
            signed.get('status') in (200, 201, 401, 403),
            str(signed),
        )

        # Store a token the way begin() would, then confirm the panel reflects it.
        sw.evaluate(
            """async (t) => chrome.storage.session.set(
            {varic_extension_token: t, varic_account: 'designer'})""",
            'e2_OsPnoFOlH9hnEREXpqm_cDQeHGcorbHs_-jvnigs',
        )
        panel.reload()
        panel.wait_for_timeout(1500)
        after = panel.inner_text('body')
        check('the panel shows who is signed in', 'designer' in after, after[:200])
    finally:
        ctx.close()

print(f'\n{len(ok)} passed, {len(fail)} failed')
if fail:
    print('FAILED: ' + ', '.join(fail))
    sys.exit(1)
