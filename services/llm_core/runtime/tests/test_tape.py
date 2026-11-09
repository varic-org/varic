"""Slice 5 (QM_SLICE_5_TAPES.md): record real model turns, replay them
deterministically. Pins the honesty rules structurally:

  - round-trip: record against a stub → serve returns an identical TurnResult
    and replays the status/delta callback sequence;
  - a MISS is a hard TapeMiss naming the re-record command — never a skip;
  - changing the prompt template flips the key (invalidation works);
  - token-shaped strings are scrubbed at write time;
  - shadow mode logs divergence instead of overwriting;
  - re-recording a different-text answer for the same key becomes a variant
    (the measured-bimodal-fixture case), and serve replays variant #1.

No network. Run: python3 -m unittest llm_core.runtime.tests.test_tape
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


class _StubRunner:
    """A stand-in for the REAL SDK runner in these unit tests only — the tape
    layer itself never fabricates records.

    Its signature MIRRORS _AgentSDKRunner exactly, including `allow_edits`
    (agent_sdk.py run_turn) and `auth_mode` (run_completion). A stub that pins an
    older parameter list is what let a real TypeError through: the review found
    that preview.py's `allow_edits=True` turn crashed under every tape mode while
    this suite stayed green. Keep these signatures in lockstep with the real
    runner, and assert the drift (test_signature_matches_the_real_runner)."""

    def __init__(self, text='the answer', tokens=(11, 7)):
        self.text = text
        self.tokens = tokens
        self.calls = 0
        self.seen_kwargs = None

    def run_turn(
        self,
        prompt,
        system,
        model,
        project_root,
        tool_call_cap,
        cap_message,
        on_status=None,
        on_delta=None,
        oauth_token=None,
        attachments=None,
        allow_edits=False,
        diff_context=None,
        read_scope=None,
        tools=None,
        sources=None,
        database=None,
        outputs=None,
    ):
        self.calls += 1
        self.seen_kwargs = {
            'allow_edits': allow_edits,
            'diff_context': diff_context,
            'read_scope': read_scope,
            'tools': tools,
        }
        if on_status:
            # The REAL shape agent_sdk's PreToolUse hook emits:
            # on_status(bare_tool_name, tool_input_DICT). The old stub emitted
            # string args only — a shape production never produces — which is
            # why the suite pinned a fiction and missed the serve-mode
            # AttributeError an epic gate later found.
            on_status('read_file', {'path': 'src/App.tsx'})
            on_status('edit_file', {'path': 'src/App.tsx', 'search': 'a', 'replace': 'b'})
        if on_delta:
            on_delta('the ')
            on_delta('answer')
        return TurnResult(self.text, *self.tokens)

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
        self.seen_kwargs = {'auth_mode': auth_mode}
        return TurnResult(self.text, *self.tokens)


def _call_turn(
    runner, prompt='fix the button', system='SYS', model='m-1', on_status=None, on_delta=None
):
    return runner.run_turn(
        prompt,
        system,
        model,
        '/tmp/proj',
        5,
        'cap',
        on_status,
        on_delta,
        oauth_token='sk-ant-oat01-SECRET',
    )


class RoundTripTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='tape-test-')
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_record_then_serve_identical_result_and_callbacks(self):
        _call_turn(tape.TapeRecorder(_StubRunner(), self.dir))
        statuses, deltas = [], []
        res = _call_turn(
            tape.TapeRunner(self.dir),
            on_status=lambda *a: statuses.append(list(a)),
            on_delta=lambda c: deltas.append(c),
        )
        self.assertEqual(res.text, 'the answer')
        self.assertEqual((res.tokens_input, res.tokens_output), (11, 7))
        self.assertEqual(
            statuses,
            [
                ['read_file', {'path': 'src/App.tsx'}],
                ['edit_file', {'path': 'src/App.tsx', 'search': 'a', 'replace': 'b'}],
            ],
        )
        self.assertEqual(''.join(deltas), 'the answer')

    def test_replayed_status_is_a_dict_its_consumer_can_dereference(self):
        """chat.py's _tool_status_text does tool_input.get(...). A str()-ed
        status replays as a string and raises AttributeError on serve — the
        one mode the feature exists to provide."""
        _call_turn(tape.TapeRecorder(_StubRunner(), self.dir))
        seen = []

        def consumer(name, tool_input):  # mirrors chat.py's shape
            seen.append(tool_input.get('path', 'file'))

        _call_turn(tape.TapeRunner(self.dir), on_status=consumer)
        self.assertEqual(seen, ['src/App.tsx', 'src/App.tsx'])

    def test_secrets_inside_status_payloads_are_scrubbed(self):
        """edit_file's tool_input carries the raw before/after text of a real
        file. A credential in that file must not reach a committed tape."""

        class _LeakyRunner(_StubRunner):
            def run_turn(
                self,
                prompt,
                system,
                model,
                project_root,
                tool_call_cap,
                cap_message,
                on_status=None,
                on_delta=None,
                oauth_token=None,
                attachments=None,
                allow_edits=False,
                **kw,
            ):
                if on_status:
                    on_status(
                        'edit_file',
                        {
                            'path': '.env',
                            'search': 'GITHUB_TOKEN=ghp_AAAAAAAAAAAAAAAAAAAAAAAA',
                            'replace': 'GITHUB_TOKEN=${GITHUB_TOKEN}',
                        },
                    )
                return TurnResult('done', 1, 1)

        _call_turn(tape.TapeRecorder(_LeakyRunner(), self.dir))
        raw = open(os.path.join(self.dir, os.listdir(self.dir)[0])).read()
        self.assertNotIn('ghp_AAAAAAAAAAAAAAAAAAAAAAAA', raw)
        self.assertIn('***', raw)
        self.assertIn('.env', raw)  # structure survives, only the secret dies

    def test_the_vendor_reported_cost_survives_a_record_serve_round_trip(self):
        """A runtime may report what the vendor ACTUALLY charged. Recording tokens but
        not cost_usd made a replayed turn lose the spend entirely — the tape looked
        faithful and quietly wasn't.
        Same shape as tokens_cached_input: written by _write, read by
        _turn_result, absent on older tapes → None."""

        class _CostRunner(_StubRunner):
            def run_turn(self, *a, **kw):
                return TurnResult('the answer', 11, 7, tokens_cached_input=3, cost_usd=0.0116715)

        _call_turn(tape.TapeRecorder(_CostRunner(), self.dir))
        raw = open(os.path.join(self.dir, os.listdir(self.dir)[0])).read()
        self.assertIn('cost_usd', raw)
        res = _call_turn(tape.TapeRunner(self.dir))
        self.assertAlmostEqual(res.cost_usd, 0.0116715, places=9)
        self.assertEqual(res.tokens_cached_input, 3)

    def test_a_tape_recorded_before_cost_existed_replays_as_None(self):
        _call_turn(tape.TapeRecorder(_StubRunner(), self.dir))
        path = os.path.join(self.dir, os.listdir(self.dir)[0])
        with open(path) as f:
            rec = json.load(f)
        rec.pop('cost_usd')
        with open(path, 'w') as f:
            json.dump(rec, f)
        self.assertIsNone(_call_turn(tape.TapeRunner(self.dir)).cost_usd)

    def test_miss_is_a_hard_fail_naming_the_rerecord_command(self):
        with self.assertRaises(tape.TapeMiss) as ctx:
            _call_turn(tape.TapeRunner(self.dir))
        self.assertIn('--record-tapes', str(ctx.exception))

    def test_prompt_template_change_flips_the_key(self):
        _call_turn(tape.TapeRecorder(_StubRunner(), self.dir), prompt='v1 of the prompt')
        with self.assertRaises(tape.TapeMiss):
            _call_turn(tape.TapeRunner(self.dir), prompt='v2 of the prompt')

    def test_oauth_token_never_recorded_and_text_scrubbed(self):
        stub = _StubRunner(text='here is a leaked sk-ant-oat01-AAAAAAAAAAAAAAAAAAAAAAAA token')
        _call_turn(tape.TapeRecorder(stub, self.dir))
        files = os.listdir(self.dir)
        self.assertEqual(len(files), 1)
        raw = open(os.path.join(self.dir, files[0])).read()
        self.assertNotIn('SECRET', raw)  # the oauth_token argument
        self.assertNotIn('sk-ant-oat01-AAAA', raw)  # token-shaped text scrubbed
        self.assertIn('***', raw)

    def test_completion_and_turn_are_keyed_separately(self):
        rec = tape.TapeRecorder(_StubRunner(), self.dir)
        rec.run_completion('fix the button', 'SYS', 'm-1')
        with self.assertRaises(tape.TapeMiss):
            _call_turn(tape.TapeRunner(self.dir))  # same texts, different method


class VariantAndShadowTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='tape-test-')
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_rerecord_different_text_becomes_a_variant(self):
        _call_turn(tape.TapeRecorder(_StubRunner('answer A'), self.dir))
        _call_turn(tape.TapeRecorder(_StubRunner('answer B'), self.dir))
        files = os.listdir(self.dir)
        obj = json.load(open(os.path.join(self.dir, files[0])))
        self.assertEqual([v['text'] for v in obj['variants']], ['answer A', 'answer B'])
        # Serve replays variant #1 deterministically.
        res = _call_turn(tape.TapeRunner(self.dir))
        self.assertEqual(res.text, 'answer A')

    def test_shadow_logs_divergence_without_overwriting(self):
        _call_turn(tape.TapeRecorder(_StubRunner('recorded'), self.dir))
        shadow = tape.TapeRecorder(_StubRunner('live differs'), self.dir, compare=True)
        _call_turn(shadow)
        files = os.listdir(self.dir)
        obj = json.load(open(os.path.join(self.dir, files[0])))
        self.assertEqual(obj['text'], 'recorded')  # tape untouched
        self.assertEqual(obj['divergences'], 1)  # divergence counted

    def test_shadow_matching_any_variant_is_agreement(self):
        _call_turn(tape.TapeRecorder(_StubRunner('answer A'), self.dir))
        _call_turn(tape.TapeRecorder(_StubRunner('answer B'), self.dir))
        shadow = tape.TapeRecorder(_StubRunner('answer B'), self.dir, compare=True)
        _call_turn(shadow)
        files = os.listdir(self.dir)
        obj = json.load(open(os.path.join(self.dir, files[0])))
        self.assertNotIn('divergences', obj)


class RealCallShapeTest(unittest.TestCase):
    """The bug the review found: preview.py's agent-edit turn passes
    allow_edits=True, _LoggedRunner forwards it untouched, and a wrapper that
    doesn't accept it raises TypeError — silently killing the one turn
    --record-tapes exists to capture."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='tape-test-')
        self.addCleanup(shutil.rmtree, self.dir, True)

    def _full_arity_call(self, runner):
        # A run_turn call with EVERY positional argument filled. Named `_preview_edit_call`
        # until 2026-09-20 because it was copied byte-for-byte from preview.py's `_agent_edit`;
        # that caller is gone, the shape it pinned is not. The point was never preview — it is
        # that a call using the full signature round-trips record -> serve without losing an
        # argument, which is exactly where a positional-argument bug would hide.
        return runner.run_turn(
            'edit the button',
            'SYS',
            'm-1',
            '/tmp/proj',
            12,
            'cap',
            None,
            None,
            oauth_token='sk-ant-oat01-X',
            attachments=None,
            allow_edits=True,
        )

    def test_recorder_accepts_and_forwards_allow_edits(self):
        stub = _StubRunner()
        res = self._full_arity_call(tape.TapeRecorder(stub, self.dir))
        self.assertEqual(res.text, 'the answer')
        # preview's edit turn passes no diff_context — get_diff belongs to chat's Review
        # mode alone, so an edit turn must reach the runner without it. Nor a read_scope:
        # an edit turn writes to the working folder by definition, and a branch read has
        # nothing to write to. Nor `tools`: narrowing the allowlist belongs to a workflow
        # step that declared what it may do, and None here means "whatever allow_edits
        # decided" — the behaviour every caller predating tools already had.
        self.assertEqual(
            stub.seen_kwargs,
            {'allow_edits': True, 'diff_context': None, 'read_scope': None, 'tools': None},
        )

    def test_serve_replays_the_edit_turn(self):
        self._full_arity_call(tape.TapeRecorder(_StubRunner('edited!'), self.dir))
        res = self._full_arity_call(tape.TapeRunner(self.dir))
        self.assertEqual(res.text, 'edited!')

    def test_allow_edits_is_part_of_the_key(self):
        # An edit turn and a read-only turn with identical system+prompt+model
        # are DIFFERENT model behaviours — they must not share a recording.
        self._full_arity_call(tape.TapeRecorder(_StubRunner('edited!'), self.dir))
        with self.assertRaises(tape.TapeMiss):
            _call_turn(
                tape.TapeRunner(self.dir), prompt='edit the button', system='SYS', model='m-1'
            )

    def test_completion_auth_mode_kwarg_survives(self):
        stub = _StubRunner()
        tape.TapeRecorder(stub, self.dir).run_completion(
            'p', 'SYS', 'm-1', oauth_token='t', auth_mode='api_key'
        )
        self.assertEqual(stub.seen_kwargs, {'auth_mode': 'api_key'})

    def test_falsy_but_meaningful_kwarg_values_stay_in_the_key(self):
        """0 == False in Python, so a membership filter would silently drop a
        kwarg valued 0 and let two different behaviours share one recording.
        Identity checks keep 0 / '' / 0.0 distinguishable; only literal None
        and False (the "absent"/default cases) drop out."""
        base = tape.tape_key('run_turn', 'SYS', 'P', 'm-1')
        self.assertEqual(tape.tape_key('run_turn', 'SYS', 'P', 'm-1', {'allow_edits': False}), base)
        self.assertEqual(tape.tape_key('run_turn', 'SYS', 'P', 'm-1', {'attachments': None}), base)
        for falsy in (0, 0.0, ''):
            self.assertNotEqual(
                tape.tape_key('run_turn', 'SYS', 'P', 'm-1', {'temperature': falsy}),
                base,
                f'kwarg valued {falsy!r} vanished from the key',
            )
        # ...and different falsy values must not collide with each other.
        self.assertNotEqual(
            tape.tape_key('run_turn', 'SYS', 'P', 'm-1', {'temperature': 0}),
            tape.tape_key('run_turn', 'SYS', 'P', 'm-1', {'temperature': ''}),
        )

    def test_key_is_stable_across_calls_and_dict_order(self):
        a = tape.tape_key(
            'run_turn', 'SYS', 'P', 'm', {'allow_edits': True, 'auth_mode': 'api_key'}
        )
        b = tape.tape_key(
            'run_turn', 'SYS', 'P', 'm', {'auth_mode': 'api_key', 'allow_edits': True}
        )
        self.assertEqual(a, b)
        self.assertNotIn('/', a)  # key is used as a filename

    def test_attachments_are_part_of_the_key(self):
        """Two turns identical except for their image are different model
        inputs. attachments is a NAMED parameter, so it never enters **kwargs —
        the wrappers must fold its digest in explicitly or the two collide."""
        d = tempfile.mkdtemp(prefix='tape-test-')
        self.addCleanup(shutil.rmtree, d, True)
        img_a = [{'type': 'image', 'data': 'AAAA'}]
        img_b = [{'type': 'image', 'data': 'BBBB'}]

        def record(att, text):
            tape.TapeRecorder(_StubRunner(text), d).run_turn(
                'same prompt', 'SYS', 'm-1', '/p', 5, 'cap', None, None, attachments=att
            )

        record(img_a, 'answer about image A')
        record(img_b, 'answer about image B')
        self.assertEqual(len(os.listdir(d)), 2, 'images collided into one tape')

        served = tape.TapeRunner(d).run_turn(
            'same prompt', 'SYS', 'm-1', '/p', 5, 'cap', None, None, attachments=img_b
        )
        self.assertEqual(served.text, 'answer about image B')

    def test_no_attachments_key_is_unchanged(self):
        # A text-only turn must not gain a digest segment it never had.
        self.assertEqual(
            tape.tape_key('run_turn', 'SYS', 'P', 'm-1', {}),
            tape.tape_key('run_turn', 'SYS', 'P', 'm-1'),
        )

    def test_callbacks_and_credential_never_enter_the_key(self):
        base = tape.tape_key('run_turn', 'SYS', 'P', 'm-1')
        noisy = tape.tape_key(
            'run_turn',
            'SYS',
            'P',
            'm-1',
            {
                'on_status': lambda *a: None,
                'on_delta': lambda c: None,
                'oauth_token': 'sk-ant-oat01-DIFFERENT',
            },
        )
        self.assertEqual(noisy, base)

    def test_signature_matches_the_real_runner(self):
        """Drift guard: every parameter the real runner accepts must be
        accept-able by the wrappers (via name or **kwargs) AND by the stub.

        Where the teeth are: the wrappers now take **kwargs, so for them this
        assertion is vacuous by construction — deliberately, since forwarding
        blindly is the correct behaviour there. The STUB has no **kwargs, and
        that is the half that bites: a new real-runner parameter fails this
        test until the stub is updated, which is exactly the drift that let
        the allow_edits TypeError ship green."""
        import inspect

        from llm_core import agent_sdk

        for method in ('run_turn', 'run_completion'):
            real = inspect.signature(getattr(agent_sdk._AgentSDKRunner, method))
            for wrapper in (tape.TapeRecorder, tape.TapeRunner, _StubRunner):
                sig = inspect.signature(getattr(wrapper, method))
                has_var_kw = any(
                    p.kind is inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
                )
                for name in real.parameters:
                    if name == 'self':
                        continue
                    self.assertTrue(
                        name in sig.parameters or has_var_kw,
                        f'{wrapper.__name__}.{method} cannot accept '
                        f'{name!r} which the real runner takes',
                    )


class EnvActivationTest(unittest.TestCase):
    def test_no_env_is_a_no_op(self):
        os.environ.pop('VARIC_TAPE_MODE', None)
        stub = _StubRunner()
        self.assertIs(tape.wrap_if_enabled(stub), stub)

    def test_bad_mode_raises(self):
        os.environ['VARIC_TAPE_MODE'] = 'yolo'
        try:
            with self.assertRaises(ValueError):
                tape.wrap_if_enabled(_StubRunner())
        finally:
            os.environ.pop('VARIC_TAPE_MODE', None)

    def test_serve_mode_wraps(self):
        d = tempfile.mkdtemp(prefix='tape-test-')
        self.addCleanup(shutil.rmtree, d, True)
        os.environ['VARIC_TAPE_MODE'] = 'serve'
        os.environ['VARIC_TAPE_DIR'] = d
        try:
            wrapped = tape.wrap_if_enabled(_StubRunner())
            self.assertIsInstance(wrapped, tape.TapeRunner)
        finally:
            os.environ.pop('VARIC_TAPE_MODE', None)
            os.environ.pop('VARIC_TAPE_DIR', None)


if __name__ == '__main__':
    unittest.main()
