"""Setup runs on the project's writer, for all five AIs a project can choose (ANY_MODEL_PLAN
slices 1, 6, 7, 10): the model it sets up on, whether it may start, and the ONE credential each
place it runs is handed — this computer, a box with Varic's proxy off, a box behind the proxy.

  * the setup model is the writer's vendor's (the server model itself on a server);
  * a unit waits by name for that vendor's credential (a server: a passed Test server), never
    for Claude's, and never starts on a key from this process's environment;
  * this computer gets that vendor's credential and no other; a box behind the proxy a job
    token for that vendor only and never a key or the server's address; with the proxy off,
    the key itself — and a server on the wire its connect found.

Run:
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_vendor_matrix_setup
"""

from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from .. import (  # noqa: F401 -- `api`: the family head
    api,
    host_work,
    host_work_gate,
    local_box,
    setup_models,
)
from .. import vendor_matrix_harness as vm
from ..api import host_work as host_work_api
from ..api.core_harness import NO_MODEL
from ..factories import _PRIMARY_KEY
from ..model_catalog_gen import provider_for
from ..models import Project
from .test_box_inproc import _git

LOCAL = Project.ExecutionMode.LOCAL
#: How a box asks for a unit's credential: it is never told anything a key could be.
SECRETS = (vm.SERVER_KEY, *vm.PROJECT_KEY.values(), *vm.OPERATOR_ENV.values())


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY, PUBLIC_APP_URL='https://varic.test')
class _Setup(TestCase):
    def setUp(self):
        vm.resolve_dns(self)
        self.user = User.objects.create_user('setup', 'setup@example.com', 'pw')

    def missing(self, project, *, here):
        work = SimpleNamespace(project=Project.objects.get(pk=project.pk), kind='setup')
        with mock.patch('devtools.local_box.runs_here', return_value=here):
            return host_work_gate.credential_missing(work)

    def box_creds(self, project, *, proxy):
        with (
            self.settings(VARIC_BOX_LLM_PROXY=proxy),
            mock.patch('devtools.llm_tokens.mint', return_value='vjt_job') as mint,
        ):
            out = setup_models.for_a_box(object(), Project.objects.get(pk=project.pk))
        return out, (mint.call_args.args[1] if mint.called else None)


@tag('desktop')
class SetupRunsOnTheWriter(_Setup):
    def test_the_setup_model_and_its_stronger_step_are_the_writers_vendor(self):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                chosen = setup_models.models_for(vm.make(self.user, v))
                self.assertEqual(chosen['provider'], v.provider)
                self.assertEqual(provider_for(chosen['model']), v.provider)
                if v.on_server:
                    self.assertEqual((chosen['model'], chosen['stronger']), (vm.OWN, ''))
                else:
                    self.assertEqual(provider_for(chosen['stronger']), v.provider)

    def test_paid_it_may_start_here_and_on_a_box(self):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v)
                self.assertEqual(setup_models.refusal(project), '')
                self.assertEqual(self.missing(project, here=True), '')
                with self.settings(VARIC_BOX_LLM_PROXY=True):
                    self.assertEqual(self.missing(project, here=False), '')

    def test_unpaid_it_waits_for_its_own_vendor_by_name_never_for_claude(self):
        names = {'openai': 'OpenAI', 'google': 'Google Gemini'}
        with mock.patch.dict('os.environ', vm.OPERATOR_ENV):
            for v in vm.VENDORS:
                with self.subTest(vendor=v.key):
                    said = self.missing(vm.make(self.user, v, paid=False), here=True)
                    self.assertTrue(said)
                    if v.on_server:
                        self.assertIn('no server connected', said.lower())
                    elif v.provider != 'anthropic':
                        self.assertIn(names[v.provider], said)
                        self.assertNotIn('Claude', said)

    def test_an_untested_server_model_waits_for_test_server(self):
        for v in (vm.BY_KEY['endpoint-chat'], vm.BY_KEY['endpoint-messages']):
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v, paid=False)
                vm.serve(project, v, verdict='not_ready')
                self.assertIn("hasn't passed Test server", self.missing(project, here=True))

    def test_nothing_chosen_is_refused_by_name_and_never_waits_on_claude(self):
        project = vm.make(self.user, None)
        self.assertEqual(setup_models.provider_of(project), '')
        self.assertEqual(setup_models.refusal(project), NO_MODEL)
        self.assertEqual(self.missing(project, here=True), NO_MODEL)
        self.assertEqual(self.missing(project, here=False), NO_MODEL)


