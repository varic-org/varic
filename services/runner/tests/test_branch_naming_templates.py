"""FB-5 Phase 3: `branch_template` is a per-project SETTING, and both planes honour it.

`test_branch_naming_twins.py`'s sibling — same two copies, same "the backend is
authoritative" posture, split off it because one file over the 500-line ceiling fails the
gate (rulebook, "File size & structure") and because the seam is real: that file pins the
RULES varic names things by, this one pins what happens when the user states their own.
It imports `COPIES` and `MINTS` from there so there is exactly one list of the copies under
test and one table of Phase 2's expected names.

`DEFAULT_TEMPLATE` is now a FALLBACK, not the only shape. The properties that survive a
user template, in the order they matter:

  1. **an empty column renders BYTE-IDENTICALLY to Phase 2** — the whole safety story for
     every project that never opens the setting, asserted here rather than assumed;
  2. **the id token survives whatever the user wrote** (D3) — `worktree add -B` force-moves
     a ref and the PR dedupe is by bare name, so a collision is silent commit loss;
  3. **one deterministic empty-collapse rule**, so no mint site special-cases the variables
     it happens to leave empty;
  4. **the two planes accept and refuse exactly the same templates** — a plane that stores
     what the other refuses is the divergence D4 exists to prevent.

The PR-title half and the settings dry-run are `test_branch_naming_pr_titles.py`.

Run:
    PYTHONPATH=services python -m unittest runner.tests.test_branch_naming_templates -v
"""

import unittest
from datetime import date

from .test_branch_naming_twins import COPIES, MINTS

# (template, title, ticket, id_token, fallback, rendered)
TEMPLATE_MINTS = (
    # The user's own namespace, no `runner/` anywhere (D4: the
    # reserved-namespace refusal does not apply to a template; varic is VACATING it).
    (
        'ENG/{slug}-{id}',
        'Checkout redesign',
        '',
        's58',
        'runner/stream-58',
        'ENG/checkout-redesign-s58',
    ),
    (
        '{type}/{slug}',
        'Fix login timeout',
        '',
        's58',
        'runner/stream-58',
        'fix/fix-login-timeout-s58',
    ),
    # `{id}` is AUTO-APPENDED when the template omits it: the user may MOVE the token,
    # never remove it.
    ('{slug}', 'Checkout redesign', '', 's58', 'runner/stream-58', 'checkout-redesign-s58'),
    ('{id}/{slug}', 'Checkout redesign', '', 's58', 'runner/stream-58', 's58/checkout-redesign'),
    # `{ticket}` is VERBATIM, not lowercased: the ids that matter are tracker ids, and the CI
    # filter or issue link keyed on `ENG-1234` is case-sensitive. Lowercasing it would break
    # the exact integration this feature exists to serve.
    (
        '{ticket}/{slug}-{id}',
        'Checkout redesign',
        'ENG-1234',
        's58',
        'runner/stream-58',
        'ENG-1234/checkout-redesign-s58',
    ),
    # …and the empty-collapse rule: an empty LEADING SEGMENT is dropped, not rendered as
    # `/checkout-redesign-s58`, which git refuses outright.
    (
        '{ticket}/{slug}-{id}',
        'Checkout redesign',
        '',
        's58',
        'runner/stream-58',
        'checkout-redesign-s58',
    ),
    # An empty variable in the MIDDLE collapses its separator run to a single '-'.
    (
        '{ticket}-{slug}-{id}',
        'Checkout redesign',
        '',
        's58',
        'runner/stream-58',
        'checkout-redesign-s58',
    ),
    (
        '{slug}-{ticket}-{id}',
        'Checkout redesign',
        '',
        's58',
        'runner/stream-58',
        'checkout-redesign-s58',
    ),
    # Literal text survives verbatim INCLUDING ITS CASE — a template is the user's own
    # convention, and lowercasing `ENG` would break the CI filter they set it for.
    (
        'team/ENG_{ticket}/{slug}-{id}',
        'Checkout redesign',
        'ENG-1234',
        's58',
        'runner/stream-58',
        'team/ENG_ENG-1234/checkout-redesign-s58',
    ),
    # Every content variable empty ⇒ the site's own legacy name, byte for byte. Phase 2's
    # rule, generalised from "the slug is empty" to "the template said nothing".
    ('ENG/{slug}-{id}', '🎉', '', 's58', 'runner/stream-58', 'runner/stream-58'),
    ('{ticket}-{slug}-{id}', '', '', 'r412', 'runner/run-412', 'runner/run-412'),
    # …but ONE non-empty content variable is enough to render.
    ('{ticket}-{slug}-{id}', '🎉', 'GE-001', 's58', 'runner/stream-58', 'GE-001-s58'),
    # A template naming NO content variable always renders — nothing in it can be empty.
    ('ENG/{id}', '🎉', '', 's58', 'runner/stream-58', 'ENG/s58'),
    ('{date}/{id}', '🎉', '', 's58', 'runner/stream-58', '2026-09-01/s58'),
    (
        '{date}/{type}/{slug}-{id}',
        'Fix login timeout',
        '',
        's58',
        'runner/stream-58',
        '2026-09-01/fix/fix-login-timeout-s58',
    ),
    # Illegal ref characters in the user's LITERAL text are made legal rather than refused at
    # mint: seven of the eight mint sites have no human to show an error to, and a name git
    # rejects is a run that dies at `worktree add` after the model has been paid for. Save
    # time is where the typist hears about it — see BAD_BRANCH_TEMPLATES.
    (
        'a..b/{slug}-{id}',
        'Checkout redesign',
        '',
        's58',
        'runner/stream-58',
        'a-b/checkout-redesign-s58',
    ),
    (
        '{slug}.lock-x/{id}',
        'Checkout redesign',
        '',
        's58',
        'runner/stream-58',
        'checkout-redesign.lock-x/s58',
    ),
    (
        '{slug}.lock/{id}',
        'Checkout redesign',
        '',
        's58',
        'runner/stream-58',
        'checkout-redesign/s58',
    ),
    ('-{slug}-{id}', 'Checkout redesign', '', 's58', 'runner/stream-58', 'checkout-redesign-s58'),
)

