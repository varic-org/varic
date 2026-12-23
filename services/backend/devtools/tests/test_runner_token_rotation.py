"""R619: a project's runner token is the team's, so a person who could read it does not keep it.

Removing or suspending an owner or admin of the workspace rotates every project's token there;
a plain member's removal rotates only the projects they own. The copy they kept is refused;
the box's held unit gets the new token (H7) and its runner claims with it.

    infra/scripts/backend_tests.sh devtools.tests.test_runner_token_rotation
"""

from django.contrib.auth.models import User

from devtools.factories import mkproject
from devtools.models import RunnerToken, WorkspaceMembership
from devtools.tests.test_host_demand import DemandTestCase

CREDS = '/api/devtools/runner/credentials/'


class _Seated(DemandTestCase):
    def setUp(self):
        super().setUp()
        self.ws = self.project.workspace
        self.carol = self._seat('carol', WorkspaceMembership.Role.ADMIN)
        self.client.force_login(self.carol)
        self.copied = RunnerToken.objects.get_or_create(project=self.project)[0].token
        self.assertEqual(self._creds(self.copied), 200)

    def _seat(self, name, role):
        user = User.objects.create(username=name)
        WorkspaceMembership.objects.create(
            workspace=self.ws, user=user, role=role, status=WorkspaceMembership.Status.ACTIVE
        )
        return user

    def _creds(self, token):
        """401 refused; anything else (a box project's 409 included) is authenticated."""
        code = self.client.get(CREDS, HTTP_AUTHORIZATION=f'Bearer {token}').status_code
        return 401 if code == 401 else 200

    def _as_owner(self, verb, user):
        self.client.force_login(self.user)
        r = getattr(self.client, verb)(f'/api/devtools/workspaces/{self.ws.id}/members/{user.id}/')
        self.assertEqual(r.status_code, 200, r.content)


class RotationTest(_Seated):
    def test_a_removed_admins_copy_is_refused(self):
        self._as_owner('delete', self.carol)
        self.assertEqual(self._creds(self.copied), 401)

    def test_a_suspended_admins_copy_is_refused(self):
        self.client.force_login(self.user)
        r = self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/members/{self.carol.id}/suspend/'
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self._creds(self.copied), 401)

    def test_the_boxs_held_unit_gets_the_new_token_and_runs(self):
        self._ticket()
        work_id = self._claim().json()['work_id']
        self._as_owner('delete', self.carol)
        got = self.client.get(
            f'/api/devtools/host/work/{work_id}/runner-token/',
            HTTP_AUTHORIZATION=f'Bearer {self.host.bearer}',
        ).json()['runner_token']
        self.assertNotEqual(got, self.copied)
        claim = self.client.get(
            '/api/devtools/runner/next-job-v2/', HTTP_AUTHORIZATION=f'Bearer {got}'
        )
        self.assertEqual(claim.status_code, 200, claim.content)

    def test_a_plain_members_removal_rotates_only_what_they_own(self):
        dave = self._seat('dave', WorkspaceMembership.Role.MEMBER)
        theirs = mkproject(name='D', owner=dave, workspace=self.ws)
        mine = RunnerToken.objects.create(project=theirs).token
        self._as_owner('delete', dave)
        self.assertEqual(RunnerToken.objects.get(project=self.project).token, self.copied)
        self.assertNotEqual(RunnerToken.objects.get(project=theirs).token, mine)

    def test_denying_a_request_rotates_nothing(self):
        erin = User.objects.create(username='erin')
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=erin,
            role=WorkspaceMembership.Role.ADMIN,
            status=WorkspaceMembership.Status.REQUESTED,
        )
        self._as_owner('delete', erin)
        self.assertEqual(self._creds(self.copied), 200)