@tag('desktop')
class EachPlaceGetsOneCredential(_Setup):
    def test_a_box_with_the_proxy_off_gets_the_writers_key_and_no_other(self):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v)
                for other in vm.VENDORS:  # every other credential held too
                    if other.provider != v.provider:
                        vm.give_key(project, other)
                if v.on_server:
                    vm.serve(project, v)
                out, _ = self.box_creds(project, proxy=False)
                if v.on_server:
                    self.assertEqual(
                        (out['endpoint']['base_url'], out['endpoint']['token'],
                         out['endpoint']['wire']), (vm.SERVER, vm.SERVER_KEY, v.wire),
                    )  # fmt: skip
                    self.assertNotIn('anthropic_key', out)
                    self.assertFalse(out.get('provider_keys'))
                elif v.provider == 'anthropic':
                    self.assertEqual(out['anthropic_key'], vm.PROJECT_KEY['anthropic'])
                    self.assertNotIn('provider_keys', out)
                else:
                    self.assertEqual(out['provider_keys'], {v.provider: vm.PROJECT_KEY[v.provider]})
                    self.assertNotIn('anthropic_key', out)

    def test_a_box_behind_the_proxy_gets_a_job_token_for_the_writers_vendor_only(self):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v)
                out, minted = self.box_creds(project, proxy=True)
                self.assertEqual(minted, [v.provider])
                self.assertEqual(out['llm_token'], 'vjt_job')
                self.assertIn(v.provider, out['llm_base_urls'])
                for secret in SECRETS:
                    self.assertNotIn(secret, str(out))
                if v.on_server:
                    self.assertEqual(out['endpoint']['wire'], v.wire)
                    self.assertNotIn('base_url', out['endpoint'])

    def test_this_computer_gets_the_writers_credential_and_no_other(self):
        repo = self._repo()
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v, mode=LOCAL, github=False)
                for other in vm.VENDORS:
                    if other.provider != v.provider:
                        vm.give_key(project, other)
                if v.on_server:
                    vm.serve(project, v)
                host = local_box.attach(project, repo)
                project = Project.objects.get(pk=project.pk)
                out = host_work_api._here(host, project, secret=True)
                self.assertEqual(provider_for(out['setup_model']), v.provider)
                if v.on_server:
                    self.assertEqual((out['endpoint']['token'], out['endpoint']['wire']),
                                     (vm.SERVER_KEY, v.wire))  # fmt: skip
                    self.assertNotIn('anthropic_key', out)
                elif v.provider == 'anthropic':
                    self.assertEqual(out['anthropic_key'], vm.PROJECT_KEY['anthropic'])
                    self.assertNotIn('provider_keys', out)
                else:
                    self.assertEqual(out['provider_keys'], {v.provider: vm.PROJECT_KEY[v.provider]})
                    self.assertNotIn('anthropic_key', out)

    def test_the_environments_key_is_never_handed_out_for_a_project_without_one(self):
        with mock.patch.dict('os.environ', vm.OPERATOR_ENV):
            for v in vm.VENDORS:
                if v.on_server:
                    continue
                with self.subTest(vendor=v.key):
                    out, _ = self.box_creds(vm.make(self.user, v, paid=False), proxy=False)
                    for secret in vm.OPERATOR_ENV.values():
                        self.assertNotIn(secret, str(out))

    def _repo(self):
        import os
        import shutil
        import tempfile

        root = os.path.realpath(tempfile.mkdtemp(prefix='matrix-setup-'))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        with open(os.path.join(root, 'a.txt'), 'w') as f:
            f.write('a\n')
        _git(root, 'init', '-q', '-b', 'main')
        _git(root, 'add', '-A')
        _git(root, 'commit', '-q', '-m', 'first')
        return root
