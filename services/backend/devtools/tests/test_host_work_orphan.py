"""A unit of work whose owner is gone -- a project-less job check whose job was deleted -- is
refused, never run acting for nobody (which on this computer reads the signed-out rows for a
tagged workspace's work). The claim answers 204 and the held routes 409; the unit ends FAILED.

    infra/scripts/backend_tests.sh devtools.tests.test_host_work_orphan
"""

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from .. import agents_jobs, host_work
from ..factories import mint_host, workspace_for
from ..models import Agent, AgentTrigger, HostWork


class OrphanedUnitTest(TestCase):
    def setUp(self):
        self.ws = workspace_for(User.objects.create_user('solo', 's@t.com', 'pw'))
        self.box, self.bearer = mint_host(
            self.ws, name='b', work_kinds=['setup', 'agents'], last_seen_at=timezone.now()
        )
        agent = Agent.objects.create(
            workspace=self.ws, name='Solo', provider='openrouter', model='m', box=self.box,
            repos=['acme/web'],
        )  # fmt: skip
        self.job = AgentTrigger.objects.create(
            agent=agent,
            kind='schedule',
            config={
                'check': {
                    'script': 'gh pr checks 7',
                    'reviewed': agents_jobs.reviewed(agent.pk, 'gh pr checks 7'),
                }
            },
        )
        agents_jobs._ask_box(self.job)
        self.auth = {'HTTP_AUTHORIZATION': f'Bearer {self.bearer}'}

    def test_the_claim_refuses_a_unit_whose_job_is_gone(self):
        self.job.delete()
        got = self.client.get(
            '/api/devtools/host/next-work/?kinds=check&protocol=2&caps=projectless', **self.auth
        )
        self.assertEqual(got.status_code, 204, got.content)
        work = HostWork.objects.get(kind=HostWork.Kind.CHECK)
        self.assertEqual((work.state, work.error_kind), (HostWork.State.FAILED, 'orphaned'))

    def test_a_held_unit_whose_job_went_is_409_not_signed_out_credentials(self):
        work = host_work.claim(self.box, ['check'], protocol=2, caps=['projectless'])
        self.job.delete()
        got = self.client.get(f'/api/devtools/host/work/{work.pk}/credential/', **self.auth)
        self.assertEqual(got.status_code, 409, got.content)
        self.assertEqual(HostWork.objects.get(pk=work.pk).state, HostWork.State.FAILED)
