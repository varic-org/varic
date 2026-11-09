"""The other end of `See the build ↗` — does `?run=<id>` open that run in the Varic app?

WHY IT LIVES BESIDE THE EXTENSION'S OTHER BROWSER SCRIPTS. It is the app's half of one
extension feature: the panel builds the URL, the app has to honour it, and a link that opens
the wrong page is a broken feature whichever side is at fault. Nothing else in the repo tests
it — `apps/frontend`'s `node --test` suite does not render React, and this is a router,
a fetch and a resolve.

WHAT IT COVERS
  * `?project_id=&tab=workflows&run=<id>` opens the builder AT that run's detail panel
  * a run that cannot be resolved leaves the Workflows list on screen and says which run
    could not be opened — never a blank builder, which reads as "your workflow was emptied"

IT FOUND A REAL BUG the first time it ran: the deep-link effect guarded its fetch with a
per-run `live` flag, and `loadDefs` resolving twice re-ran the effect, whose cleanup cleared
the flag on the fetch that was still in flight — while the once-latch stopped a retry. The
link then worked or did not depending on which response won a race.

RUN IT (the web stack up, a session that can reach the project):
    VARIC_E2E_RUN=13 ~/.varic-venv/bin/python apps/extension/e2e/deeplink_e2e.py
"""

import os
import sys

from playwright.sync_api import sync_playwright

APP = os.environ.get('VARIC_E2E_APP', 'http://localhost:5175')
PROJECT = os.environ.get('VARIC_E2E_PROJECT', '1')
RUN = os.environ.get('VARIC_E2E_RUN', '')
EMAIL = os.environ.get('VARIC_E2E_EMAIL', 'd@x.com')
PASSWORD = os.environ.get('VARIC_E2E_PASSWORD', 'pw12345!')

if RUN == '':
    raise SystemExit('set VARIC_E2E_RUN to a real workflow run id in that project')

ok, fail = [], []


def check(name, cond, detail=''):
    (ok if cond else fail).append(name)
    print(('  PASS  ' if cond else '  FAIL  ') + name + (f'\n          {detail}' if detail else ''))


with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True)
    page = browser.new_page()
    page.on('pageerror', lambda e: print(f'  [APP ERROR] {str(e)[:300]}'))
    try:
        page.goto(f'{APP}/login', wait_until='domcontentloaded')
        page.wait_for_timeout(1200)
        if page.locator('input[type="password"]').count():
            page.fill('input[type="email"], input[name="email"]', EMAIL)
            page.fill('input[type="password"]', PASSWORD)
            page.keyboard.press('Enter')
            page.wait_for_timeout(3000)

        # THE LINK THE PANEL HANDS OUT, verbatim.
        page.goto(
            f'{APP}/devtools?project_id={PROJECT}&tab=workflows&run={RUN}',
            wait_until='domcontentloaded',
        )
        page.wait_for_timeout(5000)
        header = page.get_by_text(f'Run #{RUN}', exact=True)
        # The run's own DETAIL panel, not merely the runs list that mentions the number —
        # asserting on body text alone would pass on a list that happens to contain it.
        check(
            'the run detail panel opened from the URL alone',
            header.count() == 1 and header.first.is_visible(),
            page.inner_text('body')[:300].replace('\n', ' | '),
        )
        check(
            'it landed inside the workflow the run belongs to',
            'PAST RUNS' in page.inner_text('body'),
        )

        page.goto(
            f'{APP}/devtools?project_id={PROJECT}&tab=workflows&run=99999',
            wait_until='domcontentloaded',
        )
        page.wait_for_timeout(5000)
        body = page.inner_text('body')
        check(
            'a run that cannot be opened leaves the list on screen and says so',
            'could not be opened' in body or 'not one of this' in body,
            body[:300].replace('\n', ' | '),
        )
        check('and it really is the list, not an empty builder', 'Create workflow' in body)
    finally:
        browser.close()

print(f'\n  {len(ok)} passed, {len(fail)} failed')
if fail:
    print('  failed: ' + ', '.join(fail))
    sys.exit(1)
