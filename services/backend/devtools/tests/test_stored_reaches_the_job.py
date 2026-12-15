"""What a person stores for a project on this computer, over HTTP, and where it arrives.

The app keeps no secret files for a project any more: Settings writes to this backend, and
this backend hands each thing to whatever uses it --

  * app-env          -> the runner's CLAIM (`app_env`), and the setup conversation's
                        per-unit credential on this computer's box agent;
  * provider keys    -> the runner's credential fetch (`provider_keys`);
  * GitHub token     -> the runner's credential fetch (`github_token`);
  * a model server   -> nowhere outside this process: chat and workflow steps dial it
                        (`vendor_route.connection`). Here that server may be on loopback.

  infra/scripts/backend_tests_sqlite.sh devtools.tests.test_stored_reaches_the_job
"""

from unittest.mock import patch

from django.test import override_settings, tag

from credentials_core import ENDPOINT_SERVER_CLOUD, ENDPOINT_SERVER_LOCAL

from .. import endpoint_checks, host_work, vendor_route
from ..endpoint_checks_harness import finished_run, tested
from ..factories import give_github, mkproject
from .test_local_setup import _Here

GH = 'ghp_FAKE_stored_reaches_the_job'
OPENAI = 'sk-FAKE-openai-stored-reaches-the-job'
OLLAMA = 'http://localhost:11434'
SERVER_KEY = 'srv-FAKE-own-server-key'


@tag('desktop')
# A local project is dialled as local only on the desktop app's own backend (inproc).
@override_settings(BOX_RPC_TRANSPORT='inproc')
class StoredOverHttp(_Here):
    def put(self, path, body, project=None):
        return self.client.put(
            f'/api/devtools/projects/{(project or self.local).id}/{path}/',
            body,
            content_type='application/json',
        )

    def runner(self, path):
        token = self.client.get(f'/api/devtools/runner-token/?project_id={self.local.id}')
        return self.client_class().get(
            f'/api/devtools/runner/{path}', HTTP_AUTHORIZATION=f'Bearer {token.json()["token"]}'
        )

    def test_app_env_reaches_the_runners_claim_and_the_setup_units_credential(self):
        res = self.put('app-env', {'env': {'DATABASE_URL': 'postgres://x', 'FLAG': 'on'}})
        self.assertEqual(sorted(res.json()['keys']), ['DATABASE_URL', 'FLAG'])
        self.store_token()
        ticket = self.client.post(
            f'/api/devtools/tickets/?project_id={self.local.id}',
            {
                'type': 'feature',
                'prerequisites': [],
                'what_to_do': 'x',
                'acceptance_criteria': ['y'],
                'notes': '',
            },
            content_type='application/json',
        ).json()
        ran = self.client.post(
            f'/api/devtools/tickets/{ticket["id"]}/run/?project_id={self.local.id}'
        )
        self.assertEqual(ran.status_code, 200, ran.content)
        claim = self.runner('next-job/')
        self.assertEqual(claim.status_code, 200, claim.content)
        self.assertEqual(
            (claim.json()['execution_mode'], claim.json()['app_env']),
            ('local', {'DATABASE_URL': 'postgres://x', 'FLAG': 'on'}),
        )
        work = host_work.enqueue(self.local)
        self.claim()
        cred = self.box('get', f'work/{work.id}/credential/').json()
        self.assertEqual(cred['app_env'], {'DATABASE_URL': 'postgres://x', 'FLAG': 'on'})

    def test_a_provider_key_and_the_github_token_reach_the_runners_credential_fetch(self):
        self.store_token()
        give_github(self.local, GH)  # the workspace's GitHub (R617), saved in Integrations
        with patch('devtools.api._validate_github_token', return_value=(True, ['repo'], '')):
            res = self.put('credentials', {'provider_keys': {'openai': OPENAI}})
        self.assertEqual(res.status_code, 200, res.content)
        self.assertNotIn(GH, res.content.decode())
        self.assertNotIn(OPENAI, res.content.decode())
        cred = self.runner('credentials/').json()
        self.assertEqual((cred['github_token'], cred['provider_keys']), (GH, {'openai': OPENAI}))
        self.assertEqual((cred['auth_mode'], cred['anthropic_key']), ('subscription', None))

    def test_a_model_server_on_this_computer_is_accepted_and_is_what_a_call_dials(self):
        twin = mkproject(owner=self.user, name='Twin', execution_mode='local')
        # The save stands on a finished Test server run (R553).
        finished_run(
            self.user,
            self.local,
            base_url=OLLAMA,
            token=SERVER_KEY,
            verdict=tested(models=('qwen3:8b',)),
        )
        res = self.put('endpoint', {'base_url': OLLAMA, 'token': SERVER_KEY})
        self.assertEqual(res.status_code, 200, res.content)
        # Loopback is this computer's own port for a project that runs here, and stays
        # refused (the cloud kind) for a local-mode project this server only has a row for.
        self.assertEqual(
            (endpoint_checks.kind_for(self.local), endpoint_checks.kind_for(twin)),
            (ENDPOINT_SERVER_LOCAL, ENDPOINT_SERVER_CLOUD),
        )
        self.assertEqual((res.json()['host'], res.json()['models']), (OLLAMA, ['qwen3:8b']))
        self.assertNotIn(SERVER_KEY, res.content.decode())
        self.local.refresh_from_db()
        dialled = vendor_route.connection(self.local, 'endpoint/qwen3:8b')
        self.assertEqual(
            (dialled['base_url'], dialled['token'], dialled['execution_mode']),
            (OLLAMA, SERVER_KEY, 'local'),
        )
        # And the runner is handed neither the address nor its token.
        with patch('devtools.api._validate_github_token', return_value=(True, ['repo'], '')):
            self.put('credentials', {'github_token': GH})
        cred = self.runner('credentials/').content.decode()
        self.assertNotIn('11434', cred)
        self.assertNotIn(SERVER_KEY, cred)

    def test_the_real_guard_lets_this_computers_project_name_loopback_over_http(self):
        from credentials_core import private_reach

        twin = mkproject(owner=self.user, name='Twin', execution_mode='local')
        for project in (self.local, twin):
            finished_run(self.user, project, base_url=OLLAMA)
        here = self.put('endpoint', {'base_url': OLLAMA, 'token': ''})
        hosted = self.put('endpoint', {'base_url': OLLAMA, 'token': ''}, project=twin)
        self.assertEqual(here.status_code, 200, here.content)
        self.assertEqual(
            (hosted.status_code, hosted.json()['detail']),
            (422, private_reach.refusal(private_reach.NEVER, 'localhost')),
        )
