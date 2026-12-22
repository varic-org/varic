from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from ..credresolve import anthropic_key_for, model_keys
from ..crypto import CredentialEncryptionError, decrypt, encrypt, rotate
from ..factories import (
    _PRIMARY_KEY,
    _fernet_key,
    give_anthropic,
    mkproject,
    repos_listed,
)
from ..models import (
    Project,
    ProjectCredential,
)


@tag('desktop')
class CredentialCryptoTest(TestCase):
    """Crypto round-trip, MultiFernet rotation, and fail-fast behavior."""

    @override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
    def test_round_trip_and_ciphertext_differs_from_plaintext(self):
        plaintext = 'ghp_supersecret_TOKEN_123'
        ct = encrypt(plaintext)
        self.assertIsInstance(ct, bytes)
        # Ciphertext must not contain the plaintext bytes anywhere.
        self.assertNotIn(plaintext.encode(), ct)
        self.assertNotEqual(ct, plaintext.encode())
        self.assertEqual(decrypt(ct), plaintext)

    @override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
    def test_round_trip_unicode_and_empty_string(self):
        # Adversarial inputs: unicode + empty string still round-trip.
        for plaintext in ('', 'tøken-ünïcode-🔑', ' leading/trailing '):
            ct = encrypt(plaintext)
            self.assertEqual(decrypt(ct), plaintext)

    def test_multifernet_new_then_old_decrypts_token_written_with_old(self):
        """Key list [new, old] must decrypt a token that was written under old —
        this is the whole point of MultiFernet for zero-downtime rotation."""
        old_key = _fernet_key()
        new_key = _fernet_key()

        # Write a token under OLD only.
        with override_settings(CREDENTIAL_ENCRYPTION_KEY=old_key):
            ct_old = encrypt('written-with-old')

        # Now configure [new (primary), old]. decrypt must still succeed.
        with override_settings(CREDENTIAL_ENCRYPTION_KEY=f'{new_key},{old_key}'):
            self.assertEqual(decrypt(ct_old), 'written-with-old')

            # rotate() must re-encrypt under the NEW primary so the token then
            # decrypts even if old is later dropped.
            ct_rotated = rotate(ct_old)
            self.assertIsInstance(ct_rotated, bytes)
            self.assertNotEqual(bytes(ct_rotated), bytes(ct_old))

        # Drop OLD entirely. The rotated token must still decrypt; the original
        # old-only ciphertext must NOT.
        with override_settings(CREDENTIAL_ENCRYPTION_KEY=new_key):
            self.assertEqual(decrypt(ct_rotated), 'written-with-old')
            with self.assertRaises(Exception):  # noqa: B017
                decrypt(ct_old)

    @override_settings(CREDENTIAL_ENCRYPTION_KEY='')
    def test_fail_fast_when_key_empty(self):
        with self.assertRaises(CredentialEncryptionError):
            encrypt('x')
        with self.assertRaises(CredentialEncryptionError):
            decrypt(b'x')

    @override_settings(CREDENTIAL_ENCRYPTION_KEY='   ')
    def test_fail_fast_when_key_whitespace_only(self):
        # Adversarial: whitespace-only is not a real key.
        with self.assertRaises(CredentialEncryptionError):
            encrypt('x')

    @override_settings(CREDENTIAL_ENCRYPTION_KEY='not-a-valid-fernet-key')
    def test_fail_fast_when_key_malformed(self):
        with self.assertRaises(CredentialEncryptionError):
            encrypt('x')


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class CredentialModelPropsTest(TestCase):
    """Model decrypt-on-access properties: setting encrypts, getting decrypts,
    clearing nulls the enc column. Plaintext is never persisted.

    The GitHub and Anthropic props are gone (Step 6b — both identities live on a
    `Connection`), so what is left on this row is the app-env. It is the same contract,
    asserted on the columns that still exist; `extra_provider_keys` gets the same treatment
    in `ProviderKeysTest` below, and the connection's own round-trip is
    `devtools.tests.test_credwrite.test_the_secret_is_encrypted_at_rest`.
    """

    def setUp(self):
        self.user = User.objects.create_user('cred_model', 'cm@test.com', 'pw')
        self.project = mkproject(
            name='P',
            github_repo='owner/repo',
            owner=self.user,
        )

    def test_setter_encrypts_and_getter_decrypts(self):
        cred = ProjectCredential(project=self.project)
        cred.app_env = {'DATABASE_URL': 'postgres://secret'}
        cred.save()

        self.assertIsNotNone(cred.app_env_enc)
        # The enc column must NOT contain the plaintext.
        self.assertNotIn(b'postgres://secret', bytes(cred.app_env_enc))

        # Re-read from DB and decrypt via the property.
        fresh = ProjectCredential.objects.get(pk=cred.pk)
        self.assertEqual(fresh.app_env, {'DATABASE_URL': 'postgres://secret'})

    def test_setting_empty_or_none_clears_enc_column(self):
        cred = ProjectCredential(project=self.project)
        cred.app_env = {'DATABASE_URL': 'postgres://secret'}
        cred.save()
        self.assertIsNotNone(cred.app_env_enc)

        cred.app_env = {}  # empty clears
        self.assertIsNone(cred.app_env_enc)
        self.assertEqual(cred.app_env, {})


