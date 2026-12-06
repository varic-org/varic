"""Work with no project (`execution`): an agent with no project runs on its "Runs on" box, else
its workspace's default box, in a scratch folder of its own -- and only on a box whose agent
says it can (`projectless`). One with a project keeps running in that project's repo.

    infra/scripts/backend_tests.sh devtools.tests.test_projectless_work
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase, tag
from django.utils import timezone

from .. import agents, agents_box, agents_inbox, execution, host_work, llm_tokens
from ..factories import attach_box, mint_host, mkproject, workspace_for
from ..models import Agent, AgentTurn, HostWork, ProjectCredential, WorkspaceCredential

CAPS = ['projectless']
RUNNING = HostWork.State.RUNNING


def _box(ws, name):
    host, bearer = mint_host(
        ws, name=name, work_kinds=['setup', 'agents'], last_seen_at=timezone.now()
    )
    host.bearer = bearer
    return host


@tag('desktop')
class ProjectlessWorkTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('solo', 's@t.com', 'pw')
        self.ws = workspace_for(self.user)
        self.runs_on, self.default = _box(self.ws, 'runs-on'), _box(self.ws, 'default')
        self.ws.default_box = self.default
        self.ws.save(update_fields=['default_box'])
        WorkspaceCredential.objects.create(
            workspace=self.ws, extra_provider_keys={'openrouter': 'sk-or-ws'}
        )
        self.agent = Agent.objects.create(
            workspace=self.ws, name='Solo', provider='openrouter', model='m', box=self.runs_on
        )

    def turn(self, agent=None):
        agent = Agent.objects.get(pk=(agent or self.agent).pk)
        return agents_inbox.post(agents_inbox.Source.APP, agent=agent, text='hi').turn

    def next_work(self, host, caps='projectless'):
        url = f'/api/devtools/host/next-work/?kinds=agents&protocol=2&caps={caps}'
        return self.client.get(url, HTTP_AUTHORIZATION=f'Bearer {host.bearer}')

    def test_a_turn_is_queued_for_its_workspace_with_no_project(self):
        work = self.turn().work
        self.assertIsNone(work.project_id)
        self.assertEqual(work.workspace_id, self.ws.id)
        self.assertEqual(work.pinned_to_id, self.runs_on.id)

    def test_with_no_runs_on_box_it_goes_to_the_workspace_default(self):
        Agent.objects.filter(pk=self.agent.pk).update(box=None)
        self.agent.refresh_from_db()
        self.assertEqual(self.turn().work.pinned_to_id, self.default.id)

    def test_only_its_box_claims_it(self):
        work = self.turn().work
        self.assertEqual(self.next_work(self.default).status_code, 204)
        r = self.next_work(self.runs_on)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()['work_id'], r.json()['project_id']), (work.id, None))

    def test_a_box_that_does_not_say_projectless_never_claims_it(self):
        self.turn()
        self.assertEqual(self.next_work(self.runs_on, caps='').status_code, 204)
        self.assertIsNone(host_work.claim(self.runs_on, ['agents'], protocol=2))
        self.assertIsNotNone(host_work.claim(self.runs_on, ['agents'], protocol=2, caps=CAPS))

    def test_slots_are_counted_per_box_across_project_and_projectless_work(self):
        project = mkproject(name='P', owner=self.user, workspace=self.ws, execution_mode='cloud')
        attach_box(project, name='p-box')  # its own box: none of this is on it
        for _ in range(host_work.AGENT_SLOTS - 1):
            HostWork.objects.create(project=project, workspace=self.ws, kind='agents',
                                    pinned_to=self.runs_on, host=self.runs_on, state=RUNNING)  # fmt: skip
        HostWork.objects.create(workspace=self.ws, kind='agents', host=self.runs_on, state=RUNNING)
        turn = self.turn()
        self.assertTrue(agents.waits(turn))
        self.assertIsNone(host_work.claim(self.runs_on, ['agents'], protocol=2, caps=CAPS))
        HostWork.objects.filter(state=RUNNING).first().delete()
        self.assertFalse(agents.waits(AgentTurn.objects.get(pk=turn.pk)))
        self.assertEqual(
            host_work.claim(self.runs_on, ['agents'], protocol=2, caps=CAPS).pk, turn.work_id
        )

    def test_the_turn_works_in_a_scratch_folder_and_names_no_repo(self):
        work = self.turn().work
        host_work.claim(self.runs_on, ['agents'], protocol=2, caps=CAPS)
        spec = agents_box.spec(HostWork.objects.get(pk=work.pk))
        self.assertEqual(
            {k: spec[k] for k in ('project_id', 'folder', 'github_repo', 'github_token')},
            {'project_id': None, 'folder': '', 'github_repo': '', 'github_token': ''},
        )
        # The proxy is on: a job token and Varic's URL, never the key (test_agents_place).
        self.assertEqual(spec['login']['provider'], 'openrouter')
        self.assertTrue(spec['login']['llm_token'].startswith('vjt_'))

    def test_with_no_workspace_key_it_stays_queued_no_credential(self):
        work = self.turn().work
        WorkspaceCredential.objects.filter(workspace=self.ws).delete()
        self.assertIsNone(host_work.claim(self.runs_on, ['agents'], protocol=2, caps=CAPS))
        work.refresh_from_db()
        self.assertEqual((work.state, work.error_kind), ('queued', 'no_credential'))
        WorkspaceCredential.objects.create(
            workspace=self.ws, extra_provider_keys={'openrouter': 'sk-or-ws'}
        )
        self.assertEqual(
            host_work.claim(self.runs_on, ['agents'], protocol=2, caps=CAPS).pk, work.pk
        )

    def test_a_projects_key_is_never_spent_by_projectless_work(self):
        project = mkproject(name='P', owner=self.user, workspace=self.ws, execution_mode='cloud')
        ProjectCredential.objects.create(project=project, extra_provider_keys={'openai': 'sk-p'})
        agent = Agent.objects.create(
            workspace=self.ws, name='O', provider='openai', box=self.runs_on
        )
        with self.assertRaisesMessage(ValueError, 'no OpenAI login'):
            self.turn(agent)

    def test_a_turn_with_no_live_box_is_refused(self):
        type(self.runs_on).objects.filter(pk=self.runs_on.pk).update(
            last_seen_at=timezone.now() - timedelta(days=1)
        )
        with self.assertRaises(agents.Conflict):
            self.turn()

    def test_the_sweep_names_a_waiting_unit_whose_box_went_quiet(self):
        work = self.turn().work
        type(self.runs_on).objects.filter(pk=self.runs_on.pk).update(
            last_seen_at=timezone.now() - timedelta(days=1)
        )
        host_work.reclaim()
        work.refresh_from_db()
        self.assertEqual((work.state, work.error_kind), ('queued', 'no_host'))

    def test_a_job_token_names_the_workspace(self):
        work = self.turn().work
        llm_tokens.mint(work, ['anthropic'])
        token = work.llm_tokens.get()
        self.assertEqual((token.project_id, token.workspace_id), (None, self.ws.id))

    def test_project_work_still_runs_on_the_projects_box_in_its_repo(self):
        project = mkproject(name='P', owner=self.user, workspace=self.ws, github_repo='o/r',
                            execution_mode='cloud')  # fmt: skip
        box = attach_box(project, work_kinds=['agents'], last_seen_at=timezone.now())
        ctx = execution.of_project(project)
        self.assertEqual((ctx.workspace, ctx.box, ctx.project), (self.ws, box, project))
        agent = Agent.objects.create(workspace=self.ws, project=project, name='P', provider='openrouter',
                                     model='m', box=self.runs_on)  # fmt: skip
        self.assertEqual(execution.of_agent(agent).box, box)
        work = self.turn(agent).work
        self.assertEqual((work.project_id, work.pinned_to_id), (project.id, None))
        self.assertEqual(host_work.claim(box, ['agents'], protocol=1).pk, work.pk)
        self.assertEqual(agents_box.spec(work)['github_repo'], 'o/r')
