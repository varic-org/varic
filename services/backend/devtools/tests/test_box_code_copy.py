"""A box that serves a project holds its code -- otherwise chat on it reads nothing.

  * a new cloud project's box is sent a copy of its code;
  * a project given the workspace's default box by a queued press is sent one;
  * cutover sends one to every project on a box;
  * a box saying on connect that it has no copy is sent one, even if it had one before;
  * a box that already has the code is not sent it again;
  * the checklist picker (PATCH box/) is a MOVE: copy on the new box, switch when it lands,
    clean the old one -- never an instant switch;
  * a copy still waiting for the box a project is leaving does not block a move;
  * a copy that fails -- setup's or a move's -- names the repo, the box and git's reason;
  * a finished unit no longer reports the phase it was in.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_box_code_copy
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from devtools import box_cutover, box_move, boxes
from devtools import host_work as hw
from devtools.factories import (
    attach_box,
    give_anthropic,
    mint_host,
    mkproject,
    repos_listed,
    workspace_for,
)
from devtools.models import HostWork, Project, ProjectSetupRecipe

Kind, State = HostWork.Kind, HostWork.State
HEAD = 'b' * 40


def _clones(project, **kw):
    return HostWork.objects.filter(project=project, kind=Kind.CLONE, **kw)


class CopyTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='owner')
        self.ws = workspace_for(self.user)
        self.client.force_login(self.user)

    def _project(self, **kw):
        project = mkproject(owner=self.user, name='acme', github_repo='o/acme', **kw)
        give_anthropic(project)
        return project

    def _claim(self, host, kinds='setup,clone,purge'):
        return self.client.get(
            f'/api/devtools/host/next-work/?kinds={kinds}',
            HTTP_AUTHORIZATION=f'Bearer {host.bearer}',
        )

    def _result(self, host, work_id, body):
        return self.client.post(
            f'/api/devtools/host/work/{work_id}/result/',
            data=body,
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {host.bearer}',
        )

    def _land_clone(self, host):
        claimed = self._claim(host).json()
        self.assertEqual(claimed['kind'], 'clone')
        res = self._result(host, claimed['work_id'], {'ok': True, 'detail': {'head': HEAD}})
        self.assertEqual(res.status_code, 200, res.content)
        return claimed['work_id']


class TestEveryWayAProjectGainsABoxCopiesTheCode(CopyTestCase):
    def setUp(self):
        super().setUp()
        repos_listed(self)

    def test_a_new_cloud_project_s_box_is_sent_its_code(self):
        r = self.client.post(
            '/api/devtools/projects/',
            data={'name': 'acme', 'github_repo': 'o/acme'},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content)
        project = Project.objects.get(pk=r.json()['id'])
        self.assertIsNotNone(project.box_id)
        clone = _clones(project).get()
        self.assertEqual((clone.state, clone.pinned_to_id), (State.QUEUED, project.box_id))
        # GitHub was not asked (no token): no branch is guessed, the box clones the remote HEAD.
        self.assertEqual(clone.ref, '')

    def test_a_press_that_hands_out_the_default_box_sends_the_code_too(self):
        project = self._project()
        box = boxes.ensure_workspace_box(self.ws)
        boxes.rotate(box)  # a server connected it
        boxes.ensure_workspace_box(self.ws)
        hw.enqueue(project)
        self.assertEqual(Project.objects.get(pk=project.pk).box_id, box.id)
        self.assertEqual(_clones(project, pinned_to=box, state=State.QUEUED).count(), 1)

    def test_cutover_sends_every_project_its_code(self):
        project = self._project()
        box = attach_box(project, name='a')
        with override_settings(VARIC_BOX_EXECUTION=True):
            self.assertTrue(box_cutover.cutover(self.ws.id))
        self.assertEqual(_clones(project, pinned_to=box, state=State.QUEUED).count(), 1)

    def test_a_box_that_already_has_the_code_is_not_sent_it_again(self):
        project = self._project()
        box = attach_box(project, name='a')
        box_move.ensure_code(project)
        self._land_clone(box)
        self.assertIsNone(box_move.ensure_code(project))
        self.assertEqual(_clones(project).count(), 1)

    def test_a_box_saying_it_has_no_copy_is_sent_one_even_after_it_had_one(self):
        project = self._project()
        box = attach_box(project, name='a')
        box_move.ensure_code(project)
        self._land_clone(box)
        other = self._project_elsewhere()
        self.assertEqual(box_move.heal(box.id, [project.id, other.id]), [project.id])
        self.assertEqual(_clones(project, state=State.QUEUED, pinned_to=box).count(), 1)
        self.assertFalse(_clones(other).exists(), "another box's project is not this box's to copy")

    def _project_elsewhere(self):
        stranger = User.objects.create(username='stranger')
        theirs = mkproject(owner=stranger, name='theirs', github_repo='o/theirs')
        attach_box(theirs, name='theirs')
        return theirs

    def test_a_project_with_no_repo_has_nothing_to_copy(self):
        project = mkproject(owner=self.user, name='blank', github_repo='')
        attach_box(project, name='a')
        self.assertIsNone(box_move.ensure_code(project))


class TestThePickerMovesTheProject(CopyTestCase):
    def setUp(self):
        super().setUp()
        self.project = self._project()
        now = timezone.now()
        self.old = attach_box(self.project, name='old', disk_free_gb=60, observed_at=now)
        box_move.ensure_code(self.project)
        self._land_clone(self.old)
        self.new, self.new.bearer = mint_host(self.ws, name='new', disk_free_gb=60, observed_at=now)

    def _pick(self, box):
        return self.client.patch(
            f'/api/devtools/projects/{self.project.id}/box/',
            data={'box_id': box.id},
            content_type='application/json',
        )

    def _box_id(self):
        return Project.objects.values_list('box_id', flat=True).get(pk=self.project.pk)

    def test_picking_a_box_copies_first_switches_after_and_cleans_the_old_one(self):
        self.assertEqual(self._pick(self.new).status_code, 200)
        self.assertEqual(self._box_id(), self.old.id, 'no instant switch: the new box has no code')
        self._land_clone(self.new)
        self.assertEqual(self._box_id(), self.new.id)
        purge = HostWork.objects.get(project=self.project, kind=Kind.PURGE)
        self.assertEqual((purge.pinned_to_id, purge.state), (self.old.id, State.QUEUED))

    def test_picking_the_box_it_is_on_changes_nothing(self):
        self.assertEqual(self._pick(self.old).status_code, 200)
        self.assertFalse(_clones(self.project, state=State.QUEUED).exists())

    def test_a_copy_waiting_for_the_box_being_left_does_not_block_the_move(self):
        box_move.heal(self.old.id, [self.project.id])
        self.assertEqual(self._pick(self.new).status_code, 200)
        queued = _clones(self.project, state=State.QUEUED).get()
        self.assertEqual(queued.pinned_to_id, self.new.id)

    def test_a_copy_onto_the_current_box_is_not_reported_as_a_move(self):
        box_move.heal(self.old.id, [self.project.id])
        self.assertEqual(box_move.status(self.project)['state'], 'idle')


class TestACopyThatFailsSaysWhy(CopyTestCase):
    GIT = "remote: Repository not found.\nfatal: repository 'https://github.com/o/acme.git/' not found"

    def test_a_setup_whose_clone_failed_is_a_failed_setup_naming_repo_box_and_reason(self):
        project = self._project()
        box = attach_box(project, name='web-03')
        hw.enqueue(project)
        work_id = self._claim(box, 'setup').json()['work_id']
        self._result(box, work_id, {'ok': False, 'error': self.GIT, 'error_kind': 'clone_failed'})
        want = f"Couldn't copy o/acme onto web-03: {self.GIT}"
        work = HostWork.objects.get(pk=work_id)
        self.assertEqual(
            (work.state, work.reason, work.error_kind), (State.FAILED, want, 'clone_failed')
        )
        recipe = ProjectSetupRecipe.objects.get(project=project)
        self.assertEqual((recipe.run_state, recipe.run_reason), ('failed', want))

    def test_a_move_whose_clone_failed_names_repo_box_and_reason(self):
        project = self._project()
        box = attach_box(project, name='web-03')
        box_move.ensure_code(project)
        work_id = self._claim(box).json()['work_id']
        self._result(box, work_id, {'ok': False, 'error': self.GIT, 'error_kind': 'clone_failed'})
        self.assertEqual(
            HostWork.objects.get(pk=work_id).reason, f"Couldn't copy o/acme onto web-03: {self.GIT}"
        )


class TestAFinishedUnitIsNotStillInAPhase(CopyTestCase):
    def test_the_phase_clears_when_the_unit_ends(self):
        project = self._project()
        box = attach_box(project, name='a')
        box_move.ensure_code(project)
        work_id = self._claim(box).json()['work_id']
        self.client.post(
            f'/api/devtools/host/work/{work_id}/progress/',
            data={'seq': 1, 'frames': [], 'phase': 'cloning'},
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {box.bearer}',
        )
        self.assertEqual(HostWork.objects.get(pk=work_id).phase, 'cloning')
        self._result(box, work_id, {'ok': False, 'error': 'nope'})
        work = HostWork.objects.get(pk=work_id)
        self.assertEqual((work.state, work.phase), (State.FAILED, ''))
