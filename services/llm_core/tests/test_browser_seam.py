"""The browser runtime seam — dispatch, the honest miss, and the posture the untrusted
HTML meets (GENERAL_CHAT_SPLIT_PLAN Phase 4C).

Run from services/:
    PYTHONPATH=. python3 -m unittest llm_core.tests.test_browser_seam -v

Hermetic: both backends are FAKE here. The one non-hermetic case is skipped unless
Playwright and a Chromium are actually installed, and it is the only one that renders
real bytes — everything else is about what the seam does when a browser is missing,
broken, or lying about what it produced.
"""

import unittest
from unittest import mock

from .. import browser


class FakeBrowser:
    """A backend as the seam sees one: a name, a posture, and one method per capability."""

    def __init__(self, name, *, isolated=False, data=b'%PDF-1.4 fake', up=True, boom=None):
        self.name = name
        self.isolated = isolated
        self._data = data
        self._up = up
        self._boom = boom
        self.seen = []

    def available(self):
        return self._up

    def render_pdf(self, html):
        self.seen.append(html)
        if self._boom:
            raise self._boom
        return self._data


class NoMethodBrowser:
    name = 'stub'
    isolated = False

    def available(self):
        return True


def _only(*backends):
    return mock.patch.object(browser, '_BACKENDS', list(backends))


class TheStrongestContainmentRunsTheUntrustedHtml(unittest.TestCase):
    def test_an_isolated_backend_is_tried_before_an_in_process_one(self):
        # Registration order must NOT decide who runs model-written HTML: the cage is
        # registered last (a Django app-ready import) and still has to win.
        loose = FakeBrowser('playwright')
        caged = FakeBrowser('cage', isolated=True, data=b'%PDF-caged')
        with _only(loose, caged):
            res = browser.render_pdf('<h1>hi</h1>')
        self.assertTrue(res.ok)
        self.assertEqual(res.backend, 'cage')
        self.assertEqual(res.data, b'%PDF-caged')
        self.assertEqual(loose.seen, [], 'the in-process browser saw HTML the cage had taken')

    def test_registration_order_breaks_a_tie_between_equal_postures(self):
        first = FakeBrowser('a', data=b'%PDF-a')
        second = FakeBrowser('b', data=b'%PDF-b')
        with _only(first, second):
            self.assertEqual(browser.render_pdf('<p/>').backend, 'a')

    def test_registering_the_same_name_twice_replaces_it(self):
        with mock.patch.object(browser, '_BACKENDS', []):
            browser.register(FakeBrowser('cage', isolated=True, data=b'%PDF-old'))
            browser.register(FakeBrowser('cage', isolated=True, data=b'%PDF-new'))
            self.assertEqual([b.name for b in browser.backends()], ['cage'])
            self.assertEqual(browser.render_pdf('<p/>').data, b'%PDF-new')


