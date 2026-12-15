"""FB-5 Phase 3: `pr_title_template`, and the settings dry-run that explains both fields.

The third sibling of `test_branch_naming_twins.py` (rules) and
`test_branch_naming_templates.py` (branch templates), split off for the 500-line ceiling
and at a real seam: this file is about the PR TITLE and about what a human is shown while
they type, neither of which touches how a branch is minted.

Two things here are load-bearing beyond "the two planes agree":

  * **The default PR title is EXPRESSIBLE in its own template language.** `_pr_naming`
    composes today's title from the RAW human title truncated at 120 — not the kebab slug —
    so without a `{title}` variable the closest a user could write is
    `feat: checkout-redesign (PROJ-12)` where they have `feat: Checkout redesign (PROJ-12)`
    today. Anyone who touched the field would make their PR list worse, and "an empty
    column changes nothing" would stop being true the moment someone wrote the current
    behaviour down explicitly. `test_the_default_pr_title_template_reproduces_todays_title_
    byte_for_byte` is the proof the variable set is expressive enough.
  * **The preview is SERVER-rendered and twinned.** The pane hardcodes no template, no
    variable list and no default; a preview that disagreed with the mint would be worse
    than none, and a browser-side copy of these rules is the third mirror this repo can
    still avoid for free. Twinned because an endpoint that exists only in cloud leaves the
    desktop pane permanently in "preview unavailable" — a feature that works on one plane.

Run:
    PYTHONPATH=services python -m unittest runner.tests.test_branch_naming_pr_titles -v
"""

import sys
import unittest
from datetime import date
from pathlib import Path

# services/ — the gate discovers with PYTHONPATH=services, which reaches orchestrator.* and
# runner.* but NOT devtools.*. The twins module does the same bootstrap, but a module-level
# `from devtools import …` here runs BEFORE that import can fire, so this file has to do it
# itself — running green under `-m unittest a b c` and failing to LOAD under discovery is
# exactly the kind of difference that only shows up in CI.
SERVICES = Path(__file__).resolve().parents[2]
if str(SERVICES / 'backend') not in sys.path:
    sys.path.append(str(SERVICES / 'backend'))

from devtools import branch_naming_preview as backend_preview  # noqa: E402
from runner import pr_naming  # noqa: E402

from .test_branch_naming_twins import COPIES  # noqa: E402

# The settings-preview siblings of the two minting copies.
PREVIEW_COPIES = (('services/backend/devtools/branch_naming_preview.py', backend_preview),)

# (template, title, ticket key, id_token, rendered PR title)
PR_TITLES = (
    # The built-in shape, written out in the language it is the default for.
    (
        '{type}: {title} ({ticket})',
        'Checkout redesign',
        'PROJ-12',
        'j7',
        'feat: Checkout redesign (PROJ-12)',
    ),
    # No key: the brackets collapse.
    ('{type}: {title} ({ticket})', 'Checkout redesign', '', 'j7', 'feat: Checkout redesign'),
    ('{ticket}: {slug}', 'Checkout redesign', 'ENG-1234', 'j7', 'ENG-1234: checkout-redesign'),
    (
        '{type}: {slug} ({ticket})',
        'Fix login timeout',
        'ENG-1',
        'j7',
        'fix: fix-login-timeout (ENG-1)',
    ),
    ('[{id}] {title}', 'Checkout redesign', '', 'j7', '[j7] Checkout redesign'),
    # No template ⇒ '' ⇒ the runner composes its own title exactly as it does today.
    ('', 'Checkout redesign', 'ENG-1', 'j7', ''),
    # Every content variable empty ⇒ '' ⇒ the runner's own composition, same rule as branches.
    ('{ticket}: {title}', '🎉', '', 'j7', ''),
    # Whitespace an empty variable leaves behind is collapsed, never handed to `gh` as ': x'.
    ('{ticket}  {slug}', 'Checkout redesign', '', 'j7', 'checkout-redesign'),
)

