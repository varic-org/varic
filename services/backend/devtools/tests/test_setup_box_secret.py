"""A credential given to a cloud setup becomes the project's secret, and Varic keeps no copy of
it in the thread: not in the transcript `/setup/status/` serves, not in the unit's frame tail,
not in the unit's inbox.

Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_box_secret
"""

import json

from ..models import HostWork, ProjectCredential
from .test_setup_box_talk import BoxTalkCase

_SECRET_ASK = {
    'event': 'needs_you',
    'ask': {
        'id': 'ask-1',
        'kind': 'secret',
        'question': 'Stripe key -- checkout needs it',
        'name': 'STRIPE_KEY',
        'why': 'Stripe key -- checkout needs it',
    },
}


class TestSecretsFromTheBox(BoxTalkCase):
    def _kept(self, unit) -> str:
        work = HostWork.objects.get(pk=unit['work_id'])
        return json.dumps([self.status()['transcript'], work.frames, work.inbox])

    def test_a_secret_typed_in_chat_is_stored_on_the_project_and_masked_in_what_is_kept(self):
        self.press()
        unit = self.claim()
        self.beat(unit['work_id'], {'event': 'you_said', 'text': 'the password is correct-horse-9'})
        self.beat(
            unit['work_id'],
            {'event': 'secret_saved', 'name': 'DB_PASS'},
            secrets={'DB_PASS': 'correct-horse-9'},
        )
        cred = ProjectCredential.objects.get(project=self.project)
        self.assertEqual(cred.app_env.get('DB_PASS'), 'correct-horse-9')
        kept = self._kept(unit)
        self.assertNotIn('correct-horse-9', kept)
        self.assertIn({'kind': 'secret', 'name': 'DB_PASS'}, self.status()['transcript'])

    def test_a_password_said_in_words_is_masked_the_moment_it_arrives(self):
        # Before anything saved it: the live stream reads the frame tail straight away.
        self.press()
        unit = self.claim()
        self.beat(unit['work_id'], {'event': 'you_said', 'text': 'the password is correct-horse-9'})
        self.assertNotIn('correct-horse-9', self._kept(unit))

    def test_an_obvious_credential_in_a_frame_is_never_stored_raw(self):
        self.press()
        unit = self.claim()
        self.beat(
            unit['work_id'],
            {'event': 'you_said', 'text': 'use DATABASE_URL=postgres://app:pa55word@db/app'},
        )
        self.assertNotIn('pa55word', self._kept(unit))

    def test_a_project_secret_is_masked_in_frames(self):
        ProjectCredential.objects.get_or_create(project=self.project)
        cred = ProjectCredential.objects.get(project=self.project)
        cred.app_env = {'STRIPE_SECRET_KEY': 'sk_test_51abcdef'}
        cred.save()
        self.press()
        unit = self.claim()
        self.beat(unit['work_id'], {'event': 'said', 'text': 'found sk_test_51abcdef in .env'})
        self.assertNotIn('sk_test_51abcdef', self._kept(unit))

    def test_a_value_typed_into_a_secret_card_is_stored_and_only_saved_is_forwarded(self):
        self.press()
        unit = self.claim()
        self.beat(unit['work_id'], _SECRET_ASK)
        self.assertEqual(self.status()['pending_asks'][0]['name'], 'STRIPE_KEY')
        self.press({'answer': {'id': 'ask-1', 'value': 'sk_test_zzzz9'}})
        item = self.beat(unit['work_id'])['inbox'][0]
        self.assertEqual(item['value'], 'saved')
        cred = ProjectCredential.objects.get(project=self.project)
        self.assertEqual(cred.app_env.get('STRIPE_KEY'), 'sk_test_zzzz9')
        self.assertNotIn('sk_test_zzzz9', self._kept(unit))

    def test_a_refused_name_is_not_stored_and_the_beat_still_answers(self):
        self.press()
        unit = self.claim()
        res = self.beat(unit['work_id'], secrets={'bad name': 'x' * 10})
        self.assertIn('cancel', res)
        cred = ProjectCredential.objects.filter(project=self.project).first()
        self.assertNotIn('bad name', (cred.app_env if cred else {}))


class TestAnOrdinaryAnswer(BoxTalkCase):
    def test_a_credential_in_it_is_stored_and_the_inbox_only_holds_a_mask(self):
        self.press()
        unit = self.claim()
        self.beat(
            unit['work_id'],
            {
                'event': 'needs_you',
                'ask': {'id': 'ask-2', 'kind': 'question', 'question': 'Login?'},
            },
        )
        self.press({'answer': {'id': 'ask-2', 'value': 'admin, the password is Hx77loginSecret'}})
        item = self.beat(unit['work_id'])['inbox'][0]
        self.assertEqual(item['secrets'], ['PASSWORD'])
        self.assertNotIn('Hx77loginSecret', json.dumps(item))
        cred = ProjectCredential.objects.get(project=self.project)
        self.assertEqual(cred.app_env.get('PASSWORD'), 'Hx77loginSecret')
