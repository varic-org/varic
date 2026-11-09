"""Runner-side hard idiom-conformance gate: the _idiom_conformance_fails integration (real git
diff + ticket text + self-gating). The pure check is exhaustively covered in the backend
test_responsive_profile_gate.py; this guards the runner wiring (diff extraction, added-only,
gating)."""

import os
import subprocess
import tempfile
import unittest

from runner.main import _idiom_conformance_fails


def _git(cwd, *args):
    subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True, check=False)


class IdiomGateIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp()
        _git(self.repo, 'init', '-q')
        _git(self.repo, 'config', 'user.email', 't@t.com')
        _git(self.repo, 'config', 'user.name', 't')
        open(os.path.join(self.repo, 'a.css'), 'w').write('.x { color: red; }\n')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-qm', 'base')
        self.base = subprocess.run(
            ['git', '-C', self.repo, 'rev-parse', 'HEAD'], capture_output=True, text=True
        ).stdout.strip()

    def _commit(self, fname, content):
        open(os.path.join(self.repo, fname), 'w').write(content)
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-qm', 'change')

    _TW = dict(
        styling_stack='tailwind',
        responsive_mechanism='css-toggle',
        responsive_method='tailwind-breakpoint-classes',
        breakpoints='md=768px',
        confidence='HIGH',
        evidence='x',
        in_scope=True,
    )

    def test_wrong_idiom_diff_produces_blocking_fail(self):
        self._commit('b.css', '.card {}\n@media (min-width: 768px) { .card { display: flex; } }\n')
        fails = _idiom_conformance_fails(
            self.repo, self.base, dict(self._TW), {'title': 'add card'}
        )
        self.assertEqual(len(fails), 1)
        self.assertIn('Wrong responsive idiom', fails[0])

    def test_correct_idiom_no_fail(self):
        self._commit('Card.tsx', 'export const C = () => <div className="md:flex" />\n')
        self.assertEqual(
            _idiom_conformance_fails(self.repo, self.base, dict(self._TW), {'title': 'x'}), []
        )

    def test_no_profile_no_op(self):
        self._commit('b.css', '@media (min-width: 768px) {}\n')
        self.assertEqual(_idiom_conformance_fails(self.repo, self.base, None, {'title': 'x'}), [])

    def test_explicit_ticket_method_no_op(self):
        self._commit('b.css', '@media (min-width: 768px) {}\n')
        t = {'title': 'add card', 'what_to_do': 'use raw @media queries here'}
        self.assertEqual(_idiom_conformance_fails(self.repo, self.base, dict(self._TW), t), [])

    def test_low_confidence_no_op(self):
        self._commit('b.css', '@media (min-width: 768px) {}\n')
        prof = dict(self._TW, confidence='MEDIUM')
        self.assertEqual(_idiom_conformance_fails(self.repo, self.base, prof, {'title': 'x'}), [])

    def test_md_anchor_comment_does_not_false_block(self):
        # bughunter F1: a routine PR adding a comment referencing a `.md` file must NOT block, even
        # in a css-modules HIGH repo (where a real Tailwind class WOULD be the wrong idiom).
        css_mod = dict(
            styling_stack='css-modules',
            responsive_mechanism='css-toggle',
            responsive_method='css-media-queries',
            breakpoints='md=768px',
            confidence='HIGH',
            evidence='x',
            in_scope=True,
        )
        self._commit('util.js', '// see docs/architecture.md:overview\nexport const x = 1\n')
        self.assertEqual(
            _idiom_conformance_fails(self.repo, self.base, css_mod, {'title': 'x'}), []
        )


if __name__ == '__main__':
    unittest.main()
