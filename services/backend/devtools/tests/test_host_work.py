"""The wire a box claims work over: H3 claim, H4 progress+heartbeat, H5 result, H6 credential.

Six properties, each one a thing that is cheap to assert now and expensive to discover later:

  * **the claim is single-flight.** It runs under a per-deployment advisory lock and the
    state transition is the claim, so two boxes polling in the same instant produce one
    winner and one 204 — never two containers on one worktree.
  * **it counts against `max_concurrent`, parameterised at 1 AND 2.** We SHIP serial. The
    test runs at two so that N>1 is proven a config change today rather than a re-derivation
    of in-flight accounting inside the lock later, which is exactly where a race lives.
  * **an unauthorised project is skipped**, not served — D1 is allow-by-default with an
    explicit opt-out, and the opt-out has to actually stop work.
  * **progress extends the lease and DROPS a replayed seq**, so a box retrying after a blip
    does not duplicate its own transcript.
  * **a result on a stale work id 409s.** A box that lost its lease, had the unit reclaimed
    and then came back must not overwrite the answer that replaced it.
  * **D3: a project with no Anthropic key WAITS with a named reason** and never falls back
    to a box-wide key. The unit stays queued naming what is missing, not somebody else's
    key quietly paying for the run -- and adding the key is all it takes to start it.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_host_work
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, tag
from django.utils import timezone

from devtools import host_work as hw
from devtools.factories import attach_box, give_anthropic, mint_host, mkproject
from devtools.host_work_words import NO_CREDENTIAL
from devtools.models import HostWork, WorkerHost, WorkerHostProject

NEXT = '/api/devtools/host/next-work/?kinds=setup'


def _credential(project) -> str:
    return f'/api/devtools/host/work/{project}/credential/'


@tag('desktop')
class HostWorkTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='dev')
        self.project = mkproject(
            owner=self.user, name='acme', github_repo='o/acme', execution_mode='cloud'
        )
        give_anthropic(self.project)
        self.host = attach_box(
            self.project, name='ci-box-1', disk_free_gb=60, observed_at=timezone.now()
        )

    def _project(self, name, key=True):
        """Another project on the same box."""
        project = mkproject(owner=self.user, name=name, github_repo=f'o/{name}', box=self.host)
        if key:
            give_anthropic(project)
        return project

    def _box(self, name):
        """Another box in the same workspace."""
        host, host.bearer = mint_host(self.project.workspace, name=name)
        return host

    def _claim(self, host=None, kinds='setup'):
        host = host or self.host
        return self.client.get(
            f'/api/devtools/host/next-work/?kinds={kinds}',
            HTTP_AUTHORIZATION=f'Bearer {host.bearer}',
        )

    def _post(self, path, body, host=None):
        return self.client.post(
            path,
            data=body,
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {(host or self.host).bearer}',
        )


class TestNextWork(HostWorkTestCase):
    def test_claim_is_single_flight_under_the_advisory_lock(self):
        hw.enqueue(self.project)
        other = self._box('ci-box-2')

        first = self._claim()
        self.assertEqual(first.status_code, 200)
        work_id = first.json()['work_id']

        # A second box, the same instant in every way that matters: the unit is already
        # claimed, so there is nothing to serve. Two containers on one worktree is the
        # failure this closes.
        second = self._claim(host=other)
        self.assertEqual(second.status_code, 204)

        row = HostWork.objects.get(pk=work_id)
        self.assertEqual(row.state, HostWork.State.RUNNING)
        self.assertEqual(row.host_id, self.host.id)
        self.assertIsNotNone(row.lease_expires_at)

    def test_the_claim_lock_key_is_its_own_namespace(self):
        """A setup claim must never serialise against a coding claim or a merge. 4_000_001
        is ALREADY the merge key (`api/runner_merge.py`, `api/streams_adopt.py`) — the plan
        said it was free and it is not, which is why this is asserted rather than trusted."""
        self.assertNotIn(hw.HOST_CLAIM_LOCK_KEY, (1_000_001, 2_000_001, 3_000_001, 4_000_001))

    def test_claim_refuses_above_max_concurrent(self):
        """Parameterised at 1 AND 2. We ship 1; nothing in the code spells 1."""
        for cap in (1, 2):
            with self.subTest(max_concurrent=cap):
                HostWork.objects.all().delete()
                WorkerHost.objects.filter(pk=self.host.pk).update(max_concurrent=cap)
                for i in range(cap + 1):
                    hw.enqueue(self._project(f'p{cap}-{i}'))

                served = [self._claim() for _ in range(cap + 1)]
                codes = [r.status_code for r in served]
                self.assertEqual(
                    codes,
                    [200] * cap + [204],
                    f'cap {cap}: the box was served {codes.count(200)} units',
                )
                self.assertEqual(
                    HostWork.objects.filter(host=self.host, state=HostWork.State.RUNNING).count(),
                    cap,
                )

    def test_claim_skips_a_project_this_host_is_not_authorised_for(self):
        excluded = self._project('other')
        WorkerHostProject.objects.create(host=self.host, project=excluded, allowed=False)
        hw.enqueue(excluded)
        self.assertEqual(self._claim().status_code, 204)

        # And the same box serves its own project with no edge at all.
        hw.enqueue(self.project)
        self.assertEqual(self._claim().status_code, 200)

    def test_a_disabled_box_is_told_rather_than_served(self):
        hw.enqueue(self.project)
        WorkerHost.objects.filter(pk=self.host.pk).update(enabled=False)
        self.assertEqual(self._claim().status_code, 204)
        self.assertEqual(HostWork.objects.get().state, HostWork.State.QUEUED)

    def test_a_kind_the_box_does_not_accept_is_not_served(self):
        hw.enqueue(self.project)
        WorkerHost.objects.filter(pk=self.host.pk).update(work_kinds=['tickets'])
        self.assertEqual(self._claim().status_code, 204)

    def test_the_claim_carries_no_secret(self):
        """The claim holds the advisory lock, so the credential rides a SEPARATE call — the
        repo's own precedent, and the reason `/runner/credentials/` is not on `next-job`."""
        hw.enqueue(self.project)
        body = self._claim().json()
        blob = str(body).lower()
        for forbidden in ('sk-ant', 'anthropic_key', 'token', 'ghp_'):
            self.assertNotIn(forbidden, blob, f'the claim leaked {forbidden}')
        self.assertEqual(body['project_id'], self.project.id)
        self.assertEqual(body['github_repo'], 'o/acme')
        self.assertGreater(body['lease_seconds'], 0)
        self.assertEqual(body['host_protocol'], 2)


