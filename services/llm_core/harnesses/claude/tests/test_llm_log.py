"""R34: the [llm] transparency log — every model exchange printed to stdout/stderr
with the '[llm] ' per-line prefix, scrubbed, excerpted, privacy-gated.

Run from services/:
    python -m unittest llm_core.harnesses.claude.tests.test_llm_log -v
"""

import base64
import contextlib
import io
import os
import re
import unittest

from llm_core import agent_sdk, llm_log


@contextlib.contextmanager
def _captured():
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        yield out, err


class _EnvMixin:
    def _set_debug(self, value):
        orig = os.environ.get('VARIC_DEBUG')

        def _restore():
            if orig is None:
                os.environ.pop('VARIC_DEBUG', None)
            else:
                os.environ['VARIC_DEBUG'] = orig

        self.addCleanup(_restore)
        if value is None:
            os.environ.pop('VARIC_DEBUG', None)
        else:
            os.environ['VARIC_DEBUG'] = value


class LlmLogFormatTest(unittest.TestCase, _EnvMixin):
    def setUp(self):
        self._set_debug(None)

    def test_pair_ids_are_3_hex_and_distinct(self):
        ids = {llm_log.next_pair_id() for _ in range(64)}
        self.assertEqual(len(ids), 64)  # counter, not per-call random — no collisions
        for i in ids:
            self.assertRegex(i, r'^[0-9a-f]{3}$')

    def test_model_label(self):
        self.assertEqual(llm_log.model_label('claude-sonnet-4-6'), 'claude-sonnet')
        self.assertEqual(llm_log.model_label('claude-haiku-4-5-20251001'), 'claude-haiku')
        self.assertEqual(llm_log.model_label(''), '?')

    def test_the_send_line_names_the_model_AND_the_vendor(self):
        """E8 — "name the model you ran" used to stop at chat.

        R108 makes the chat composer state a concrete model; every other model-bearing
        surface — preview's twin draw, its gates, the router, the code edit, the rulebook
        scan, workflow steps — named its model only through `model_label`, which strips
        the digits and never says whose money it is. `gemini-3` and `gpt-5` are FAMILIES;
        which credential was just spent is the fact a user is owed, and it rides the one
        line every one of those surfaces already prints."""
        for model, expected in (
            ('claude-sonnet-4-6', 'claude-sonnet (anthropic)'),
            ('gpt-5.6-sol', 'gpt-5.6-sol (openai)'),
            ('gemini-3.5-flash-lite', 'gemini-3.5-flash-lite (google)'),
        ):
            self.assertEqual(llm_log.model_line(model), expected)

    def test_an_uncataloged_id_is_named_without_inventing_a_vendor(self):
        """A BYO id is a legitimate state (R127). Guessing 'anthropic' for one would be
        exactly the lie this line exists to stop, so the label degrades alone."""
        self.assertEqual(llm_log.model_line('some-byo-model'), 'some-byo-model')
        self.assertEqual(llm_log.model_line(''), '?')

    def test_the_failure_line_names_the_model_too(self):
        """'FAILED · TimeoutError' says neither which model died nor whose key paid for
        it. The failure line is the one a human actually reads."""
        ex = llm_log.Exchange('twin-gate', 'gemini-3.5-flash-lite', 'p')
        with _captured() as (_, err):
            ex.failed(TimeoutError('stalled'))
        text = err.getvalue()
        self.assertIn('gemini-3.5-flash-lite (google)', text)
        self.assertIn('FAILED', text)

    def test_elapsed_format(self):
        self.assertEqual(llm_log._fmt_elapsed(14.24), '14.2s')
        self.assertEqual(llm_log._fmt_elapsed(130), '2m 10s')

    def test_send_header_and_reply_format(self):
        with _captured() as (out, _):
            ex = llm_log.Exchange('twin-draw', 'claude-sonnet-4-6', 'line one\nline two')
            ex.ok('reply text')
        lines = out.getvalue().splitlines()
        self.assertTrue(all(ln.startswith('[llm] ') for ln in lines))  # EVERY physical line
        self.assertRegex(
            lines[0],
            r'^\[llm\] → #[0-9a-f]{3} twin-draw · claude-sonnet \(anthropic\) · sending 17 chars$',
        )
        self.assertEqual(lines[1], '[llm]   │ line one')
        self.assertEqual(lines[2], '[llm]   │ line two')
        reply_hdr = [ln for ln in lines if '· ok ·' in ln]
        self.assertEqual(len(reply_hdr), 1)
        self.assertRegex(
            reply_hdr[0], r'^\[llm\] ← #[0-9a-f]{3} twin-draw · ok · \d+\.\ds · 10 chars$'
        )
        self.assertIn('[llm]   │ reply text', lines)

    def test_head_tail_excerpt_with_omission_marker(self):
        body = '\n'.join(f'L{i}' for i in range(30))
        with _captured() as (out, _):
            llm_log.Exchange('twin-draw', 'm', body)
        text = out.getvalue()
        for kept in ('L0', 'L5', 'L28', 'L29'):
            self.assertIn(f'  │ {kept}\n', text)
        self.assertNotIn('  │ L6\n', text)
        self.assertNotIn('  │ L27\n', text)
        self.assertIn('  │ … 22 lines omitted — full text in log file …', text)

    def test_line_cap_500(self):
        # Space-separated words: long but NOT token-shaped (the scrubber redacts any
        # 40+ char opaque blob — that behavior has its own test below).
        with _captured() as (out, _):
            llm_log.Exchange('twin-draw', 'm', 'word ' * 200)
        body = [ln for ln in out.getvalue().splitlines() if '  │ ' in ln][0]
        self.assertLessEqual(len(body), len('[llm]   │ ') + 501)
        self.assertTrue(body.endswith('…'))

    def test_varic_debug_full_body_no_cut(self):
        self._set_debug('1')
        long_line = 'word ' * 200  # long but not token-shaped (survives the scrubber)
        body = '\n'.join(f'L{i}' for i in range(30)) + '\n' + long_line
        with _captured() as (out, _):
            llm_log.Exchange('twin-draw', 'm', body)
        text = out.getvalue()
        self.assertIn('  │ L15\n', text)  # middle lines kept
        self.assertIn(long_line, text)  # no 500-char cap
        self.assertNotIn('lines omitted', text)

    def test_chat_bodies_only_under_debug(self):
        with _captured() as (out, _):
            ex = llm_log.Exchange('chat', 'claude-sonnet-4-6', 'secret question')
            ex.ok('secret answer')
        text = out.getvalue()
        self.assertIn('→ #', text)  # headers always
        self.assertIn('· ok ·', text)
        self.assertNotIn('secret question', text)  # bodies debug-only for chat
        self.assertNotIn('secret answer', text)
        self._set_debug('1')
        with _captured() as (out2, _):
            ex = llm_log.Exchange('chat', 'claude-sonnet-4-6', 'secret question')
            ex.ok('secret answer')
        self.assertIn('secret question', out2.getvalue())
        self.assertIn('secret answer', out2.getvalue())

    def test_scrubbed_before_emit(self):
        token = 'sk-ant-oat01-' + 'a' * 40
        with _captured() as (out, _):
            llm_log.Exchange('twin-draw', 'm', f'header\nAuthorization: Bearer {token}\ntail')
        text = out.getvalue()
        self.assertNotIn(token, text)
        self.assertIn('[redacted]', text)

    def test_short_secret_assignments_scrubbed_default_mode(self):
        # Bughunter probe: values shorter than the 40-char opaque-blob floor must still
        # be caught by the keyword pass — secret/password/passwd are leaky words.
        with _captured() as (out, _):
            llm_log.Exchange(
                'twin-draw', 'm', 'MY_DB_SECRET=hunter2pass\nPOSTGRES_PASSWORD=pg123\nPASSWD: x1'
            )
        text = out.getvalue()
        self.assertNotIn('hunter2pass', text)
        self.assertNotIn('pg123', text)
        self.assertNotIn(': x1', text)
        self.assertIn('[redacted]', text)

    def test_short_secret_assignments_scrubbed_under_debug_too(self):
        # Full-body mode widens the excerpt, NEVER the scrub — same redaction applies.
        self._set_debug('1')
        with _captured() as (out, _):
            ex = llm_log.Exchange('twin-draw', 'm', 'POSTGRES_PASSWORD=pg-prod-123')
            ex.ok('reply with MY_DB_SECRET=hunter2pass inside')
        text = out.getvalue()
        self.assertNotIn('pg-prod-123', text)
        self.assertNotIn('hunter2pass', text)
        self.assertIn('[redacted]', text)

    def test_image_attachment_never_emits_bytes(self):
        data = base64.b64encode(b'\x89PNG' + b'\x00' * 4096).decode('ascii')
        block = {
            'type': 'image',
            'source': {'type': 'base64', 'media_type': 'image/png', 'data': data},
        }
        with _captured() as (out, _):
            llm_log.Exchange('twin-draw', 'm', 'prompt', attachments=[block])
        text = out.getvalue()
        self.assertNotIn(data[:64], text)
        self.assertRegex(text, r'\[image \d+ KB\]')

    def test_failed_goes_to_stderr_with_error_type(self):
        with _captured() as (out, err):
            ex = llm_log.Exchange('twin-gate', 'claude-haiku-4-5', 'p')
            ex.failed(TimeoutError('boom'))
        self.assertRegex(
            err.getvalue(),
            # `claude-haiku-4-5` is not a catalog id (the shipped row carries a date
            # suffix), so the vendor degrades to nothing rather than being guessed —
            # the uncataloged/BYO case, asserted here on a real header.
            r'^\[llm\] ← #[0-9a-f]{3} twin-gate · claude-haiku · FAILED · \d+\.\ds · TimeoutError$',
        )
        self.assertNotIn('FAILED', out.getvalue())

    def test_progress_line_throttled_format(self):
        orig = llm_log._PROGRESS_EVERY_S
        llm_log._PROGRESS_EVERY_S = 0
        self.addCleanup(lambda: setattr(llm_log, '_PROGRESS_EVERY_S', orig))
        with _captured() as (out, _):
            ex = llm_log.Exchange('twin-draw', 'm', 'p')
            ex.progress(130, 15320)
        self.assertIn('· still generating · 2m 10s · 15,320 chars', out.getvalue())

    def test_progress_throttle_suppresses_rapid_fire(self):
        with _captured() as (out, _):
            ex = llm_log.Exchange('twin-draw', 'm', 'p')
            for i in range(50):
                ex.progress(i, i * 100)  # all inside the 30s window
        self.assertNotIn('still generating', out.getvalue())


