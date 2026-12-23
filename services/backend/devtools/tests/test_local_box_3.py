"""What a relaunch and an unbuilt surface say for a project on this computer.

The box agent dies with the app, so at boot a rulebook scan it held goes back on the queue.
A project that runs here is told in a sentence about this computer what it cannot do yet;
its hosted twin keeps its own answers.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_local_box_3
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_local_box_3
"""

import os
from datetime import timedelta
from unittest.mock import patch

from django.test import override_settings, tag
from django.utils import timezone

from .. import local_box
from ..factories import mkproject
from ..models import HostWork, Project, ProjectRulebook
from .test_local_box import _Create


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class AfterARelaunch(_Create):
    def setUp(self):
        super().setUp()
        self.local = Project.objects.get(pk=self.create(repo_path=str(self.repo)).json()['id'])
        self.now = timezone.now()

    def test_a_scan_the_dead_worker_held_goes_back_on_the_queue(self):
        rb, _ = ProjectRulebook.objects.get_or_create(project=self.local)
        ProjectRulebook.objects.filter(pk=rb.pk).update(scan_state='scanning')
        held = HostWork.objects.create(
            project=self.local,
            workspace_id=self.local.workspace_id,
            kind=HostWork.Kind.RULEBOOK_SCAN,
            state=HostWork.State.RUNNING,
            host=self.local.box,
            claimed_at=self.now,
            lease_expires_at=self.now + timedelta(minutes=9),
        )
        self.assertEqual(local_box.end_abandoned_setups(), 1)
        rb.refresh_from_db()
        held.refresh_from_db()
        self.assertEqual((rb.scan_state, held.state), ('pending', HostWork.State.FAILED))
        self.assertTrue(
            HostWork.objects.filter(
                project=self.local, kind=held.kind, state=HostWork.State.QUEUED, attempt=2
            ).exists()
        )


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class WhatIsNotBuiltHereYetSaysSo(_Create):
    """A project that runs on this computer is not told to do something that changes
    nothing. Its hosted twin keeps every answer it had."""

    def setUp(self):
        super().setUp()
        self.local = Project.objects.get(pk=self.create(repo_path=str(self.repo)).json()['id'])
        self.twin = mkproject(owner=self.local.owner, name='Twin')

    def test_what_needs_an_api_key_says_so_and_a_key_in_the_environment_pays_for_nothing(self):
        from ninja.errors import HttpError

        from .. import api

        with patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-ant-AMBIENT'}):
            with self.assertRaises(HttpError) as here:
                api._resolve_anthropic_key(self.local)
            # The operator's key pays for no project on any plane (R577).
            with self.assertRaises(HttpError) as hosted:
                api._resolve_anthropic_key(self.twin)
        self.assertEqual(str(here.exception), local_box.NEEDS_API_KEY.format(what='This'))
        self.assertNotIn('Add one in project settings', str(here.exception))
        self.assertEqual(
            str(hosted.exception),
            'No Anthropic API key set for this project. Add one in Settings → AI providers.',
        )

    def test_replaying_a_recorded_setup_is_refused_in_a_sentence_about_this_computer(self):
        # Setup itself runs here (`test_local_box_agent`); only the replay is not built.
        pressed = self.client.post(f'/api/devtools/setup/run/?project_id={self.local.id}')
        self.assertEqual(pressed.status_code, 400)
        self.assertEqual(pressed.json()['detail'], local_box.NO_REPLAY)
        twin = self.client.post(f'/api/devtools/setup/run/?project_id={self.twin.id}')
        self.assertNotIn('this computer', twin.content.decode())

    def test_the_hosted_twin_is_still_asked_for_its_repo(self):
        pressed = self.client.post(
            f'/api/devtools/setup/capture/?project_id={self.twin.id}',
            {},
            content_type='application/json',
        )
        self.assertNotIn('this computer', pressed.content.decode())
