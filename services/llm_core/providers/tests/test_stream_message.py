"""`vendor_http.stream_message`: a Messages reply read through the SDK's stream, so the
caller's Stop (`vendor_tools.stop_on`) leaves it mid-answer instead of waiting it out."""

import threading
import time
import unittest
from types import SimpleNamespace

from llm_core import vendor_http
from llm_core import vendor_tools as vt

_USAGE = SimpleNamespace(
    input_tokens=40, cache_read_input_tokens=7, cache_creation_input_tokens=0, output_tokens=1
)


class _Stream:
    """The SDK's stream: its first event, then nothing until `more` — the model writing."""

    def __init__(self, client):
        self.client = client

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.client.closed.set()
        return False

    def __iter__(self):
        self.client.opened.wait(10)
        yield SimpleNamespace(type='message_start', message=SimpleNamespace(usage=_USAGE))
        self.client.started.set()
        self.client.more.wait(10)
        yield SimpleNamespace(type='content_block_delta')

    def get_final_message(self):
        self.client.finished = True
        return 'the whole message'


class _Client:
    def __init__(self):
        self.messages = self
        self.started, self.more, self.closed = (threading.Event() for _ in range(3))
        self.opened = threading.Event()  # held clear: the server has not answered yet
        self.opened.set()
        self.finished, self.asked = False, []

    def stream(self, **kwargs):
        self.asked.append(kwargs)
        return _Stream(self)


class AMessagesReplyIsReadAsItIsWritten(unittest.TestCase):
    def test_an_answer_nobody_stops_comes_back_whole(self):
        client = _Client()
        client.more.set()
        self.assertEqual(vendor_http.stream_message(client, model='m'), 'the whole message')
        self.assertEqual(client.asked, [{'model': 'm'}])

    def test_stop_leaves_mid_answer_with_what_the_stream_had_counted(self):
        client, stop = _Client(), threading.Event()

        def press_stop():
            client.started.wait(5)
            stop.set()

        threading.Thread(target=press_stop, daemon=True).start()
        began = time.monotonic()
        with vt.stop_on(stop), self.assertRaises(vt.StreamStopped) as caught:
            vendor_http.create_message(client, model='m')
        self.assertLess(time.monotonic() - began, 2)
        spent = caught.exception.spent.usage
        self.assertEqual((spent.input_tokens, spent.cache_read_input_tokens), (40, 7))
        self.assertIsNone(spent.output_tokens, 'only the last event holds the output count')
        # The reading side closes the stream at the next event and never takes the answer.
        client.more.set()
        self.assertTrue(client.closed.wait(5))
        self.assertFalse(client.finished)

    def test_a_stop_before_the_first_event_reports_nothing_spent(self):
        client, stop = _Client(), threading.Event()
        client.opened.clear()
        stop.set()
        with vt.stop_on(stop), self.assertRaises(vt.StreamStopped) as caught:
            vendor_http.stream_message(client, model='m')
        self.assertIsNone(caught.exception.spent)
        client.opened.set()
        client.more.set()

    def test_what_the_stream_raises_reaches_the_caller(self):
        client = _Client()
        client.stream = lambda **_kw: (_ for _ in ()).throw(ValueError('refused'))
        with self.assertRaisesRegex(ValueError, 'refused'):
            vendor_http.stream_message(client, model='m')

    def test_a_stop_between_calls_is_heard_before_the_next_one(self):
        stop = threading.Event()
        with vt.stop_on(stop):
            vt.check_stop('anthropic')  # not set: goes on
            stop.set()
            with self.assertRaises(vt.StreamStopped):
                vt.check_stop('anthropic')
        vt.check_stop('anthropic')  # nobody listening: goes on


if __name__ == '__main__':
    unittest.main()