class ProviderKeysTest(TestCase):
    """Per-provider API keys (MULTI_RUNTIME Phase 5 / QM_SLICE_8).

    Cloud is API keys only — a mixed-vendor harness resolves a credential per
    stage from ONE dict, so the wire contract is per-provider. Anthropic is NOT in this
    row's blob and never was: it is an identity, so it lives on a `Connection` and is
    RESOLVED into the merged view."""

    def setUp(self):
        repos_listed(self)
        self.user = User.objects.create_user('provkeys', 'pk@test.com', 'pw')
        self.project = mkproject(name='P', github_repo='owner/repo', owner=self.user)

    def test_blob_encrypts_and_never_holds_plaintext(self):
        cred = ProjectCredential(project=self.project)
        cred.extra_provider_keys = {'openai': 'sk-openai-secret'}
        cred.save()
        self.assertIsNotNone(cred.provider_keys_enc)
        self.assertNotIn(b'sk-openai-secret', bytes(cred.provider_keys_enc))
        fresh = ProjectCredential.objects.get(pk=cred.pk)
        self.assertEqual(fresh.extra_provider_keys, {'openai': 'sk-openai-secret'})

    def test_provider_keys_merges_the_resolved_anthropic_credential(self):
        """The runner reads ONE dict; where each key is stored is our business.

        This is the fix R291 names rather than a detail of storage: an Anthropic key living
        only in Integrations used to make a project look Anthropic-less to the model picker
        and the claim gate, while a workflow LLM node ran happily on that same key."""
        cred = ProjectCredential(project=self.project)
        cred.extra_provider_keys = {'openai': 'sk-openai-key'}
        cred.save()
        give_anthropic(self.project, 'sk-ant-key')
        self.assertEqual(
            model_keys(self.project), {'anthropic': 'sk-ant-key', 'openai': 'sk-openai-key'}
        )

    def test_no_keys_yields_an_empty_dict_not_none(self):
        cred = ProjectCredential.objects.create(project=self.project)
        self.assertEqual(cred.extra_provider_keys, {})
        self.assertEqual(model_keys(self.project), {})

    def test_blank_values_are_dropped_on_write(self):
        cred = ProjectCredential(project=self.project)
        cred.extra_provider_keys = {'openai': '  ', 'deepseek': 'sk-ds'}
        self.assertEqual(cred.extra_provider_keys, {'deepseek': 'sk-ds'})

    def test_corrupt_blob_degrades_to_empty_rather_than_500(self):
        """Fails CLOSED — a key that outlived its blob must not take the whole
        credentials endpoint (and every run) down with it."""
        cred = ProjectCredential.objects.create(project=self.project)
        cred.provider_keys_enc = b'not-a-valid-fernet-token'
        cred.save()
        self.assertEqual(ProjectCredential.objects.get(pk=cred.pk).extra_provider_keys, {})

    def test_api_partial_write_sets_clears_and_leaves_alone(self):
        self.client.force_login(self.user)
        url = f'/api/devtools/projects/{self.project.id}/credentials/'

        self.client.put(
            url,
            data={'provider_keys': {'openai': 'sk-o', 'deepseek': 'sk-d'}},
            content_type='application/json',
        )
        cred = ProjectCredential.objects.get(project=self.project)
        self.assertEqual(cred.extra_provider_keys, {'openai': 'sk-o', 'deepseek': 'sk-d'})

        # blank clears ONLY that provider; the absent one is untouched
        self.client.put(
            url, data={'provider_keys': {'openai': ''}}, content_type='application/json'
        )
        cred.refresh_from_db()
        self.assertEqual(cred.extra_provider_keys, {'deepseek': 'sk-d'})

        # omitting the field entirely changes nothing
        self.client.put(url, data={'github_repo': 'owner/repo'}, content_type='application/json')
        cred.refresh_from_db()
        self.assertEqual(cred.extra_provider_keys, {'deepseek': 'sk-d'})

    def test_api_cannot_shadow_anthropic_through_the_blob(self):
        """Two storage locations for one provider would be a silent-precedence bug."""
        self.client.force_login(self.user)
        self.client.put(
            f'/api/devtools/projects/{self.project.id}/credentials/',
            data={'provider_keys': {'anthropic': 'sk-ant-sneaky'}},
            content_type='application/json',
        )
        cred = ProjectCredential.objects.get(project=self.project)
        self.assertNotIn('anthropic', cred.extra_provider_keys)

    def test_create_persists_provider_keys_from_either_surface(self):
        """The web app and the desktop app in cloud mode BOTH post here, so a key
        set at create must land in exactly one place regardless of surface."""
        self.client.force_login(self.user)
        r = self.client.post(
            '/api/devtools/projects/',
            data={
                'name': 'P2',
                'github_repo': 'o/r',
                'anthropic_key': 'sk-ant-api03-abcdefghij',
                'provider_keys': {'openai': 'sk-proj-abcdefghijklmnop'},
            },
            content_type='application/json',
        )
        self.assertIn(r.status_code, (200, 201), r.content[:300])
        cred = ProjectCredential.objects.get(project__name='P2')
        self.assertEqual(cred.extra_provider_keys, {'openai': 'sk-proj-abcdefghijklmnop'})
        # anthropic went to its CONNECTION, and the merged view still shows both
        self.assertEqual(
            anthropic_key_for(Project.objects.get(name='P2')), 'sk-ant-api03-abcdefghij'
        )
        self.assertEqual(set(model_keys(cred.project)), {'anthropic', 'openai'})

    def test_create_never_puts_anthropic_in_the_blob(self):
        self.client.force_login(self.user)
        self.client.post(
            '/api/devtools/projects/',
            data={
                'name': 'P3',
                'github_repo': 'o/r',
                'provider_keys': {
                    'anthropic': 'sk-ant-sneaky',
                    'openai': 'sk-proj-abcdefghijklmnop',
                },
            },
            content_type='application/json',
        )
        cred = ProjectCredential.objects.get(project__name='P3')
        self.assertNotIn('anthropic', cred.extra_provider_keys)
        self.assertIn('openai', cred.extra_provider_keys)

    def test_create_without_provider_keys_is_unchanged(self):
        """The overwhelmingly common create must not grow a credential row it
        never had."""
        self.client.force_login(self.user)
        self.client.post(
            '/api/devtools/projects/',
            data={'name': 'P4', 'github_repo': 'o/r'},
            content_type='application/json',
        )
        self.assertFalse(ProjectCredential.objects.filter(project__name='P4').exists())

    def test_status_reports_names_never_values(self):
        self.client.force_login(self.user)
        url = f'/api/devtools/projects/{self.project.id}/credentials/'
        self.client.put(
            url,
            data={'provider_keys': {'openai': 'sk-openai-secret'}},
            content_type='application/json',
        )
        body = self.client.get(url).content.decode()
        self.assertIn('openai', body)
        self.assertNotIn('sk-openai-secret', body)
