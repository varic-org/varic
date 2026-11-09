"""Per-project stack packs (Enhancement #3) — runner-side tests.

Covers: the loader parses the shipped chakra.md; the detector matches when a fake
worktree has a package.json containing @chakra-ui/react and NOT otherwise; applies_to
scoping; render_packs formatting + empty case; and fail-soft on a missing/garbage pack
dir. Packs are prompt-only and must NEVER raise into the run.
"""

import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from runner import main as rm


def _reset_pack_cache():
    rm._PACKS_CACHE = None


class TestPackLoader(unittest.TestCase):
    def setUp(self):
        _reset_pack_cache()

    def tearDown(self):
        _reset_pack_cache()

    def test_loads_shipped_chakra_pack(self):
        packs = rm._load_packs()
        names = [p['name'] for p in packs]
        self.assertIn('chakra', names)
        chakra = next(p for p in packs if p['name'] == 'chakra')
        self.assertEqual(chakra['detect_glob'], '**/package.json')
        self.assertEqual(chakra['detect_substring'], '@chakra-ui/react')
        self.assertEqual(chakra['applies_to'], '')
        self.assertIn('@varic/ui', chakra['body'])

    def test_load_is_memoized(self):
        first = rm._load_packs()
        self.assertIs(rm._load_packs(), first)

    def test_parse_pack_rejects_missing_name_or_body(self):
        self.assertIsNone(rm._parse_pack('---\ndetect_glob: x\n---\nbody'))  # no name
        self.assertIsNone(rm._parse_pack('---\nname: x\n---\n   '))  # empty body
        self.assertIsNone(rm._parse_pack('no frontmatter at all'))
        self.assertIsNone(rm._parse_pack(''))

    def test_parse_pack_strips_quotes(self):
        p = rm._parse_pack('---\nname: x\ndetect_glob: "**/a.json"\n---\nguidance')
        self.assertEqual(p['detect_glob'], '**/a.json')
        self.assertEqual(p['body'], 'guidance')

    def test_missing_pack_dir_fails_soft(self):
        with mock.patch.object(rm, '_PACKS_DIR', '/nonexistent/dir/packs'):
            _reset_pack_cache()
            self.assertEqual(rm._load_packs(), [])

    def test_garbage_pack_file_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'good.md'), 'w') as f:
                f.write('---\nname: good\ndetect_glob: "**/x"\ndetect_substring: foo\n---\nok')
            with open(os.path.join(d, 'bad.md'), 'w') as f:
                f.write('not a pack — no frontmatter')
            with mock.patch.object(rm, '_PACKS_DIR', d):
                _reset_pack_cache()
                names = [p['name'] for p in rm._load_packs()]
                self.assertEqual(names, ['good'])

    def test_malformed_files_skipped_good_ones_survive(self):
        # A directory of malformed packs alongside one good one: every bad file is dropped,
        # the loader still returns the good pack, and nothing raises.
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, '1-good.md'), 'w') as f:
                f.write('---\nname: good\ndetect_glob: "**/x"\n---\nbody')
            # unterminated frontmatter (no closing ---)
            with open(os.path.join(d, '2-unterminated.md'), 'w') as f:
                f.write('---\nname: broken\ndetect_glob: x\nbody with no end marker')
            # frontmatter present but no name key
            with open(os.path.join(d, '3-noname.md'), 'w') as f:
                f.write('---\ndetect_glob: "**/y"\n---\nbody')
            # frontmatter + name but empty body
            with open(os.path.join(d, '4-nobody.md'), 'w') as f:
                f.write('---\nname: empty\n---\n   \n')
            # completely empty file
            with open(os.path.join(d, '5-empty.md'), 'w') as f:
                f.write('')
            with mock.patch.object(rm, '_PACKS_DIR', d):
                _reset_pack_cache()
                names = [p['name'] for p in rm._load_packs()]
                self.assertEqual(names, ['good'])

    def test_unreadable_pack_file_skipped(self):
        # A pack file whose open() raises (mocked OSError) must be skipped, not crash the
        # loader — the good pack still loads. (Mocking open is more portable than chmod,
        # which root/uid quirks can defeat.)
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, '1-good.md'), 'w') as f:
            f.write('---\nname: good\n---\nbody')
        with open(os.path.join(d, '2-bad.md'), 'w') as f:
            f.write('---\nname: bad\n---\nbody')

        real_open = open

        def flaky_open(path, *a, **k):
            if str(path).endswith('2-bad.md'):
                raise OSError('boom: unreadable')
            return real_open(path, *a, **k)

        with (
            mock.patch.object(rm, '_PACKS_DIR', d),
            mock.patch('builtins.open', side_effect=flaky_open),
        ):
            _reset_pack_cache()
            names = [p['name'] for p in rm._load_packs()]
        self.assertEqual(names, ['good'])


