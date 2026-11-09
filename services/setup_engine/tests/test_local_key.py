"""A framework's local signing key is made by Varic, never asked for and never a "made-up"
value (R530): `DJANGO_SECRET_KEY` and its kind sign this install's own sessions only.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_local_key -v
"""

from __future__ import annotations

import types
import unittest

from setup_core.redact import Redactor
from setup_engine.agent_prompt import SYSTEM
from setup_engine.local_key import STORED, LocalKey, is_local_key
from setup_engine.project_secrets import ProjectSecrets


def _secrets(env=None, persist=None):
    saved = {}
    secrets = ProjectSecrets(
        Redactor(), lambda e: None, dict(env or {}), persist=persist or saved.__setitem__
    )
    secrets.machine = types.SimpleNamespace(env={})
    return secrets, saved


class LocalKeyTest(unittest.TestCase):
    def test_varic_makes_it_keeps_it_and_hands_it_over_under_the_projects_own_name(self):
        secrets, saved = _secrets()
        text, is_error = LocalKey(secrets).tool({'name': 'DJANGO_SECRET_KEY'})
        self.assertFalse(is_error, text)
        value = secrets.machine.env['DJANGO_SECRET_KEY']
        self.assertGreaterEqual(len(value), 50)
        # Stored under a name the project's environment may hold; the reply never shows it.
        self.assertEqual(saved, {STORED + 'DJANGO_SECRET_KEY': value})
        self.assertNotIn(value, text)
        self.assertEqual(secrets.redactor.text(f'key={value}'), 'key=••••')

    def test_the_next_run_signs_with_the_same_key(self):
        secrets, saved = _secrets()
        LocalKey(secrets).tool({'name': 'SECRET_KEY_BASE'})
        again, _ = _secrets(env=saved)
        LocalKey(again).tool({'name': 'SECRET_KEY_BASE'})
        self.assertEqual(
            again.machine.env['SECRET_KEY_BASE'], secrets.machine.env['SECRET_KEY_BASE']
        )

    def test_a_key_the_project_already_has_is_left_alone(self):
        secrets, saved = _secrets(env={'APP_KEY': 'zz-their-own'})
        text, is_error = LocalKey(secrets).tool({'name': 'APP_KEY'})
        self.assertFalse(is_error)
        self.assertIn('already has', text)
        self.assertEqual(saved, {})

    def test_anything_that_reaches_a_real_service_is_refused(self):
        for name in (
            'STRIPE_SECRET_KEY',
            'OPENAI_API_KEY',
            'DATABASE_URL',
            'AWS_SECRET_ACCESS_KEY',
        ):
            with self.subTest(name=name):
                self.assertFalse(is_local_key(name))
                text, is_error = LocalKey(_secrets()[0]).tool({'name': name})
                self.assertTrue(is_error)
                self.assertIn('ask_user', text)

    def test_the_agent_is_told_never_to_ask_for_one(self):
        self.assertIn('make_local_key', SYSTEM)


if __name__ == '__main__':
    unittest.main()
