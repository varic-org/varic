"""`write_output` — the cap, the refusals, and the account it leaves behind
(GENERAL_CHAT_SPLIT_PLAN Phase 4, D3a — R412 proposal).

Run from services/:
    PYTHONPATH=. python3 -m unittest llm_core.tests.test_write_output -v

Hermetic: `Outputs` writes nothing itself (the two planes' stores do), so every branch
here is the one a model actually meets — a sentence it can act on, never an exception and
never a silent truncation. The two store contracts live beside their stores
(`orchestrator.tests.test_chat_turn_output`, `devtools.tests.test_chat_turn_output`).
"""

import unittest
from unittest import mock

from .. import browser as chat_browser
from .. import outputs as chat_out


class TheOfferIsOneSpec(unittest.TestCase):
    def test_the_spec_names_the_cap_and_the_shapes_the_model_may_ask_for(self):
        # The model is told the cap BEFORE it spends a round finding it: a 5 MB refusal
        # after a 5 MB argument is the whole turn's budget for nothing.
        self.assertEqual(chat_out.SPEC['name'], 'write_output')
        self.assertIn('5 MB', chat_out.SPEC['description'])
        self.assertIn('CSV', chat_out.SPEC['description'])
        self.assertEqual(
            sorted(chat_out.SPEC['input_schema']['required']), ['content', 'media_type', 'name']
        )


class ATextFileIsBufferedNotStored(unittest.TestCase):
    def setUp(self):
        self.out = chat_out.Outputs()

    def test_a_csv_is_buffered_with_its_bytes_and_the_model_is_told_it_is_ready(self):
        text, is_error = self.out.write('users.csv', 'text/csv', 'id,name\n1,a\n')
        self.assertFalse(is_error)
        self.assertIn('users.csv', text)
        self.assertIn('download', text)
        self.assertEqual(self.out.pending(), [('users.csv', 'text/csv', b'id,name\n1,a\n')])
        # NOTHING is in the account yet: the file has no id until a store gives it one, and
        # an account listing a file with no url is a download link that is not there.
        self.assertEqual(self.out.files(), [])

    def test_a_charset_parameter_is_dropped_so_one_type_is_stored_one_way(self):
        self.out.write('a.md', 'text/markdown; charset=utf-8', '# hi')
        self.assertEqual(self.out.pending()[0][1], 'text/markdown')

    def test_a_path_in_the_name_keeps_only_the_file(self):
        # A model writes `reports/2026/q3.csv` without meaning a directory, and the bytes
        # go to a server-minted id either way — the only thing a separator could do is end
        # up in a `Content-Disposition` header.
        self.out.write('reports/2026/q3.csv', 'text/csv', 'a\n')
        self.assertEqual(self.out.pending()[0][0], 'q3.csv')

    def test_the_named_non_text_types_are_served_too(self):
        for kind in ('application/json', 'application/x-ndjson', 'text/tab-separated-values'):
            self.assertTrue(chat_out.servable(kind), kind)


class WhatItWillNotHold(unittest.TestCase):
    """Every refusal is a SENTENCE and stores NOTHING. Not an exception (a dead turn where
    one more round would have answered) and not a truncation (a file the person downloads
    believing it is the answer)."""

    def setUp(self):
        self.out = chat_out.Outputs()

    def _refused(self, *args):
        text, is_error = self.out.write(*args)
        self.assertTrue(is_error, text)
        self.assertEqual(self.out.pending(), [], 'a refusal stored something')
        return text

    def test_content_past_the_cap_is_refused_by_size_and_never_truncated(self):
        text = self._refused('big.csv', 'text/csv', 'x' * (chat_out.MAX_BYTES + 1))
        self.assertIn('5 MB', text)
        self.assertIn('NOT truncated', text)

    def test_exactly_the_cap_is_accepted(self):
        _text, is_error = self.out.write('big.csv', 'text/csv', 'x' * chat_out.MAX_BYTES)
        self.assertFalse(is_error)
        self.assertEqual(len(self.out.pending()[0][2]), chat_out.MAX_BYTES)

    def test_a_type_this_surface_will_not_serve_is_named_with_what_it_will(self):
        text = self._refused('chart.png', 'image/png', 'not really a png')
        self.assertIn('image/png', text)
        self.assertIn('CSV', text)

    def test_no_name_no_type_and_no_content_each_say_which_is_missing(self):
        self.assertIn('filename', self._refused('', 'text/csv', 'a'))
        self.assertIn('media type', self._refused('a.csv', '', 'a'))
        self.assertIn('nothing to store', self._refused('a.csv', 'text/csv', ''))

    def test_a_seventh_file_is_refused_naming_six_and_the_first_six_survive(self):
        for i in range(chat_out.MAX_FILES):
            _t, err = self.out.write(f'{i}.csv', 'text/csv', 'a\n')
            self.assertFalse(err)
        text, is_error = self.out.write('7.csv', 'text/csv', 'a\n')
        self.assertTrue(is_error)
        self.assertIn(str(chat_out.MAX_FILES), text)
        self.assertEqual(len(self.out.pending()), chat_out.MAX_FILES)


