"""GitHub identity + diagnosability on the CLOUD host.

Mirror of the local `services/orchestrator/tests/test_github_identity_*.py` family. Two
claims:

- WHICH credential acted is in the node's OUTPUTS on reads (`read_as`) as well as writes
  (`posted_as`, already there since #382). `trace` is never exposed by `_node_run_row`, so
  outputs is the only place a user can see it.
- WHAT GitHub actually said: 401 / 403 / 404 map to three distinct, actionable messages
  instead of the one opaque `… 404 {"message":"Not Found"}` they all used to produce.

R1 (docs/BUILDING_SMART_FEATURES.md): GitHub is FAKED here. The status mapping is proven
against SYNTHETIC responses — it proves the mapping and the message, not that GitHub
returns those statuses in those situations.
"""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from devtools.factories import give_github

from ..fixtures import project_for
from ..integrations import github as gh
from ..models import Connection, WorkflowDefinition, WorkflowRun
from ..run_builder import IDENTITY_CONNECTION, run_definition

_DIFF = '--- a/v.py\n+++ b/v.py\n@@ -1,2 +1,3 @@\n a\n b\n+c\n'


class _Resp:
    def __init__(self, status_code, text='', headers=None):
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}


class _Session:
    def __init__(self, resp):
        self.resp = resp

    def get(self, url, headers=None, timeout=None):
        return self.resp

    def post(self, url, headers=None, json=None, timeout=None):
        return self.resp


class GitHubStatusMappingTests(TestCase):
    """401, 403 and 404 are three different fixes and used to read identically."""

    def _client(self, resp):
        return gh.GitHubClient('t', session=_Session(resp))

    def test_401_says_the_sign_in_is_rejected(self):
        with self.assertRaises(gh.GitHubAccessError) as cm:
            self._client(_Resp(401, '{"message":"Bad credentials"}')).get_pr_diff('o/r', 1)
        self.assertIn('rejected the sign-in (401)', str(cm.exception).lower())

    def test_403_missing_scope_names_the_scope(self):
        with self.assertRaises(gh.GitHubAccessError) as cm:
            self._client(_Resp(403, '{"message":"Forbidden"}')).create_review('o/r', 1)
        self.assertIn("'repo' scope", str(cm.exception).lower())

    def test_403_rate_limit_is_not_reported_as_a_missing_scope(self):
        with self.assertRaises(gh.GitHubAccessError) as cm:
            self._client(
                _Resp(403, 'API rate limit exceeded', {'X-RateLimit-Remaining': '0'})
            ).get_pr_diff('o/r', 1)
        self.assertIn('rate limit reached', str(cm.exception).lower())
        self.assertNotIn('scope', str(cm.exception).lower())

    def test_404_says_the_repo_is_not_visible(self):
        with self.assertRaises(gh.GitHubAccessError) as cm:
            self._client(_Resp(404, '{"message":"Not Found"}')).get_pr_diff('o/r', 1)
        msg = str(cm.exception).lower()
        self.assertIn('cannot see o/r (404)', msg)
        self.assertIn('private repo', msg)

    def test_an_unmapped_status_keeps_the_raw_shape(self):
        """422 is the stale-review-line case — its BODY is what the user needs, and
        api_workflow._github_error_reason parses it back out."""
        with self.assertRaises(gh.GitHubError) as cm:
            self._client(_Resp(422, '{"message":"Validation Failed"}')).create_review('o/r', 1)
        self.assertNotIsInstance(cm.exception, gh.GitHubAccessError)
        self.assertIn('422', str(cm.exception))

    def test_the_mapped_message_survives_the_api_error_extractor(self):
        """The approve endpoint runs every GitHubError through _github_error_reason before
        putting it in a 400. A mapped message has no JSON body to parse, so it must pass
        through whole rather than be reduced to nothing."""
        from ..api_workflow import _github_error_reason

        with self.assertRaises(gh.GitHubAccessError) as cm:
            self._client(_Resp(401, 'nope')).get_pr_diff('o/r', 1)
        self.assertIn('rejected the sign-in', _github_error_reason(cm.exception))


class _ProjectBase(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='varic', github_repo='o/r')

    def _connection(self, token='ghp_conn'):
        return Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='github',
            name='github',
            secret_config={'token': token},
        )

    def _credential(self, token='ghp_cred'):
        """The project's OWN credential. It used to be a `ProjectCredential` column and is
        now a connection row like every other identity (Step 6b) — the helper keeps its name
        because what it means to these tests is unchanged: the project acting as itself."""
        return give_github(self.project, token, name='GitHub')

    def _read_wf(self, cfg):
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='wf',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                {'id': 'read', 'type': 'read', 'config': {'cfg': cfg}},
            ],
            edges=[{'source': 'start', 'target': 'read'}],
        )

    def _run(self, d, payload=None):
        return run_definition(
            d, owner=self.user, project=self.project, trigger_payload=payload or {}
        )


class CredentialSourceTests(_ProjectBase):
    """Phase 0a: a read now says which credential fetched the diff, the same way a post
    already said which credential posted it."""

    def test_a_pr_diff_read_reports_the_credential_it_used(self):
        self._connection()
        with patch('agentbuilder.integrations.github.GitHubClient.get_pr_diff', return_value=_DIFF):
            run = self._run(
                self._read_wf({'integration': 'github', 'capability': 'pr.diff'}), {'pr_number': 8}
            )
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(run.node_runs.get(node_id='read').outputs['read_as'], IDENTITY_CONNECTION)

    def test_a_read_on_the_projects_own_credential_says_so(self):
        """Its own credential IS a connection now (Step 6b), so the byline says so. This
        used to read "this project's GitHub account" — the label for the row-less legacy
        secret, which no longer exists."""
        self._credential()
        with patch('agentbuilder.integrations.github.GitHubClient.get_pr_diff', return_value=_DIFF):
            run = self._run(
                self._read_wf({'integration': 'github', 'capability': 'pr.diff'}), {'pr_number': 8}
            )
        self.assertEqual(run.node_runs.get(node_id='read').outputs['read_as'], IDENTITY_CONNECTION)