class TestPackDetector(unittest.TestCase):
    def setUp(self):
        _reset_pack_cache()

    def tearDown(self):
        _reset_pack_cache()

    def _worktree(self, pkg_json_contents):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, 'package.json'), 'w') as f:
            f.write(pkg_json_contents)
        return d

    def test_matches_when_substring_present(self):
        wt = self._worktree('{"dependencies": {"@chakra-ui/react": "^3.0.0"}}')
        applied = [p['name'] for p in rm._detect_packs(wt)]
        self.assertIn('chakra', applied)

    def test_no_match_when_substring_absent(self):
        wt = self._worktree('{"dependencies": {"react": "^18"}}')
        applied = [p['name'] for p in rm._detect_packs(wt)]
        self.assertNotIn('chakra', applied)

    def test_no_match_when_no_glob_hit(self):
        d = tempfile.mkdtemp()  # no package.json at all
        self.assertEqual(rm._detect_packs(d), [])

    def test_excludes_node_modules(self):
        d = tempfile.mkdtemp()
        nm = os.path.join(d, 'node_modules', 'pkg')
        os.makedirs(nm)
        # only copy lives under node_modules → must be excluded → no match
        with open(os.path.join(nm, 'package.json'), 'w') as f:
            f.write('{"dependencies": {"@chakra-ui/react": "^3"}}')
        self.assertEqual([p['name'] for p in rm._detect_packs(d)], [])

    def test_substring_only_in_node_modules_is_not_detected(self):
        # A real-repo footgun: the substring lives ONLY inside a nested
        # node_modules/.../package.json. The exclusion must drop it so we don't
        # mis-detect chakra from a transitive dependency's manifest.
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        # root package.json WITHOUT the substring
        with open(os.path.join(d, 'package.json'), 'w') as f:
            f.write('{"dependencies": {"react": "^18"}}')
        nm = os.path.join(d, 'node_modules', 'some-dep')
        os.makedirs(nm)
        with open(os.path.join(nm, 'package.json'), 'w') as f:
            f.write('{"dependencies": {"@chakra-ui/react": "^3"}}')
        self.assertEqual([p['name'] for p in rm._detect_packs(d)], [])

    def test_applies_to_scoping(self):
        with tempfile.TemporaryDirectory() as packdir:
            with open(os.path.join(packdir, 'fe.md'), 'w') as f:
                f.write(
                    '---\nname: fe\ndetect_glob: "**/package.json"\n'
                    'detect_substring: react\napplies_to: frontend\n---\nfe-only guidance'
                )
            with mock.patch.object(rm, '_PACKS_DIR', packdir):
                _reset_pack_cache()
                wt = self._worktree('{"dependencies": {"react": "^18"}}')
                self.assertEqual(
                    [p['name'] for p in rm._detect_packs(wt, agent='frontend')], ['fe']
                )
                self.assertEqual(rm._detect_packs(wt, agent='backend'), [])
                # blank agent = repo-level, bypasses applies_to gate
                self.assertEqual([p['name'] for p in rm._detect_packs(wt, agent='')], ['fe'])

    def test_blank_applies_to_pack_matches_every_agent(self):
        # The shipped chakra pack has applies_to='' → must apply for ANY agent slug.
        wt = self._worktree('{"dependencies": {"@chakra-ui/react": "^3"}}')
        for agent in ('frontend', 'backend', 'infra', ''):
            self.assertIn(
                'chakra',
                [p['name'] for p in rm._detect_packs(wt, agent=agent)],
                f'blank applies_to should match agent={agent!r}',
            )

    def test_nonexistent_worktree_path_returns_empty(self):
        self.assertEqual(rm._detect_packs('/no/such/worktree/path/xyz'), [])

    def test_empty_string_worktree_path_returns_empty(self):
        self.assertEqual(rm._detect_packs(''), [])

    def test_symlink_loop_does_not_hang_and_still_detects(self):
        # A directory symlink loop inside the recursive glob must not wedge the run.
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, 'package.json'), 'w') as f:
            f.write('{"dependencies": {"@chakra-ui/react": "^3"}}')
        sub = os.path.join(d, 'sub')
        os.makedirs(sub)
        try:
            os.symlink(d, os.path.join(sub, 'loop'))
        except (OSError, NotImplementedError):
            self.skipTest('symlinks unsupported on this platform')
        t0 = time.time()
        names = [p['name'] for p in rm._detect_packs(d)]
        self.assertLess(time.time() - t0, 5.0)
        self.assertIn('chakra', names)

    def test_giant_binary_package_json_does_not_crash(self):
        # A 5MB binary blob named package.json: read with errors='ignore', no substring
        # match, no raise. (Guards the f.read() in the substring scan.)
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, 'package.json'), 'wb') as f:
            f.write(b'\x00' * (5 * 1024 * 1024))
        self.assertEqual(rm._detect_packs(d), [])

    def test_many_package_jsons_are_capped(self):
        # Thousands of matches: the [:50] cap bounds the substring scan. None contain the
        # substring → no match, and it returns quickly.
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        for i in range(500):
            sub = os.path.join(d, f'p{i:04d}')
            os.makedirs(sub)
            with open(os.path.join(sub, 'package.json'), 'w') as f:
                f.write('{"name": "x"}')
        t0 = time.time()
        self.assertEqual(rm._detect_packs(d), [])
        self.assertLess(time.time() - t0, 5.0)


