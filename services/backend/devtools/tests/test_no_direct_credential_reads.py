"""Step 4's exit gate: nothing outside the resolver reads a credential off a model.

The first survey of the consolidation listed six readers of `ProjectCredential`. The second
found ELEVEN more, including `devtools/api/__init__.py`'s `_resolve_anthropic_key`, which fans
out to chat, chat-stream, preview, preview-twin, extract, streams and consul. A missed reader
is not a cosmetic miss: it is a live code path resolving a credential by a rule nobody else
uses, which is the entire defect this phase deletes. Two careful surveys disagreed by eleven,
so a third would not have settled it either — this test is what makes the count checkable
instead of surveyable.

WHY AN ALLOWLIST AND NOT A TYPE CHECK. `data.github_token` on a ninja Schema and
`cred.github_token` on the model are the same AST node; only a type checker could tell them
apart, and this repo has none for Python by deliberate decision (`CODEBASE_RULEBOOK.md`, Open
questions). So the unit is the FILE, and each exempt file would carry its reason below.

THE ALLOWLIST IS A RATCHET: IT MAY ONLY SHRINK, AND IT IS NOW EMPTY. Its four entries were
the model that declared the columns and the two writers that filled them; Step 6b deleted the
columns and repointed both writers at the connection, so none of them names these attributes
any more. Adding an entry means a new reader outside the seam, which is the thing being
prevented — if you need one, the answer is `credresolve`, not a line here. The ratchet test
below rejects an entry that is not needed, so the empty dict cannot quietly grow.

WHAT THE GATE MEANS NOW THAT THE COLUMNS ARE GONE. Two things, and the second is the one that
outlives the migration: no production module may read a credential off a model attribute, AND
these four names may not come back as a `ProjectCredential` property. The two writers still
ACCEPT `github_token` / `anthropic_key` — the request field names are permanent, because
django-ninja drops an unknown field silently — but they read them through
`credresolve.WRITABLE`, a table, which is both the tidier shape and invisible here. That is
not an evasion: an AST cannot tell a Schema field from a column, and exempting the whole file
to permit two Schema reads would have exempted it for a column read too.

HONEST LIMIT, so nobody mistakes this for a proof: it sees ATTRIBUTE access. `getattr(obj,
name)` with a computed name is invisible to it. A reader determined to evade this gate can.
One written the ordinary way cannot, and every one of the seventeen was written the ordinary
way.
"""

import ast
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parent.parent.parent
_CREDENTIAL_ATTRS = {
    'github_token',
    'anthropic_key',
    'github_token_enc',
    'anthropic_key_enc',
}

#: Test FIXTURE modules that are not named `test_*`, so the scan below skips them. AN
#: EXPLICIT SET, NOT A `*_harness.py` GLOB. The glob it replaces also dropped
#: `devtools/api/core_harness.py` — production code, imported by `devtools/api/__init__.py`
#: and sitting on the runner claim-gate path — out of the haystack entirely, without appearing
#: in `_ALLOWED` and therefore without carrying the reason this file promises every exempt
#: module carries. The gate was green for it only by luck of naming: it happens to mention
#: none of the four attributes, so a credential read added there tomorrow would have been
#: invisible. A set cannot silently widen when someone names a new module `*_harness.py`.
_TEST_FIXTURES = {
    'agentbuilder/cloud_degradation_harness.py',
    'agentbuilder/comment_fix_harness.py',
    'devtools/factories.py',
}

#: file -> why it is allowed to touch these names. MAY ONLY SHRINK. Empty since Step 6b, and
#: an empty ratchet is the end state rather than a disabled one: the test below fails on an
#: entry that is not needed, so nothing can be added back except a real, argued exemption.
_ALLOWED: dict[str, str] = {}