class APdfIsRenderedThroughTheBrowserSeam(unittest.TestCase):
    """The model writes HTML and asks for `application/pdf`; varic renders it
    (GENERAL_CHAT_SPLIT_PLAN Phase 4C). Both backends are FAKE here — the seam's own
    suite owns the real Chromium."""

    def setUp(self):
        self.out = chat_out.Outputs()
        self.rendered = []

    def _browser(self, result):
        def render(html):
            self.rendered.append(html)
            return result

        return mock.patch.object(chat_browser, 'render_pdf', render)

    def _no_browser(self):
        return self._browser(
            chat_browser.Result(
                error='no browser here could render_pdf — cage is not available here'
            )
        )

    def test_the_html_goes_to_the_browser_and_the_pdf_bytes_are_what_is_buffered(self):
        with self._browser(chat_browser.Result(ok=True, data=b'%PDF-1.4 real', backend='cage')):
            text, is_error = self.out.write('q3.pdf', 'application/pdf', '<h1>Q3</h1>')
        self.assertFalse(is_error, text)
        self.assertEqual(self.rendered, ['<h1>Q3</h1>'])
        self.assertEqual(self.out.pending(), [('q3.pdf', 'application/pdf', b'%PDF-1.4 real')])
        self.assertIn('q3.pdf', text)
        self.assertIn('download', text)

    def test_a_name_without_the_extension_still_downloads_as_a_pdf(self):
        with self._browser(chat_browser.Result(ok=True, data=b'%PDF-1.4', backend='cage')):
            self.out.write('quarterly report', 'application/pdf', '<p/>')
        self.assertEqual(self.out.pending()[0][0], 'quarterly report.pdf')

    def test_the_cap_is_measured_on_the_RENDERED_bytes_not_on_the_html(self):
        # A page of HTML can render to a hundred-megabyte PDF. The cap belongs to the
        # STORE, so it is the thing that will be stored that has to fit — and a file over
        # it is refused whole, never truncated into a PDF that will not open.
        big = b'%PDF-1.4' + b'x' * chat_out.MAX_BYTES
        with self._browser(chat_browser.Result(ok=True, data=big, backend='cage')):
            text, is_error = self.out.write('huge.pdf', 'application/pdf', '<p>small</p>')
        self.assertTrue(is_error)
        self.assertEqual(self.out.pending(), [])
        self.assertIn('5 MB', text)
        self.assertIn('NOT truncated', text)

    def test_html_over_the_cap_is_refused_before_a_browser_is_ever_started(self):
        with self._browser(chat_browser.Result(ok=True, data=b'%PDF-1.4')):
            text, is_error = self.out.write(
                'big.pdf', 'application/pdf', '<p>' + 'x' * chat_out.MAX_BYTES
            )
        self.assertTrue(is_error)
        self.assertEqual(self.rendered, [], 'a browser was launched for a file that cannot fit')

    def test_a_seventh_file_is_refused_before_a_browser_is_ever_started(self):
        for i in range(chat_out.MAX_FILES):
            self.out.write(f'{i}.csv', 'text/csv', 'a\n')
        with self._browser(chat_browser.Result(ok=True, data=b'%PDF-1.4')):
            _text, is_error = self.out.write('7.pdf', 'application/pdf', '<p/>')
        self.assertTrue(is_error)
        self.assertEqual(self.rendered, [])

    def test_with_no_browser_the_html_is_stored_and_the_sentence_names_what_was_missing(self):
        # NEVER HTML PRETENDING TO BE A PDF, and never a dead turn: the person still gets
        # the document, and the model is told to say it is HTML.
        with self._no_browser():
            text, is_error = self.out.write('q3.pdf', 'application/pdf', '<h1>Q3</h1>')
        self.assertTrue(is_error, 'a PDF that was not rendered came back as a success')
        self.assertEqual(self.out.pending(), [('q3.html', 'text/html', b'<h1>Q3</h1>')])
        self.assertIn('cage is not available here', text)
        self.assertIn('q3.html', text)
        self.assertIn('not a PDF', text)
        self.assertIn('Do not try again', text)

    def test_an_empty_page_is_refused_before_the_browser_and_says_so(self):
        with self._browser(chat_browser.Result(ok=True, data=b'%PDF-1.4')):
            text, is_error = self.out.write('q3.pdf', 'application/pdf', '')
        self.assertTrue(is_error)
        self.assertIn('nothing to store', text)
        self.assertEqual(self.rendered, [])

    def test_the_store_will_serve_a_pdf_and_the_spec_says_to_send_html(self):
        self.assertTrue(chat_out.servable('application/pdf'))
        self.assertIn('PDF', chat_out.SPEC['description'])
        self.assertIn('HTML', chat_out.SPEC['description'])