class AMissingBackendIsNamedNeverGuessedAt(unittest.TestCase):
    def test_an_unavailable_backend_is_skipped_and_the_next_one_answers(self):
        caged = FakeBrowser('cage', isolated=True, up=False)
        loose = FakeBrowser('playwright')
        with _only(caged, loose):
            res = browser.render_pdf('<p/>')
        self.assertEqual(res.backend, 'playwright')
        self.assertEqual(caged.seen, [])

    def test_a_backend_that_breaks_is_recorded_and_the_next_one_still_answers(self):
        caged = FakeBrowser('cage', isolated=True, boom=RuntimeError('podman not available'))
        loose = FakeBrowser('playwright')
        with _only(caged, loose):
            res = browser.render_pdf('<p/>')
        self.assertTrue(res.ok)
        self.assertEqual(res.backend, 'playwright')

    def test_with_nothing_that_works_the_sentence_names_every_backend_and_why(self):
        # THE POINT OF THE PHASE: a dev shell with no Electron and no Playwright gets a
        # sentence naming which browser was missing — never an exception, never a file.
        caged = FakeBrowser('cage', isolated=True, up=False)
        loose = FakeBrowser('playwright', boom=RuntimeError('Executable does not exist'))
        with _only(caged, loose):
            res = browser.render_pdf('<p/>')
        self.assertFalse(res.ok)
        self.assertEqual(res.data, None)
        self.assertIn('cage', res.error)
        self.assertIn('not available here', res.error)
        self.assertIn('playwright', res.error)
        self.assertIn('Executable does not exist', res.error)

    def test_no_backend_registered_at_all_still_answers_in_a_sentence(self):
        with _only():
            res = browser.render_pdf('<p/>')
        self.assertFalse(res.ok)
        self.assertIn('no browser', res.error)

    def test_a_backend_that_cannot_do_the_method_is_skipped_by_name(self):
        with _only(NoMethodBrowser()):
            res = browser.render_pdf('<p/>')
        self.assertFalse(res.ok)
        self.assertIn('stub', res.error)
        self.assertIn('render_pdf', res.error)

    def test_bytes_that_are_not_a_pdf_are_a_failure_not_a_file(self):
        # NEVER HTML PRETENDING TO BE A PDF. A backend that hands back the input, or an
        # error page, or nothing at all, fails the check and the next backend is tried.
        liar = FakeBrowser('cage', isolated=True, data=b'<html>error</html>')
        loose = FakeBrowser('playwright', data=b'%PDF-real')
        with _only(liar, loose):
            res = browser.render_pdf('<p/>')
        self.assertEqual(res.backend, 'playwright')
        self.assertEqual(res.data, b'%PDF-real')

        with _only(FakeBrowser('cage', isolated=True, data=b'<html/>')):
            res = browser.render_pdf('<p/>')
        self.assertFalse(res.ok)
        self.assertIn('not a PDF', res.error)

        with _only(FakeBrowser('cage', isolated=True, data=b'')):
            res = browser.render_pdf('<p/>')
        self.assertFalse(res.ok)
        self.assertIn('no bytes', res.error)


class LaterMethodsLandOnTheSameDispatch(unittest.TestCase):
    """navigate / click / screenshot / read-the-console are the whole reason this is a
    seam and not a function. Each is one `call(...)` line over the same registry, so this
    asserts the dispatch is method-agnostic TODAY, before there is a second method."""

    def test_an_unknown_method_dispatches_by_the_same_rules(self):
        class Shooter(FakeBrowser):
            def screenshot(self, url):
                self.seen.append(url)
                return b'\x89PNG'

        caged = Shooter('cage', isolated=True)
        with _only(FakeBrowser('playwright'), caged):
            res = browser.call('screenshot', 'http://localhost:3000')
        self.assertTrue(res.ok)
        self.assertEqual(res.backend, 'cage')
        self.assertEqual(res.data, b'\x89PNG')

    def test_a_checker_rejects_a_bad_answer_and_the_next_backend_is_tried(self):
        good = FakeBrowser('playwright', data=b'ok')
        with _only(FakeBrowser('cage', isolated=True, data=b'bad'), good):
            res = browser.call('render_pdf', '<p/>', check=lambda d: '' if d == b'ok' else 'nope')
        self.assertEqual(res.backend, 'playwright')


# ── the in-process backend's posture ─────────────────────────────────────────


class FakeRoute:
    def __init__(self):
        self.aborted = 0

    def abort(self):
        self.aborted += 1


class FakePage:
    def __init__(self, rec):
        self._rec = rec

    def set_content(self, html, **kw):
        self._rec['set_content'] = (html, kw)

    def goto(self, *a, **kw):  # pragma: no cover - the test asserts it is never called
        self._rec['goto'] = (a, kw)

    def set_default_timeout(self, ms):
        self._rec['timeout'] = ms

    def pdf(self, **kw):
        self._rec['pdf'] = kw
        if self._rec.get('explode'):
            raise RuntimeError('render blew up')
        return b'%PDF-1.4 from the fake'


