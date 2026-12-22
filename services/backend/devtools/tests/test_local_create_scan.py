"""Creating a project from a folder on this computer starts its rulebook scan (R102).

"Starts" on this backend means the runner beside the folder is handed the scan the next time
it asks (`/runner/next-scan/`): create leaves the rulebook `pending`, and the claim is what
turns that into a scan. So each case is read at the claim, which is what would run:

  * the rulebook box is on by default, and a project created with a working model
    credential is handed its scan;
  * with the box unticked there is no rulebook and nothing to hand out;
  * with no model credential the scan is not handed out, because it could only fail;
  * a trigger that breaks is never a reason for the create to fail.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_local_create_scan
    infra/scripts/backend_tests.sh devtools.tests.test_local_create_scan
"""

from unittest.mock import patch

from django.test import override_settings, tag

from ..factories import _PRIMARY_KEY, _anthropic_ok, _gh_ok
from ..models import Project, ProjectRulebook, RunnerToken
from .test_local_box import _Create

KEY = 'sk-ant-api03-FAKE-not-a-real-key'


@tag('desktop')
@override_settings(
    BOX_RPC_TRANSPORT='inproc',
    CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY,
    MODEL_ACCESS_SUBSCRIPTION_STORE=True,
)
class CreatingItStartsTheScan(_Create):
    def setUp(self):
        super().setUp()
        for name, verdict in (
            ('devtools.code_hosts.github.repo_access', _gh_ok()),
            ('_validate_anthropic_key', _anthropic_ok()),
        ):
            patcher = patch(name if '.' in name else f'devtools.api.{name}', return_value=verdict)
            patcher.start()
            self.addCleanup(patcher.stop)

    def made(self, **fields) -> Project:
        """The create the app sends for a folder. `rulebook_enabled` is left out unless a
        case names it, so the default is the server's own."""
        body = {
            'name': 'Mine',
            'repo_path': str(self.repo),
            'harness_id': 'claude',
            'model_access': 'api_key',
            **fields,
        }
        res = self.client.post('/api/devtools/projects/', body, content_type='application/json')
        self.assertEqual(res.status_code, 200, res.content)
        return Project.objects.get(pk=res.json()['id'])

    def next_scan(self, project):
        token = RunnerToken.objects.get_or_create(project=project)[0].token
        return self.client.get(
            '/api/devtools/runner/next-scan/', HTTP_AUTHORIZATION=f'Bearer {token}'
        )

    def test_the_runner_is_handed_a_scan_only_when_the_box_is_ticked_and_it_can_run(self):
        with self.subTest('ticked by default, with a model credential'):
            project = self.made(anthropic_key=KEY)
            self.assertTrue(project.rulebook_enabled)
            self.assertEqual(ProjectRulebook.objects.get(project=project).scan_state, 'pending')
            res = self.next_scan(project)
            self.assertEqual(res.status_code, 200, res.content)
            self.assertTrue(res.json()['scan_id'])
            self.assertEqual(ProjectRulebook.objects.get(project=project).scan_state, 'scanning')

        with self.subTest('unticked'):
            project = self.made(name='Unticked', anthropic_key=KEY, rulebook_enabled=False)
            self.assertFalse(ProjectRulebook.objects.filter(project=project).exists())
            self.assertEqual(self.next_scan(project).status_code, 204)

        with self.subTest('no model credential yet'):
            project = self.made(name='Connect later')
            self.assertEqual(self.next_scan(project).status_code, 204)
            self.assertEqual(ProjectRulebook.objects.get(project=project).scan_state, 'pending')

        with self.subTest('the trigger breaks'):
            with patch('devtools.api.scan_claimable', side_effect=RuntimeError('boom')):
                project = self.made(name='Broken trigger', anthropic_key=KEY)
            self.assertEqual(ProjectRulebook.objects.get(project=project).scan_state, 'pending')
