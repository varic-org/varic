"""A job's check script for an agent IN a project (`host_work._check_credential`): GitHub as
that agent's `github` tool acts -- the project's token, and the agent's own repo before the
project's -- and on the Varic server only for repos of its workspace's projects (R615): the
workspace's GitHub is the team's, and the check is member-written shell. `test_host_work` covers only a check whose job is gone; `test_projectless_work_2` an
agent with no project.

    infra/scripts/backend_tests.sh devtools.tests.test_host_work_check_agent
"""

from unittest import mock

from django.test import override_settings

from devtools import host_work as hw
from devtools.factories import mkproject
from devtools.models import Agent, AgentTrigger, HostWork, Project, WorkerHost

from .test_host_work import HostWorkTestCase, _credential


class ProjectAgentCheckTest(HostWorkTestCase):
    def credential(self, repos):
        agent = Agent.objects.create(
            workspace=self.project.workspace, project=self.project, name='Triage',
            provider='anthropic', model='m', box=self.host, repos=repos,
        )  # fmt: skip
        job = AgentTrigger.objects.create(
            agent=agent, kind='schedule', config={'check': {'script': 'gh pr checks 7'}}
        )
        work = hw.enqueue(
            self.project, kind=HostWork.Kind.CHECK, params={'job': job.pk, 'script': 'x'}
        )
        WorkerHost.objects.filter(pk=self.host.pk).update(work_kinds=['agents'])
        self.assertEqual(self._claim(kinds='check').status_code, 200)
        with mock.patch('devtools.credresolve.github_token_for', return_value='ghp_p') as gh:
            got = self.client.get(
                _credential(work.pk), HTTP_AUTHORIZATION=f'Bearer {self.host.bearer}'
            )
        self.assertEqual(got.status_code, 200, got.content)
        if got.json()['github_token']:  # the project's GitHub, through its own context
            self.assertEqual(gh.call_args.args[0], self.project)
        return got.json()

    def test_an_agent_with_no_repo_of_its_own_checks_its_project_s(self):
        body = self.credential([])
        self.assertEqual((body['github_token'], body['github_repo']), ('ghp_p', 'o/acme'))

    def test_an_agent_s_own_repo_wins_over_its_project_s(self):
        mkproject(name='Other', owner=self.project.owner, workspace=self.project.workspace,
                  github_repo='O/Other')  # fmt: skip
        body = self.credential(['o/other'])
        self.assertEqual((body['github_token'], body['github_repo']), ('ghp_p', 'o/other'))

    @override_settings(BOX_RPC_TRANSPORT='redis')  # the Varic server: its GitHub is the team's
    def test_a_repo_no_project_of_the_workspace_names_gets_no_github(self):
        from django.contrib.auth.models import User

        mkproject(name='Elsewhere', owner=User.objects.create(username='teammate'),
                  github_repo='teammate-org/private')  # fmt: skip  # another workspace's
        body = self.credential(['o/acme', 'teammate-org/private'])
        self.assertEqual((body['github_token'], body['github_repo']), ('', ''))

    @override_settings(BOX_RPC_TRANSPORT='redis')
    def test_a_deleted_project_s_repo_is_not_the_team_s_any_more(self):
        from django.utils import timezone

        Project.objects.filter(pk=self.project.pk).update(deleted_at=timezone.now())
        body = self.credential(['o/acme'])
        self.assertEqual(body['github_token'], '')