# (title, Varic ticket id) — with no ticket key, each must produce EXACTLY what the runner
# composes, which never shows Varic's own id. The titles
# are pre-normalised because both planes' `_ticket_title` already collapses interior
# whitespace before either naming path sees one (`api_runner_payload.py`, `queue_rows.py`),
# which is what makes the collapse inside `render_pr_title` a no-op on real input and this
# equality total rather than approximate.
DEFAULT_PR_TITLE_CASES = (
    ('Checkout redesign', 'GE-014'),
    ('Fix login timeout', 'ENG-1234'),
    ('Login 500 on submit', 'S12-003'),
    ('Add a dark mode toggle', 'WF-31-1'),
    ('x' * 400, 'GE-001'),  # both truncate the title at 120
    ('🎉', 'GE-003'),  # unsluggable ⇒ '' ⇒ the runner keeps its plain
    ('', 'GE-004'),
)


class PrTitleTemplateTwinsTestCase(unittest.TestCase):
    """D5: the PR title crosses the runner seam as a RENDERED STRING, never as a template —
    the runner must not learn a template language it has no variables for. Both planes
    render it, so a desktop claim and a cloud claim title the same PR identically."""

    def test_pr_titles_render_the_same_on_both_planes(self):
        for template, title, ticket, token, want in PR_TITLES:
            with self.subTest(template=template, title=title):
                for label, mod in COPIES:
                    self.assertEqual(
                        mod.render_pr_title(title, token, template, issue=ticket), want, label
                    )

    def test_the_default_pr_title_template_reproduces_todays_title_byte_for_byte(self):
        """The PR-title field is only usable if its OWN default can be written in it — see
        the module docstring. This is the same class of assertion the branch half makes for
        an empty column, on the surface where the default is a composition rather than a
        constant."""
        for label, mod in COPIES:
            for title, ticket in DEFAULT_PR_TITLE_CASES:
                with self.subTest(copy=label, title=title[:20]):
                    legacy, _ = pr_naming._pr_naming([ticket], [title], 'some/branch')
                    rendered = mod.render_pr_title(title, 'j7', mod.DEFAULT_PR_TITLE_TEMPLATE)
                    if rendered:
                        self.assertEqual(rendered, legacy, label)
                    else:
                        # The pairing R24 is about: an unsluggable title yields the legacy
                        # title AND the legacy branch, never one of each.
                        self.assertEqual(legacy, title.strip() or pr_naming.NO_TITLE, label)

    def test_a_rendered_title_fits_what_github_accepts(self):
        """`gh pr create` refuses a title over 256 characters — the branch is then pushed
        with no PR at all, which is work delivered with its review surface missing."""
        for label, mod in COPIES:
            with self.subTest(copy=label):
                out = mod.render_pr_title(
                    'y' * 4000, 'j7', '{title} {slug} {ticket} {id}', issue='Z-' + '9' * 400
                )
                self.assertLessEqual(len(out), mod.PR_TITLE_MAX_LEN, label)
                with self.assertRaises(mod.InvalidTemplateError) as ctx:
                    mod.validate_pr_title_template('x' * 190 + ' {title} {slug} {ticket}')
                self.assertEqual(ctx.exception.field, 'pr_title_template', label)

    def test_a_pr_title_template_takes_the_same_variables_plus_title(self):
        for label, mod in COPIES:
            with self.subTest(copy=label):
                self.assertEqual(
                    mod.validate_pr_title_template('{ticket}: {title}'), '{ticket}: {title}', label
                )
                with self.assertRaises(mod.InvalidTemplateError) as ctx:
                    mod.validate_pr_title_template('{titel}: {slug}')
                self.assertIn('titel', str(ctx.exception), label)

    def test_no_id_is_appended_to_a_pr_title(self):
        """Uniqueness is a property of the BRANCH — that is what collides and destroys
        commits. Forcing a run id into every PR title would be our taste, not protection."""
        for label, mod in COPIES:
            with self.subTest(copy=label):
                self.assertEqual(
                    mod.render_pr_title('Checkout redesign', 's58', '{title}'),
                    'Checkout redesign',
                    label,
                )