# Templates BOTH planes must accept. Each is a shape a real team's convention takes.
GOOD_TEMPLATES = (
    '',  # the built-in default — the only value every existing project has
    'ENG/{slug}-{id}',
    '{ticket}/{slug}',
    'runner/{type}/{slug}-{id}',
    '{date}/{slug}-{id}',
    # Long, but still short enough that the appended id fits inside base_branch.
    'x' * 180,
)

# (template, the word the refusal must name). Every refusal is justified by the user losing
# a RUN or a SETTING — never by our conventions. See `validate_branch_template`.
BAD_BRANCH_TEMPLATES = (
    ('{tikcet}/{slug}-{id}', 'tikcet'),  # a typo renders literally, then dies at mint time
    ('{user}/{slug}-{id}', 'user'),  # a variable we deliberately do not ship (OPEN-3)
    ('{}/{slug}', '{}'),
    ('x' * 201, '200'),  # longer than the column that stores it in cloud
    ('{slug}-{ticket}-{date}-' + 'x' * 150 + '-{id}', '200'),  # worst case overflows base_branch
    # `{title}` keeps its spaces and punctuation, so a branch template naming it would be
    # silently mangled at a mint site nobody is watching. Refuse where the typist is.
    ('{title}-{id}', '{title}'),
    ('ENG/{title}', '{slug}'),  # …and the refusal names the variable they wanted instead
)


