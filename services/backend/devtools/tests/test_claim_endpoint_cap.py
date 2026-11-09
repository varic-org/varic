"""A ticket whose AI is on the project's own server goes only to a runner that has pi (S9).

A runner advertises `endpoint` in `?caps=` when pi is installed; an older one, or one without
pi, would refuse the model on every claim. The lane is withheld from it with a sentence in the
log, the way a user-owned branch is withheld from a runner without `user-branch`.

Run: infra/scripts/backend_tests.sh devtools.tests.test_claim_endpoint_cap
"""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, tag

from .. import api, ticket_claimability
from ..factories import mkproject
from ..models import DevToolsHarness, DevToolsTicket, ProjectCredential, Run, RunSession

OWN = 'endpoint/qwen3:8b'


class _Case(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('cap_user', 'cap@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        DevToolsTicket.objects.create(
            id='T-1',
            agent='',
            type='feature',
            status='queued',
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
        )
        for name, value in (('_ticket_refusal', ''), ('_run_gate_enforced', False)):
            patch = mock.patch.object(api, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)

    def _pick(self, worker, review, caps):
        self.project.harness = DevToolsHarness.objects.create(
            id=f'zz-{len(caps)}-{worker[:3]}-{review[:3]}',
            name='zz',
            owner=self.user,
            worker_model=worker,
            review_model=review,
        )
        self.project.save(update_fields=['harness'])
        return ticket_claimability.pick_lane(self.project, caps)


@tag('desktop')
class OwnServerClaimTest(_Case):
    def test_a_runner_without_pi_is_not_handed_an_own_server_ticket(self):
        with self.assertLogs('varic.devtools', level='WARNING') as said:
            self.assertIsNone(self._pick(OWN, OWN, {'user-branch'}))
        self.assertIn('own server', ' '.join(said.output))

    def test_one_role_on_the_server_is_enough_to_withhold(self):
        self.assertIsNone(self._pick('claude-sonnet-4-6', OWN, {'user-branch'}))

    def test_a_runner_with_pi_claims_it(self):
        self.assertIsNotNone(self._pick(OWN, OWN, {'user-branch', 'endpoint'}))

    def test_a_vendor_model_needs_no_pi(self):
        self.assertIsNotNone(self._pick('claude-sonnet-4-6', 'gpt-5.6-sol', {'user-branch'}))


@tag('desktop')
class OwnServerOneRunAcrossWorkstreams(_Case):
    """A self-hosted server serves one run at a time ACROSS workstreams, as within a batch
    (`runner/own_server.py`); VARIC_OWN_SERVER_CONCURRENCY raises it. Hosted models run a
    workstream each, at once."""

    def setUp(self):
        super().setUp()
        busy, free = (
            RunSession.objects.create(
                owner=self.user,
                project=self.project,
                name=n,
                auto_close=False,
                status=RunSession.Status.ACTIVE,
                base_branch=f'runner/{n}',
            )  # fmt: skip
            for n in ('busy', 'free')
        )
        Run.objects.create(owner=self.user, project=self.project, session=busy,
                           status=Run.Status.RUNNING)  # fmt: skip
        DevToolsTicket.objects.filter(id='T-1').update(stream=free)
        self.free = free

    def _lane(self, model, env=None):
        with mock.patch.dict('os.environ', env or {}):
            picked = self._pick(model, model, {'user-branch', 'endpoint'})
        return picked and picked[0]

    def test_a_second_workstream_waits_for_the_own_server(self):
        self.assertIsNone(self._lane(OWN))

    def test_the_cap_can_be_raised_for_a_server_that_serves_in_parallel(self):
        self.assertEqual(self._lane(OWN, {'VARIC_OWN_SERVER_CONCURRENCY': '2'}), self.free.id)

    def test_hosted_models_run_two_workstreams_at_once(self):
        self.assertEqual(self._lane('claude-sonnet-4-6'), self.free.id)


@tag('desktop')
class OwnServerOneRunPerServer(_Case):
    """The one-at-a-time is per SERVER: another project's run on the same server takes the
    turn; a run on a different server does not."""

    def _serve(self, project, url):
        cred, _ = ProjectCredential.objects.get_or_create(project=project)
        cred.endpoint = {'base_url': url, 'auth_token': 't', 'models': ['qwen3:8b']}
        cred.save()

    def _other_running_on(self, url):
        other = mkproject(name='Y', github_repo='o/y', owner=self.user)
        other.harness = DevToolsHarness.objects.create(
            id='zz-other', name='zz', owner=self.user, worker_model=OWN, review_model=OWN
        )
        other.save(update_fields=['harness'])
        self._serve(other, url)
        Run.objects.create(owner=self.user, project=other, status=Run.Status.RUNNING)

    def test_a_second_project_on_the_same_server_waits(self):
        self._serve(self.project, 'http://gpu.lan:11434/')
        self._other_running_on('http://gpu.lan:11434')
        self.assertIsNone(self._pick(OWN, OWN, {'user-branch', 'endpoint'}))

    def test_projects_on_different_servers_both_run(self):
        self._serve(self.project, 'http://gpu-a.lan:11434')
        self._other_running_on('http://gpu-b.lan:11434')
        self.assertIsNotNone(self._pick(OWN, OWN, {'user-branch', 'endpoint'}))
