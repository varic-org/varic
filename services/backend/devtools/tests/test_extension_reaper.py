"""The 24h extension reaper: a build nobody ran to completion fails aloud.

`reap_stale_extension_builds` fails every build past the TTL that never ended, and
settles its pending marks as `no_outcome` so none stays invisibly pending. A build younger
than the TTL, and one that already ended, are left alone.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_reaper
"""

import os
from datetime import timedelta

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.utils import timezone

from devtools.extension import agent as extension_agent
from devtools.extension import arc as extension_arc
from devtools.models import ExtensionBuild, ExtensionVerdict
from devtools.tasks.extension import EXTENSION_UNCLAIMED_TTL, reap_stale_extension_builds
from devtools.tests.test_extension_arc import ArcTestCase, entry, packet


class ExtensionReaperTests(ArcTestCase):
    def _running(self, stale=True):
        build = self.build_row(
            packet([entry('e_1', ['t_1']), entry('e_2', ['t_2'])], ['t_1', 't_2'])
        )
        extension_arc.claim(build)
        extension_agent._queue(build)
        if stale:
            ExtensionBuild.objects.filter(pk=build.pk).update(
                created_at=timezone.now() - EXTENSION_UNCLAIMED_TTL - timedelta(minutes=1)
            )
        return build

    def _decisions(self, build):
        return {
            r.entry_id: (r.decision, r.outcome_reason)
            for r in ExtensionVerdict.objects.filter(build=build)
        }

    def test_a_build_past_the_ttl_fails_and_settles_every_mark(self):
        build = self._running()
        self.assertIn('1', reap_stale_extension_builds())
        build.refresh_from_db()
        self.assertEqual(build.status, ExtensionBuild.Status.FAILED)
        self.assertEqual(build.failure_reason, extension_agent.TIMED_OUT)
        unfinished = (ExtensionVerdict.Decision.NO_OUTCOME, extension_agent.UNFINISHED)
        self.assertEqual(
            self._decisions(build),
            {'e_1': unfinished, 'e_2': unfinished},
            'a mark stayed invisibly pending after the TTL',
        )

    def test_a_build_younger_than_the_ttl_is_untouched(self):
        build = self._running(stale=False)
        self.assertIn('0', reap_stale_extension_builds())
        build.refresh_from_db()
        self.assertEqual(build.status, ExtensionBuild.Status.RUNNING)
        decisions = {d for d, _ in self._decisions(build).values()}
        self.assertEqual(decisions, {ExtensionVerdict.Decision.PENDING})

    def test_reaping_twice_changes_nothing_more(self):
        self._running()
        self.assertIn('1', reap_stale_extension_builds())
        second = reap_stale_extension_builds()
        self.assertIn('0', second, f'the reaper found work twice: {second}')
