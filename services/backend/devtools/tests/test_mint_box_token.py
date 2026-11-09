"""R679: `mint_box_token` (behind `varic box add`) prints one live install token for the box on
the server's own machine, and a re-run means the same box, never a second one.

    infra/scripts/backend_tests.sh devtools.tests.test_mint_box_token
"""

import io

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from .. import boxes
from ..models import BoxInstallToken, WorkerHost


def run(*args):
    out = io.StringIO()
    call_command('mint_box_token', *args, stdout=out)
    return out.getvalue().strip()


class MintBoxTokenTest(TestCase):
    def setUp(self):
        call_command('bootstrap_admin', '--email', 'admin@example.com', stdout=io.StringIO())

    def test_r679_prints_only_a_token_that_enrolls_the_named_box(self):
        token = run()
        self.assertRegex(token, r'^vbx_[0-9a-f]{32}$')
        host = WorkerHost.objects.get(name='this-server')
        row = BoxInstallToken.objects.get(token_hash=boxes.hash_token(token))
        self.assertEqual(row.host, host)
        enrolled, _ = boxes.enroll(token, hostname='srv')
        self.assertEqual(enrolled.pk, host.pk)

    def test_r679_rerun_is_the_same_box(self):
        first = run()
        self.assertEqual(run(), first, 'the live command is handed back, not voided')
        boxes.enroll(first, hostname='srv')
        again = run()
        self.assertNotEqual(again, first)
        self.assertEqual(WorkerHost.objects.filter(name='this-server').count(), 1)
        self.assertEqual(
            BoxInstallToken.objects.get(token_hash=boxes.hash_token(again)).host.name, 'this-server'
        )

    def test_r679_no_admin_is_a_clear_error(self):
        with self.assertRaisesMessage(CommandError, 'no active admin nobody@example.com'):
            run('--email', 'nobody@example.com')