class NamingPreviewTwinsTestCase(unittest.TestCase):
    """The settings dry-run behind `POST .../naming/preview/`, on both planes."""

    def test_the_preview_carries_what_the_pane_must_not_hardcode(self):
        for label, mod in PREVIEW_COPIES:
            with self.subTest(copy=label):
                out = mod.naming_preview(today=date(2026, 9, 1))
                self.assertEqual(out['defaults']['branch'], 'runner/{type}/{slug}-{id}')
                self.assertEqual(out['sample']['date'], '2026-09-01')
                self.assertEqual(
                    [v['token'] for v in out['variables']],
                    ['{type}', '{slug}', '{title}', '{id}', '{ticket}', '{date}'],
                    label,
                )
                # `{title}` is offered for the PR title and withheld from the branch, the one
                # place the two fields genuinely differ.
                by_token = {v['token']: v for v in out['variables']}
                self.assertFalse(by_token['{title}']['in_branch'], label)
                self.assertTrue(by_token['{title}']['in_pr_title'], label)
                self.assertTrue(by_token['{slug}']['can_be_empty'], label)
                self.assertFalse(by_token['{id}']['can_be_empty'], label)

    def test_the_preview_shows_the_defaults_rendering_todays_names(self):
        for label, mod in PREVIEW_COPIES:
            with self.subTest(copy=label):
                out = mod.naming_preview(today=date(2026, 9, 1))
                self.assertEqual(out['branch']['rendered'], 'runner/feat/checkout-redesign-s58')
                self.assertEqual(out['pr_title']['rendered'], 'feat: Checkout redesign', label)
                self.assertEqual(
                    out['pr_title']['rendered_with_issue'],
                    'feat: Checkout redesign (PROJ-123)',
                    label,
                )
                self.assertEqual(out['commit']['rendered'], 'Checkout redesign', label)
                self.assertEqual(
                    out['commit']['rendered_with_issue'], 'PROJ-123: Checkout redesign', label
                )
                self.assertFalse(out['branch']['id_auto_appended'], label)
                self.assertIsNone(out['branch']['id_start'], label)

    def test_the_preview_says_where_it_appended_the_id(self):
        """The pane must not string-search for the token to decide what to paint — it can
        legitimately appear inside the user's own text. The server says where."""
        for label, mod in PREVIEW_COPIES:
            with self.subTest(copy=label):
                out = mod.naming_preview('ENG/{slug}', today=date(2026, 9, 1))['branch']
                self.assertTrue(out['id_auto_appended'], label)
                self.assertEqual(out['rendered'][out['id_start'] :], 's58', label)

    def test_the_preview_shows_the_keyed_case_only_when_the_template_places_it(self):
        for label, mod in PREVIEW_COPIES:
            with self.subTest(copy=label):
                out = mod.naming_preview('{ticket}/{slug}-{id}', today=date(2026, 9, 1))['branch']
                self.assertEqual(out['rendered'], 'checkout-redesign-s58', label)
                self.assertEqual(out['rendered_with_issue'], 'PROJ-123/checkout-redesign', label)
                # An identical second line teaches nothing, so it is not sent.
                self.assertIsNone(
                    mod.naming_preview('ENG/{slug}-{id}')['branch']['rendered_with_issue'], label
                )

    def test_a_template_that_can_render_to_only_the_id_is_a_note_not_an_error(self):
        """D2 says a mint never rejects a template for saying nothing — so neither does a
        save. The pane shows it as a muted note that varic will use its own name."""
        for label, mod in PREVIEW_COPIES:
            with self.subTest(copy=label):
                out = mod.naming_preview('{ticket}-{id}', today=date(2026, 9, 1))['branch']
                self.assertTrue(out['valid'], label)
                self.assertIsNone(out['detail'], label)
                self.assertTrue(out['falls_back_to_default'], label)
                # A template naming no content variable can never fall back.
                self.assertFalse(
                    mod.naming_preview('ENG/{id}')['branch']['falls_back_to_default'], label
                )

    def test_an_invalid_template_previews_as_a_field_scoped_message(self):
        for label, mod in PREVIEW_COPIES:
            with self.subTest(copy=label):
                out = mod.naming_preview('{tikcet}/{slug}', '{titel}')
                self.assertFalse(out['branch']['valid'], label)
                self.assertIn('{ticket}', out['branch']['detail'], label)
                self.assertFalse(out['pr_title']['valid'], label)
                self.assertIn('titel', out['pr_title']['detail'], label)


