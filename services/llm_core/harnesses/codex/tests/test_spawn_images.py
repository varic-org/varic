"""Codex attachments: what rides the `-i` spill, and what is refused OUT LOUD.

The defect this pins: the spill defaulted to `.png` for any media type missing from
`_IMAGE_EXT_BY_TYPE`, and codex sniffs an attachment by FILENAME — so a .heic/.avif/.bmp
(nothing upstream validates the type; `chat_attach` checks kind, decode and size only)
was written as `att-N.png` and handed over as a corrupt PNG with nobody told: not the
user, not the model.

Co-located rather than in `orchestrator/tests/` because the rulebook puts
`services/llm_core/` tests beside their source, and deliberately SELF-CONTAINED — it
fakes its own Popen instead of borrowing `codex_runner_harness`, so llm_core keeps
importing cleanly with no orchestrator on the path.

Run from services/:
    python3 -m unittest llm_core.harnesses.codex.tests.test_spawn_images -v
"""

import base64
import io
import os
import unittest
from unittest import mock

from llm_core.harnesses.codex import runner as codex_runner
from llm_core.harnesses.codex.runner import CodexRunner

MODEL = 'gpt-5.6-terra'
BODY = (
    '{"type":"thread.started","thread_id":"t0"}\n'
    '{"type":"turn.started"}\n'
    '{"type":"item.completed","item":{"id":"i0","type":"agent_message","text":"ok"}}\n'
)


def block(media_type, data):
    return {
        'type': 'image',
        'source': {
            'type': 'base64',
            'media_type': media_type,
            'data': base64.b64encode(data).decode(),
        },
    }


PNG_BYTES = b'\x89PNG-not-really'
JPG_BYTES = b'\xff\xd8-not-really'
TIFF_BYTES = b'II*\x00-not-really'
PNG = block('image/png', PNG_BYTES)
JPG = block('image/jpeg', JPG_BYTES)
TIFF = block('image/tiff', TIFF_BYTES)
HEIC = block('image/heic', b'ftypheic')


def _bytes_at(path):
    with open(path, 'rb') as f:
        return f.read()


class FakePopen:
    """Captures argv AND the spilled files' bytes at spawn time — the jail is torn
    down when `_call` returns, so reading them afterwards proves nothing."""

    last = None

    def __init__(self, argv, stdin=None, stdout=None, stderr=None, **kw):
        FakePopen.last = self
        self.argv = argv
        self.spilled = [
            (p, _bytes_at(p)) for a, p in zip(argv, argv[1:], strict=False) if a == '-i'
        ]
        self.stdout = io.StringIO(BODY)
        self.returncode = None
        self.killed = False

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def poll(self):
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9


class FakeProject:
    codex_auth = '{"auth_mode": "chatgpt", "tokens": {}}'


def prompt_of(proc):
    return proc.argv[-1]


def notices(statuses):
    return [payload.get('text', '') for name, payload in statuses if name == 'tool_result']


class ImageSpillTest(unittest.TestCase):
    def _run(self, attachments, capabilities=('images',), completion=False):
        statuses = []
        with (
            mock.patch.object(codex_runner.subprocess, 'Popen', FakePopen),
            mock.patch.object(
                codex_runner._catalog, 'capabilities', lambda model_id: list(capabilities)
            ),
        ):
            runner = CodexRunner(FakeProject())
            if completion:
                runner.run_completion(
                    'the prompt',
                    'SYS',
                    MODEL,
                    attachments=attachments,
                    on_status=lambda n, p: statuses.append((n, p)),
                )
            else:
                runner.run_turn(
                    'the prompt',
                    'SYS',
                    MODEL,
                    '/tmp/proj',
                    5,
                    'CAP',
                    lambda n, p: statuses.append((n, p)),
                    None,
                    attachments=attachments,
                )
        return FakePopen.last, statuses

    def test_an_unknown_media_type_is_still_announced_never_guessed(self):
        """The drop branch survives the capability flip: a type with no known
        extension has nothing honest to write, so it is dropped LOUDLY — while a
        known-typed sibling in the SAME call still rides."""
        proc, statuses = self._run([TIFF, PNG])
        # The unknown block never reached the spill; the known one did.
        self.assertEqual(len(proc.spilled), 1)
        path, data = proc.spilled[0]
        self.assertTrue(path.endswith('.png'), path)
        self.assertEqual(data, PNG_BYTES)
        # The user is told, on the reserved verbatim-text channel...
        self.assertTrue(
            any('unrecognized image type' in n for n in notices(statuses)),
            f'the drop was silent — statuses were {statuses!r}',
        )
        # ...and so is the model, so its answer cannot pretend it saw the picture.
        self.assertIn('[harness note]', prompt_of(proc))

    def test_no_file_is_ever_written_under_a_lying_extension(self):
        """The `.png` fallback's actual damage: `att-0.png` holding TIFF bytes."""
        proc, _ = self._run([HEIC, TIFF])
        self.assertEqual(proc.spilled, [])
        self.assertNotIn('-i', proc.argv)

    def test_the_completion_path_announces_too(self):
        """Preview is the caller that actually attaches a screenshot and it only
        uses run_completion — a notice wired to one entry point is not a notice."""
        proc, statuses = self._run([TIFF], completion=True)
        self.assertEqual(proc.spilled, [])
        self.assertTrue(any('unrecognized image type' in n for n in notices(statuses)), statuses)
        self.assertIn('[harness note]', prompt_of(proc))

    def test_the_two_drops_say_different_things(self):
        """A runtime with no image input, and an image whose type is unwritable, are
        different facts. One message for both would tell the user to change the model
        when the fix is to re-export the file."""
        _, capability_drop = self._run([PNG], capabilities=())
        _, type_drop = self._run([TIFF])
        self.assertTrue(any('image input is not supported' in n for n in notices(capability_drop)))
        self.assertFalse(any('unrecognized image type' in n for n in notices(capability_drop)))
        self.assertTrue(any('unrecognized image type' in n for n in notices(type_drop)))
        self.assertFalse(any('image input is not supported' in n for n in notices(type_drop)))

    def test_known_types_ride_with_their_own_extensions_and_no_note(self):
        proc, statuses = self._run([PNG, JPG])
        self.assertEqual(
            [(os.path.splitext(p)[1], d) for p, d in proc.spilled],
            [('.png', PNG_BYTES), ('.jpg', JPG_BYTES)],
        )
        self.assertEqual(notices(statuses), [])
        self.assertNotIn('[harness note]', prompt_of(proc))

    def test_the_spill_itself_has_no_fallback_left_to_guess_with(self):
        """The other half of the fix. If a future edit to `_compose` ever lets an
        unknown type reach the spill, `_call` must BREAK rather than invent a name
        for it — a `.get(media, '.png')` there is how this shipped silently once."""
        with mock.patch.object(codex_runner.subprocess, 'Popen', FakePopen):
            with self.assertRaises(KeyError):
                CodexRunner(FakeProject())._call(
                    model=MODEL,
                    prompt='p',
                    images=[TIFF],
                    sandbox_args=['--sandbox', 'read-only'],
                    workdir=None,
                    total_s=5,
                    tool_call_cap=None,
                    on_status=None,
                    on_progress=None,
                    completion=True,
                )


if __name__ == '__main__':
    unittest.main()
