"""Tickets on the user's own server, as one real run on a self-hosted MLX server broke them
(2026-10-20, Qwen3.6-35B, three tickets in parallel):

  * the batch ran its tickets in parallel on one server: all three pre-maps timed out;
  * each worker degenerated into a loop for nine minutes, twice;
  * the block note was the prompt's own placeholder, "<reason>";
  * a ticket that CREATES `src/pages/Login.tsx` was told the file "does NOT exist … search".

Run from services/:
    PYTHONPATH=services python -m unittest runner.tests.test_own_server_run -v
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner import main  # noqa: E402

degenerate = main._degenerate
supervise = main._stop_mod.supervise
pi = main._rt_pi

OWN = 'endpoint/mlx-community/Qwen3.6-35B-A3B-6bit'
MASK = '<|mask_start|>thinking\n</think>\n\n'
PARAGRAPH = (
    '<antThinking>\nLet me start by reading the relevant files to understand the current '
    'state and what needs to be done. The ticket asks me to update `src/main.tsx` to wrap '
    'the app with `BrowserRouter` and `AuthProvider`.\n\nLet me first read the current '
    '`src/main.tsx` file.\n</antThinking>\n\n'
)
OPENING = "\n\nI'll start by reading the codebase rules and checking the existing structure.\n"


def _tickets(n):
    return {
        f'T-{i}': {'id': f'T-{i}', 'agent': '', 'type': 'feature', 'raw_markdown': 'x'}
        for i in range(1, n + 1)
    }


class OneTicketAtATimeOnYourOwnServer(unittest.TestCase):
    def _peak(self, harness, env=None):
        live, peak, lock = [0], [0], threading.Lock()

        def chain(c, batch, shared):
            with lock:
                live[0] += 1
                peak[0] = max(peak[0], live[0])
            time.sleep(0.05)
            with lock:
                live[0] -= 1

        out = io.StringIO()
        with (
            mock.patch.object(main, '_fetch_tickets', return_value=_tickets(3)),
            mock.patch.object(main, 'run_chain', new=chain),
            mock.patch.dict(os.environ, env or {}),
            contextlib.redirect_stdout(out),
        ):
            main._implement_batch(
                ticket_ids=['T-1', 'T-2', 'T-3'],
                worktree_path='/tmp/varic-worktree-test',
                branch='runner/x',
                run_db=None,
                first_job_id=7,
                base_url='http://control-plane.invalid',
                token='t',
                headers={},
                model_config=main._harness_to_config(harness),
                job_ids=[7],
            )
        return peak[0], out.getvalue()

    def test_a_harness_on_your_own_server_runs_its_tickets_one_at_a_time_and_says_so(self):
        peak, log = self._peak({'worker_model': OWN, 'review_model': OWN})
        self.assertEqual(peak, 1)
        self.assertIn('Running one at a time on your own server', log)

    def test_one_role_on_your_own_server_is_enough(self):
        harness = {
            'worker_model': 'claude-sonnet-5',
            'review_model': 'claude-sonnet-5',
            'agent_models': {'sherlock': OWN},
        }
        self.assertEqual(self._peak(harness)[0], 1)

    def test_a_hosted_vendor_keeps_its_parallelism(self):
        peak, log = self._peak({'worker_model': 'gpt-6.2-sol', 'review_model': 'gpt-6.2-sol'})
        self.assertEqual(peak, 3)
        self.assertNotIn('your own server', log)

    def test_the_env_raises_the_cap_for_a_server_that_serves_in_parallel(self):
        env = {'VARIC_OWN_SERVER_CONCURRENCY': '2'}
        peak, log = self._peak({'worker_model': OWN, 'review_model': OWN}, env)
        self.assertEqual(peak, 2)
        self.assertIn('Running 2 at a time on your own server', log)


class AReviewRunsAsLongAsItIsWorking(unittest.TestCase):
    """Review and fix have no total limit on any model: only the no-progress watchdog."""

    def _calls(self, model):
        calls = []

        def run_model(**kw):
            calls.append(kw)
            return mock.Mock(text='<<<ISSUES>>>\nNONE\n<<<END>>>', lines=[])

        with tempfile.TemporaryDirectory() as repo:
            git = ['git', '-C', repo, '-c', 'user.email=t@t', '-c', 'user.name=t']
            subprocess.run(['git', 'init', '-q', repo], check=True)
            subprocess.run([*git, 'commit', '-q', '--allow-empty', '-m', 'base'], check=True)
            with open(os.path.join(repo, 'a.txt'), 'w') as f:
                f.write('x\n')
            subprocess.run([*git, 'add', '.'], check=True)
            subprocess.run([*git, 'commit', '-q', '-m', 'change'], check=True)
            with mock.patch.object(main, 'run_model', run_model):
                for review in (main._bughunter_review, main._architect_review):
                    # The stub reply is not in every CLI's event shape; only the call matters.
                    with contextlib.suppress(main._seam_module('review_gate').ReviewUnavailable):
                        review({'id': 'T-1'}, repo, 'HEAD~1', model, 'http://x', 't')
                main._fix_attempt({'id': 'T-1'}, ['bug'], repo, 'http://x', 't', model)
        return calls

    def test_no_stage_passes_a_total_limit(self):
        for model in (OWN, 'claude-sonnet-5', 'gemini-3.1-pro'):
            with self.subTest(model=model):
                calls = self._calls(model)
                self.assertEqual(len(calls), 3)
                self.assertEqual([c.get('timeout') for c in calls], [None] * 3)


def _deltas(text, size=4):
    """`text` as pi streams it: a message_start, then one message_update per few chars."""
    yield json.dumps(
        {'type': 'message_start', 'message': {'role': 'assistant'}}, separators=(',', ':')
    )
    for i in range(0, len(text), size):
        event = {'type': 'text_delta', 'contentIndex': 1, 'delta': text[i : i + size]}
        yield json.dumps(
            {'type': 'message_update', 'assistantMessageEvent': event}, separators=(',', ':')
        )


def _watch(text):
    """Feed `text` as pi deltas; return (verdict, characters it took)."""
    watch = degenerate.Watch(pi._delta)
    fed = 0
    for line in _deltas(text):
        watch.feed(line + '\n', 0.0)
        fed += len(json.loads(line).get('assistantMessageEvent', {}).get('delta', ''))
        if watch.verdict(0.0):
            return watch.verdict(0.0), fed
    return None, fed


def _lockfile(n=400):
    packages = {
        f'node_modules/pkg-{i}': {
            'version': f'1.{i % 7}.{i}',
            'resolved': f'https://registry.npmjs.org/pkg-{i}/-/pkg-{i}-1.{i % 7}.{i}.tgz',
            'integrity': f'sha512-{(str(i) * 40)[:64]}',
            'license': 'MIT',
            'dependencies': {'tslib': '^2.6.2'},
        }
        for i in range(n)
    }
    return json.dumps({'name': 'todo', 'lockfileVersion': 3, 'packages': packages}, indent=2)


class AStuckModelIsStoppedInSeconds(unittest.TestCase):
    """The three loops are the real run's, at the lengths the server streamed them for."""

    def test_control_tokens_stop_the_run_within_a_screen_of_them(self):
        said, fed = _watch(OPENING + MASK * 1600)
        self.assertIn('raw control tokens', said)
        self.assertIn('<|mask_start|>', said)
        self.assertLess(fed, 1000)

    def test_a_punctuation_loop_stops_within_a_thousand_and_some_characters(self):
        said, fed = _watch('\n\n' + '.\n\n' * 8000)
        self.assertIn('stuck repeating itself', said)
        self.assertLess(fed, 1500)

    def test_a_repeated_paragraph_stops_within_a_dozen_repeats(self):
        said, fed = _watch(PARAGRAPH * 240)
        self.assertIn('stuck repeating itself', said)
        self.assertLess(fed, len(PARAGRAPH) * 16)

    def test_a_long_lockfile_diff_is_not_a_loop(self):
        self.assertEqual(_watch(_lockfile()), (None, len(_lockfile())))

    def test_long_json_arrays_and_a_zeros_buffer_are_not_a_loop(self):
        rows = json.dumps([{'id': i, 'done': i % 2 == 0, 'title': f'todo {i}'} for i in range(800)])
        zeros = 'const buf = [' + ', '.join(['0'] * 1500) + '];\n'
        rule = '// ' + '-' * 76 + '\n'
        for text in (rows, zeros, rule * 3 + 'x = 1\n' + rule):
            self.assertEqual(_watch(text)[0], None, text[:60])

    def test_a_real_pi_child_in_a_loop_is_killed_and_the_ticket_says_why(self):
        script = (
            'import json, sys, time\n'
            f'for line in {list(_deltas(OPENING + MASK * 100000))[:3000]!r}:\n'
            '    print(line, flush=True)\n'
            '    time.sleep(0.001)\n'
            'time.sleep(60)\n'
        )
        path = os.path.join(self.enterContext(tempfile.TemporaryDirectory()), 'pi.py')
        with open(path, 'w') as f:  # Linux caps one argv string at 128 KiB
            f.write(script)
        started = time.monotonic()
        with self.assertRaises(supervise.RunInterrupted) as ended:
            supervise.stream(
                [sys.executable, path],
                keep=pi._keep,
                watch=degenerate.Watch(pi._delta),
                start_new_session=True,
            )
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(ended.exception.kind, supervise.PROVIDER)
        self.assertIn('Your model got stuck', ended.exception.message)


