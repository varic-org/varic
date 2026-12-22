"""Which model, which credential, may it run — asked of all five AIs a project can choose
(ANY_MODEL_PLAN slice 10): Claude, ChatGPT, Gemini, and the user's own server on either wire.

For each one, on a hosted project:
  * the harness resolves every role onto THAT vendor, and a second vendor's key beside it
    moves nothing (a pin beats presence);
  * the credential gates (`_credentials_valid`, `scan_claimable`, the claim) pass on its own
    credential and on nothing else — a server model only once it passed Test server;
  * the runner claim hands out that vendor's model and that vendor's credential alone, the
    server on the wire its connect found.

Run:
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_vendor_matrix_gates
"""

from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from credentials_core.urlguard import agent_url

from .. import api
from .. import vendor_matrix_harness as vm
from ..factories import _PRIMARY_KEY, _anthropic_ok, _gh_ok, builtin_harness
from ..model_catalog_gen import provider_for
from ..models import DevToolsTicket, Project, Run, RunnerToken


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY, CREDENTIAL_RUN_GATE_ENFORCED=True)
class _Matrix(TestCase):
    def setUp(self):
        for name, verdict in (
            ('devtools.code_hosts.github.repo_access', _gh_ok()),
            ('_validate_anthropic_key', _anthropic_ok()),
        ):
            patcher = patch(name if '.' in name else f'devtools.api.{name}', return_value=verdict)
            patcher.start()
            self.addCleanup(patcher.stop)
        vm.resolve_dns(self)
        self.user = User.objects.create_user('matrix', 'matrix@example.com', 'pw')
        self.client.force_login(self.user)

    def roles(self, project) -> dict:
        cfg = api._harness_config(project)
        return {
            'worker': cfg['worker_model'],
            'review': cfg['review_model'],
            **{f'agent:{k}': m for k, m in cfg['agent_models'].items()},
            'scan': api._scan_agent_models(project)['auditor'],
        }

    def claim(self, project, path='/api/devtools/runner/next-job/'):
        token = RunnerToken.objects.get_or_create(project=project)[0].token
        return self.client.get(path, HTTP_AUTHORIZATION=f'Bearer {token}')

    def creds(self, project):
        token = RunnerToken.objects.get_or_create(project=project)[0].token
        return self.client.get(
            '/api/devtools/runner/credentials/', HTTP_AUTHORIZATION=f'Bearer {token}'
        )

    def queue(self, project, tid):
        return DevToolsTicket.objects.create(
            id=tid, project=project, owner=project.owner, status='queued', what_to_do='do',
            acceptance_criteria='ac',
        )  # fmt: skip


@tag('desktop')
class EveryRoleIsTheChosenVendor(_Matrix):
    def test_every_role_resolves_onto_the_chosen_vendor(self):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v)
                roles = self.roles(project)
                self.assertEqual({r: provider_for(m) for r, m in roles.items()},
                                 dict.fromkeys(roles, v.provider), roles)  # fmt: skip
                self.assertEqual(api._harness_providers(project), {v.provider})

    def test_the_writer_is_mid_and_the_reviewer_best_on_a_vendor_and_the_server_model_on_a_server(
        self,
    ):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                cfg = api._harness_config(vm.make(self.user, v))
                self.assertEqual(
                    (cfg['worker_model'], cfg['review_model']), (v.model('mid'), v.model('best'))
                )

    def test_a_second_vendors_credential_beside_it_moves_nothing(self):
        """Every other credential stored too: the choice still decides, never the key list."""
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v)
                for other in vm.VENDORS:
                    if other.provider != v.provider:
                        vm.give_key(project, other)
                if v.on_server:
                    vm.serve(project, v)  # an other-wire `serve` must not have replaced its own
                project = Project.objects.get(pk=project.pk)
                self.assertEqual(api._harness_providers(project), {v.provider})
                self.assertEqual({provider_for(m) for m in self.roles(project).values()},
                                 {v.provider})  # fmt: skip


@tag('desktop')
class TheGatesPassOnItsOwnCredentialOnly(_Matrix):
    def test_its_own_credential_opens_every_gate(self):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v)
                self.assertTrue(api._credentials_valid(project))
                self.assertTrue(api.scan_claimable(project))
                self.assertEqual(
                    (api._ticket_refusal(project), api._scan_refusal(project)), ('', '')
                )

    def test_without_its_credential_every_gate_waits_and_none_says_no_model(self):
        """A chosen AI with its key missing is not "no model": the gates wait, the refusals
        that would say "choose an AI" stay silent."""
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v, paid=False)
                self.assertFalse(api._credentials_valid(project))
                self.assertFalse(api.scan_claimable(project))
                self.assertEqual(
                    (api._ticket_refusal(project), api._scan_refusal(project)), ('', '')
                )

    def test_a_key_held_by_its_workspace_opens_every_gate(self):
        """R635: a project on its workspace's AI runs on the workspace's key."""
        project = vm.on_workspace_key(vm.make(self.user, vm.BY_KEY['openai'], paid=False), 'openai')
        self.assertTrue(api._credentials_valid(project))
        self.assertTrue(api.scan_claimable(project))

    def test_every_other_vendors_credential_does_not_stand_in_for_its_own(self):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v, paid=False)
                for other in vm.VENDORS:
                    if other.provider != v.provider:
                        vm.give_key(project, other)
                project = Project.objects.get(pk=project.pk)
                if v.on_server:
                    # The other-wire row stored a server too: take it away again.
                    cred = project.credential
                    cred.endpoint = {}
                    cred.save()
                    project = Project.objects.get(pk=project.pk)
                self.assertFalse(api._credentials_valid(project))
                self.assertFalse(api.scan_claimable(project))

    def test_a_server_model_runs_only_once_it_passed_test_server(self):
        for v in (vm.BY_KEY['endpoint-chat'], vm.BY_KEY['endpoint-messages']):
            for verdict, ok in (('ready', True), ('ready_with_warnings', True),
                                ('not_ready', False), ('', False)):  # fmt: skip
                with self.subTest(vendor=v.key, verdict=verdict):
                    project = vm.make(self.user, v, paid=False)
                    vm.serve(project, v, verdict=verdict)
                    project = Project.objects.get(pk=project.pk)
                    self.assertIs(api._credentials_valid(project), ok)
                    self.assertIs(api.scan_claimable(project), ok)

    def test_another_model_passing_on_the_same_server_does_not_count(self):
        for v in (vm.BY_KEY['endpoint-chat'], vm.BY_KEY['endpoint-messages']):
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v, paid=False)
                vm.serve(project, v, checks={'v': 2, 'models': {'other:1b': {'verdict': 'ready'}}})
                self.assertFalse(api._credentials_valid(Project.objects.get(pk=project.pk)))

    def test_a_hosted_project_without_github_waits_on_every_vendor(self):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v, github=False)
                self.assertFalse(api._credentials_valid(project))
                self.assertFalse(api.scan_claimable(project))