class TestCredential(HostWorkTestCase):
    def test_the_credential_is_fetched_out_of_band_and_never_stored(self):
        hw.enqueue(self.project)
        work_id = self._claim().json()['work_id']
        got = self.client.get(_credential(work_id), HTTP_AUTHORIZATION=f'Bearer {self.host.bearer}')
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got['Cache-Control'], 'no-store')
        # R435: a job token for Varic's LLM proxy, never the key (`test_llm_tokens`).
        self.assertEqual(got.json()['anthropic_key'], '')
        self.assertTrue(got.json()['llm_token'].startswith('vjt_'))

    def test_another_box_cannot_read_this_units_credential(self):
        hw.enqueue(self.project)
        work_id = self._claim().json()['work_id']
        thief = self._box('thief')
        got = self.client.get(_credential(work_id), HTTP_AUTHORIZATION=f'Bearer {thief.bearer}')
        self.assertEqual(got.status_code, 409)


class TestCheckUnit(HostWorkTestCase):
    """A job's check script: a box that runs agents claims it past a full max_concurrent, with
    no model key, is sent the script, and gets GitHub's credential and nothing else."""

    def test_a_box_that_runs_agents_claims_a_check_past_max_concurrent_without_a_key(self):
        bare = self._project('bare', key=False)
        WorkerHost.objects.filter(pk=self.host.pk).update(work_kinds=['agents'], max_concurrent=1)
        busy = hw.enqueue(self._project('busy'))
        HostWork.objects.filter(pk=busy.pk).update(host=self.host, state=HostWork.State.RUNNING)
        work = hw.enqueue(bare, kind=HostWork.Kind.CHECK, params={'job': 3, 'script': 'gh pr view'})
        got = self._claim(kinds='check')
        self.assertEqual(got.status_code, 200, got.content)
        self.assertEqual((got.json()['work_id'], got.json()['script']), (work.pk, 'gh pr view'))

    def test_its_credential_is_github_and_no_more(self):
        work = hw.enqueue(self.project, kind=HostWork.Kind.CHECK, params={'job': 3, 'script': 'x'})
        WorkerHost.objects.filter(pk=self.host.pk).update(work_kinds=['agents'])
        self.assertEqual(self._claim(kinds='check').status_code, 200)
        with mock.patch('devtools.credresolve.github_token_for', return_value='ghp_x'):
            got = self.client.get(
                _credential(work.pk), HTTP_AUTHORIZATION=f'Bearer {self.host.bearer}'
            )
        body = got.json()
        self.assertEqual((body['github_token'], body['github_repo']), ('ghp_x', 'o/acme'))
        self.assertEqual((body['anthropic_key'], body['llm_token']), ('', ''))


