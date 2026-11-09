"""The screenshot rail (EVIDENCE_THROUGH_PLAN §7, runner half).

Four properties, in the order they protect money and customers:

  1. THE LEAK GUARD — `.varic_record/` is a registered injected pattern, so `git add -A`
     never stages a materialised screenshot and a force-added one is unstaged before
     push (the PR #451 leak class, closed in advance for this rail).
  2. THE GATE — an image-blind harness (a model on the project's own server, `can('images')` false — this
     rail is that flag's first consumer) triggers NO fetch at all: no HTTP, no files.
  3. THE FILES — key→filename mapping by media type, oversize skipped against the
     batch budget with a log line, and the prompt block naming what actually landed.
  4. THE CARRY — a per-ticket sub-worktree receives the parent's marks directory.

Run:
    cd services && python3 -m unittest runner.tests.test_mark_assets
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from runner import main, mark_assets, runtime
from runner.runtime import claude as runtime_claude
from runner.runtime import codex as runtime_codex
from runner.runtime import pi as runtime_pi


def _git(cwd, *args):
    return subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True)


def _fake_runtime(caps):
    rt = mock.Mock()
    rt.profile = runtime.RuntimeProfile(
        id='fake', control_transport='cli-stream-json', capabilities=frozenset(caps)
    )
    return rt


def _response(status=200, content=b'', json_body=None):
    resp = mock.Mock()
    resp.status_code = status
    resp.content = content
    resp.json.return_value = json_body
    return resp


class InjectedPatternTest(unittest.TestCase):
    """Property 1 — the one place this design is allowed to be paranoid."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = os.path.join(self.tmp, 'repo')
        os.makedirs(self.repo)
        _git(self.repo, 'init', '-q')
        _git(self.repo, 'config', 'user.email', 't@t.t')
        _git(self.repo, 'config', 'user.name', 't')
        with open(os.path.join(self.repo, 'README.md'), 'w') as f:
            f.write('x')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'init')
        self.wt = os.path.join(self.tmp, 'wt')
        _git(self.repo, 'worktree', 'add', '-q', self.wt, 'HEAD')

    def _write_mark(self):
        marks = os.path.join(self.wt, '.varic_record', 'marks')
        os.makedirs(marks, exist_ok=True)
        with open(os.path.join(marks, 'e_1.png'), 'wb') as f:
            f.write(b'\x89PNG fake')

    def test_the_patterns_are_registered(self):
        self.assertIn('.varic_record/', main._RUNNER_INJECTED_PATTERNS)
        self.assertIn('.varic_record', main._RUNNER_INJECTED_PATTERNS)

    def test_git_add_all_never_stages_a_mark_screenshot(self):
        main._protect_worktree(self.wt)
        self._write_mark()
        with open(os.path.join(self.wt, 'src.py'), 'w') as f:
            f.write('work')
        _git(self.wt, 'add', '-A')
        staged = _git(self.wt, 'diff', '--cached', '--name-only').stdout
        self.assertNotIn('.varic_record', staged)
        self.assertIn('src.py', staged)  # real work still staged

    def test_a_force_added_mark_screenshot_is_unstaged_before_push(self):
        main._protect_worktree(self.wt)
        self._write_mark()
        _git(self.wt, 'add', '-f', '.varic_record/marks/e_1.png')
        staged = _git(self.wt, 'diff', '--cached', '--name-only').stdout
        self.assertIn('.varic_record/marks/e_1.png', staged)  # the exclude cannot stop -f
        main._unstage_injected_artifacts(self.wt)
        staged = _git(self.wt, 'diff', '--cached', '--name-only').stdout
        self.assertNotIn('.varic_record', staged)


class ImagesGateTest(unittest.TestCase):
    """Property 2 — image-blind means NO transfer, not a failed one."""

    def setUp(self):
        self.wt = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.wt, ignore_errors=True)
        mark_assets._PROMPT_BLOCKS.clear()
        self.addCleanup(mark_assets._PROMPT_BLOCKS.clear)

    def test_the_real_profiles_split_exactly_as_the_plan_says(self):
        # THE first consumer of the 'images' capability, each declaration behind a real
        # run on its own pinned CLI: claude always; codex via C3's `codex exec -i` proof
        # (runtime_codex.PROFILE's comment); pi's hosted dialect via a real Gemini read of a
        # PNG (runtime_pi.HOSTED_PROFILE's comment). A model on the project's own server has
        # no such run, so `endpoint` declares nothing. A dialect that loses the real path
        # must drop the declaration here, not quietly keep it.
        self.assertTrue(runtime_claude.PROFILE.can('images'))
        self.assertTrue(runtime_codex.PROFILE.can('images'))
        self.assertFalse(runtime_pi.PROFILE.can('images'))
        self.assertTrue(runtime_pi.HOSTED_PROFILE.can('images'))

    def test_an_image_blind_harness_fetches_nothing(self):
        with (
            mock.patch.object(main, 'runtime_for', return_value=_fake_runtime(set())),
            mock.patch.object(mark_assets.requests, 'get') as fake_get,
        ):
            mark_assets.prepare(self.wt, ['EXT-bld_1'], 'gpt-x', 'http://cp', {})
        fake_get.assert_not_called()
        self.assertEqual(mark_assets.prompt_block('EXT-bld_1'), '')
        self.assertFalse(os.path.exists(os.path.join(self.wt, '.varic_record')))

    def test_a_non_envelope_batch_fetches_nothing_even_when_images_work(self):
        with (
            mock.patch.object(main, 'runtime_for', return_value=_fake_runtime({'images'})),
            mock.patch.object(mark_assets.requests, 'get') as fake_get,
        ):
            mark_assets.prepare(self.wt, ['S19-001'], 'claude-x', 'http://cp', {})
        fake_get.assert_not_called()

    def test_a_previous_claims_block_is_never_inherited(self):
        mark_assets._PROMPT_BLOCKS['EXT-bld_1'] = 'stale'
        with (
            mock.patch.object(main, 'runtime_for', return_value=_fake_runtime(set())),
            mock.patch.object(mark_assets.requests, 'get'),
        ):
            mark_assets.prepare(self.wt, ['EXT-bld_1'], 'gpt-x', 'http://cp', {})
        self.assertEqual(mark_assets.prompt_block('EXT-bld_1'), '')


