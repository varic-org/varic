"""Work with no project, continued (`test_projectless_work`): the router, a job's check, the
proxy's rate bucket, the queue a saved agent leaves alone, and whose tag decides the team step.

    infra/scripts/backend_tests.sh devtools.tests.test_projectless_work_2
"""

from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from .. import (
    agents,
    agents_jobs,
    agents_login,
    agents_router,
    execution,
    host_work,
    llm_tokens,
)
from ..factories import attach_box, mint_host, mkproject, workspace_for
from ..host_work_gate import credential_missing
from ..host_work_words import team_offline
from ..models import (
    Agent,
    AgentTrigger,
    AgentTurn,
    HostWork,
    JobLlmToken,
    WorkerHost,
    WorkspaceCredential,
)


def reviewed(agent, script):
    return {'script': script, 'reviewed': agents_jobs.reviewed(agent.pk, script)}


ROUTES = [{'agent_id': 1, 'name': 'Helper', 'description': 'everything'}]


class Answer:
    status_code = 200

    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


@tag('desktop')
class ProjectlessWorkTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('solo', 's@t.com', 'pw')
        self.ws = workspace_for(self.user)
        self.box, self.bearer = mint_host(
            self.ws, name='b', work_kinds=['setup', 'agents'], last_seen_at=timezone.now()
        )
        self.agent = Agent.objects.create(
            workspace=self.ws, name='Solo', provider='openrouter', model='m', box=self.box,
            repos=['acme/web'],
        )  # fmt: skip

    def keys(self, **keys):
        WorkspaceCredential.objects.update_or_create(
            workspace=self.ws, defaults={'extra_provider_keys': keys}
        )

    def test_the_router_decides_with_the_workspace_s_decision_key(self):
        self.keys(openrouter='sk-or-ws')
        jev = {'answers': {'pick': {'choice': '1. Helper', 'confidence': 0.9}}}
        with mock.patch('requests.post', return_value=Answer(jev)):
            got = agents_router.classify(self.agent, {'routes': ROUTES}, 'hi')
        self.assertEqual((got['via'], got['agent_id']), ('openrouter-decisions', 1))

    def test_the_router_with_no_login_names_the_agent(self):
        with self.assertRaisesMessage(ValueError, 'Agent "Solo" has no key for its router'):
            agents_router.classify(self.agent, {'routes': ROUTES}, 'hi')

    def test_a_job_check_gets_the_workspace_github_and_the_agent_s_repo(self):
        mkproject(name='Web', owner=self.user, workspace=self.ws, github_repo='acme/web')  # R615
        job = AgentTrigger.objects.create(agent=self.agent, kind='schedule',
                                          config={'check': reviewed(self.agent, 'gh pr checks 7')})  # fmt: skip
        agents_jobs._ask_box(job)
        work = host_work.claim(self.box, ['check'], protocol=2, caps=['projectless'])
        self.assertEqual(work.kind, HostWork.Kind.CHECK)
        with mock.patch('devtools.credresolve.github_token_for', return_value='ghp_ws') as gh:
            got = self.client.get(f'/api/devtools/host/work/{work.pk}/credential/',
                                  HTTP_AUTHORIZATION=f'Bearer {self.bearer}')  # fmt: skip
        self.assertEqual(got.status_code, 200, got.content)
        body = got.json()
        self.assertEqual(
            (body['project_id'], body['github_token'], body['github_repo']),
            (None, 'ghp_ws', 'acme/web'),
        )
        self.assertEqual(gh.call_args.kwargs['workspace'], self.ws)

    def test_a_job_check_of_an_agent_with_no_repo_gets_no_github(self):
        self.agent.repos = []
        self.agent.save(update_fields=['repos'])
        job = AgentTrigger.objects.create(agent=self.agent, kind='schedule',
                                          config={'check': reviewed(self.agent, 'gh repo list')})  # fmt: skip
        agents_jobs._ask_box(job)
        work = host_work.claim(self.box, ['check'], protocol=2, caps=['projectless'])
        with mock.patch('devtools.credresolve.github_token_for', return_value='ghp_ws'):
            got = self.client.get(f'/api/devtools/host/work/{work.pk}/credential/',
                                  HTTP_AUTHORIZATION=f'Bearer {self.bearer}')  # fmt: skip
        self.assertEqual(got.status_code, 200, got.content)
        self.assertEqual((got.json()['github_token'], got.json()['github_repo']), ('', ''))

    def test_project_less_jobs_of_two_workspaces_keep_their_own_rate_bucket(self):
        other = workspace_for(User.objects.create_user('two', 't@t.com', 'pw'))
        job = JobLlmToken.Kind.JOB
        a, b = (JobLlmToken(kind=job, project_id=None, workspace_id=w.id) for w in (self.ws, other))
        self.assertNotEqual(llm_tokens.bucket_key(a), llm_tokens.bucket_key(b))
        self.assertEqual(llm_tokens.bucket_key(a), f'w{self.ws.id}')

    def test_saving_a_project_agent_never_pins_its_queued_work(self):
        project = mkproject(name='P', owner=self.user, workspace=self.ws, execution_mode='cloud')
        attach_box(project, name='p-box', work_kinds=['agents'], last_seen_at=timezone.now())
        agent = Agent.objects.create(
            workspace=self.ws, project=project, name='InP', provider='openrouter', model='m'
        )
        turn = AgentTurn.objects.create(agent=agent, session=1, prompt='hi')
        turn.work = HostWork.objects.create(project=project, workspace=self.ws, kind='agents')
        turn.save(update_fields=['work'])
        agents.update(agent, {'box_id': None, 'instructions': 'typo fixed'})
        turn.work.refresh_from_db()
        self.assertIsNone(turn.work.pinned_to_id)

    def test_the_agent_list_reads_no_workspace_box_for_a_project_less_agent(self):
        Agent.objects.filter(pk=self.agent.pk).update(box=None)
        self.agent.refresh_from_db()
        with mock.patch.object(execution, '_workspace_box') as probe:
            self.assertEqual(agents.agent_out(self.agent)['workdir'], '')
        probe.assert_not_called()

    def test_a_url_check_of_an_agent_on_this_computer_may_read_localhost(self):
        WorkerHost.objects.filter(pk=self.box.pk).update(this_computer=True)
        self.agent.refresh_from_db()
        resp = mock.MagicMock(status_code=200)
        resp.raw.read.return_value = b'ok'
        resp.__enter__.return_value = resp
        with mock.patch('requests.get', return_value=resp):
            self.assertEqual(agents_jobs._read(self.agent, {'url': 'http://localhost:3000/'}), 'ok')

    def test_a_key_name_outside_the_registry_is_not_offered(self):
        self.keys(openrouter='sk-or-ws', mistral='k')
        offered = [p['id'] for p in agents_login.available(execution.of_agent(self.agent))]
        self.assertIn('openrouter', offered)
        self.assertNotIn('mistral', offered)

    @override_settings(VARIC_HOST_TOKEN='vht_x')
    def test_an_untagged_agent_s_missing_login_is_not_blamed_on_the_team(self):
        link = SimpleNamespace(token=None, workspace_id=7, workspace_name='Acme')
        turn = AgentTurn.objects.create(agent=self.agent, session=1, prompt='hi')
        work = HostWork.objects.create(workspace=self.ws, kind='agents',
                                       params={'turn_id': turn.pk})  # fmt: skip
        with (
            mock.patch('devtools.team_link.of', lambda tag: link if tag == 7 else None),
            mock.patch('devtools.host_work_gate._missing', return_value='no login here'),
        ):
            self.assertEqual(credential_missing(work), 'no login here')
            Agent.objects.filter(pk=self.agent.pk).update(cloud_workspace_id=7)
            self.assertEqual(credential_missing(HostWork.objects.get(pk=work.pk)),
                             team_offline('Acme'))  # fmt: skip
