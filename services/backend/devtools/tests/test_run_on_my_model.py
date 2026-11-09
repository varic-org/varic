"""A ticket run on a project whose AI is My model, saved the way the wizard saves it.

infra/scripts/backend_tests.sh devtools.tests.test_run_on_my_model
"""

import json
from unittest import mock

from django.test import tag

from credentials_core.checks.fake_servers_harness import FakeServer

from ..endpoint_checks_harness import finished_run, public_dns
from ..models import DevToolsHarness, DevToolsTicket, ProjectRulebook
from . import test_runs_here as base

SERVER = 'https://gpu-01.acme.example'


@tag('desktop')
class RunOnMyModel(base._Here):
    def setUp(self):
        super().setUp()
        dns = mock.patch('socket.getaddrinfo', side_effect=public_dns)
        dns.start()
        self.addCleanup(dns.stop)

    def test_run_is_not_blocked_once_the_model_passed_test_server(self):
        run = finished_run(
            self.user, self.project, base_url=SERVER, token='k', model='',
            fake=FakeServer(models=('qwen3:8b',)),
        )  # fmt: skip
        res = self.client.put(
            f'/api/devtools/projects/{self.project.id}/endpoint/',
            data=json.dumps({'base_url': SERVER, 'token': 'k', 'model': '', 'check_run_id': str(run.pk)}),
            content_type='application/json',
        )  # fmt: skip
        self.assertEqual(res.status_code, 200, res.content)
        model = f'endpoint/{run.tested_model}'
        self.project.harness = DevToolsHarness.objects.create(
            id='zz-q', name='Q', owner=self.user, worker_model=model, review_model=model,
            agent_models={p: model for p in ('sherlock', 'architect', 'bughunter', 'auditor')},
        )  # fmt: skip
        self.project.save()
        ProjectRulebook.objects.get_or_create(project=self.project)
        DevToolsTicket.objects.create(
            id='T-1', type='feature', prerequisites=[], what_to_do='x', acceptance_criteria=[],
            owner=self.user, project=self.project, status='ready',
        )  # fmt: skip
        res = self.client.post(f'/api/devtools/tickets/T-1/run/?project_id={self.project.id}')
        self.assertNotEqual(res.status_code, 403, res.content)
