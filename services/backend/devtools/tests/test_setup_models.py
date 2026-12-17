"""Setup runs on the provider that WRITES the project's code, on any vendor: its middle tier
first, its own best when it keeps failing, and that provider's key alone -- never a Claude
credential that merely happens to be stored.

DB-GATED: Django TestCases needing a Postgres.
Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_models
"""

from django.contrib.auth.models import User
from django.test import TestCase

from llm_core.catalog import model_catalog_gen as catalog

from .. import (  # noqa: F401 -- `api` first: the family head
    api,
    host_work,
    host_work_gate,
    setup_models,
)
from ..factories import give_anthropic
from ..models import DevToolsHarness, Project, ProjectCredential


class SetupModelsTest(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='zz-setup-models')
        self.project = Project.objects.create(owner=self.user, name='zz', github_repo='zz/zz')

    def _builds_with(self, hid, worker, review):
        self.project.harness = DevToolsHarness.objects.create(
            id=hid, name=hid, owner=self.user, worker_model=worker, review_model=review
        )
        self.project.save(update_fields=['harness'])

    def _work(self):
        """A setup unit of this project, as far as the claim gate reads one."""
        from types import SimpleNamespace

        return SimpleNamespace(project=self.project, kind='setup')

    def _keys(self, **keys):
        cred, _ = ProjectCredential.objects.get_or_create(project=self.project)
        cred.extra_provider_keys = keys
        cred.save()

    def test_each_vendor_sets_up_on_its_own_middle_tier_and_never_steps_up(self):
        for hid, provider in (('zz-gpt', 'openai'), ('zz-gem', 'google'), ('zz-cl', 'anthropic')):
            writer = catalog.model_for_tier('best', provider)
            self._builds_with(hid, writer, writer)
            with self.subTest(provider=provider):
                chosen = setup_models.models_for(self.project)
                self.assertEqual(chosen['provider'], provider)
                self.assertEqual(chosen['model'], catalog.model_for_tier('mid', provider))
                self.assertEqual(catalog.provider_for(chosen['model']), provider)
                self.assertNotIn('stronger', chosen)

    def test_a_mixed_crew_sets_up_on_the_one_that_writes(self):
        self._builds_with('zz-mix', 'claude-sonnet-5-5', 'gpt-6.2-sol')
        self.assertEqual(setup_models.provider_of(self.project), 'anthropic')
        self._builds_with('zz-mix2', 'gpt-6.1-terra', 'claude-sonnet-5-5')
        self.assertEqual(setup_models.provider_of(self.project), 'openai')

    def test_only_the_writers_own_key_is_handed_over(self):
        self._builds_with('zz-gpt2', 'gpt-6.1-terra', 'gpt-6.2-sol')
        give_anthropic(self.project, 'sk-ant-zz-canary', validated=True)
        self._keys(openai='sk-zz-openai')
        self.assertEqual(setup_models.key_for(self.project, 'openai'), {'openai': 'sk-zz-openai'})
        # Claude's credential is never a provider key, and a vendor with no key gives nothing.
        self.assertEqual(setup_models.key_for(self.project, 'anthropic'), {})
        self.assertEqual(setup_models.key_for(self.project, 'google'), {})

    def test_a_chatgpt_project_is_not_left_queued_for_want_of_claude(self):
        self._builds_with('zz-gpt3', 'gpt-6.1-terra', 'gpt-6.2-sol')
        self._keys(openai='sk-zz-openai')
        with self.settings(), _runs_here(True):
            self.assertEqual(host_work_gate.credential_missing(self._work()), '')

    def test_a_missing_key_names_the_vendor_the_project_chose_never_claude(self):
        self._builds_with('zz-gpt4', 'gpt-6.1-terra', 'gpt-6.2-sol')
        give_anthropic(self.project, 'sk-ant-zz-canary', validated=True)
        with _runs_here(True):
            missing = host_work_gate.credential_missing(self._work())
        self.assertIn('OpenAI is not connected', missing)
        self.assertNotIn('Claude', missing)

    def test_a_box_follows_the_same_rule_as_this_computer(self):
        self._builds_with('zz-gpt5', 'gpt-6.1-terra', 'gpt-6.2-sol')
        with _runs_here(False):
            self.assertIn(
                'OpenAI is not connected', host_work_gate.credential_missing(self._work())
            )
            self._keys(openai='sk-zz-openai')
            for proxy in (True, False):
                with self.subTest(proxy=proxy), self.settings(VARIC_BOX_LLM_PROXY=proxy):
                    self.assertEqual(host_work_gate.credential_missing(self._work()), '')

    def test_every_vendor_reaches_a_proxied_box_through_the_relay(self):
        self._builds_with('zz-gem2', 'gemini-4-hydrogen', 'gemini-4-hydrogen')
        self._keys(google='zz-google')
        for proxy in (True, False):
            with _runs_here(False), self.settings(VARIC_BOX_LLM_PROXY=proxy):
                self.assertEqual(host_work_gate.credential_missing(self._work()), '')

    def test_a_box_is_handed_a_token_for_the_writers_vendor_or_its_key_never_both(self):
        from unittest import mock

        self._builds_with('zz-gpt6', 'gpt-6.1-terra', 'gpt-6.2-sol')
        give_anthropic(self.project, 'sk-ant-zz-canary', validated=True)
        self._keys(openai='sk-zz-openai')
        with (
            self.settings(VARIC_BOX_LLM_PROXY=True),
            mock.patch('devtools.llm_tokens.mint', return_value='vjt_zz') as mint,
        ):
            out = setup_models.for_a_box(object(), self.project)
        self.assertEqual(mint.call_args.args[1], ['openai'])
        self.assertEqual(out['llm_token'], 'vjt_zz')
        self.assertIn('openai', out['llm_base_urls'])
        self.assertNotIn('provider_keys', out)
        with self.settings(VARIC_BOX_LLM_PROXY=False):
            out = setup_models.for_a_box(object(), self.project)
        self.assertEqual(out['provider_keys'], {'openai': 'sk-zz-openai'})
        self.assertNotIn('anthropic_key', out)
        self.assertNotIn('llm_token', out)
        self.assertEqual(out['setup_model'], 'gpt-6.1-terra')
        self.assertNotIn('setup_stronger', out)
        self.assertIsNone(out['setup_window'])  # a catalog model's window rides the catalog

    def test_a_gateway_models_window_from_its_listing_is_handed_to_the_box(self):
        from unittest import mock

        with mock.patch('devtools.provider_models.context', return_value=1048576) as ctx:
            self.assertEqual(setup_models.window_for('openrouter/zz-vendor/zz-model'), 1048576)
        ctx.assert_called_once_with('openrouter/zz-vendor/zz-model')

    def test_the_cloud_checklist_names_the_vendor_the_project_builds_with(self):
        from unittest import mock

        from .. import readiness

        self._builds_with('zz-gpt7', 'gpt-6.1-terra', 'gpt-6.2-sol')
        with mock.patch('devtools.api._credentials_valid', return_value=True):
            step = readiness._credentials(self.project)
        # It read "GitHub and Anthropic connected" for a project that never uses Anthropic.
        self.assertEqual(step['detail'], 'GitHub and OpenAI connected')


def _runs_here(answer: bool):
    from unittest import mock

    return mock.patch('devtools.local_box.runs_here', return_value=answer)