class TitleTypeFollowsBranch(unittest.TestCase):
    """A workstream named "Fix negate" mints `fix/…`; its first task "negate() returns n
    unchanged" reads like a feature. Seen live 2026-12-15: PR `feat: … (GH-4)` on
    `fix/GH-4-fix-negate`. The title now says what the branch says, on both planes."""

    TASK = 'negate() returns n unchanged'

    def test_the_runner_titles_from_the_branch_type(self):
        title, _ = pr_naming._pr_naming(['S1-001'], [self.TASK], 'fix/GH-4-fix-negate')
        self.assertTrue(title.startswith('fix: '), title)
        title, _ = pr_naming._pr_naming(['S1-001'], ['Broken login'], 'feat/PROJ-1-login')
        self.assertTrue(title.startswith('feat: '), title)

    def test_the_control_plane_titles_from_the_branch_type(self):
        from devtools import branch_naming

        tpl = branch_naming.DEFAULT_PR_TITLE_TEMPLATE
        out = branch_naming.render_pr_title(self.TASK, 'j1', tpl, issue='GH-4',
                                            branch='fix/GH-4-fix-negate')  # fmt: skip
        self.assertEqual(out, f'fix: {self.TASK} (GH-4)')

    def test_a_branch_with_no_type_falls_back_to_the_title(self):
        from devtools import branch_naming

        for branch in ('ENG/GH-4-negate', 'runner/job-7', ''):
            with self.subTest(branch=branch):
                self.assertEqual(pr_naming._branch_type(branch), '')
                self.assertEqual(branch_naming.branch_type(branch), '')
                title, _ = pr_naming._pr_naming(['S1-001'], [self.TASK], branch)
                self.assertTrue(title.startswith('feat: '), title)

    def test_brackets_in_the_title_are_kept_and_empty_template_ones_dropped(self):
        from devtools import branch_naming

        tpl = branch_naming.DEFAULT_PR_TITLE_TEMPLATE
        self.assertEqual(
            branch_naming.render_pr_title('negate() returns n', 'j1', tpl, issue='GH-4'),
            'feat: negate() returns n (GH-4)',
        )
        self.assertEqual(
            branch_naming.render_pr_title('negate() returns n', 'j1', tpl),
            'feat: negate() returns n',
        )
        self.assertEqual(
            branch_naming.render_pr_title('Fix [x] crash', 'j1', '[{ticket}] {title}'),
            'Fix [x] crash',
        )

    def test_the_two_copies_agree(self):
        from devtools import branch_naming

        for branch in ('fix/a', 'feat/b', 'FIX/c', 'fix', 'chore/d', 'fixes/e', 'a/fix/b'):
            with self.subTest(branch=branch):
                self.assertEqual(pr_naming._branch_type(branch), branch_naming.branch_type(branch))


if __name__ == '__main__':
    unittest.main()


class SlugLeavesOutTheKey(unittest.TestCase):
    """An agent titles its fix "GH-12: fix reverse()"; the branch already places `{ticket}`.
    Seen live 2026-12-15: `fix/GH-12-gh-12-fix-reverse-…`."""

    def test_a_key_in_the_title_is_not_slugged_twice(self):
        from devtools import branch_naming

        for title in ('GH-12: fix reverse()', '[GH-12] fix reverse()', 'fix reverse() (gh-12)'):
            name = branch_naming.mint_branch(
                title, 'j1', 'x', template='{type}/{ticket}-{slug}', issue='GH-12'
            )
            self.assertEqual(name, 'fix/GH-12-fix-reverse', title)

    def test_a_template_without_ticket_keeps_the_key_in_the_slug(self):
        from devtools import branch_naming

        name = branch_naming.mint_branch(
            'GH-12: fix reverse()', 'j1', 'x', template='{type}/{slug}', issue='GH-12'
        )
        self.assertIn('gh-12', name)

    def test_a_longer_key_is_left_alone(self):
        from devtools import branch_naming

        name = branch_naming.mint_branch(
            'GH-123 fix', 'j1', 'x', template='{type}/{ticket}-{slug}', issue='GH-12'
        )
        self.assertIn('gh-123', name)