class ThePlaceholderIsNotAnAnswer(unittest.TestCase):
    def test_a_bare_placeholder_answer_is_a_classified_failure(self):
        said = degenerate.answer_failure('<reason>')
        self.assertIn('placeholder “<reason>”', said)

    def test_the_fast_path_blocks_on_it_with_that_reason(self):
        res = mock.Mock(lines=[])
        with (
            mock.patch.object(main, 'run_model', return_value=res),
            mock.patch.object(main, 'assistant_text_for', return_value='<reason>'),
            mock.patch.object(main, '_metrics_for', return_value={}),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            got = main._run_fast_path({'id': 'T-1', 'raw_markdown': 'x'}, '/tmp', [], OWN)
        self.assertEqual(got.status, 'BLOCKED')
        self.assertEqual(got.error_kind, 'infra')
        self.assertIn('placeholder “<reason>”', got.notes)

    def test_the_prompt_echoed_back_in_the_stream_is_not_the_workers_result(self):
        """pi restates the user message, prompt and its BLOCKED template included, in its
        own events. The real run's block note was that template's `<reason>`."""
        prompt = main._worker_prompt({'id': 'T-1', 'raw_markdown': 'x'}, '', '')
        echo = json.dumps({'type': 'message_end', 'message': {'role': 'user', 'content': prompt}})
        self.assertIsNone(main._extract_marker_json([echo + '\n']))

    def test_a_worker_that_parrots_the_template_is_a_classified_failure(self):
        said = '<<<RESULT>>>\n{"status":"BLOCKED","files":[],"notes":"<reason>"}\n<<<END>>>'
        end = {
            'type': 'message_end',
            'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': said}]},
        }
        kind, why = main._classify_stream_failure([json.dumps(end) + '\n'], OWN)
        self.assertEqual(kind, 'infra')
        self.assertIn('placeholder “<reason>”', why)