class LoggedRunnerSeamTest(unittest.TestCase, _EnvMixin):
    """get_runner() wraps ANY runner (fakes included) — one seam covers every caller.

    EVERY FAKE BELOW IS MARKED `# drift-ok:` AND THAT IS THE POINT OF THIS FILE. The
    thing under test here is the _LoggedRunner seam's tolerance for runners that DON'T
    have the newest parameter list — it strips `purpose` before the inner call, and
    drops `on_progress` for a runner with no slot for it. Giving these fakes `**kwargs`
    (what `test_fake_runner_drift` asks of a fake anywhere else) would let a broken
    seam pass: an un-stripped `purpose` would be silently absorbed instead of raising,
    and the compatibility branch would be exercised by nothing. Narrow signatures are
    the assertion here, not drift."""

    def setUp(self):
        self._set_debug(None)
        self.addCleanup(lambda: agent_sdk.set_runner_factory(None))

    def test_purpose_is_stripped_before_the_inner_runner(self):
        seen = {}

        # drift-ok: NO purpose kwarg on purpose — the pre-R34 fake shape. If the seam
        # stopped stripping `purpose`, a **kwargs fake would absorb it and pass.
        class _Fake:
            def run_completion(self, prompt, system, model, oauth_token=None, attachments=None):
                seen['prompt'] = prompt
                return agent_sdk.TurnResult('ok-text', None, None)

        agent_sdk.set_runner_factory(lambda: _Fake())
        with _captured() as (out, _):
            result = agent_sdk.get_runner().run_completion(
                prompt='p', system='s', model='claude-haiku-4-5', purpose='twin-gate'
            )
        self.assertEqual(result.text, 'ok-text')
        self.assertEqual(seen['prompt'], 'p')
        self.assertIn('twin-gate', out.getvalue())
        self.assertIn('· ok ·', out.getvalue())

    def test_on_progress_dropped_for_fakes_without_the_kwarg(self):
        # drift-ok: the OLD shape IS the fixture — the seam must drop on_progress for a
        # runner with no slot for it, and a **kwargs fake would have a slot.
        class _Old:
            def run_completion(self, prompt, system, model, oauth_token=None, attachments=None):
                return agent_sdk.TurnResult('t', None, None)

        agent_sdk.set_runner_factory(lambda: _Old())
        with _captured():
            result = agent_sdk.get_runner().run_completion(
                prompt='p',
                system='s',
                model='m',
                on_progress=lambda e, c: None,
                purpose='twin-draw',
            )
        self.assertEqual(result.text, 't')

    def test_explicit_on_progress_none_dropped_for_old_fakes(self):
        # Bughunter LOW: on_progress=None passed EXPLICITLY must not reach a fake
        # without the kwarg — the seam drops a None value outright.
        # drift-ok: the OLD shape IS the fixture — the seam must drop on_progress for a
        # runner with no slot for it, and a **kwargs fake would have a slot.
        class _Old:
            def run_completion(self, prompt, system, model, oauth_token=None, attachments=None):
                return agent_sdk.TurnResult('t', None, None)

        agent_sdk.set_runner_factory(lambda: _Old())
        with _captured():
            result = agent_sdk.get_runner().run_completion(
                prompt='p', system='s', model='m', on_progress=None, purpose='twin-draw'
            )
        self.assertEqual(result.text, 't')

    def test_on_status_dropped_for_fakes_without_the_kwarg(self):
        """THE SECOND OPTIONAL CALLBACK, shimmed like the first.

        `on_progress` had a three-way guard; `on_status` (C4's image-drop channel) rode
        straight through into the inner call. A runner without it raised TypeError, and
        `preview_core.snapshot_edit_prompt.generate_ops` swallows any exception into
        `return []` — so the user read "couldn't apply — say it differently". A WRONG
        ANSWER, not an error, on the one channel whose whole job is to say what was
        dropped."""

        # drift-ok: the OLD shape IS the fixture — the seam must drop on_status for a
        # runner with no slot for it, and a **kwargs fake would have a slot.
        class _Old:
            def run_completion(self, prompt, system, model, oauth_token=None, attachments=None):
                return agent_sdk.TurnResult('t', None, None)

        agent_sdk.set_runner_factory(lambda: _Old())
        with _captured():
            result = agent_sdk.get_runner().run_completion(
                prompt='p',
                system='s',
                model='m',
                on_status=lambda *a: None,
                purpose='preview-edit',
            )
        self.assertEqual(result.text, 't')

    def test_explicit_on_status_none_dropped_for_old_fakes(self):
        # drift-ok: the OLD shape IS the fixture — the seam must drop on_status for a
        # runner with no slot for it, and a **kwargs fake would have a slot.
        class _Old:
            def run_completion(self, prompt, system, model, oauth_token=None, attachments=None):
                return agent_sdk.TurnResult('t', None, None)

        agent_sdk.set_runner_factory(lambda: _Old())
        with _captured():
            result = agent_sdk.get_runner().run_completion(
                prompt='p', system='s', model='m', on_status=None, purpose='preview-edit'
            )
        self.assertEqual(result.text, 't')

    def test_on_status_reaches_a_runner_that_has_it(self):
        """The other half: dropping it for an old fake may not become dropping it for
        the real drivers, which are the ones that actually emit the notice."""
        said = []

        # drift-ok: the fake's EXACT parameter list is the fixture — it must have
        # on_status and nothing newer, so the seam takes the forwarding branch.
        class _New:
            def run_completion(
                self, prompt, system, model, oauth_token=None, attachments=None, on_status=None
            ):
                on_status('tool_result', {'text': '1 image was not sent'})
                return agent_sdk.TurnResult('t', None, None)

        agent_sdk.set_runner_factory(lambda: _New())
        with _captured():
            agent_sdk.get_runner().run_completion(
                prompt='p',
                system='s',
                model='m',
                on_status=lambda *a: said.append(a),
                purpose='preview-edit',
            )
        self.assertEqual(said, [('tool_result', {'text': '1 image was not sent'})])

    def test_non_twin_purposes_are_bodies_debug_only(self):
        # rulebook/workflow/summary (and unknown tags) follow the chat privacy rule.
        # drift-ok: same narrow-by-design shape as the rest of this file — the seam's
        # tolerance for an older runner is what is under test here, not the runner.
        class _Fake:
            def run_completion(self, prompt, system, model, oauth_token=None, attachments=None):
                return agent_sdk.TurnResult('generated workflow text', None, None)

        agent_sdk.set_runner_factory(lambda: _Fake())
        with _captured() as (out, _):
            agent_sdk.get_runner().run_completion(
                prompt='workflow prompt body', system='s', model='m', purpose='workflow'
            )
        text = out.getvalue()
        self.assertIn('workflow ·', text)  # header tagged
        self.assertNotIn('workflow prompt body', text)  # body suppressed
        self.assertNotIn('generated workflow text', text)

    def test_on_progress_hooked_for_capable_runners(self):
        fed = []

        # drift-ok: the fake's EXACT parameter list is the fixture — it must have
        # on_progress and nothing newer, so the seam takes the hooked branch and not the
        # dropped one. **kwargs would make both branches look identical.
        class _New:
            def run_completion(
                self, prompt, system, model, oauth_token=None, attachments=None, on_progress=None
            ):
                on_progress(65, 12000)
                return agent_sdk.TurnResult('t', None, None)

        agent_sdk.set_runner_factory(lambda: _New())
        orig = llm_log._PROGRESS_EVERY_S
        llm_log._PROGRESS_EVERY_S = 0
        self.addCleanup(lambda: setattr(llm_log, '_PROGRESS_EVERY_S', orig))
        with _captured() as (out, _):
            agent_sdk.get_runner().run_completion(
                prompt='p',
                system='s',
                model='m',
                on_progress=lambda e, c: fed.append((e, c)),
                purpose='twin-draw',
            )
        self.assertEqual(fed, [(65, 12000)])  # caller's hook still fed
        self.assertIn('still generating', out.getvalue())  # and the log's '…' line

    def test_failure_logged_then_reraised(self):
        # drift-ok: narrow by design, like every fake in this file.
        class _Boom:
            def run_completion(self, prompt, system, model, oauth_token=None, attachments=None):
                raise TimeoutError('stalled')

        agent_sdk.set_runner_factory(lambda: _Boom())
        with _captured() as (_, err):
            with self.assertRaises(TimeoutError):
                agent_sdk.get_runner().run_completion(
                    prompt='p', system='s', model='m', purpose='twin-draw'
                )
        self.assertIn('FAILED', err.getvalue())
        self.assertIn('TimeoutError', err.getvalue())

    def test_run_turn_defaults_to_chat_privacy(self):
        # drift-ok: narrow by design — this pins the seam's run_turn privacy default
        # against a runner that predates the newest parameters.
        class _Fake:
            def run_turn(
                self,
                prompt,
                system,
                model,
                project_root,
                tool_call_cap,
                cap_message,
                on_status,
                on_delta,
                oauth_token=None,
                attachments=None,
            ):
                return agent_sdk.TurnResult('the reply', None, None)

        agent_sdk.set_runner_factory(lambda: _Fake())
        with _captured() as (out, _):
            agent_sdk.get_runner().run_turn(
                prompt='user asked something private',
                system='s',
                model='m',
                project_root=None,
                tool_call_cap=5,
                cap_message='cap',
                on_status=None,
                on_delta=None,
            )
        text = out.getvalue()
        self.assertIn('chat', text)  # tagged
        self.assertNotIn('something private', text)  # body suppressed (no VARIC_DEBUG)
        self.assertNotIn('the reply', text)

    def test_pair_id_matches_between_send_and_reply(self):
        # drift-ok: narrow by design, like every fake in this file.
        class _Fake:
            def run_completion(self, prompt, system, model, oauth_token=None, attachments=None):
                return agent_sdk.TurnResult('r', None, None)

        agent_sdk.set_runner_factory(lambda: _Fake())
        with _captured() as (out, _):
            agent_sdk.get_runner().run_completion(
                prompt='p', system='s', model='m', purpose='twin-extract'
            )
        ids = re.findall(r'#([0-9a-f]{3})', out.getvalue())
        self.assertEqual(len(ids), 2)
        self.assertEqual(ids[0], ids[1])


if __name__ == '__main__':
    unittest.main()
