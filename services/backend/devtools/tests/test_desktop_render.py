"""A PDF asked for in chat on a local project is rendered by the app's own Chromium.

The desktop profile has no cage image and no render sidecar; what it has is the Chromium the
app ships and Playwright in its own Python (`requirements-desktop.txt`), found through
`PLAYWRIGHT_BROWSERS_PATH`, which the app passes. So on this profile:

  * the in-process `playwright` backend is the one registered -- and the cage is not: its
    image is not on a person's computer, and a `podman` that happens to be installed would
    be asked to pull `varic-cage:latest` from whatever registry answers to that name;
  * the chat tool's PDF is what that backend rendered;
  * with no Playwright, or no browser for it to start, the page is stored as HTML and the
    answer says so (the sentence `llm_core.outputs` has always given). Nothing raises.

Hosted keeps the cage first. Chromium is not started here: Playwright is a stand-in module.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_desktop_render
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_desktop_render
"""

import sys
import types
from contextlib import contextmanager
from unittest.mock import patch

from django.apps import apps
from django.test import SimpleTestCase, override_settings, tag

from llm_core import browser as seam
from llm_core import outputs

PDF = b'%PDF-1.7 harmless'
PAGE = {'name': 'report.pdf', 'media_type': 'application/pdf', 'content': '<h1>Totals</h1>'}


class _Registered(SimpleTestCase):
    """The backends app-ready registers under the settings in force, on a clean seam."""

    def setUp(self):
        kept = list(seam._BACKENDS)
        self.addCleanup(lambda: seam._BACKENDS.__setitem__(slice(None), kept))
        seam._BACKENDS[:] = [seam.PlaywrightBrowser()]
        apps.get_app_config('devtools').ready()
        self.names = [backend.name for backend in seam.backends()]


@contextmanager
def _playwright(launch):
    """A `playwright.sync_api` whose Chromium is `launch()`: bytes for the PDF, or a raise."""

    class Page:
        def set_default_timeout(self, ms): ...
        def set_content(self, html, wait_until): ...
        def pdf(self, **kwargs):
            return PDF

    class Context:
        def route(self, pattern, handler): ...
        def new_page(self):
            return Page()

    class Browser:
        def new_context(self):
            return Context()

        def close(self): ...

    class Chromium:
        def launch(self, headless):
            launch()
            return Browser()

    @contextmanager
    def sync_playwright():
        yield types.SimpleNamespace(chromium=Chromium())

    package = types.ModuleType('playwright')
    api = types.ModuleType('playwright.sync_api')
    api.sync_playwright = sync_playwright
    package.sync_api = api
    with patch.dict(sys.modules, {'playwright': package, 'playwright.sync_api': api}):
        yield


def _no_browser_binary():
    raise RuntimeError("BrowserType.launch: Executable doesn't exist")


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', VARIC_RENDERER_SOCKET='')
class OnThisComputer(_Registered):
    def test_the_apps_own_chromium_is_the_only_browser_asked(self):
        self.assertEqual(self.names, ['playwright'])

    def test_a_pdf_asked_for_in_chat_is_rendered_by_it(self):
        writes = outputs.Outputs()
        with _playwright(lambda: None):
            text, is_error = writes.run(PAGE)
        self.assertFalse(is_error, text)
        self.assertEqual(writes.pending(), [('report.pdf', 'application/pdf', PDF)])

    def test_with_no_playwright_the_page_is_kept_as_html_and_the_answer_says_so(self):
        writes = outputs.Outputs()
        with patch.dict(sys.modules, {'playwright': None, 'playwright.sync_api': None}):
            text, is_error = writes.run(PAGE)
        self.assertTrue(is_error)
        self.assertIn('playwright is not available here', text)
        self.assertIn('stored as report.html instead', text)
        self.assertEqual(writes.pending(), [('report.html', 'text/html', b'<h1>Totals</h1>')])

    def test_with_no_browser_to_start_it_is_the_same_sentence_not_a_failed_turn(self):
        writes = outputs.Outputs()
        with _playwright(_no_browser_binary):
            text, is_error = writes.run(PAGE)
        self.assertTrue(is_error)
        self.assertIn("playwright failed: BrowserType.launch: Executable doesn't exist", text)
        self.assertEqual([name for name, _, _ in writes.pending()], ['report.html'])


@override_settings(BOX_RPC_TRANSPORT='redis', VARIC_RENDERER_SOCKET='')
class OnHosted(_Registered):
    def test_the_cage_is_still_registered_and_asked_first(self):
        self.assertEqual(self.names, ['cage', 'playwright'])