class TestD3NoCredential(HostWorkTestCase):
    def test_a_keyless_project_stays_queued_naming_the_missing_key(self):
        """D3, binding: the credential comes from the PROJECT, never a box-wide key. And an
        early press never refuses: the unit waits, saying what is missing, and adding the
        key is all it takes."""
        bare = self._project('bare', key=False)
        work = hw.enqueue(bare)

        self.assertEqual(self._claim().status_code, 204, 'a keyless project was served')

        work.refresh_from_db()
        self.assertEqual(work.state, HostWork.State.QUEUED)
        self.assertEqual(work.error_kind, 'no_credential')
        # Its AI runs on Claude and holds no key: the wait names the key it needs.
        self.assertEqual(work.reason, NO_CREDENTIAL)
        self.assertNotIn('ANTHROPIC_API_KEY', work.reason, 'the refusal names an env var')

        give_anthropic(bare)
        got = self._claim()
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.json()['work_id'], work.id)

    def test_a_keyless_project_does_not_block_the_one_behind_it(self):
        hw.enqueue(self._project('bare', key=False))
        good = hw.enqueue(self.project)
        got = self._claim()
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.json()['work_id'], good.id)


class TestOneActiveUnit(HostWorkTestCase):
    def test_a_second_enqueue_returns_the_active_unit(self):
        first = hw.enqueue(self.project)
        second = hw.enqueue(self.project)
        self.assertEqual(second.id, first.id)
        self.assertEqual(HostWork.objects.filter(project=self.project).count(), 1)

    def test_a_finished_unit_does_not_block_the_next(self):
        first = hw.enqueue(self.project)
        hw.finish(first, state=HostWork.State.DONE, reason='')
        self.assertNotEqual(hw.enqueue(self.project).id, first.id)


class TestProgress(HostWorkTestCase):
    def setUp(self):
        super().setUp()
        hw.enqueue(self.project)
        self.work_id = self._claim().json()['work_id']
        self.path = f'/api/devtools/host/work/{self.work_id}/progress/'

    def test_progress_extends_the_lease_and_drops_a_replayed_seq(self):
        before = HostWork.objects.get(pk=self.work_id)
        HostWork.objects.filter(pk=self.work_id).update(
            lease_expires_at=before.lease_expires_at - timedelta(minutes=5)
        )
        shrunk = HostWork.objects.get(pk=self.work_id).lease_expires_at

        first = self._post(self.path, {'seq': 1, 'phase': 'install', 'frames': [{'t': 'a'}]})
        self.assertEqual(first.status_code, 200)
        self.assertFalse(first.json()['cancel'])
        row = HostWork.objects.get(pk=self.work_id)
        self.assertGreater(row.lease_expires_at, shrunk, 'the lease was not extended')
        self.assertEqual(row.frame_seq, 1)
        self.assertEqual(len(row.frames), 1)
        self.assertEqual(row.phase, 'install')

        # The SAME post again, as a box retrying after a blip does.
        again = self._post(self.path, {'seq': 1, 'phase': 'install', 'frames': [{'t': 'a'}]})
        self.assertEqual(again.status_code, 200)
        row = HostWork.objects.get(pk=self.work_id)
        self.assertEqual(row.frame_seq, 1)
        self.assertEqual(len(row.frames), 1, 'a replayed seq duplicated the transcript')

        self._post(self.path, {'seq': 2, 'phase': 'verify', 'frames': [{'t': 'b'}]})
        self.assertEqual(HostWork.objects.get(pk=self.work_id).frame_seq, 2)

    def test_the_frame_tail_is_bounded(self):
        for seq in range(1, hw.FRAME_TAIL + 20):
            self._post(self.path, {'seq': seq, 'frames': [{'t': seq}]})
        self.assertEqual(len(HostWork.objects.get(pk=self.work_id).frames), hw.FRAME_TAIL)

    def test_progress_on_a_finished_unit_409s(self):
        self._post(
            f'/api/devtools/host/work/{self.work_id}/result/',
            {'ok': False, 'error': 'nope'},
        )
        self.assertEqual(self._post(self.path, {'seq': 9, 'frames': []}).status_code, 409)

    def test_progress_from_another_box_409s(self):
        thief = self._box('thief')
        self.assertEqual(
            self._post(self.path, {'seq': 1, 'frames': []}, host=thief).status_code, 409
        )