class BranchTemplateTwinsTestCase(unittest.TestCase):
    """Both minting copies must render AND validate a template identically — a desktop that
    accepts what cloud refuses, or names the same stream differently, is exactly what the
    twin posture exists to prevent."""

    def test_an_empty_template_is_byte_identical_to_phase_2(self):
        """THE safety story. `branch_template` defaults to '' and stays '' unless a human
        types something, so this equality is what makes the feature invisible until used —
        and every already-minted name is untouched by construction on top of it."""
        for label, mod in COPIES:
            for title, token, fallback, want in MINTS:
                with self.subTest(copy=label, title=title):
                    self.assertEqual(mod.mint_branch(title, token, fallback), want, label)
                    for blank in ('', '   ', mod.DEFAULT_TEMPLATE):
                        self.assertEqual(
                            mod.mint_branch(title, token, fallback, template=blank), want, label
                        )

    def test_a_user_template_renders_the_same_on_both_planes(self):
        for template, title, ticket, token, fallback, want in TEMPLATE_MINTS:
            with self.subTest(template=template, title=title):
                for label, mod in COPIES:
                    self.assertEqual(
                        mod.mint_branch(
                            title,
                            token,
                            fallback,
                            template=template,
                            ticket=ticket,
                            today=date(2026, 9, 1),
                        ),
                        want,
                        label,
                    )

    def test_no_template_can_drop_the_id_token(self):
        """D3, the one place we overrule "we don't force the user". Nothing enforces branch
        uniqueness — no unique constraint on `base_branch` in Postgres or SQLite,
        `runner/attach.py` force-moves refs with `worktree add -B`, and `delivery.py` /
        `mergecell.py` dedupe PRs by BARE branch name — so two sessions on one name is
        silent commit loss plus two changes adopting one PR, and the person who loses the
        work is usually not the person who edited the setting."""
        for label, mod in COPIES:
            for template in ('{slug}', 'ENG/{slug}', '{type}/{ticket}', 'flat', '{date}'):
                with self.subTest(copy=label, template=template):
                    a = mod.mint_branch(
                        'Checkout redesign', 's1', 'runner/stream-1', template, 'GE-1'
                    )
                    b = mod.mint_branch(
                        'Checkout redesign', 's2', 'runner/stream-2', template, 'GE-1'
                    )
                    self.assertIn('s1', a, label)
                    self.assertIn('s2', b, label)
                    self.assertNotEqual(a, b, label)

    def test_a_user_template_still_fits_the_narrower_plane(self):
        """`RunSession.base_branch` is max_length=200 in Postgres; the orchestrator's SQLite
        column is unbounded TEXT. Save-time validation caps the WORST case, and the mint
        budgets the slug against whatever the template's fixed part left."""
        for label, mod in COPIES:
            for template in (
                'ENG/{slug}-{id}',
                '{ticket}/{slug}/{date}-{id}',
                'x' * 150 + '/{slug}-{id}',
            ):
                with self.subTest(copy=label, template=template[:24]):
                    name = mod.mint_branch(
                        'y' * 4000,
                        'wf999999-999999',
                        'runner/stream-1',
                        template=template,
                        ticket='z' * 400,
                    )
                    self.assertLessEqual(len(name), mod.BRANCH_MAX_LEN, label)

    def test_a_rendered_user_template_is_always_a_legal_git_ref(self):
        """Not taste: a name git refuses is a run that dies at `git worktree add` AFTER the
        model has been paid for, at a site with no human to show an error to."""
        for label, mod in COPIES:
            for template, title, ticket, token, fallback, _ in TEMPLATE_MINTS:
                with self.subTest(copy=label, template=template):
                    name = mod.mint_branch(title, token, fallback, template=template, ticket=ticket)
                    self.assertIsNone(mod.ref_shape_error(name), f'{label}: {name!r}')

    def test_a_rendered_name_equal_to_the_target_falls_back(self):
        """D4's work≠target rule SURVIVES but changes kind: a template cannot know a stream's
        target, and seven of the eight mint sites have no human to show a 422 to.
        `_stream_refs` diffs target against base, so work == target renders as "nothing has
        changed yet" — the success-shaped emptiness R120 exists to prevent."""
        for label, mod in COPIES:
            with self.subTest(copy=label):
                self.assertEqual(
                    mod.mint_branch(
                        'main', 's58', 'runner/stream-58', template='{slug}', target='main-s58'
                    ),
                    'runner/feat/main-s58',
                    label,
                )
                # …and when even the built-in default collides, the site's legacy name wins.
                self.assertEqual(
                    mod.mint_branch(
                        'main',
                        's58',
                        'runner/stream-58',
                        template='runner/{type}/{slug}',
                        target='runner/feat/main-s58',
                    ),
                    'runner/stream-58',
                    label,
                )

    def test_both_planes_accept_the_same_templates(self):
        for template in GOOD_TEMPLATES:
            with self.subTest(template=template[:24]):
                for label, mod in COPIES:
                    self.assertEqual(
                        mod.validate_branch_template(template), template.strip(), label
                    )

    def test_both_planes_refuse_the_same_templates(self):
        for template, word in BAD_BRANCH_TEMPLATES:
            with self.subTest(template=template[:40]):
                for label, mod in COPIES:
                    with self.assertRaises(mod.InvalidTemplateError, msg=label) as ctx:
                        mod.validate_branch_template(template)
                    self.assertIn(word, str(ctx.exception), label)
                    # Which INPUT to put the message under. Without it the settings pane can
                    # only show a page-level error and the user guesses which field is wrong.
                    self.assertEqual(ctx.exception.field, 'branch_template', label)

    def test_an_unknown_variable_is_refused_with_a_did_you_mean(self):
        """`{tikcet}` renders LITERALLY and then fails at mint time, hours later, with no
        user present and a run already claimed. Fail where the typist is."""
        for label, mod in COPIES:
            with self.subTest(copy=label):
                with self.assertRaises(mod.InvalidTemplateError) as ctx:
                    mod.validate_branch_template('{tikcet}/{slug}')
                self.assertIn('{ticket}', str(ctx.exception), label)
                # No near match ⇒ the whole list, so the user is never left guessing.
                with self.assertRaises(mod.InvalidTemplateError) as ctx:
                    mod.validate_branch_template('{zzzzzz}/{slug}')
                for token in ('{type}', '{slug}', '{id}', '{ticket}', '{date}'):
                    self.assertIn(token, str(ctx.exception), label)

    def test_the_runner_namespace_is_not_refused_in_a_template(self):
        """D4: the prefix guard kept a USER from claiming
        varic's namespace; a template is varic VACATING it. Any prefix, or none."""
        for label, mod in COPIES:
            with self.subTest(copy=label):
                self.assertEqual(
                    mod.validate_branch_template('runner/{slug}-{id}'), 'runner/{slug}-{id}', label
                )
                self.assertEqual(mod.validate_branch_template('{slug}'), '{slug}', label)


