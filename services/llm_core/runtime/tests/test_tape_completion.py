"""The tape layer's COMPLETION path carries a status channel too (C4's image-drop notice).

Split out of `test_tape.py` (at the 500-line ceiling). The parent covers `run_turn`, the
key, scrubbing, variants and shadow mode; this covers the one thing the completion path
does that the turn path does not have to be told twice about.

WHY IT IS ITS OWN FILE AND NOT A TAIL. `run_completion` is the ONLY method preview uses,
and it is the method the tape layer was recording nothing for — a fresh empty `_Recording()`
on the record side, `_serve` with no callbacks on the replay side. So in serve mode the
"your screenshot was not sent" notice was silent, and a taped test read that silence as
"the image was carried". A fixture that cannot express the failure is the faked-model lie
this whole module is written against.

No network. Run: python3 -m unittest llm_core.runtime.tests.test_tape_completion
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(HERE))))

from llm_core import tape  # noqa: E402
from llm_core.harnesses.claude.agent_sdk import TurnResult  # noqa: E402

# The image-drop notice, in the shape `codex_call._compose`
# actually emit it: ('tool_result', {'text': ...}) on the on_status channel.
_DROP_NOTE = (
    'tool_result',
    {'text': 'Gemini 3.6 Flash cannot read images — 1 image was not sent.'},
)


class _DroppingRunner:
    """A completion runner that DROPS the attached image and says so — the only thing
    `run_completion`'s on_status channel ever carries.

    Standalone rather than a subclass of `test_tape._StubRunner`: this suite exercises
    the completion path only, and a test module that imports another test module is the
    cycle the `*_harness.py` leaf convention exists to prevent. Its parameter list still
    mirrors `_AgentSDKRunner.run_completion` exactly — `test_fake_runner_drift` scans
    this tree and would fail a fake that pinned an older one."""

    def __init__(self, text='the answer', tokens=(11, 7)):
        self.text = text
        self.tokens = tokens
        self.calls = 0

    def run_completion(
        self,
        prompt,
        system,
        model,
        oauth_token=None,
        attachments=None,
        on_progress=None,
        auth_mode='subscription',
        on_status=None,
    ):
        self.calls += 1
        if on_status:
            on_status(*_DROP_NOTE)
        return TurnResult(self.text, *self.tokens)


class CompletionStatusChannelTest(unittest.TestCase):
    """THE COMPLETION PATH HAS A STATUS CHANNEL TOO, and the tape must carry it.

    C4 gave `run_completion` an `on_status` so codex's image-drop notice
    could reach the user. The tape layer then re-opened the same hole one floor down:
    `TapeRecorder.run_completion` wrote a fresh empty `_Recording()` and
    `TapeRunner.run_completion` called `_serve` with no callbacks at all. Preview uses
    ONLY `run_completion` — so in serve mode the notice was silent, and a taped test
    read that silence as "the image was carried". A fixture that cannot express the
    failure is the faked-model lie this whole module is written against."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='tape-status-')
        self.addCleanup(shutil.rmtree, self.dir, True)

    def _record(self, on_status=None):
        return tape.TapeRecorder(_DroppingRunner(), self.dir).run_completion(
            'draw it', 'SYS', 'm-1', attachments=[{'type': 'image'}], on_status=on_status
        )

    def test_the_recorder_still_delivers_the_notice_live(self):
        seen = []
        self._record(on_status=lambda *a: seen.append(a))
        self.assertEqual(seen, [_DROP_NOTE])

    def test_the_notice_is_written_to_the_tape(self):
        self._record()
        [name] = os.listdir(self.dir)
        with open(os.path.join(self.dir, name)) as fh:
            entry = json.load(fh)
        self.assertEqual(entry['statuses'], [['tool_result', {'text': _DROP_NOTE[1]['text']}]])

    def test_serve_replays_the_notice(self):
        self._record()
        replayed = []
        result = tape.TapeRunner(self.dir).run_completion(
            'draw it',
            'SYS',
            'm-1',
            attachments=[{'type': 'image'}],
            on_status=lambda *a: replayed.append(a),
        )
        self.assertEqual(result.text, 'the answer')
        self.assertEqual([tuple(a) for a in replayed], [_DROP_NOTE])

    def test_serve_without_a_listener_is_not_an_error(self):
        """Most completion callers pass nothing — replaying into None must be a no-op,
        not an exception on a path that has no listener."""
        self._record()
        self.assertEqual(
            tape.TapeRunner(self.dir)
            .run_completion('draw it', 'SYS', 'm-1', attachments=[{'type': 'image'}])
            .text,
            'the answer',
        )


if __name__ == '__main__':
    unittest.main()
