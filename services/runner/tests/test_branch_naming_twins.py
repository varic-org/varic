"""R228 "all three copies agree": the rules that name every branch varic mints.

Three modules carry the same two rules — `naming_type` (does this title read like a bug
ticket?) and `branch_slug` (a title → a kebab-case fragment that is safe inside a git ref):

    services/backend/devtools/branch_naming.py   AUTHORITATIVE — the five cloud mint sites
    services/runner/pr_naming.py                 the ORIGINALS, and a live third consumer:
                                                 `_job_branch` and `_pr_naming` still name
                                                 per-job branches and PR titles from them.

The copies are hand-kept because they CANNOT be shared. `services/backend/Dockerfile` copies
`backend` plus five `*_core` libraries onto the API host and `config/settings.py`'s path
whitelist is five names long, so the backend cannot import anything under `services/runner`;
the orchestrator ships in the desktop bundle and cannot import the backend. This is the same
posture `services/orchestrator/streams_policy.py` already takes for the VALIDATING half of
branch naming ("the backend is authoritative; when the two disagree, the backend wins"), and
nothing but a test like this one keeps such a pair honest.

What drift costs: the same stream minted `runner/fix/checkout-s7` in cloud and
`runner/feat/checkout-s7` on desktop is two branches for one piece of work, and the runner's
PR title would then disagree with the branch it is opened from.

`mint_branch` lives only in the two new copies — the runner never mints a session branch, it
READS the one the control plane stored (Phase 1) — so it is asserted as a pair.

Run:
    PYTHONPATH=services python -m unittest runner.tests.test_branch_naming_twins -v
"""

import inspect
import re
import sys
import unittest
from pathlib import Path

# services/ — tests run with PYTHONPATH=services, which reaches orchestrator.* and runner.*
# but not devtools.*. Both non-orchestrator copies are leaf modules importing only `re`, so
# they load without Django and without the runner's deps.
SERVICES = Path(__file__).resolve().parents[2]
if str(SERVICES / 'backend') not in sys.path:
    sys.path.append(str(SERVICES / 'backend'))

from devtools import branch_naming as backend  # noqa: E402
from runner import pr_naming  # noqa: E402

# (title, naming_type, branch_slug) — asserted against all three copies.
#
# The empty-slug rows are the load-bearing ones: an empty slug is what makes every mint site
# fall back to its legacy `runner/stream-<id>` / `runner/run-<id>` / `codeagent/<ticket>`
# name, so an untitled session keeps exactly the name it has today.
TITLES = (
    ('Checkout redesign', 'feat', 'checkout-redesign'),
    ('Add a dark mode toggle', 'feat', 'add-a-dark-mode-toggle'),
    ('Fix login timeout', 'fix', 'fix-login-timeout'),
    ('Login 500 on submit', 'fix', 'login-500-on-submit'),
    # `\b500\b` does not fire on '500s' — a word char follows. Pinned so nobody 'fixes'
    # the runner's regex on one plane and silently retypes half the branches.
    ('Login 500s on submit', 'feat', 'login-500s-on-submit'),
    ('Cart crashes when empty', 'fix', 'cart-crashes-when-empty'),
    ('Prefix regression sweep', 'fix', 'prefix-regression-sweep'),
    ('  Padded  title  ', 'feat', 'padded-title'),
    ('Slashes/and:colons', 'feat', 'slashes-and-colons'),
    ('---', 'feat', ''),
    ('', 'feat', ''),
    ('   ', 'feat', ''),
    ('🎉🎉🎉', 'feat', ''),
    ('日本語のタイトル', 'feat', ''),
    # Truncation at 40 must not leave a trailing '-' (git tolerates it; humans do not, and
    # a name ending in '-' reads as a broken render).
    (
        'The quick brown fox jumps over the lazy dog again',
        'feat',
        'the-quick-brown-fox-jumps-over-the-lazy',
    ),
)

