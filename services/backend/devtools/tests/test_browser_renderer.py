"""The cloud plane's PDF backend: the render sidecar, reached over its unix socket.

The contract cases run the REAL `renderer.server` (its render function faked, so no
Chromium) against the REAL client, on a socket in a temp dir — the two halves live in two
images and nothing else would notice them drifting apart.

Run from the repo root:
    bash infra/scripts/backend_tests.sh devtools.tests.test_browser_renderer
"""

import os
import shutil
import socket
import tempfile
import threading
from unittest import mock

from django.test import SimpleTestCase, override_settings

from llm_core import browser as seam
from llm_core.outputs import MAX_BYTES
from renderer import server as sidecar

from .. import browser_renderer

PDF = b'%PDF-1.4 fake'


class Sidecar(SimpleTestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='rnd-')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.sock = os.path.join(self.tmp, 's')
        quiet = mock.patch.object(sidecar.Handler, 'log_message', lambda *a, **k: None)
        quiet.start()
        self.addCleanup(quiet.stop)
        # The seam's registry is process-wide; each test gets its own.
        registry = mock.patch.object(seam, '_BACKENDS', [seam.PlaywrightBrowser()])
        registry.start()
        self.addCleanup(registry.stop)

    def serve(self, render=lambda html: PDF, **kwargs):
        srv = sidecar.Server(self.sock, render=render, **kwargs)
        thread = threading.Thread(target=srv.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv

    def through_the_seam(self, html='<p>hi</p>'):
        seam.register(browser_renderer.RendererBrowser(self.sock))
        with mock.patch.object(seam.PlaywrightBrowser, 'available', return_value=False):
            return seam.render_pdf(html)


class AvailableMeansTheSocketIsThere(Sidecar):
    def test_no_socket_is_not_available(self):
        self.assertFalse(browser_renderer.RendererBrowser(self.sock).available())

    def test_a_plain_file_at_the_path_is_not_available(self):
        open(self.sock, 'w').close()
        self.assertFalse(browser_renderer.RendererBrowser(self.sock).available())

    def test_a_socket_is_available_and_its_going_away_is_seen_at_once(self):
        backend = browser_renderer.RendererBrowser(self.sock)
        self.serve()
        self.assertTrue(backend.available())
        os.unlink(self.sock)
        self.assertFalse(backend.available(), 'availability must not be cached')


class TheClientAndTheServerAgree(Sidecar):
    def test_html_goes_over_as_utf8_and_the_pdf_comes_back(self):
        seen = []
        self.serve(lambda html: seen.append(html) or PDF)
        backend = browser_renderer.RendererBrowser(self.sock)
        self.assertEqual(backend.render_pdf('<h1>Résumé</h1>'), PDF)
        self.assertEqual(seen, ['<h1>Résumé</h1>'.encode()])

    def test_the_seam_names_it_as_the_browser_that_rendered(self):
        self.serve()
        result = self.through_the_seam()
        self.assertEqual((result.ok, result.backend, result.data), (True, 'renderer', PDF))

    def test_a_pdf_over_the_chat_cap_arrives_whole_for_outputs_to_refuse(self):
        big = b'%PDF' + b'0' * MAX_BYTES
        self.serve(lambda html: big)
        self.assertEqual(
            len(browser_renderer.RendererBrowser(self.sock).render_pdf('<p>x</p>')), len(big)
        )

    def test_the_sidecars_reason_reaches_the_person_through_the_seam(self):
        def boom(html):
            raise sidecar.RenderError('render_failed', 'Timeout 20000ms exceeded.')

        self.serve(boom)
        result = self.through_the_seam()
        self.assertFalse(result.ok)
        self.assertIn('renderer failed: Timeout 20000ms exceeded.', result.error)

    def test_a_busy_sidecar_is_a_sentence_not_a_hang(self):
        started, release = threading.Event(), threading.Event()

        def slow(html):
            started.set()
            release.wait(10)
            return PDF

        self.serve(slow, max_concurrent=1, slot_wait_s=0.05)
        backend = browser_renderer.RendererBrowser(self.sock)
        holder = threading.Thread(target=backend.render_pdf, args=('<p>first</p>',))
        holder.start()
        self.addCleanup(holder.join)
        self.addCleanup(release.set)
        self.assertTrue(started.wait(5))
        result = self.through_the_seam()
        self.assertIn('renderer failed: all 1 render slots stayed busy', result.error)

    def test_a_socket_nobody_answers_is_a_failure_the_seam_reports(self):
        dead = socket.socket(socket.AF_UNIX)
        dead.bind(self.sock)
        dead.close()  # bound, never listening: the sidecar died and left its socket behind
        result = self.through_the_seam()
        self.assertFalse(result.ok)
        self.assertIn('renderer failed: ', result.error)

    def test_a_pdf_cut_off_mid_answer_is_a_failure_not_a_file(self):
        # A sidecar killed or recreated while writing: the head of a PDF, then a hang-up.
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(self.sock)
        listener.listen(1)
        self.addCleanup(listener.close)

        def answer_short():
            peer, _ = listener.accept()
            with peer:
                seen = b''
                while not seen.endswith(b'</p>'):  # the whole request, or the client's
                    seen += peer.recv(65536)  # own send is what breaks
                peer.sendall(
                    b'HTTP/1.1 200 OK\r\nContent-Type: application/pdf\r\n'
                    b'Content-Length: 5000\r\n\r\n%PDF-1.4 partial'
                )

        thread = threading.Thread(target=answer_short)
        thread.start()
        self.addCleanup(thread.join)
        result = self.through_the_seam()
        self.assertFalse(result.ok)
        self.assertIn('hung up before the whole PDF arrived', result.error)

    def test_an_answer_that_is_not_the_sidecars_json_still_says_something(self):
        with mock.patch.object(
            sidecar.Handler, '_answer', return_value=(502, 'text/plain', b'oops')
        ):
            self.serve()
            result = self.through_the_seam()
        self.assertIn('renderer failed: the render sidecar answered 502', result.error)


class RegisteredOnlyWhereThereIsASidecar(Sidecar):
    def names(self):
        return [b.name for b in seam.backends()]

    @override_settings(VARIC_RENDERER_SOCKET='')
    def test_unset_means_absent_not_a_stub(self):
        browser_renderer.register()
        self.assertEqual(self.names(), ['playwright'])

    def test_set_means_it_is_tried_ahead_of_the_in_process_browser(self):
        with override_settings(VARIC_RENDERER_SOCKET=self.sock):
            browser_renderer.register()
        self.assertEqual(self.names(), ['renderer', 'playwright'])
        self.assertEqual(seam.backends()[0].socket_path, self.sock)

    def test_it_is_registered_after_the_cage_so_the_cage_still_goes_first(self):
        from ..cage import browser as cage_browser

        with override_settings(VARIC_RENDERER_SOCKET=self.sock):
            cage_browser.register()
            browser_renderer.register()
        self.assertEqual(self.names(), ['cage', 'renderer', 'playwright'])
