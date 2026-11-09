"""`rotate_credential_key` must reach EVERY table holding Fernet material (R292).

The command had no test at all, and it covered two of the five encrypted columns in
the tree. That combination is why this file exists rather than a wider one. There are
THREE now — Step 6b dropped `github_token_enc` and `anthropic_key_enc`, because both
secrets live in `Connection.secret_config_enc`, which is the column the command used
to miss.

The drill each test runs is the real operational procedure, not a proxy for it:
write under the OLD key, configure [NEW, OLD], rotate, then **drop OLD** and read.
A test that rotates and reads while the old key is still configured proves nothing —
MultiFernet would decrypt an unrotated row perfectly well, so the assertion passes
whether or not the command touched the row at all.

`Connection.secret_config` carries the sharpest edge, and now carries the credentials
too. It is not alone: `extra_provider_keys` and `app_env` degrade to `{}` on an
undecryptable blob as well. EVERY remaining column fails SILENTLY, by deliberate
design — they fail closed so a dead key cannot 500 the claim gate. That posture is
right, and it is exactly why a skipped column is invisible: after the old key is
dropped such a row reads as a credential the user never configured. So
`assertEqual(..., {'token': ...})` is the assertion that matters, and
`assertNotEqual(conn.secret_config, {})` is the one that would have caught the
original gap.
"""

from cryptography.fernet import Fernet, InvalidToken
from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from agentbuilder.models import Connection

from ..factories import _fernet_key, mkproject
from ..models import ProjectCredential, WorkspaceCredential


class RotationCoversEveryEncryptedColumnTest(TestCase):
    """Rotate, drop the old key, and every secret in the tree still reads back."""

    def setUp(self):
        self.old_key = _fernet_key()
        self.new_key = _fernet_key()
        self.user = User.objects.create_user('rotate', 'rot@test.com', 'pw')
        self.project = mkproject(owner=self.user, name='rotate-me')

    def _write_everything_under_the_old_key(self):
        """Populate every encrypted column while OLD is the only configured key."""
        with override_settings(CREDENTIAL_ENCRYPTION_KEY=self.old_key):
            cred = ProjectCredential(project=self.project)
            cred.app_env = {'DATABASE_URL': 'postgres://secret'}
            cred.extra_provider_keys = {'google': 'goog-old-key'}
            cred.endpoint = {
                'base_url': 'https://gpu-01.acme.example',
                'auth_token': 'sk-my-own-server',
                'models': ['qwen2.5-coder:32b'],
            }
            cred.save()

            conn = Connection(
                owner=self.user, project=self.project, integration='github', name='GitHub'
            )
            conn.secret_config = {'token': 'ghp_connection_token'}
            conn.save()
            anthropic = Connection(
                owner=self.user, project=self.project, integration='anthropic', name='Anthropic'
            )
            anthropic.secret_config = {'api_key': 'sk-ant-old-key'}
            anthropic.save()
        self.anthropic_pk = anthropic.pk
        return cred.pk, conn.pk

    def test_every_secret_survives_dropping_the_old_key(self):
        cred_pk, conn_pk = self._write_everything_under_the_old_key()

        # [new primary, old] — the state during rotation.
        with override_settings(CREDENTIAL_ENCRYPTION_KEY=f'{self.new_key},{self.old_key}'):
            call_command('rotate_credential_key')

        # Step 4 of the procedure: the old key is GONE. Anything the command missed
        # is now unreadable — loudly for ProjectCredential, silently for Connection.
        with override_settings(CREDENTIAL_ENCRYPTION_KEY=self.new_key):
            cred = ProjectCredential.objects.get(pk=cred_pk)
            self.assertEqual(cred.app_env, {'DATABASE_URL': 'postgres://secret'})
            self.assertEqual(cred.extra_provider_keys.get('google'), 'goog-old-key')
            # Degrades to {} on an unreadable blob exactly like app_env, so a column the
            # command skipped reads after step 4 as a server the user never connected.
            self.assertEqual(cred.endpoint.get('auth_token'), 'sk-my-own-server')
            self.assertEqual(cred.endpoint.get('base_url'), 'https://gpu-01.acme.example')

            conn = Connection.objects.get(pk=conn_pk)
            # The silent-loss signature: an empty dict, no exception, no log line. This is
            # now where BOTH credentials live, so this one assertion is the whole shard.
            self.assertNotEqual(conn.secret_config, {})
            self.assertEqual(conn.secret_config, {'token': 'ghp_connection_token'})
            self.assertEqual(
                Connection.objects.get(pk=self.anthropic_pk).secret_config,
                {'api_key': 'sk-ant-old-key'},
            )

    def test_a_connection_secret_is_actually_re_encrypted_not_merely_readable(self):
        """The ciphertext must change. Reading correctly under [new, old] would pass
        even if the command never wrote, so assert the bytes moved."""
        _, conn_pk = self._write_everything_under_the_old_key()
        before = bytes(Connection.objects.get(pk=conn_pk).secret_config_enc)

        with override_settings(CREDENTIAL_ENCRYPTION_KEY=f'{self.new_key},{self.old_key}'):
            call_command('rotate_credential_key')

        after = bytes(Connection.objects.get(pk=conn_pk).secret_config_enc)
        self.assertNotEqual(before, after)
        # And the new ciphertext is readable by the NEW key alone.
        with override_settings(CREDENTIAL_ENCRYPTION_KEY=self.new_key):
            self.assertEqual(
                Connection.objects.get(pk=conn_pk).secret_config, {'token': 'ghp_connection_token'}
            )

    def test_rotation_is_idempotent(self):
        cred_pk, conn_pk = self._write_everything_under_the_old_key()
        with override_settings(CREDENTIAL_ENCRYPTION_KEY=f'{self.new_key},{self.old_key}'):
            call_command('rotate_credential_key')
            call_command('rotate_credential_key')

        with override_settings(CREDENTIAL_ENCRYPTION_KEY=self.new_key):
            self.assertEqual(
                ProjectCredential.objects.get(pk=cred_pk).app_env,
                {'DATABASE_URL': 'postgres://secret'},
            )
            self.assertEqual(
                Connection.objects.get(pk=conn_pk).secret_config, {'token': 'ghp_connection_token'}
            )

    def test_a_row_no_configured_key_can_read_fails_the_run_and_writes_nothing(self):
        """A damaged row must stop the rotation, not be skipped past. The operator's
        very next step is to drop a key, and skipping is how that becomes data loss."""
        _, conn_pk = self._write_everything_under_the_old_key()
        stranger = _fernet_key()

        with override_settings(CREDENTIAL_ENCRYPTION_KEY=f'{self.new_key},{stranger}'):
            with self.assertRaises(CommandError) as caught:
                call_command('rotate_credential_key')
            self.assertIn('CREDENTIAL_ENCRYPTION_KEY', str(caught.exception))

        # Nothing was written: the row still decrypts under its original key.
        with override_settings(CREDENTIAL_ENCRYPTION_KEY=self.old_key):
            self.assertEqual(
                Connection.objects.get(pk=conn_pk).secret_config, {'token': 'ghp_connection_token'}
            )

    def test_dry_run_reports_both_tables_and_writes_nothing(self):
        _, conn_pk = self._write_everything_under_the_old_key()
        before = bytes(Connection.objects.get(pk=conn_pk).secret_config_enc)

        with override_settings(CREDENTIAL_ENCRYPTION_KEY=f'{self.new_key},{self.old_key}'):
            call_command('rotate_credential_key', '--dry-run')

        self.assertEqual(bytes(Connection.objects.get(pk=conn_pk).secret_config_enc), before)

    def test_an_empty_connection_is_left_alone(self):
        """A connection with no secret must not be written, and must not raise."""
        conn = Connection.objects.create(
            owner=self.user, project=self.project, integration='slack', name='Slack'
        )
        with override_settings(CREDENTIAL_ENCRYPTION_KEY=f'{self.new_key},{self.old_key}'):
            call_command('rotate_credential_key')
        conn.refresh_from_db()
        self.assertFalse(conn.secret_config_enc)
        self.assertEqual(conn.secret_config, {})