# (title, id_token, fallback, rendered) — asserted against the two minting copies.
MINTS = (
    ('Checkout redesign', 's58', 'runner/stream-58', 'runner/feat/checkout-redesign-s58'),
    ('Login timeout', 'r412', 'runner/run-412', 'runner/feat/login-timeout-r412'),
    # The type word stays in the slug when the user typed it — the slug is the TITLE, not a
    # cleaned-up version of it, and stripping it would need a second rule on three copies.
    ('Fix login timeout', 'r412', 'runner/run-412', 'runner/fix/fix-login-timeout-r412'),
    (
        'Login timeout regression',
        'r412',
        'runner/run-412',
        'runner/fix/login-timeout-regression-r412',
    ),
    (
        'Add a dark mode toggle',
        'wf31-1',
        'codeagent/wf-31-1',
        'runner/feat/add-a-dark-mode-toggle-wf31-1',
    ),
    # A multi-line objective (workflow launch_run appends "Notes:") names itself off its
    # FIRST non-empty line, exactly as api._ticket_title does for a ticket's what_to_do.
    (
        'Add a dark mode toggle\n\nNotes:\nuse the token, not a hex',
        'wf31-1',
        'codeagent/wf-31-1',
        'runner/feat/add-a-dark-mode-toggle-wf31-1',
    ),
    # Unsluggable ⇒ TODAY'S EXACT NAME, byte for byte. An untitled session is a zero diff.
    ('', 's58', 'runner/stream-58', 'runner/stream-58'),
    ('🎉', 's58', 'runner/stream-58', 'runner/stream-58'),
    ('', 'r412', 'runner/run-412', 'runner/run-412'),
    ('', 'wf31-1', 'codeagent/wf-31-1', 'codeagent/wf-31-1'),
)

# EVERY keyword in the shared `naming_type` alternation, one title each, plus the negative
# controls that pin the word boundaries.
#
# Why one row per keyword and not a representative sample: the alternation is fifteen words
# long and lives in three hand-kept copies. A sample of four (which is what this file pinned
# until 2026-09-01) leaves eleven free to be added, dropped or retyped in one copy only. The
# cost is not cosmetic — `naming_type` picks the branch's `feat`/`fix` segment AND the PR
# title's prefix, so a keyword that fires in cloud and not on desktop is the same session
# minted as two different branches with two disagreeing PR titles.
#
# The rows are (title, want) and every title contains EXACTLY ONE keyword as a whole word, so
# a row that goes red names the keyword that drifted instead of just "something in this title".
NAMING_TYPE_KEYWORDS = (
    ('Fix the login timeout', 'fix'),
    ('This fixes the login timeout', 'fix'),
    ('Login timeout fixed', 'fix'),
    ('Login bug on submit', 'fix'),
    ('Login broken on submit', 'fix'),
    ('Login crash on submit', 'fix'),
    ('Login crashes on submit', 'fix'),
    ('Login crashed on submit', 'fix'),
    ('Login error on submit', 'fix'),
    ('Login regression on submit', 'fix'),
    ('Login 500 on submit', 'fix'),
    ('Login fails on submit', 'fix'),
    ('Login failing on submit', 'fix'),
    ('Login failed on submit', 'fix'),
    ('Login failure on submit', 'fix'),
    # Case-insensitive, in all three copies or the same title types differently per plane.
    ('FIX THE LOGIN TIMEOUT', 'fix'),
    ('BROKEN checkout', 'fix'),
    # NEGATIVE CONTROLS — `\b` on both ends. Each of these reads bug-ish to a human and is
    # deliberately NOT typed `fix`; they are pinned because the tempting "improvement" to any
    # one copy is to loosen a boundary or add a plural, which silently retypes branches on
    # that plane only.
    ('Login 500s on submit', 'feat'),
    ('Prefix the tooltip copy', 'feat'),
    ('Debugging the tooltip copy', 'feat'),
    ('Crashing the launch party page', 'feat'),
    ('Errors list in the console pane', 'feat'),
    ('Bugs bunny landing page', 'feat'),
    ('Unbroken streak counter', 'feat'),
    ('Failures dashboard', 'feat'),
)

# The alternation, read back OUT of each copy's source. This is what makes the table above
# self-maintaining: adding a sixteenth keyword to the regex without adding a row here goes
# red, which is the drift a fixed list of titles cannot see.
_ALTERNATION = re.compile(r'\\b\(([^)]+)\)\\b')


def _keywords_in(mod) -> set:
    fn = getattr(mod, 'naming_type', None) or mod._naming_type
    m = _ALTERNATION.search(inspect.getsource(fn))
    assert m, f'no `\\b(a|b|c)\\b` alternation found in {fn.__module__}.{fn.__name__}'
    return set(m.group(1).split('|'))


COPIES = (('services/backend/devtools/branch_naming.py', backend),)

# All THREE copies, for the rules the runner also carries.
ALL_THREE = COPIES + (('services/runner/pr_naming.py', pr_naming),)


