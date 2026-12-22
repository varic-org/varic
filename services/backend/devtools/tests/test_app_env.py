"""Per-project app-env (encrypted user env vars) — model + owner-API coverage.

app_env is secret-bearing: encrypted at rest on ProjectCredential, write-only, and NEVER
echoed. The status endpoint returns KEY NAMES only; values never leave the box. These tests
run against local Postgres (TestCase) with a freshly generated Fernet key.
"""

from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from ..factories import mkproject, repos_listed
from ..models import ProjectCredential, ProjectSettingChange

_PRIMARY_KEY = Fernet.generate_key().decode()


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class AppEnvModelTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ae_u', 'u@test.com', 'pw')
        self.project = mkproject(name='P', github_repo='o/r', owner=self.user)

    def test_round_trip_and_ciphertext_hides_values(self):
        cred = ProjectCredential.objects.create(project=self.project)
        cred.app_env = {'DATABASE_URL': 'postgres://secret', 'FLAG': 'on'}
        cred.save()
        self.assertIsNotNone(cred.app_env_enc)
        # The plaintext secret value must not appear in the ciphertext bytes.
        self.assertNotIn(b'postgres://secret', bytes(cred.app_env_enc))

        cred.refresh_from_db()
        self.assertEqual(cred.app_env, {'DATABASE_URL': 'postgres://secret', 'FLAG': 'on'})

    def test_empty_clears(self):
        cred = ProjectCredential.objects.create(project=self.project)
        cred.app_env = {'X': '1'}
        cred.save()
        self.assertIsNotNone(cred.app_env_enc)
        cred.app_env = {}
        self.assertIsNone(cred.app_env_enc)
        self.assertEqual(cred.app_env, {})

    def test_unset_is_empty_dict(self):
        cred = ProjectCredential.objects.create(project=self.project)
        self.assertEqual(cred.app_env, {})

    def test_corrupt_blob_degrades_to_empty_not_crash(self):
        """A blob that outlived its key / got corrupted must NOT 500 the read or crash the
        boot — it fails closed to {} (no leak) with a warning."""
        cred = ProjectCredential.objects.create(
            project=self.project, app_env_enc=b'not-a-fernet-token'
        )
        self.assertEqual(cred.app_env, {})


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class AppEnvApiTest(TestCase):
    def setUp(self):
        repos_listed(self)
        self.user_a = User.objects.create_user('ae_a', 'a@test.com', 'pwA')
        self.user_b = User.objects.create_user('ae_b', 'b@test.com', 'pwB')
        self.project_a = mkproject(name='A', github_repo='a/a', owner=self.user_a)
        self.project_b = mkproject(name='B', github_repo='b/b', owner=self.user_b)
        self.client.force_login(self.user_a)

    def _url(self, pid=None):
        return f'/api/devtools/projects/{pid or self.project_a.id}/app-env/'

    def test_get_status_no_row_is_200_empty(self):
        resp = self.client.get(self._url())
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json(), {'keys': [], 'count': 0})
        self.assertFalse(ProjectCredential.objects.filter(project=self.project_a).exists())

    def test_put_stores_and_status_returns_key_names_not_values(self):
        resp = self.client.put(
            self._url(),
            data={'env': {'DATABASE_URL': 'postgres://s', 'API_KEY': 'sk-hidden'}},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(sorted(body['keys']), ['API_KEY', 'DATABASE_URL'])
        self.assertEqual(body['count'], 2)
        # No value ever appears in the response payload.
        self.assertNotIn('sk-hidden', resp.content.decode())
        self.assertNotIn('postgres://s', resp.content.decode())
        # Persisted + decryptable.
        cred = ProjectCredential.objects.get(project=self.project_a)
        self.assertEqual(cred.app_env, {'DATABASE_URL': 'postgres://s', 'API_KEY': 'sk-hidden'})

    def test_put_is_merge_upsert(self):
        """A second write ADDS/OVERWRITES; untouched keys survive (values never read back)."""
        self.client.put(
            self._url(), data={'env': {'A': '1', 'B': '2'}}, content_type='application/json'
        )
        resp = self.client.put(
            self._url(), data={'env': {'B': '22', 'C': '3'}}, content_type='application/json'
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['keys'], ['A', 'B', 'C'])
        cred = ProjectCredential.objects.get(project=self.project_a)
        self.assertEqual(cred.app_env, {'A': '1', 'B': '22', 'C': '3'})  # A survived, B updated

    def test_put_remove_deletes_specific_keys(self):
        self.client.put(
            self._url(),
            data={'env': {'A': '1', 'B': '2', 'C': '3'}},
            content_type='application/json',
        )
        resp = self.client.put(
            self._url(), data={'env': {}, 'remove': ['B']}, content_type='application/json'
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['keys'], ['A', 'C'])
        cred = ProjectCredential.objects.get(project=self.project_a)
        self.assertEqual(cred.app_env, {'A': '1', 'C': '3'})

    def test_put_upsert_and_remove_in_one_call(self):
        self.client.put(
            self._url(), data={'env': {'A': '1', 'B': '2'}}, content_type='application/json'
        )
        resp = self.client.put(
            self._url(), data={'env': {'C': '3'}, 'remove': ['A']}, content_type='application/json'
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['keys'], ['B', 'C'])

    def test_put_rejects_malformed_key_422(self):
        resp = self.client.put(
            self._url(), data={'env': {'BAD KEY': 'x'}}, content_type='application/json'
        )
        self.assertEqual(resp.status_code, 422, resp.content)
        self.assertIn('BAD KEY', resp.json()['detail'])
        # Nothing stored on a rejected write.
        self.assertFalse(
            ProjectCredential.objects.filter(
                project=self.project_a, app_env_enc__isnull=False
            ).exists()
        )

    def test_put_rejects_forbidden_and_reserved_prefix_422(self):
        for bad in ('ANTHROPIC_API_KEY', 'POSTGRES_PASSWORD', 'NPM_CONFIG_REGISTRY', 'VARIC_FOO'):
            resp = self.client.put(
                self._url(), data={'env': {bad: 'x'}}, content_type='application/json'
            )
            self.assertEqual(resp.status_code, 422, f'{bad}: {resp.content}')
            self.assertIn(bad, resp.json()['detail'])

    def test_put_records_audit_key_names_only(self):
        self.client.put(
            self._url(),
            data={'env': {'DATABASE_URL': 'postgres://s'}},
            content_type='application/json',
        )
        change = ProjectSettingChange.objects.get(project=self.project_a, field='app_env')
        self.assertEqual(change.new_value, 'DATABASE_URL')
        # The secret VALUE must never reach the audit trail.
        self.assertNotIn('postgres://s', change.new_value)
        self.assertNotIn('postgres://s', change.old_value)

    def test_cannot_read_other_users_app_env(self):
        resp = self.client.get(self._url(self.project_b.id))
        self.assertEqual(resp.status_code, 404)

    def test_cannot_write_other_users_app_env(self):
        resp = self.client.put(
            self._url(self.project_b.id), data={'env': {'X': '1'}}, content_type='application/json'
        )
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(ProjectCredential.objects.filter(project=self.project_b).exists())

    def test_create_project_with_app_env(self):
        resp = self.client.post(
            '/api/devtools/projects/',
            data={'name': 'New', 'github_repo': 'x/y', 'app_env': {'DATABASE_URL': 'postgres://c'}},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        pid = resp.json()['id']
        cred = ProjectCredential.objects.get(project_id=pid)
        self.assertEqual(cred.app_env, {'DATABASE_URL': 'postgres://c'})

    def test_create_project_rejects_malformed_app_env_key(self):
        resp = self.client.post(
            '/api/devtools/projects/',
            data={'name': 'Bad', 'github_repo': 'x/y', 'app_env': {'BAD KEY': 'x'}},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 422, resp.content)