class RefShapeTwinsTestCase(unittest.TestCase):
    """ONE ref-shape function, shared by a template's rendered sample and by the USER-PICKED
    work branch (`_normalize_work_branch` + its `streams_policy` mirror). D4: today's check
    misses three git rules on the user-owned path too — a `.lock` segment, a trailing '.',
    a leading '-' — and each is a 422 the user never sees, traded for a run that dies at
    `git worktree add` after the model has already been paid for."""

    LEGAL = ('feat/mine', 'ENG-1234', 'a/b/c', 'x.y', 'release/2.0', 'runner/stream-3')
    ILLEGAL = (
        '',
        'has space',
        'a..b',
        'a~b',
        'a^b',
        'a:b',
        'a?b',
        'a*b',
        'a[b',
        'a\\b',
        '/leading',
        'trailing/',
        '-leading',
        'trailing.',
        'feat.lock',
        'a/b.lock/c',
        'a//b',
        '.hidden/x',
        'a@{b',
        'x' * 201,
    )

    def test_ref_shape_agrees_on_both_planes(self):
        for label, mod in COPIES:
            for name in self.LEGAL:
                with self.subTest(copy=label, name=name):
                    self.assertIsNone(mod.ref_shape_error(name), label)
            for name in self.ILLEGAL:
                with self.subTest(copy=label, name=name[:20]):
                    self.assertIsNotNone(mod.ref_shape_error(name), f'{label}: {name!r}')

    def test_the_refusal_names_the_branch_and_the_reason(self):
        for label, mod in COPIES:
            with self.subTest(copy=label):
                why = mod.ref_shape_error('ENG/check out-s58')
                sentence = mod.ref_refusal('ENG/check out-s58', why)
                self.assertIn('ENG/check out-s58', sentence, label)
                self.assertIn('space', sentence, label)


if __name__ == '__main__':
    unittest.main()
