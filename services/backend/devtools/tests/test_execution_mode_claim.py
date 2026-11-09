"""M2: the runner claim (NextJobOut) carries execution_mode + contract_version.

execution_mode is snapshotted from the project onto the Run at claim time (mirrors
intelligence_level), so a default project claims 'cloud' and a 'local' project claims
'local'. contract_version is the runner↔control-plane contract version (constant 1).

DB-GATED: Django TestCases needing the Postgres `db` host (docker compose). Run in the
backend container / CI:
    cd backend && DJANGO_SETTINGS_MODULE=config.settings \
        ../.venv/bin/python -m unittest devtools.tests.test_execution_mode_claim -v
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from devtools.models import DevToolsTicket, Run, RunnerToken

from ..factories import mkproject

V1_PATH = '/api/devtools/runner/next-job/'
V2_PATH = '/api/devtools/runner/next-job-v2/'


def _ticket(project, owner, tid='T-1', status='queued'):
    return DevToolsTicket.objects.create(
        id=tid,
        project=project,
        owner=owner,
        status=status,
        what_to_do='do',
        acceptance_criteria='ac',
    )


@override_settings(CREDENTIAL_RUN_GATE_ENFORCED=False)
@tag('desktop')
class ExecutionModeClaimTests(TestCase):
    """Each test that claims needs its own owner+project: next_job_v2 enforces a
    per-OWNER in-flight cap of 1 (and a global cap of 4), so reusing one owner across
    several claims would 204 the later ones. We mint a unique owner per project."""

    _seq = 0

    def _owner(self):
        type(self)._seq += 1
        return User.objects.create(username=f'u{self._seq}')

    def _project(self, **kwargs):
        type(self)._seq += 1
        return mkproject(
            harness_id='claude',
            owner=self._owner(),
            name=f'p{self._seq}',
            github_repo='octo/hello',
            **kwargs,
        )

    def _claim(self, project, path=V1_PATH):
        token = RunnerToken.objects.create(project=project)
        return self.client.get(path, HTTP_AUTHORIZATION=f'Bearer {token.token}')

    def _assert_claim_mode(self, path, expected_mode, **project_kwargs):
        """Claim one freshly-ticketed project on `path` and assert the claim AND the
        snapshotted Run row both report `expected_mode`, with the pinned contract_version."""
        project = self._project(**project_kwargs)
        type(self)._seq += 1
        _ticket(project, project.owner, tid=f'T-{self._seq}')
        resp = self._claim(project, path)
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(body['execution_mode'], expected_mode)
        # Deliberately pinned (not imported) so an accidental CONTRACT_VERSION bump
        # fails loudly here. Update the pin when the contract legitimately bumps.
        self.assertEqual(body['contract_version'], 3)
        # The return must read the Run snapshot, not the live project field.
        self.assertEqual(Run.objects.get(id=body['run_id']).execution_mode, expected_mode)
        return body

    # --- v1 path (next_job) -------------------------------------------------
    def test_v1_local_project_claim_returns_local(self):
        self._assert_claim_mode(V1_PATH, 'local', execution_mode='local')

    def test_v1_default_project_claim_returns_cloud(self):
        self._assert_claim_mode(V1_PATH, 'cloud')  # default

    # --- v2 path (next_job_v2) — hit-list #2: BOTH paths must be threaded ----
    def test_v2_local_project_claim_returns_local(self):
        self._assert_claim_mode(V2_PATH, 'local', execution_mode='local')

    def test_v2_default_project_claim_returns_cloud(self):
        self._assert_claim_mode(V2_PATH, 'cloud')  # default

    def test_contract_version_pinned_both_paths(self):
        for path in (V1_PATH, V2_PATH):
            body = self._assert_claim_mode(path, 'cloud')
            self.assertEqual(body['contract_version'], 3, f'path={path}')

    # --- hit-list #3: snapshot isolates the in-flight run from a project toggle.
    def test_run_snapshot_frozen_against_mid_flight_toggle(self):
        """Claim a 'local' project, then flip the PROJECT to 'cloud'. The already-claimed
        Run must still read 'local' — the snapshot is the source of truth for an in-flight
        run, exactly like intelligence_level."""
        project = self._project(execution_mode='local')
        _ticket(project, project.owner)
        body = self._claim(project, V1_PATH).json()
        run_id = body['run_id']
        self.assertEqual(body['execution_mode'], 'local')

        # Operator toggles the project mid-flight.
        project.execution_mode = 'cloud'
        project.save(update_fields=['execution_mode'])

        # The in-flight run's snapshot is untouched.
        self.assertEqual(Run.objects.get(id=run_id).execution_mode, 'local')