class FakeContext:
    def __init__(self, rec):
        self._rec = rec

    def route(self, pattern, handler):
        self._rec.setdefault('routes', []).append(pattern)
        route = FakeRoute()
        handler(route)
        self._rec['aborted'] = self._rec.get('aborted', 0) + route.aborted

    def new_page(self):
        return FakePage(self._rec)


class FakeBrowserProc:
    def __init__(self, rec):
        self._rec = rec

    def new_context(self, **kw):
        self._rec['context'] = kw
        return FakeContext(self._rec)

    def close(self):
        self._rec['closed'] = True


class FakeChromium:
    def __init__(self, rec):
        self._rec = rec

    def launch(self, **kw):
        self._rec['launch'] = kw
        return FakeBrowserProc(self._rec)


class FakePlaywright:
    def __init__(self, rec):
        self.chromium = FakeChromium(rec)


class FakeSyncPlaywright:
    def __init__(self, rec):
        self._rec = rec

    def __enter__(self):
        return FakePlaywright(self._rec)

    def __exit__(self, *exc):
        return False


def _fake_playwright(rec):
    module = mock.Mock()
    module.sync_playwright = lambda: FakeSyncPlaywright(rec)
    return mock.patch.dict('sys.modules', {'playwright.sync_api': module})


class TheUntrustedHtmlNeverGetsTheNetworkOrTheDisk(unittest.TestCase):
    def test_the_html_is_set_on_a_blank_page_and_never_navigated_to(self):
        # `set_content` on about:blank, never `goto(file://…)`: a document loaded from a
        # file URL can read sibling files, and this HTML was written by a model.
        rec = {}
        with _fake_playwright(rec):
            data = browser.render_with_playwright('<h1>hi</h1>')
        self.assertEqual(data, b'%PDF-1.4 from the fake')
        self.assertEqual(rec['set_content'][0], '<h1>hi</h1>')
        self.assertNotIn('goto', rec)

    def test_every_request_the_page_makes_is_aborted(self):
        rec = {}
        with _fake_playwright(rec):
            browser.render_with_playwright('<img src="http://evil/steal?x=1">')
        self.assertEqual(rec['routes'], ['**/*'])
        self.assertEqual(rec['aborted'], 1, 'the route handler did not abort the request')

    def test_the_render_is_bounded_in_time_and_the_browser_always_closes(self):
        rec = {'explode': True}
        with _fake_playwright(rec), self.assertRaises(RuntimeError):
            browser.render_with_playwright('<p/>')
        self.assertTrue(rec['closed'], 'a failed render left a Chromium running')
        self.assertEqual(rec['timeout'], browser.RENDER_TIMEOUT_MS)

    def test_the_in_process_backend_reports_itself_unavailable_without_playwright(self):
        with mock.patch.dict('sys.modules', {'playwright.sync_api': None}):
            self.assertFalse(browser.PlaywrightBrowser().available())


class TheDefaultRegistry(unittest.TestCase):
    def test_the_in_process_backend_is_registered_and_is_not_the_isolated_one(self):
        [pw] = [b for b in browser.backends() if b.name == 'playwright']
        self.assertFalse(pw.isolated)


@unittest.skipUnless(browser.PlaywrightBrowser().available(), 'playwright not installed')
class ARealChromiumMakesARealPdf(unittest.TestCase):
    def test_trivial_html_comes_back_as_pdf_bytes(self):
        try:
            data = browser.render_with_playwright('<h1>varic</h1>')
        except Exception as exc:  # noqa: BLE001 — no browser binary on this machine
            self.skipTest(f'no chromium here: {exc}')
        self.assertEqual(data[:4], b'%PDF')
        self.assertGreater(len(data), 500)


if __name__ == '__main__':
    unittest.main()