class RotationTargetsAreCompleteTest(TestCase):
    """The gap this shard exists for was a MISSING TABLE, not a broken loop.

    So pin the enumeration itself: every BinaryField named `*_enc` on the models that
    hold credentials must appear in the command's target list. A new encrypted column
    added without a line here would otherwise be invisible until a key drop.
    """

    def test_every_encrypted_column_in_the_tree_is_a_rotation_target(self):
        from devtools.management.commands.rotate_credential_key import _targets

        covered = {(label, f) for label, _qs, fields in _targets() for f in fields}

        for model, label in (
            (ProjectCredential, 'credential'),
            (Connection, 'connection'),
            (WorkspaceCredential, 'workspace'),
        ):
            declared = {
                (label, f.name) for f in model._meta.get_fields() if f.name.endswith('_enc')
            }
            missing = declared - covered
            self.assertEqual(
                missing,
                set(),
                f'{model.__name__} has encrypted column(s) {sorted(n for _, n in missing)} that '
                'rotate_credential_key does not rotate. Add them to _targets(); a key rotation '
                'would otherwise leave them on the old key and dropping it would destroy them.',
            )


class RotationKeyMaterialTest(TestCase):
    """Guard the assumption the drill rests on: a fresh key really cannot read old bytes."""

    def test_two_generated_keys_are_not_interchangeable(self):
        a, b = _fernet_key(), _fernet_key()
        token = Fernet(a.encode()).encrypt(b'x')
        with self.assertRaises(InvalidToken):
            Fernet(b.encode()).decrypt(token)