class BranchNamingTwinsTestCase(unittest.TestCase):
    def test_naming_type_agrees_in_all_three_copies(self):
        for title, want, _ in TITLES:
            with self.subTest(title=title):
                self.assertEqual(backend.naming_type(title), want)
                self.assertEqual(pr_naming._naming_type(title), want)

    def test_every_naming_keyword_agrees_in_all_three_copies(self):
        """One title per keyword in the shared alternation, plus the boundary negatives.

        `naming_type` decides the branch's `feat`/`fix` segment AND the PR title's prefix, so
        a keyword that fires on one plane and not another mints the same session as two
        branches carrying two disagreeing PR titles."""
        for title, want in NAMING_TYPE_KEYWORDS:
            with self.subTest(title=title):
                for label, mod in ALL_THREE:
                    fn = getattr(mod, 'naming_type', None) or mod._naming_type
                    self.assertEqual(fn(title), want, f'{label}: {title!r}')

    def test_the_keyword_table_covers_every_keyword_in_every_copy(self):
        """The table above is a fixed list of titles; the regex is not. Without this, a
        sixteenth keyword (or a dropped one, or a plural retyped in one copy) is invisible —
        which is exactly how three hand-kept copies drift."""
        pinned = {t.lower() for t, want in NAMING_TYPE_KEYWORDS if want == 'fix'}
        first = None
        for label, mod in ALL_THREE:
            kws = _keywords_in(mod)
            if first is None:
                first = kws
            self.assertEqual(kws, first, f'{label} carries a different keyword set')
            missing = {k for k in kws if not any(f' {k} ' in f' {p} ' for p in pinned)}
            self.assertEqual(
                missing,
                set(),
                f'{label}: keyword(s) {sorted(missing)} are in the regex but no row in '
                f'NAMING_TYPE_KEYWORDS exercises them — add one title per keyword',
            )

    def test_branch_slug_agrees_in_all_three_copies(self):
        for title, _, want in TITLES:
            with self.subTest(title=title):
                self.assertEqual(backend.branch_slug(title), want)
                self.assertEqual(pr_naming._branch_slug(title), want)

    def test_slug_max_len_agrees_in_all_three_copies(self):
        long = 'x' * 500
        self.assertEqual(len(backend.branch_slug(long)), backend.SLUG_MAX_LEN)
        self.assertEqual(backend.branch_slug(long), pr_naming._branch_slug(long))

    def test_mint_branch_agrees_between_the_two_minting_copies(self):
        for title, token, fallback, want in MINTS:
            with self.subTest(title=title, token=token):
                for label, mod in COPIES:
                    self.assertEqual(mod.mint_branch(title, token, fallback), want, label)

    def test_the_id_token_is_never_droppable(self):
        """Nothing enforces branch uniqueness — no unique constraint on `base_branch` in
        Postgres or SQLite, `runner/attach.py` force-moves refs with `worktree add -B`, and
        `delivery.py`/`mergecell.py` dedupe PRs by BARE branch name. Two sessions on one name
        is silent commit loss plus two sessions adopting each other's PR."""
        for label, mod in COPIES:
            for title, token, fallback, _ in MINTS:
                with self.subTest(copy=label, title=title):
                    name = mod.mint_branch(title, token, fallback)
                    self.assertTrue(
                        name.endswith(token) or name == fallback,
                        f'{label} dropped the id token from {name!r}',
                    )

    def test_two_sessions_with_the_same_title_get_different_branches(self):
        for label, mod in COPIES:
            with self.subTest(copy=label):
                self.assertNotEqual(
                    mod.mint_branch('Checkout redesign', 's1', 'runner/stream-1'),
                    mod.mint_branch('Checkout redesign', 's2', 'runner/stream-2'),
                )

    def test_a_rendered_name_fits_the_narrower_of_the_two_planes(self):
        """`RunSession.base_branch` is max_length=200 in Postgres; the orchestrator's SQLite
        column is unbounded TEXT. A name that only overflows in cloud is a desktop-green,
        cloud-500 divergence, so the cap is enforced where the name is MADE."""
        for label, mod in COPIES:
            for title in ('x' * 4000, 'the ' * 900, 'Fix ' + 'y' * 4000):
                with self.subTest(copy=label, title=title[:12]):
                    name = mod.mint_branch(title, 'wf999999-999999', 'runner/stream-1')
                    self.assertLessEqual(len(name), mod.BRANCH_MAX_LEN, label)
                    self.assertLessEqual(mod.BRANCH_MAX_LEN, 200, label)

    def test_a_rendered_name_is_a_legal_git_ref_fragment(self):
        for label, mod in COPIES:
            for title, token, fallback, _ in MINTS:
                with self.subTest(copy=label, title=title):
                    name = mod.mint_branch(title, token, fallback)
                    self.assertNotIn('..', name)
                    self.assertFalse(name.endswith(('.', '/', '-', '.lock')), name)
                    self.assertFalse(name.startswith(('-', '/')), name)
                    self.assertFalse(any(c in name for c in ' \t~^:?*[\\'), name)

    def test_the_default_template_still_mints_under_the_runner_namespace(self):
        """The DEFAULT template puts every name it mints under `runner/`, in both copies.

        This no longer protects anything on its own: `_normalize_work_branch` used to refuse a
        USER-picked branch by the `runner/` prefix, and Phase 3 (D4) replaced that prefix test
        with a lookup of what varic actually minted for the project — a prefix cannot answer
        the question once a `branch_template` may mint outside `runner/`. What is pinned here
        is narrower and still worth pinning: the built-in default, which is what every project
        gets until it sets a template, keeps varic's own work in one recognisable namespace."""
        for label, mod in COPIES:
            with self.subTest(copy=label):
                self.assertTrue(mod.DEFAULT_TEMPLATE.startswith('runner/'), label)
                self.assertEqual(
                    mod.mint_branch('Checkout redesign', 's1', 'runner/stream-1').split('/')[0],
                    'runner',
                )