class TestRenderPacks(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(rm.render_packs([]), '')

    def test_formatting(self):
        out = rm.render_packs(
            [
                {'name': 'chakra', 'body': 'use @varic/ui'},
                {'name': 'django', 'body': 'snake_case'},
            ]
        )
        self.assertTrue(out.startswith('STACK PACKS (auto-detected for this repo'))
        self.assertIn('## chakra\nuse @varic/ui', out)
        self.assertIn('## django\nsnake_case', out)

    def test_caps_length(self):
        out = rm.render_packs([{'name': 'big', 'body': 'x' * 10000}])
        self.assertLessEqual(len(out), 6000 + 60)
        self.assertIn('truncated', out)

    def test_under_cap_not_truncated(self):
        out = rm.render_packs([{'name': 'small', 'body': 'tiny body'}])
        self.assertNotIn('truncated', out)
        self.assertTrue(out.endswith('tiny body'))

    def test_pack_body_is_inert_text_no_format_injection(self):
        # A pack body containing python-format / template-injection sigils must be carried
        # verbatim — render_packs/_worker_prompt interpolate the VALUE, never its contents.
        evil = '{ticket} %s {0} {{nested}} ${env} <%= rce %>'
        out = rm.render_packs([{'name': 'x', 'body': evil}])
        self.assertIn(evil, out)


class TestWorkerPromptPackInjection(unittest.TestCase):
    """The STACK PACKS block appears in the worker prompt iff packs is non-empty, and the
    pack text is injected verbatim (prompt-only — no eval/exec/templating)."""

    _ticket = {'id': 'T1', 'agent': 'frontend', 'raw_markdown': 'do the thing'}

    def test_packs_block_present_when_packs_nonempty(self):
        packs = rm.render_packs([{'name': 'chakra', 'body': 'use @varic/ui only'}])
        prompt = rm._worker_prompt(self._ticket, 'agent ctx', packs=packs)
        self.assertIn('STACK PACKS', prompt)
        self.assertIn('use @varic/ui only', prompt)
        # placed after YOUR DOMAIN CONTEXT (see _worker_prompt assembly)
        self.assertLess(prompt.index('YOUR DOMAIN CONTEXT'), prompt.index('STACK PACKS'))

    def test_no_packs_block_when_packs_empty(self):
        prompt = rm._worker_prompt(self._ticket, 'agent ctx', packs='')
        self.assertNotIn('STACK PACKS', prompt)

    def test_default_packs_arg_is_empty(self):
        # Callers that don't pass packs must get no block (backwards-compatible default).
        prompt = rm._worker_prompt(self._ticket, 'agent ctx')
        self.assertNotIn('STACK PACKS', prompt)

    def test_injected_pack_text_is_verbatim(self):
        evil = '{ticket} %s {0}'
        packs = rm.render_packs([{'name': 'x', 'body': evil}])
        prompt = rm._worker_prompt(self._ticket, 'agent ctx', packs=packs)
        self.assertIn(evil, prompt)


if __name__ == '__main__':
    unittest.main()