def _credential_attribute_sites(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in _CREDENTIAL_ATTRS:
            yield node.lineno, node.attr


def _production_files():
    """Every backend production module. Excludes tests and the named test FIXTURES.

    A fixture module builds data for a suite and is test code that simply does not start with
    `test_` (`agentbuilder/cloud_degradation_harness.py` sets a project up precisely so a test
    can assert what happens without a credential). They are listed by PATH in `_TEST_FIXTURES`
    rather than matched by name — see the note there for the production module a name pattern
    swallowed.
    """
    for path in sorted(_BACKEND.rglob('*.py')):
        rel = path.relative_to(_BACKEND)
        if any(p in ('__pycache__', 'migrations', 'preview_core', 'llm_core') for p in rel.parts):
            continue
        if rel.name.startswith('test_') or rel.name == 'tests.py':
            continue
        if rel.as_posix() in _TEST_FIXTURES:
            continue
        yield rel, path


class NoDirectCredentialReads(unittest.TestCase):
    def test_only_the_seam_names_a_credential_column(self):
        offenders = []
        for rel, path in _production_files():
            if rel.as_posix() in _ALLOWED:
                continue
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for lineno, attr in _credential_attribute_sites(tree):
                offenders.append(f'{rel}:{lineno} reads .{attr} directly')
        self.assertEqual(
            offenders,
            [],
            'a credential must be resolved through devtools.credresolve — one order, one '
            'refusal rule, one place to change it:\n' + '\n'.join(offenders),
        )

    def test_the_scan_actually_reaches_the_tree(self):
        """The haystack must not be empty.

        This repo's most expensive documented failure is a gate that passed because it was
        looking at nothing — five of them were found green-by-omission in one 2026-09-06
        sweep. A rename or a move that makes `_production_files` yield nothing would turn the
        test above into a permanent, silent pass, so assert the shape of the search itself.
        """
        files = list(_production_files())
        self.assertGreater(len(files), 300, 'the production-file walk found almost nothing')
        names = {rel.as_posix() for rel, _ in files}
        self.assertIn('devtools/api/runner_host.py', names)
        self.assertIn('agentbuilder/rb_github.py', names)
        self.assertNotIn('devtools/test_credresolve.py', names)
        # The file a `*_harness.py` pattern used to drop: production, imported by
        # `devtools/api/__init__.py`, on the runner claim-gate path. An exclusion by NAME
        # SHAPE cannot be relied on to select test code, and the exemption it granted here
        # was silent — no `_ALLOWED` entry, so nothing said the file was out of scope.
        self.assertIn('devtools/api/core_harness.py', names)
        for fixture in _TEST_FIXTURES:
            self.assertNotIn(fixture, names, f'{fixture} should be excluded as a fixture')

    def test_every_named_fixture_still_exists(self):
        """An exclusion naming a deleted file is an exclusion nobody will ever re-examine —
        and the next module to take that path name inherits an exemption it never argued
        for."""
        missing = [rel for rel in sorted(_TEST_FIXTURES) if not (_BACKEND / rel).exists()]
        self.assertEqual(missing, [], 'excluded as a test fixture but gone:\n' + '\n'.join(missing))

    def test_every_allowlisted_file_still_exists_and_still_needs_it(self):
        """A ratchet that names a deleted file stops ratcheting.

        An entry whose file is gone is dead weight; an entry whose file no longer touches
        these names is an exemption someone could hide a new reader behind. Both fail here,
        so Step 6's deletions cannot leave the allowlist quietly over-broad.
        """
        stale = []
        for rel, reason in sorted(_ALLOWED.items()):
            path = _BACKEND / rel
            if not path.exists():
                stale.append(f'{rel} is allowlisted ({reason}) but does not exist')
                continue
            tree = ast.parse(path.read_text(encoding='utf-8'))
            if not list(_credential_attribute_sites(tree)):
                stale.append(f'{rel} is allowlisted ({reason}) but no longer needs it')
        self.assertEqual(stale, [], 'the allowlist may only shrink:\n' + '\n'.join(stale))


if __name__ == '__main__':
    unittest.main()
