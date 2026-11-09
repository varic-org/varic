"""THE CLAIM-BLOCKED LINE IS SAID ONCE PER PROJECT, NOT EVERY POLL.

Measured 2026-10-17: a project with no AI connected (a normal state for days) made the
runner's 5-second poll write `claim blocked: project 1 has invalid credentials` twelve
times a minute, burying every other line in the desktop log. The refusal is unchanged;
the LINE is said the first time, and again only after the credentials came back.

Run: bash infra/scripts/backend_tests.sh devtools.tests.test_claim_blocked_once
"""

from django.test import SimpleTestCase

from .. import ticket_claimability


class ClaimBlockedOnceTestCase(SimpleTestCase):
    def setUp(self):
        ticket_claimability._claim_blocked_told.clear()

    def test_said_once_then_silent(self):
        with self.assertLogs('varic.devtools', level='WARNING') as log:
            self.assertTrue(ticket_claimability.warn_claim_blocked_once(7))
        self.assertEqual(len(log.output), 1)
        self.assertIn('claim blocked: project 7 has invalid credentials', log.output[0])
        with self.assertNoLogs('varic.devtools', level='WARNING'):
            self.assertFalse(ticket_claimability.warn_claim_blocked_once(7))
            self.assertFalse(ticket_claimability.warn_claim_blocked_once(7))

    def test_news_again_after_the_credentials_came_back(self):
        ticket_claimability.warn_claim_blocked_once(7)
        ticket_claimability.claim_unblocked(7)
        with self.assertLogs('varic.devtools', level='WARNING') as log:
            self.assertTrue(ticket_claimability.warn_claim_blocked_once(7))
        self.assertEqual(len(log.output), 1)

    def test_projects_are_told_apart(self):
        ticket_claimability.warn_claim_blocked_once(7)
        with self.assertLogs('varic.devtools', level='WARNING') as log:
            self.assertTrue(ticket_claimability.warn_claim_blocked_once(8))
        self.assertEqual(len(log.output), 1)

    def test_unblocking_an_untold_project_is_a_no_op(self):
        ticket_claimability.claim_unblocked(99)
        self.assertNotIn(99, ticket_claimability._claim_blocked_told)
