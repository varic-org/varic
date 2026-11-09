"""What a build says about itself where a human can actually reach it.

The pull request body, the audit note on the stream's envelope ticket and
`failure_reason` on the poll are the whole audit surface — there is no automated visual
verification behind any of them. These pin the plumbing that keeps the three telling one
story: `body_of` leads with "did not finish" when there is a reason, and
`stamp_audit_note` REPLACES the note on restamp rather than appending a second copy.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_audit
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from devtools.extension import pr as extension_pr
from devtools.extension import verdicts as extension_verdicts
from devtools.models import DevToolsTicket
from devtools.tests.test_extension_arc import ArcTestCase, entry, packet


class AuditNoteTests(ArcTestCase):
    def _build(self):
        return self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))

    def test_the_audit_body_lands_on_the_envelope_ticket(self):
        build = self._build()
        ticket = DevToolsTicket.objects.get(id=f'EXT-{build.build_id}')
        self.assertIn('PULL REQUEST DESCRIPTION (Varic extension build)', ticket.notes)
        self.assertIn('/pricing', ticket.notes)

    def test_restamping_replaces_rather_than_appends(self):
        build = self._build()
        extension_verdicts.record_mark_results(
            build, [{'key': 'e_1', 'outcome': 'placed', 'sha': 'abc1234'}]
        )
        notes = DevToolsTicket.objects.get(id=f'EXT-{build.build_id}').notes
        self.assertEqual(notes.count('PULL REQUEST DESCRIPTION (Varic extension build)'), 1)
        self.assertIn('abc1234', notes)

    def test_a_build_with_no_stream_stamps_nothing_and_survives(self):
        build = self.build_row(packet([entry('e_1', ['t_1'])], ['t_1']))
        build.pr_body = 'x'
        extension_pr.stamp_audit_note(build)  # no stream yet — must be a no-op

    def test_a_failed_build_says_so_first(self):
        """FIRST line, not last: the runner caps this text on its way onto the PR, and
        the sentence that must survive the cap is the one saying the rest of the body is
        not the whole story."""
        build = self._build()
        build.failure_reason = 'Varic could not queue this build.'
        build.save(update_fields=['failure_reason'])
        body = extension_pr.body_of(build)
        self.assertTrue(body.startswith('**This build did not finish.**'))
