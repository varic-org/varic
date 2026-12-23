"""The PR BODY, which is the audit surface: there is no automated visual verification,
so a reviewer who cannot see the designer's screen has only this text.

The body renders per-mark OUTCOMES: pending, placed with its commit, could-not-place
with the agent's reason, no-outcome.
"""

from devtools.extension import pr as extension_pr
from devtools.extension import verdicts as extension_verdicts
from devtools.models import ExtensionAsset, ExtensionBuild

from .test_extension_arc import ORIGIN, ArcTestCase, entry, packet  # noqa: F401


class PrBodyTests(ArcTestCase):
    def _build(self):
        return self.build_with(
            packet(
                [entry('e_1', ['t_1'], note='make the title bigger'), entry('e_2', ['t_2'])],
                ['t_1', 't_2'],
            )
        )

    def test_the_body_names_everything_a_blind_reviewer_needs(self):
        build = self._build()
        body = build.pr_body
        self.assertIn(f'{ORIGIN}/pricing', body)  # the source URL pins the instance
        self.assertIn('`/pricing`', body)  # the route
        self.assertIn('css-px', body)  # the unit (OQ-4)
        self.assertIn('no automated visual verification', body)
        self.assertIn('Varic-Mark', body)  # how to check a placed commit
        self.assertIn('make the title bigger', body)  # the designer's own words

    def test_a_pending_mark_says_the_run_has_not_reported(self):
        build = self._build()
        self.assertIn('**Queued.**', build.pr_body)
        self.assertIn('awaiting the run', build.pr_body)

    def test_outcomes_render_placed_could_not_place_and_no_outcome(self):
        build = self._build()
        extension_verdicts.record_mark_results(
            build, [{'key': 'e_1', 'outcome': 'placed', 'sha': 'abc1234'}]
        )
        build.refresh_from_db()
        body = build.pr_body
        self.assertIn('**Placed** — commit `abc1234`', body)
        self.assertIn('**No outcome reported**', body)
        self.assertIn(extension_verdicts.NO_OUTCOME_REASON, body)

    def test_could_not_place_prints_the_agents_reason_verbatim(self):
        build = self._build()
        extension_verdicts.record_mark_results(
            build,
            [
                {'key': 'e_1', 'outcome': 'placed', 'sha': 'abc1234'},
                {'key': 'e_2', 'outcome': 'could_not_place', 'reason': 'the text appears nowhere'},
            ],
        )
        build.refresh_from_db()
        self.assertIn('**Could not place.**', build.pr_body)
        self.assertIn('the text appears nowhere', build.pr_body)

    def test_the_screenshots_section_survives_with_delivered_assets_only(self):
        build = self._build()
        ExtensionAsset.objects.create(
            build=build,
            project=self.project,
            owner=self.user,
            asset_id='a_t_1',
            role='crop',
            media_type='image/png',
            size=1234,
            w=30,
            h=10,
            verified=True,
            storage_key='x',
        )
        build.pr_body = extension_pr.body_of(build)
        self.assertIn('### Screenshots', build.pr_body)
        self.assertIn('a_t_1', build.pr_body)
        self.assertIn('Not embedded', build.pr_body)

    def test_no_assets_means_no_screenshots_section(self):
        build = self._build()
        self.assertNotIn('### Screenshots', build.pr_body)

    def test_a_failed_build_leads_with_the_fact_it_did_not_finish(self):
        build = self._build()
        build.failure_reason = 'Varic could not queue this build.'
        build.save(update_fields=['failure_reason'])
        body = extension_pr.body_of(build)
        self.assertTrue(body.startswith('**This build did not finish.**'), body[:100])
        self.assertIn('Varic could not queue this build.', body)


class OutcomeTests(ArcTestCase):
    """`extension_pr.outcome` powers the poll tally — placed counts as changed, and the
    not-placed states count where the panel shows 'skipped'."""

    def test_the_tally_counts_ledger_states(self):
        build = self.build_with(
            packet([entry('e_1', ['t_1']), entry('e_2', ['t_2'])], ['t_1', 't_2'])
        )
        did = extension_pr.outcome(build)
        self.assertEqual((did['changed'], did['skipped']), (0, 0))
        extension_verdicts.record_mark_results(
            build,
            [
                {'key': 'e_1', 'outcome': 'placed', 'sha': 'abc1234'},
                {'key': 'e_2', 'outcome': 'could_not_place', 'reason': 'nope'},
            ],
        )
        did = extension_pr.outcome(build)
        self.assertEqual(did['changed'], 1)
        self.assertEqual(did['skipped'], 1)

    def test_the_pr_url_is_the_builds_own(self):
        build = self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))
        self.assertEqual(extension_pr.outcome(build)['pr_url'], '')
        build.pr_url = 'https://github.com/o/r/pull/7'
        self.assertEqual(extension_pr.outcome(build)['pr_url'], 'https://github.com/o/r/pull/7')


class BranchForTests(ArcTestCase):
    """The branch a build names: the one the designer chose or the panel remembered, and
    nothing for a placeholder or a value that is not a string."""

    def _build(self, site):
        body = packet([entry('e_1', ['t_1'])], ['t_1'])
        body['site'] = {'origin': ORIGIN, **site}
        return ExtensionBuild(packet=body)

    def test_a_chosen_or_remembered_branch_is_named(self):
        for source in extension_pr.CHOSEN_BRANCH_SOURCES:
            build = self._build({'branch': 'feat/pricing', 'branch_source': source})
            self.assertEqual(extension_pr.branch_for(build), 'feat/pricing', source)

    def test_a_branch_nobody_chose_is_not_named(self):
        build = self._build({'branch': 'main', 'branch_source': 'default'})
        self.assertEqual(extension_pr.branch_for(build), '')

    def test_a_branch_that_is_not_a_string_is_not_named(self):
        source = next(iter(extension_pr.CHOSEN_BRANCH_SOURCES))
        build = self._build({'branch': ['main'], 'branch_source': source})
        self.assertEqual(extension_pr.branch_for(build), '')