class TestResult(HostWorkTestCase):
    def setUp(self):
        super().setUp()
        hw.enqueue(self.project)
        self.work_id = self._claim().json()['work_id']
        self.path = f'/api/devtools/host/work/{self.work_id}/result/'

    def _ok_body(self, **over):
        body = {
            'ok': True,
            'runbook': '# How to run acme\n\n1. `npm ci`\n',
            'verified': True,
            'plan': {
                'commands': [{'argv': ['npm', 'ci'], 'verdict': 'run', 'exit_code': 0}],
                'end_check': [{'kind': 'http_ok', 'url': 'http://127.0.0.1:3000/'}],
            },
        }
        body.update(over)
        return body

    def test_a_good_result_lands_the_recipe_and_ends_the_unit(self):
        from devtools.models import ProjectSetupRecipe

        self.assertEqual(self._post(self.path, self._ok_body()).status_code, 200)
        row = HostWork.objects.get(pk=self.work_id)
        self.assertEqual(row.state, HostWork.State.DONE)
        self.assertIsNone(row.lease_expires_at)
        recipe = ProjectSetupRecipe.objects.get(project=self.project)
        self.assertEqual(recipe.verified_status, ProjectSetupRecipe.VerifiedStatus.OK)
        self.assertEqual(recipe.run_state, ProjectSetupRecipe.RunState.DONE)
        self.assertIn('npm ci', recipe.runbook)

    def test_the_next_capture_is_handed_the_runtimes_the_recipe_recorded(self):
        # R743: the saved `plan.runtimes` rides the next setup claim as `prior_runtimes`.
        body = self._ok_body()
        body['plan']['runtimes'] = {
            'python': {'version': '3.9.25', 'source': 'store'},
            'node': {'version': '18.20.8', 'source': 'machine'},
        }
        self.assertEqual(self._post(self.path, body).status_code, 200)
        hw.enqueue(self.project)
        got = self._claim().json()
        self.assertEqual(got['prior_runtimes'], {'python': '3.9.25', 'node': '18.20.8'})

    def test_the_recipe_names_the_commit_the_box_verified(self):
        """`verified_commit` was null on every box-recorded setup (e2e #4)."""
        from devtools.models import ProjectSetupRecipe

        self.assertEqual(self._post(self.path, self._ok_body(commit='b' * 40)).status_code, 200)
        recipe = ProjectSetupRecipe.objects.get(project=self.project)
        self.assertEqual(recipe.verified_commit, 'b' * 40)

    def test_result_on_a_stale_work_id_409s(self):
        self.assertEqual(self._post(self.path, self._ok_body()).status_code, 200)
        # The box comes back after the answer has already landed. Its second post must not
        # overwrite what replaced it.
        self.assertEqual(self._post(self.path, self._ok_body()).status_code, 409)

    def test_a_reclaimed_unit_refuses_the_box_that_lost_it(self):
        from devtools.models import ProjectSetupRecipe

        hw.reclaim(now=timezone.now() + timedelta(days=1))
        self.assertEqual(self._post(self.path, self._ok_body()).status_code, 409)
        recipe = ProjectSetupRecipe.objects.filter(project=self.project).first()
        self.assertNotEqual(
            recipe.verified_status if recipe else None, ProjectSetupRecipe.VerifiedStatus.OK
        )

    def test_a_refused_recording_ends_the_unit_with_the_refusal_sentence(self):
        """R370 on the unattended path: `setup_store.record`'s three refusals are the same
        ones a person's Record press goes through, and the sentence reaches the row."""
        from devtools.models import ProjectSetupRecipe

        got = self._post(self.path, self._ok_body(plan={'commands': [], 'end_check': []}))
        self.assertEqual(got.status_code, 200)
        row = HostWork.objects.get(pk=self.work_id)
        self.assertEqual(row.state, HostWork.State.FAILED)
        self.assertIn('working means', row.reason)
        recipe = ProjectSetupRecipe.objects.get(project=self.project)
        self.assertEqual(recipe.run_state, ProjectSetupRecipe.RunState.FAILED)
        self.assertIn('working means', recipe.run_reason)

    def test_a_failed_result_carries_its_sentence_to_the_project_row(self):
        from devtools.models import ProjectSetupRecipe

        got = self._post(
            self.path,
            {'ok': False, 'error': 'This needs DATABASE_URL to boot.', 'blocked': True},
        )
        self.assertEqual(got.status_code, 200)
        recipe = ProjectSetupRecipe.objects.get(project=self.project)
        self.assertEqual(recipe.run_state, ProjectSetupRecipe.RunState.FAILED)
        self.assertEqual(recipe.run_reason, 'This needs DATABASE_URL to boot.')
        self.assertTrue(recipe.run_blocked)
