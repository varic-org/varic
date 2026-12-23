"""What a build says about itself where a person can reach it: `body_of` leads with
"did not finish" when the build carries a failure reason.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_audit
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from devtools.extension import pr as extension_pr
from devtools.tests.test_extension_arc import ArcTestCase, entry, packet


class AuditNoteTests(ArcTestCase):
    def _build(self):
        return self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))

    def test_a_failed_build_says_so_first(self):
        """First line, not last: a reader who sees only the top of the body must learn that
        the rest of it is not the whole story."""
        build = self._build()
        build.failure_reason = 'Varic could not start this build.'
        build.save(update_fields=['failure_reason'])
        body = extension_pr.body_of(build)
        self.assertTrue(body.startswith('**This build did not finish.**'))
