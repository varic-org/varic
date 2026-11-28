"""An agent's queued work follows the agent: off a deleted project when it is kept ('detach'),
and onto its new "Runs on" box -- its jobs' checks too. A check no box can claim never blocks
the next one.

    infra/scripts/backend_tests.sh devtools.tests.test_workspace_agents_2
"""

from unittest import mock

from django.test import tag

from .. import agents_github, agents_jobs, execution
from ..factories import mkproject
from ..models import Agent, AgentTrigger, AgentTurn, HostWork
from .test_workspace_agents import Case, _box


def _turn(agent, state=HostWork.State.QUEUED, status=AgentTurn.Status.QUEUED):
    ctx = execution.of_agent(agent)
    work = execution.enqueue(ctx, kind=HostWork.Kind.AGENTS, params={})
    HostWork.objects.filter(pk=work.pk).update(state=state)
    return AgentTurn.objects.create(agent=agent, session=1, prompt='hi', status=status, work=work)


def _job(agent):
    return AgentTrigger.objects.create(
        agent=agent,
        kind=AgentTrigger.Kind.SCHEDULE,
        config={
            'check': {'script': 'echo hi', 'reviewed': agents_jobs.reviewed(agent.pk, 'echo hi')}
        },
    )


@tag('desktop')
class DetachMovesTheQueuedWorkTests(Case):
    def setUp(self):
        super().setUp()
        self.box = _box(self.ws, 'default')
        self.ws.default_box = self.box
        self.ws.save(update_fields=['default_box'])
        self.project = mkproject(name='P', owner=self.user, execution_mode='cloud')
        self.agent = Agent.objects.get(pk=self.create(project_id=self.project.id).json()['id'])
        self.url = f'/api/devtools/projects/{self.project.id}/'

    def test_a_queued_unit_survives_with_no_project_on_the_agents_box(self):
        work = _turn(self.agent).work
        self.assertEqual(work.project_id, self.project.id)
        self.assertEqual(self.client.delete(self.url + '?agents=detach').status_code, 204)
        work.refresh_from_db()
        self.assertEqual(work.state, HostWork.State.QUEUED)
        self.assertFalse(work.cancel_requested)
        self.assertEqual((work.project_id, work.workspace_id), (None, self.ws.id))
        self.assertEqual(work.pinned_to_id, self.box.id)
        ctx = execution.of_work(work)
        self.assertIsNone(ctx.project, 'never the deleted project: no repo, no GitHub token')
        self.assertEqual(ctx.box, self.box)

    def test_a_detached_agent_keeps_the_project_s_repo_and_its_own(self):
        own = Agent.objects.get(pk=self.create(name='Own', project_id=self.project.id).json()['id'])
        Agent.objects.filter(pk=own.pk).update(repos=['acme/api'])
        self.project.github_repo = 'acme/web'
        self.project.save(update_fields=['github_repo'])
        self.assertEqual(self.client.delete(self.url + '?agents=detach').status_code, 204)
        self.assertEqual(agents_github.repos(Agent.objects.get(pk=self.agent.pk)), ['acme/web'])
        self.assertEqual(agents_github.repos(Agent.objects.get(pk=own.pk)), ['acme/api'])

    def test_a_running_turn_refuses_the_detach_and_moves_nothing(self):
        work = _turn(self.agent, HostWork.State.RUNNING, AgentTurn.Status.RUNNING).work
        r = self.client.delete(self.url + '?agents=detach')
        self.assertEqual(r.status_code, 409, r.content)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.project_id, self.project.id)
        self.project.refresh_from_db()
        self.assertIsNone(self.project.deleted_at)
        work.refresh_from_db()
        self.assertFalse(work.cancel_requested)


@tag('desktop')
class ChecksFollowTheAgentTests(Case):
    def setUp(self):
        super().setUp()
        self.a, self.b = _box(self.ws, 'a'), _box(self.ws, 'b')
        self.agent = Agent.objects.get(pk=self.create(box_id=self.a.id).json()['id'])
        self.job = _job(self.agent)

    def _checks(self):
        return HostWork.objects.filter(kind=HostWork.Kind.CHECK, params__job=self.job.pk)

    def test_changing_runs_on_moves_a_queued_check(self):
        agents_jobs._ask_box(self.job)
        self.assertEqual(self._checks().get().pinned_to_id, self.a.id)
        self.patch(f'/api/agents/{self.agent.id}/', {'box_id': self.b.id})
        self.assertEqual(self._checks().get().pinned_to_id, self.b.id)

    def test_with_no_box_to_run_on_no_unit_blocks_the_next_check(self):
        Agent.objects.filter(pk=self.agent.pk).update(box=None)
        self.job.refresh_from_db()
        with mock.patch.object(execution, '_workspace_box', return_value=None):
            agents_jobs._ask_box(self.job)
        self.assertFalse(self._checks().exists())
        self.ws.default_box = self.b
        self.ws.save(update_fields=['default_box'])
        self.job.refresh_from_db()
        agents_jobs._ask_box(self.job)
        self.assertEqual(self._checks().get().pinned_to_id, self.b.id)

    def test_a_check_stranded_with_no_box_goes_to_the_box_it_has_now(self):
        stranded = HostWork.objects.create(
            project=None, workspace=self.ws, pinned_to=None, kind=HostWork.Kind.CHECK,
            params={'job': self.job.pk, 'script': 'echo hi'},
        )  # fmt: skip
        agents_jobs._ask_box(self.job)
        self.assertEqual(list(self._checks()), [stranded])
        stranded.refresh_from_db()
        self.assertEqual(stranded.pinned_to_id, self.a.id)
