"""A project on this computer, for all five AIs a project can choose (ANY_MODEL_PLAN slice 10):
pressing Run starts a ticket on its chosen AI once that AI's credential is there and refuses
by name until then, the rulebook scan is claimed on the same rule, and the runner beside this
backend is handed that AI's credential and no other. Keys in this process's environment never
stand in for a project's own, and a project that chose nothing is refused on every press.

Run:
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_vendor_matrix_local
"""

import json

from django.test import override_settings, tag

from .. import api, local_box
from .. import vendor_matrix_harness as vm
from ..api.core_harness import NO_MODEL
from ..models import DevToolsTicket, HostWork, Project, ProjectRulebook, RunnerToken
from . import test_runs_here as base


@tag('desktop')
@override_settings(SETUP_CAGE_ENABLED=True)
class _OnThisComputer(base._Here):
    def setUp(self):
        super().setUp()
        vm.environ(self, vm.OPERATOR_ENV)

    def mine(self, vendor, paid=True):
        project = vm.make(self.user, vendor, paid=paid, github=False,
                          name=f'L-{vendor.key if vendor else "none"}-{paid}')  # fmt: skip
        local_box.attach(project, str(self.repo))
        ProjectRulebook.objects.create(project=project, scan_state='pending')
        return Project.objects.get(pk=project.pk)

    def press_run(self, project):
        tid = f'T-{project.pk}'
        DevToolsTicket.objects.create(
            id=tid, type='feature', prerequisites=[], what_to_do='do', acceptance_criteria=[],
            owner=self.user, project=project, status='ready',
        )  # fmt: skip
        return self.client.post(f'/api/devtools/tickets/{tid}/run/?project_id={project.id}')

    def runner_creds(self, project):
        token = RunnerToken.objects.get_or_create(project=project)[0].token
        return self.client.get(
            '/api/devtools/runner/credentials/', HTTP_AUTHORIZATION=f'Bearer {token}'
        )


class RunsOnTheChosenAI(_OnThisComputer):
    def test_paid_run_starts_and_the_scan_is_claimable(self):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project = self.mine(v)
                self.assertTrue(local_box.runs_here(project))
                self.assertTrue(api._credentials_valid(project))
                res = self.press_run(project)
                self.assertLess(res.status_code, 300, res.content)
                self.assertTrue(api.scan_claimable(project))
                scan = self.next_scan(project)
                self.assertEqual(scan.status_code, 200, scan.content)
                # A worker runs one scan at a time: this one ends before the next vendor's.
                HostWork.objects.filter(pk=scan.json()['work_id']).update(state='done')

    def test_unpaid_run_is_refused_and_the_scan_waits(self):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project = self.mine(v, paid=False)
                self.assertFalse(api._credentials_valid(project))
                res = self.press_run(project)
                self.assertGreaterEqual(res.status_code, 400, res.content)
                if v.provider != 'anthropic':
                    self.assertNotIn('Claude', json.dumps(res.json()))
                self.assertFalse(api.scan_claimable(project))
                self.assertEqual(self.next_scan(project).status_code, 204)

    def test_the_runner_beside_it_gets_that_ais_credential_and_no_other(self):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project = self.mine(v)
                for other in vm.VENDORS:
                    if other.provider != v.provider:
                        vm.give_key(project, other)
                if v.on_server:
                    vm.serve(project, v)
                body = self.runner_creds(project).json()
                env_keys = set(vm.OPERATOR_ENV.values())
                self.assertFalse(env_keys & set(json.dumps(body).split('"')))
                if v.on_server:
                    self.assertEqual((body['endpoint']['token'], body['endpoint']['wire']),
                                     (vm.SERVER_KEY, v.wire))  # fmt: skip
                else:
                    self.assertEqual(body['provider_keys'].get(v.provider),
                                     vm.PROJECT_KEY[v.provider])  # fmt: skip
                    self.assertEqual(body['endpoint'], {})

    def test_the_environments_keys_are_never_handed_to_the_runner(self):
        for v in vm.VENDORS:
            if v.on_server:
                continue
            with self.subTest(vendor=v.key):
                res = self.runner_creds(self.mine(v, paid=False))
                for secret in vm.OPERATOR_ENV.values():
                    self.assertNotIn(secret.encode(), res.content)


class AWorkspaceKeyPays(_OnThisComputer):
    def test_a_project_on_its_workspaces_openai_key_runs_and_its_scan_is_claimed(self):
        """R635: the key "Only me · this computer" saved pays for a project on the workspace's AI."""
        project = vm.on_workspace_key(self.mine(vm.BY_KEY['openai'], paid=False), 'openai')
        self.assertTrue(api._credentials_valid(project))
        self.assertTrue(api.scan_claimable(project))
        self.assertEqual(self.next_scan(project).status_code, 200)


class NothingChosenOnThisComputer(_OnThisComputer):
    def test_every_press_is_refused_by_name_and_no_scan_is_claimed(self):
        project = self.mine(None, paid=False)
        self.assertIsNone(api._harness_config(project))
        res = self.press_run(project)
        self.assertEqual((res.status_code, res.json()['detail']), (409, NO_MODEL))
        setup = self.client.post(
            f'/api/devtools/setup/capture/?project_id={project.id}',
            data=json.dumps({}),
            content_type='application/json',
        )
        self.assertEqual(setup.json()['detail'], NO_MODEL)
        self.assertEqual(self.next_scan(project).status_code, 204)