class ANonPdfNeverTouchesTheBrowser(unittest.TestCase):
    def test_every_other_type_is_buffered_exactly_as_before(self):
        def boom(_html):  # pragma: no cover - the assertion is that it never runs
            raise AssertionError('a text file reached the browser seam')

        out = chat_out.Outputs()
        with mock.patch.object(chat_browser, 'render_pdf', boom):
            for name, kind, body in (
                ('a.csv', 'text/csv', 'a,b\n'),
                ('b.json', 'application/json', '{}'),
                ('c.html', 'text/html', '<p/>'),
                ('d.md', 'text/markdown', '# hi'),
            ):
                _text, is_error = out.write(name, kind, body)
                self.assertFalse(is_error, name)
            self.assertTrue(out.write('e.png', 'image/png', 'x')[1])
        self.assertEqual([p[0] for p in out.pending()], ['a.csv', 'b.json', 'c.html', 'd.md'])


class TheAccountSaysWhatHappened(unittest.TestCase):
    def test_a_stored_file_carries_the_shape_the_transcript_uses(self):
        out = chat_out.Outputs()
        ref = {
            'id': 'a1',
            'kind': 'file',
            'media_type': 'text/csv',
            'name': 'users.csv',
            'size': 12,
            'url': '/api/devtools/attachments/a1/?project_id=1',
        }
        out.note_stored(ref)
        self.assertEqual(out.files(), [ref])
        self.assertTrue(out.wrote_anything())

    def test_a_file_the_store_refused_is_a_named_row_with_a_reason_and_no_url(self):
        # THE FAILURE THAT MUST NOT VANISH: the model has already told the person there is
        # a download. A full disk has to be a line they can read, not a missing link.
        out = chat_out.Outputs()
        out.note_failed('users.csv', chat_out.store_failure(OSError(28, 'No space left')))
        [row] = out.files()
        self.assertEqual(row['name'], 'users.csv')
        self.assertEqual(row['error'], 'could not be stored: No space left')
        self.assertNotIn('url', row)

    def test_a_failure_with_no_os_reason_is_named_by_type_and_never_by_path(self):
        # An OSError's own text carries the absolute path it tried to write. On the cloud
        # plane that is the box's mount point, and it has no business in an answer.
        self.assertEqual(
            chat_out.store_failure(RuntimeError('/opt/chat-attachments/p1/abc is bad')),
            'could not be stored (RuntimeError)',
        )

    def test_the_account_carries_the_files_beside_the_sources(self):
        from ..sources.facts import account

        out = chat_out.Outputs()
        out.note_stored({'id': 'a1', 'kind': 'file', 'name': 'u.csv', 'size': 3, 'url': '/u'})
        got = account(None, None, out)
        self.assertEqual(got['used'], [])
        self.assertEqual([f['name'] for f in got['files']], ['u.csv'])

    def test_a_turn_that_wrote_nothing_adds_no_key(self):
        from ..sources.facts import account

        self.assertNotIn('files', account(None, None, chat_out.Outputs()))
        self.assertNotIn('files', account(None, None, None))

    def test_a_prompted_turn_whose_only_tool_was_this_one_still_says_which_way_it_went(self):
        from ..sources.facts import account

        out = chat_out.Outputs()
        out.note_protocol('prompted', 'this server cannot emit tool calls')
        out.note_stored({'id': 'a1', 'kind': 'file', 'name': 'u.csv', 'size': 3, 'url': '/u'})
        self.assertEqual(account(None, None, out)['protocol']['name'], 'prompted')


if __name__ == '__main__':
    unittest.main()