@tag('desktop')
class TheClaimCarriesTheChosenVendor(_Matrix):
    def test_a_paid_project_is_claimed_on_its_vendors_models(self):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                # One run in flight per person: each vendor's project is someone else's.
                owner = User.objects.create_user(f'claim-{v.key}')
                project = vm.make(owner, v)
                self.queue(project, f'T-{v.key}')
                res = self.claim(project)
                self.assertEqual(res.status_code, 200, res.content)
                harness = Run.objects.get(project=project).harness_config
                self.assertEqual(provider_for(harness['worker_model']), v.provider)
                self.assertEqual(provider_for(harness['review_model']), v.provider)

    def test_an_unpaid_project_is_not_claimed_and_its_ticket_stays_queued(self):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v, paid=False)
                ticket = self.queue(project, f'U-{v.key}')
                for path in ('/api/devtools/runner/next-job/', '/api/devtools/runner/next-job-v2/'):
                    self.assertEqual(self.claim(project, path).status_code, 204)
                ticket.refresh_from_db()
                self.assertEqual(ticket.status, 'queued')
                self.assertFalse(Run.objects.filter(project=project).exists())

    def test_the_runner_is_handed_its_vendors_credential_and_no_other(self):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v)
                res = self.creds(project)
                self.assertEqual(res.status_code, 200, res.content)
                body = res.json()
                if v.on_server:
                    self.assertEqual(body['provider_keys'], {})
                    self.assertIsNone(body['anthropic_key'])
                    self.assertEqual(
                        (body['endpoint']['base_url'], body['endpoint']['token'],
                         body['endpoint']['wire']),
                        (agent_url(vm.SERVER, v.wire)[0], vm.SERVER_KEY, v.wire),
                    )  # fmt: skip
                else:
                    self.assertEqual(
                        body['provider_keys'], {v.provider: vm.PROJECT_KEY[v.provider]}
                    )
                    self.assertEqual(body['endpoint'], {})

    def test_the_server_is_never_handed_out_for_a_model_that_is_not_on_it(self):
        """A Claude project that also stored a server: the runner gets no server address."""
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                if v.on_server:
                    continue
                project = vm.make(self.user, v)
                vm.serve(project, vm.BY_KEY['endpoint-chat'])
                self.assertEqual(self.creds(project).json()['endpoint'], {})


@tag('desktop')
class ATierBuiltInFollowsTheProjectsServer(_Matrix):
    def test_quick_fix_on_a_server_only_project_never_names_claude(self):
        """`quick_fix` is a tier built-in, resolved against whatever the project connected:
        a project whose only AI is its own server runs every role on the server's model,
        and its checklist never asks a My model user to connect Anthropic."""
        for v in (vm.BY_KEY['endpoint-chat'], vm.BY_KEY['endpoint-messages']):
            with self.subTest(vendor=v.key):
                project = vm.make(self.user, v)
                project.harness = builtin_harness('quick_fix')
                project.save()
                self.assertNotIn('anthropic', api._harness_providers(project))
                cfg = api._harness_config(project)
                self.assertEqual((cfg['worker_model'], cfg['review_model']), (vm.OWN, vm.OWN))
                self.assertEqual(set(cfg['agent_models'].values()), {vm.OWN})


@tag('desktop')
class NothingChosenRunsNothing(_Matrix):
    def test_a_project_with_no_ai_chosen_refuses_whatever_keys_it_holds(self):
        """R577: no AI chosen is nothing selected. Keys for every hosted vendor and a tested
        server stored beside them pick nothing for it — never Claude by precedence."""
        project = vm.make(self.user, None)
        for v in vm.VENDORS[:4]:
            vm.give_key(project, v)
        project = Project.objects.get(pk=project.pk)
        self.assertIsNone(api._harness_config(project))
        self.assertEqual(api._harness_providers(project), set())
        self.assertFalse(api._credentials_valid(project))
        self.assertFalse(api.scan_claimable(project))
        self.queue(project, 'T-none')
        self.assertEqual(self.claim(project).status_code, 204)
