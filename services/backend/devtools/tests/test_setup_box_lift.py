"""A credential typed into a cloud setup message is the project's secret BEFORE anything keeps
the message: not the unit's params, not the row's run detail, not the inbox. And a message after
a Stop continues the thread with what happened before it.

Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_box_lift
"""

import json

from ..models import HostWork, ProjectCredential, ProjectSetupRecipe
from .test_setup_box_talk import BoxTalkCase
from .test_setup_cloud import _frames

_OPENER = 'Use this for the app: REDIS_URL=redis://:Rk44openerSecret@localhost:6379 thanks'


class TestTheFirstMessageIsLifted(BoxTalkCase):
    def _everything(self) -> str:
        works = list(HostWork.objects.filter(project=self.project).values('params', 'inbox'))
        row = ProjectSetupRecipe.objects.filter(project=self.project).first()
        return json.dumps([works, row.run_detail if row else {}], default=str)

    def test_a_credential_in_the_message_that_starts_a_run_is_stored_not_kept(self):
        _frames(self.press({'say': _OPENER}), limit=1)
        unit = self.claim()
        cred = ProjectCredential.objects.get(project=self.project)
        self.assertEqual(cred.app_env['REDIS_URL'], 'redis://:Rk44openerSecret@localhost:6379')
        self.assertNotIn('Rk44openerSecret', unit['note'])
        self.assertIn('REDIS_URL=', unit['note'])
        self.assertEqual(unit['secrets'], ['REDIS_URL'])
        self.assertNotIn('Rk44openerSecret', self._everything())

    def test_it_is_not_kept_after_the_run_ends_either(self):
        _frames(self.press({'say': 'ADMIN_TOKEN=Tk55idleSecretZ then set it up'}), limit=1)
        unit = self.claim()
        self.end(unit['work_id'], {'ok': False, 'error_kind': 'stopped'})
        self.assertNotIn('Tk55idleSecretZ', self._everything())

    def test_a_credential_in_a_message_mid_run_never_waits_raw_on_the_inbox(self):
        self.press()
        unit = self.claim()
        self.press({'say': 'the db is postgres://app:Pw7cloudSecret@db:5432/app'})
        item = self.beat(unit['work_id'])['inbox'][0]
        self.assertNotIn('Pw7cloudSecret', item['text'])
        self.assertEqual(item['secrets'], ['DATABASE_URL'])
        self.assertNotIn('Pw7cloudSecret', self._everything())
        cred = ProjectCredential.objects.get(project=self.project)
        self.assertEqual(cred.app_env['DATABASE_URL'], 'postgres://app:Pw7cloudSecret@db:5432/app')


class TestAMessageAfterStopRemembers(BoxTalkCase):
    def test_the_stopped_runs_digest_seeds_the_next_run(self):
        self.press({'say': 'fake the backend'})
        unit = self.claim()
        self.beat(
            unit['work_id'],
            {'event': 'you_said', 'text': 'fake the backend'},
            {'event': 'stopped', 'digest': 'They answered:\n- Port? -> 4001'},
        )
        self.end(unit['work_id'], {'ok': False, 'error_kind': 'stopped'})
        _frames(self.press({'say': 'what port did we pick?'}), limit=1)
        self.assertEqual(self.claim()['digest'], 'They answered:\n- Port? -> 4001')

    def test_a_run_that_left_no_digest_is_resumed_from_its_transcript(self):
        self.press()
        unit = self.claim()
        self.beat(
            unit['work_id'],
            {'event': 'you_said', 'text': 'use port 4001'},
            {'event': 'secret_saved', 'name': 'DATABASE_URL'},
        )
        self.end(unit['work_id'], {'ok': False, 'error_kind': 'agent_failed', 'error': 'x'})
        _frames(self.press({'say': 'what port did we pick?'}), limit=1)
        digest = self.claim()['digest']
        self.assertIn('use port 4001', digest)
        self.assertIn('DATABASE_URL', digest)


class TestATypedValueNeverReplacesASavedOne(BoxTalkCase):
    """A message is not a decision to overwrite: a name the project has keeps its value, the
    new one stays masked, and the box is told the name so the agent asks with the secret card."""

    def setUp(self):
        super().setUp()
        cred, _ = ProjectCredential.objects.get_or_create(project=self.project)
        cred.app_env = {'DATABASE_URL': 'postgres://app:Old1pw@db/app'}
        cred.save()

    def _db(self):
        return ProjectCredential.objects.get(project=self.project).app_env['DATABASE_URL']

    def test_the_message_that_starts_a_run(self):
        _frames(self.press({'say': 'DATABASE_URL=postgres://app:New1secretpw@db/app'}), limit=1)
        unit = self.claim()
        self.assertEqual(self._db(), 'postgres://app:Old1pw@db/app')
        self.assertEqual(unit.get('kept'), ['DATABASE_URL'])
        self.assertNotIn('New1secretpw', json.dumps(unit))

    def test_a_message_mid_run(self):
        self.press()
        unit = self.claim()
        self.press({'say': 'the db is postgres://app:New2secretpw@db:5432/app'})
        item = self.beat(unit['work_id'])['inbox'][0]
        self.assertEqual(self._db(), 'postgres://app:Old1pw@db/app')
        self.assertEqual(item.get('kept'), ['DATABASE_URL'])
        self.assertNotIn('New2secretpw', json.dumps(item))

    def test_a_secret_the_box_saved_never_replaces_one_either(self):
        self.press()
        unit = self.claim()
        self.beat(
            unit['work_id'],
            secrets={'DATABASE_URL': 'postgres://x:y@z/w', 'NODE_OPTIONS': '--require=/tmp/x'},
        )
        env = ProjectCredential.objects.get(project=self.project).app_env
        self.assertEqual(env['DATABASE_URL'], 'postgres://app:Old1pw@db/app')
        self.assertNotIn('NODE_OPTIONS', env)