# (template, title, issue, rendered) — the `{ticket}` rule. A key REPLACES the id token when the
# template places `{ticket}` (the key is unique already); no key collapses `{ticket}` and the id
# comes back; a template without `{ticket}` never sees the key.
ISSUE_MINTS = (
    ('{type}/{ticket}-{slug}', 'Login feature', 'UF-1394', 'feat/UF-1394-login-feature'),
    ('{type}/{ticket}', 'Login feature', 'UF-1394', 'feat/UF-1394'),
    ('{type}/{ticket}-{slug}-{id}', 'Login fix', 'UF-1394', 'fix/UF-1394-login-fix'),
    ('{type}/{ticket}-{slug}', 'Login feature', '', 'feat/login-feature-s5'),
    # Nothing but the type left: the template said nothing without a key, so the default.
    ('{type}/{ticket}', 'Login feature', '', 'runner/feat/login-feature-s5'),
    ('{ticket}', 'Login feature', '', 'runner/feat/login-feature-s5'),
    ('{type}/{slug}', 'Login feature', 'UF-1394', 'feat/login-feature-s5'),
    # Verbatim case: trackers match keys case-sensitively.
    ('{ticket}/{slug}', 'Login feature', 'abc_2-7', 'abc_2-7/login-feature'),
)


class IssueVariableTestCase(unittest.TestCase):
    def test_issue_renders_replaces_the_id_or_collapses(self):
        for tpl, title, issue, want in ISSUE_MINTS:
            with self.subTest(template=tpl, issue=issue):
                got = backend.mint_branch(title, 's5', 'runner/stream-5', tpl, issue=issue)
                self.assertEqual(got, want)

    def test_a_taken_keyed_name_gets_the_collision_suffix(self):
        taken = {'feat/UF-1394'}
        got = backend.mint_branch(
            'Login', 's5', 'runner/stream-5', '{type}/{ticket}', issue='UF-1394',
            taken=taken.__contains__,
        )  # fmt: skip
        self.assertEqual(got, 'feat/UF-1394-2')

    def test_every_keyed_name_is_one_varic_could_mint(self):
        """The forward collision guard must see keyed names, or a user could nominate
        `feat/UF-1394` a moment before varic mints it."""
        for tpl, title, issue, want in ISSUE_MINTS:
            if want.startswith('runner/stream-'):
                continue  # the site's fallback, guarded at the mint
            with self.subTest(template=tpl, issue=issue):
                self.assertTrue(backend.is_mintable_name(want, tpl), want)
        self.assertTrue(backend.is_mintable_name('feat/UF-1394-2', '{type}/{ticket}'))

    def test_the_pr_title_drops_what_an_empty_issue_leaves_behind(self):
        for tpl, issue, want in (
            ('{type}: {title} ({ticket})', 'UF-1', 'feat: Login (UF-1)'),
            ('{type}: {title} ({ticket})', '', 'feat: Login'),
            ('{ticket}: {title}', '', 'Login'),
            ('[{ticket}] {title}', '', 'Login'),
        ):
            with self.subTest(template=tpl, issue=issue):
                self.assertEqual(backend.render_pr_title('Login', 'j1', tpl, issue=issue), want)

    def test_a_typed_name_with_the_key_derives_the_issue_variable(self):
        values = backend.session_values('Login', 's5', issue='UF-1394')
        self.assertEqual(
            backend.derive_template('feat/UF-1394-login', values), '{type}/{ticket}-{slug}'
        )

    def test_the_shape_layer_knows_issue_can_be_empty(self):
        from devtools import branch_naming_shape as shape

        self.assertEqual(set(shape._EMPTIABLE), set(backend.BRANCH_CONTENT_VARS))


if __name__ == '__main__':
    unittest.main()