class MaterialisationTest(unittest.TestCase):
    """Property 3 — the files, the names, the budget, the prompt block."""

    def setUp(self):
        self.wt = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.wt, ignore_errors=True)
        mark_assets._PROMPT_BLOCKS.clear()
        self.addCleanup(mark_assets._PROMPT_BLOCKS.clear)

    def _prepare(self, assets, byte_responses):
        """Run prepare with a canned list response and per-URL byte responses."""
        responses = [_response(json_body={'assets': assets})] + byte_responses
        with (
            mock.patch.object(main, 'runtime_for', return_value=_fake_runtime({'images'})),
            mock.patch.object(mark_assets.requests, 'get', side_effect=responses) as fake_get,
        ):
            mark_assets.prepare(self.wt, ['EXT-bld_1'], 'claude-x', 'http://cp', {})
        return fake_get

    def test_filenames_map_key_and_media_type(self):
        assets = [
            {
                'key': 'e_1',
                'asset_id': 'a1',
                'media_type': 'image/png',
                'size': 3,
                'url': '/api/devtools/runner/extension-assets/a1/',
            },
            {
                'key': 'e#0',
                'asset_id': 'a2',
                'media_type': 'image/webp',
                'size': 3,
                'url': '/api/devtools/runner/extension-assets/a2/',
            },
        ]
        self._prepare(assets, [_response(content=b'png'), _response(content=b'wbp')])
        marks = os.path.join(self.wt, '.varic_record', 'marks')
        # 'e#0' (a positional ref) sanitises to a filesystem-safe 'e_0'.
        self.assertEqual(sorted(os.listdir(marks)), ['e_0.webp', 'e_1.png'])

    def test_the_prompt_block_names_each_landed_file(self):
        assets = [
            {'key': 'e_1', 'asset_id': 'a1', 'media_type': 'image/png', 'size': 3, 'url': '/x/a1/'},
        ]
        self._prepare(assets, [_response(content=b'png')])
        block = mark_assets.prompt_block('EXT-bld_1')
        self.assertTrue(block.startswith(mark_assets.PROMPT_HEADER))
        self.assertIn('  e_1: .varic_record/marks/e_1.png', block)

    def test_an_oversize_asset_is_skipped_with_a_log_line_and_never_fetched(self):
        big = mark_assets.MAX_TOTAL_BYTES + 1
        assets = [
            {
                'key': 'e_1',
                'asset_id': 'a_big',
                'media_type': 'image/png',
                'size': big,
                'url': '/x/a_big/',
            },
            {'key': 'e_2', 'asset_id': 'a2', 'media_type': 'image/png', 'size': 3, 'url': '/x/a2/'},
        ]
        with mock.patch('builtins.print') as fake_print:
            fake_get = self._prepare(assets, [_response(content=b'png')])
        # One list call + ONE byte call (the small asset); the oversize one never fetched.
        self.assertEqual(fake_get.call_count, 2)
        logged = ' '.join(str(c) for c in fake_print.call_args_list)
        self.assertIn('a_big', logged)
        self.assertIn('e_2: .varic_record/marks/e_2.png', mark_assets.prompt_block('EXT-bld_1'))
        self.assertNotIn('e_1:', mark_assets.prompt_block('EXT-bld_1'))

    def test_a_failed_list_fetch_degrades_to_text_only(self):
        with (
            mock.patch.object(main, 'runtime_for', return_value=_fake_runtime({'images'})),
            mock.patch.object(mark_assets.requests, 'get', return_value=_response(status=503)),
        ):
            mark_assets.prepare(self.wt, ['EXT-bld_1'], 'claude-x', 'http://cp', {})
        self.assertEqual(mark_assets.prompt_block('EXT-bld_1'), '')

    def test_a_rail_crash_is_swallowed(self):
        with (
            mock.patch.object(main, 'runtime_for', return_value=_fake_runtime({'images'})),
            mock.patch.object(mark_assets.requests, 'get', side_effect=RuntimeError('boom')),
        ):
            mark_assets.prepare(self.wt, ['EXT-bld_1'], 'claude-x', 'http://cp', {})
        self.assertEqual(mark_assets.prompt_block('EXT-bld_1'), '')


class CarryTest(unittest.TestCase):
    """Property 4 — the marks survive into a per-ticket sub-worktree."""

    def setUp(self):
        self.parent = tempfile.mkdtemp()
        self.child = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.parent, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.child, ignore_errors=True)

    def test_the_marks_directory_is_carried(self):
        marks = os.path.join(self.parent, '.varic_record', 'marks')
        os.makedirs(marks)
        with open(os.path.join(marks, 'e_1.png'), 'wb') as f:
            f.write(b'x')
        mark_assets.carry_into(self.parent, self.child)
        self.assertTrue(
            os.path.isfile(os.path.join(self.child, '.varic_record', 'marks', 'e_1.png'))
        )

    def test_no_marks_means_no_op(self):
        mark_assets.carry_into(self.parent, self.child)
        self.assertFalse(os.path.exists(os.path.join(self.child, '.varic_record')))


if __name__ == '__main__':
    unittest.main()
