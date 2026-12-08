"""Setup on a model the project reaches through OpenRouter: it runs on the very model the
harness's writer names (a gateway has no tier ladder, like the user's own server), on the
project's OpenRouter key. This computer is handed that key and no other; a box behind Varic's
proxy a job token for OpenRouter and the relay's address, never the key; with the proxy off,
the key. With no key it waits, naming OpenRouter.

Run: SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_setup_openrouter
     infra/scripts/backend_tests.sh devtools.tests.test_setup_openrouter
"""

from unittest import mock

from django.test import override_settings, tag

from .. import host_work as hw
from .. import local_box, setup_models
from ..api import host_work as host_work_api
from ..factories import _PRIMARY_KEY, attach_box, mkproject
from ..models import DevToolsHarness, HostWork, Project, ProjectCredential
from . import test_vendor_matrix_setup as matrix

GATEWAY = 'openrouter/anthropic/claude-sonnet-4.5'
KEY = 'sk-or-v1-the-projects-own'
OTHER = 'AIza-another-vendors-key-0123'


class _OnOpenRouter(matrix._Setup):
    def project(self, *, key=KEY, **fields) -> Project:
        project = mkproject(owner=self.user, name='zz', github_repo='zz/zz', **fields)
        project.harness = DevToolsHarness.objects.create(
            id=f'zz-gateway-{project.pk}', name='Gateway', owner=self.user, worker_model=GATEWAY,
            review_model=GATEWAY, agent_models={},
        )  # fmt: skip
        project.save(update_fields=['harness'])
        cred = ProjectCredential(project=project)
        cred.extra_provider_keys = {'google': OTHER, **({'openrouter': key} if key else {})}
        cred.save()
        return Project.objects.get(pk=project.pk)


@tag('desktop')
class SetupRunsOnTheModelTheWriterNames(_OnOpenRouter):
    def test_it_is_that_model_with_no_stronger_step_and_is_not_refused(self):
        project = self.project()
        self.assertEqual(setup_models.refusal(project), '')
        self.assertEqual(
            setup_models.models_for(project),
            {'provider': 'openrouter', 'model': GATEWAY},
        )

    def test_with_its_key_it_may_start_here_and_on_a_box(self):
        project = self.project()
        self.assertEqual(self.missing(project, here=True), '')
        for proxy in (True, False):
            with self.settings(VARIC_BOX_LLM_PROXY=proxy):
                self.assertEqual(self.missing(project, here=False), '')

    def test_without_one_it_waits_naming_openrouter_and_spends_no_other_key(self):
        project = self.project(key='')
        with mock.patch.dict('os.environ', {'OPENROUTER_API_KEY': 'sk-or-SERVER'}):
            for here in (True, False):
                said = self.missing(project, here=here)
                self.assertIn('OpenRouter is not connected for this project yet', said)
            out, _ = self.box_creds(project, proxy=False)
        self.assertEqual(out.get('provider_keys'), {})
        self.assertNotIn('sk-or-SERVER', str(out))
        self.assertNotIn(OTHER, str(out))


@tag('desktop')
class EachPlaceGetsTheOpenRouterCredential(_OnOpenRouter):
    _repo = matrix.EachPlaceGetsOneCredential._repo

    def test_this_computer_gets_the_key_and_no_other(self):
        project = self.project(execution_mode=Project.ExecutionMode.LOCAL)
        host = local_box.attach(project, self._repo())
        out = host_work_api._here(host, Project.objects.get(pk=project.pk), secret=True)
        self.assertEqual(out['setup_model'], GATEWAY)
        self.assertNotIn('setup_stronger', out)
        self.assertEqual(out['provider_keys'], {'openrouter': KEY})
        self.assertNotIn('anthropic_key', out)
        self.assertNotIn('llm_token', out)

    def test_a_box_behind_the_proxy_gets_a_job_token_and_the_relay_never_the_key(self):
        out, minted = self.box_creds(self.project(), proxy=True)
        self.assertEqual(minted, ['openrouter'])
        self.assertEqual((out['setup_model'], out['llm_token']), (GATEWAY, 'vjt_job'))
        self.assertEqual(out['llm_base_urls']['openrouter'], 'https://varic.test/llm/openrouter/v1')
        self.assertNotIn(KEY, str(out))
        self.assertNotIn(OTHER, str(out))

    def test_a_box_with_the_proxy_off_gets_the_key_and_no_other(self):
        out, minted = self.box_creds(self.project(), proxy=False)
        self.assertIsNone(minted)
        self.assertEqual(out['provider_keys'], {'openrouter': KEY})
        self.assertNotIn('anthropic_key', out)


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY, PUBLIC_APP_URL='https://varic.test')
class ABoxAsksForTheCredential(_OnOpenRouter):
    def ask(self, project):
        box = attach_box(project, name='box-1', work_kinds=['setup'])
        auth = {'HTTP_AUTHORIZATION': f'Bearer {box.bearer}'}
        hw.enqueue(project)
        claimed = self.client.get('/api/devtools/host/next-work/?kinds=setup', **auth)
        if claimed.status_code == 204:
            return None
        self.assertEqual(claimed.status_code, 200, claimed.content[:300])
        got = self.client.get(
            f'/api/devtools/host/work/{claimed.json()["work_id"]}/credential/', **auth
        )
        self.assertEqual(got.status_code, 200, got.content[:300])
        return got

    def test_it_is_answered_with_the_model_and_a_job_token_and_never_the_key(self):
        with self.settings(VARIC_BOX_LLM_PROXY=True):
            got = self.ask(self.project(execution_mode='cloud'))
        body = got.json()
        self.assertEqual(body['setup_model'], GATEWAY)
        self.assertTrue(body['llm_token'].startswith('vjt_'), body)
        self.assertEqual(
            body['llm_base_urls']['openrouter'], 'https://varic.test/llm/openrouter/v1'
        )
        self.assertNotIn(KEY, got.content.decode())

    def test_with_no_key_the_unit_is_held_back_saying_what_is_missing(self):
        self.assertIsNone(self.ask(self.project(key='', execution_mode='cloud')))
        self.assertIn('OpenRouter is not connected', HostWork.objects.get().reason)