def _repo(files):
    d = tempfile.mkdtemp()
    for path in files:
        os.makedirs(os.path.join(d, os.path.dirname(path)), exist_ok=True)
        open(os.path.join(d, path), 'w').close()
    subprocess.run(['git', 'init', '-q', d], check=True)
    subprocess.run(['git', '-C', d, 'add', '-A'], check=True)
    return d


class ATicketThatCreatesAFile(unittest.TestCase):
    LOGIN = (
        '## What to do\nCreate `src/pages/Login.tsx`. Build a form with email and password '
        'inputs.\n\n## Acceptance criteria\n- [ ] File `src/pages/Login.tsx` exists.\n'
    )

    def test_is_told_to_create_it_not_that_it_does_not_exist(self):
        note, unresolved = main._resolve_ticket_paths(
            {'raw_markdown': self.LOGIN}, _repo(['src/main.tsx'])
        )
        self.assertNotIn('does NOT exist', note)
        self.assertIn('`src/pages/Login.tsx` does not exist yet — the ticket asks you to', note)
        self.assertEqual(unresolved, [])

    def test_under_a_files_to_create_heading(self):
        raw = '## Files to create\n- `src/context/AuthContext.tsx`\n'
        note, _ = main._resolve_ticket_paths({'raw_markdown': raw}, _repo(['src/main.tsx']))
        self.assertIn('create it', note)
        self.assertNotIn('does NOT exist', note)

    def test_a_wrong_path_to_edit_is_still_corrected(self):
        raw = 'Fix the button in `src/pages/Home/Home.tsx`.\n'
        note, _ = main._resolve_ticket_paths({'raw_markdown': raw}, _repo(['src/pages/Home.tsx']))
        self.assertIn('does NOT exist — the real file is `src/pages/Home.tsx`', note)

    def test_a_missing_path_to_edit_is_still_flagged(self):
        raw = 'Fix the button in `src/pages/Gone.tsx`.\n'
        note, unresolved = main._resolve_ticket_paths({'raw_markdown': raw}, _repo(['a/b.tsx']))
        self.assertIn('does NOT exist and no file of that name was found', note)
        self.assertEqual(unresolved, ['src/pages/Gone.tsx'])


if __name__ == '__main__':
    unittest.main()
