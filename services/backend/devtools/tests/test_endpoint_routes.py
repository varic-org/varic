"""Your server (cloud plane): the save, read and disconnect routes, and the encrypted blob.

The connection is an ADDRESS plus an OPTIONAL key, held as one encrypted blob because the
address can hide a secret. No read serves the key — nor the address as typed.

Hermetic. A save adopts a finished Test server run (`finished_run`) and the guard it re-runs
sees patched DNS. Nothing here dials anything.
"""

import json
from unittest import mock

from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from credentials_core import urlguard

from ..endpoint_checks_harness import finished_run, public_dns, tested
from ..factories import mkproject
from ..models import ProjectCredential

_PRIMARY_KEY = Fernet.generate_key().decode()

# What a person TYPES, and what is STORED. They differ by the version segment: every
# dialler appends its own (`serverprobe.MODELS_PATH`, `wire_chat.CHAT_PATH`), so the
# canonicaliser absorbs a trailing `/v1` and the two spellings name one server
# (credentials_core.tests.test_urlguard `ABaseUrlThatAlreadyNamesV1`). Typing the
# version is the common case — it is what the openai SDK and every curl example ask
# for — so the fixture types it and asserts the stored form.
SERVER = 'https://gpu-01.acme.example/v1'
SERVER_STORED = 'https://gpu-01.acme.example'
KEY = 'sk-my-own-server'
MODELS = ('qwen2.5-coder:32b', 'llama3.3:70b')
EMBEDDER = 'nomic-embed-text:latest'


def _ok(models=MODELS, embedding_models=(), tool_support=''):
    return tested(models=models, embedding_models=embedding_models, tool_support=tool_support)


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class EndpointBlobTest(TestCase):
    """The storage half: encrypted at rest, normalised on the way in, fails CLOSED."""

    def setUp(self):
        self.user = User.objects.create_user('ep_m', 'm@test.com', 'pw')
        self.project = mkproject(name='P', github_repo='o/r', owner=self.user)

    def test_round_trip_and_ciphertext_hides_the_key_and_the_address(self):
        cred = ProjectCredential.objects.create(project=self.project)
        cred.endpoint = {'base_url': SERVER, 'auth_token': KEY, 'models': list(MODELS)}
        cred.save()
        self.assertNotIn(KEY.encode(), bytes(cred.endpoint_enc))
        self.assertNotIn(b'gpu-01.acme.example', bytes(cred.endpoint_enc))

        cred.refresh_from_db()
        self.assertEqual(
            cred.endpoint,
            {
                'base_url': SERVER_STORED,
                'auth_token': KEY,
                'models': list(MODELS),
                # Positive evidence only, so the empty case is "the server said nothing",
                # i.e. every model selectable — never a guess that disables a working one.
                'embedding_models': [],
                # Same discipline about the SERVER: '' is "nobody asked", which refuses
                # nothing. Only 'no-tools' ever stops a turn.
                'tool_support': '',
                # The compatibility record — empty when the probe measured nothing, and
                # named in the setter's whitelist (D18) so it reaches disk at all.
                'compat': {},
                # Test server's summary — statuses only, empty when no run was adopted.
                'checks': {},
            },
        )

    def test_trailing_slash_is_normalised_so_the_probe_and_the_wire_agree(self):
        cred = ProjectCredential.objects.create(project=self.project)
        # The trailing `/v1` goes too, and that is the same normalisation for the same
        # reason: every dialler appends its own version segment, so a stored `/v1` was
        # dialled as `/v1/v1/models` and 404'd (credentials_core.tests.test_urlguard
        # `ABaseUrlThatAlreadyNamesV1`). Whitespace, slash and version are one rule.
        cred.endpoint = {'base_url': '  https://box.example/v1/  ', 'auth_token': ' k '}
        self.assertEqual(cred.endpoint['base_url'], 'https://box.example')
        self.assertEqual(cred.endpoint['auth_token'], 'k')

    def test_an_empty_address_clears_the_whole_connection(self):
        cred = ProjectCredential.objects.create(project=self.project)
        cred.endpoint = {'base_url': SERVER, 'auth_token': KEY, 'models': list(MODELS)}
        self.assertIsNotNone(cred.endpoint_enc)
        cred.endpoint = {}
        self.assertIsNone(cred.endpoint_enc)
        self.assertEqual(cred.endpoint, {})

    def test_corrupt_blob_degrades_to_absent_and_never_raises(self):
        """R127 put this row on the claim gate's path: a raise here 500s every claim."""
        cred = ProjectCredential.objects.create(
            project=self.project, endpoint_enc=b'not-a-fernet-token'
        )
        self.assertEqual(cred.endpoint, {})


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class EndpointRouteTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ep_a', 'a@test.com', 'pwA')
        self.other = User.objects.create_user('ep_b', 'b@test.com', 'pwB')
        self.project = mkproject(name='A', github_repo='a/a', owner=self.user)
        self.foreign = mkproject(name='B', github_repo='b/b', owner=self.other)
        self.client.force_login(self.user)

    def _url(self, project=None):
        return f'/api/devtools/projects/{(project or self.project).id}/endpoint/'

    def _save(self, base_url=SERVER, token=KEY, verdict=None):
        # The save adopts a finished Test server run (R553); this is that run.
        finished_run(
            self.user, self.project, base_url=base_url, token=token, verdict=verdict or _ok()
        )
        with mock.patch('socket.getaddrinfo', side_effect=public_dns):
            return self.client.put(
                self._url(),
                data={'base_url': base_url, 'token': token},
                content_type='application/json',
            )

    def _stored(self):
        cred = ProjectCredential.objects.filter(project=self.project).first()
        return cred.endpoint if cred else {}

    # ── save ───────────────────────────────────────────────────────────────

    def test_save_then_read_serves_host_and_models_but_never_the_token(self):
        resp = self._save()
        self.assertEqual(resp.status_code, 200, resp.content)
        resp = self.client.get(self._url())
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        # The summary of the run the save stood on (R553), statuses only.
        self.assertEqual(body.pop('checks')['models']['qwen2.5-coder:32b']['verdict'], 'ready')
        # The listing's fingerprint (`team_pass.fingerprint`): a hash of what is above, no secret.
        self.assertRegex(body.pop('listing'), r'^[0-9a-f]{16}$')
        self.assertEqual(
            body,
            {
                'connected': True,
                'host': 'https://gpu-01.acme.example',
                'models': list(MODELS),
                'embedding_models': [],
                'tool_support': '',
                'compat': {},
                'token_set': True,
            },
        )
        self.assertNotIn(KEY, resp.content.decode())

    def test_read_never_serves_a_secret_pasted_inside_the_address(self):
        """A URL may carry credentials. The read publishes scheme+host+port, so it cannot."""
        # Written straight to the blob: a save refuses such an address now (the guard runs on
        # every save), so this is the blob an older build stored.
        cred = ProjectCredential.objects.create(project=self.project)
        cred.endpoint = {'base_url': 'https://user:hunter2@box.example:8443/v1', 'models': ['m']}
        cred.save()
        resp = self.client.get(self._url())
        self.assertEqual(resp.json()['host'], 'https://box.example:8443')
        self.assertNotIn('hunter2', resp.content.decode())
        self.assertNotIn('user:', resp.content.decode())

    def test_a_save_that_skipped_the_test_is_revalidated_server_side(self):
        """No client can store a guard-refused server by not pressing Test."""
        resp = self.client.put(
            self._url(),
            data={'base_url': 'http://gpu-01.acme.example', 'token': KEY},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 422, resp.content)
        self.assertEqual(resp.json()['detail'], urlguard.CLOUD_NEEDS_HTTPS)
        self.assertEqual(self._stored(), {})

    def test_a_server_that_refuses_the_key_is_not_stored(self):
        refused = tested(False, 'Your server rejected that key (HTTP 401).')
        resp = self._save(verdict=refused)
        self.assertEqual(resp.status_code, 422, resp.content)
        self.assertEqual(resp.json()['detail'], refused['error'])
        self.assertEqual(self._stored(), {})

    def test_keyless_server_reads_as_connected(self):
        """A llama-server started with no --api-key is connected, not half-connected."""
        self._save(token='')
        body = self.client.get(self._url()).json()
        self.assertTrue(body['connected'])
        self.assertFalse(body['token_set'])

    def test_every_route_that_answers_says_which_models_cannot_chat(self):
        """THE DROP, on this plane. `save_endpoint` writes `embedding_models` into the blob
        and `_status_out` read four keys back out of it, so the fact survived encryption and
        died on the wire — and the SPA, which is compiled once for both planes, has nothing
        but these bodies to render from.

        Both answers, because the save and the read both fill the connected pane's list."""
        served = (*MODELS, EMBEDDER)
        verdict = _ok(models=served, embedding_models=(EMBEDDER,))

        saved = self._save(verdict=verdict)
        self.assertEqual(saved.json()['embedding_models'], [EMBEDDER])

        read = self.client.get(self._url())
        self.assertEqual(read.json()['models'], list(served))
        self.assertEqual(read.json()['embedding_models'], [EMBEDDER])

    def test_a_server_that_classified_nothing_answers_with_an_empty_list_not_a_missing_key(self):
        """vLLM and llama.cpp answer no capability route, and a blob written before this
        existed carries no key at all. Both are "the server said nothing", and the field is
        always present so no reader has to tell them apart."""
        self._save()
        self.assertEqual(self.client.get(self._url()).json()['embedding_models'], [])

    def test_a_project_with_no_credential_row_reads_as_disconnected(self):
        self.assertEqual(
            self.client.get(self._url()).json(),
            {
                'connected': False,
                'host': '',
                'models': [],
                'embedding_models': [],
                'tool_support': '',
                'compat': {},
                'token_set': False,
                'checks': {},
                'listing': '',
            },
        )

    # ── disconnect ─────────────────────────────────────────────────────────

    def test_disconnect_clears_the_address_the_key_and_the_models(self):
        self._save()
        resp = self.client.delete(self._url())
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(
            resp.json(),
            {
                'connected': False,
                'host': '',
                'models': [],
                'embedding_models': [],
                'tool_support': '',
                'compat': {},
                'token_set': False,
                'checks': {},
                'listing': '',
            },
        )
        self.assertEqual(self._stored(), {})

    def test_disconnect_on_a_project_with_nothing_connected_is_not_an_error(self):
        self.assertEqual(self.client.delete(self._url()).status_code, 200)

    # ── tenancy ────────────────────────────────────────────────────────────

    def test_another_users_project_is_404_not_403(self):
        """Tenant boundaries stay opaque: forbidden and nonexistent read the same."""
        for method, url in (
            (self.client.get, self._url(self.foreign)),
            (self.client.delete, self._url(self.foreign)),
        ):
            self.assertEqual(method(url).status_code, 404)


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class WhetherTheServerCanRunATooledTurnSurvivesTheRoundTrip(TestCase):
    """The connect probe's third answer, through the CLOUD's storage shape.

    The local plane keeps three attributes on a project row; this one keeps the same facts
    as keys inside one encrypted blob. The mirror is what makes the SPA — compiled once and
    shipped to both — say the same thing about the same server, so the same three values
    have to survive the same round trip here.

    `unknown` and `''` are two ways of not knowing and neither may be normalised into the
    other on the way through: only `no-tools` ever refuses a turn, and a store that cannot
    tell "asked and could not tell" from "never asked" is one refactor from refusing both.
    """

    def setUp(self):
        self.user = User.objects.create_user('ep_t', 't@test.com', 'pw')
        self.project = mkproject(name='P', github_repo='o/r', owner=self.user)
        self.client.force_login(self.user)

    def _url(self):
        return f'/api/devtools/projects/{self.project.id}/endpoint/'

    def _save(self, tool_support):
        verdict = _ok(tool_support=tool_support)
        finished_run(self.user, self.project, base_url=SERVER, token=KEY, verdict=verdict)
        with mock.patch('socket.getaddrinfo', side_effect=public_dns):
            return self.client.put(
                self._url(),
                data=json.dumps({'base_url': SERVER, 'token': KEY}),
                content_type='application/json',
            )

    def test_every_answer_is_stored_in_the_blob_and_served_back_unchanged(self):
        for answer in ('tools', 'no-tools', 'unknown', ''):
            with self.subTest(answer or '(absent)'):
                self.assertEqual(self._save(answer).status_code, 200)
                cred = ProjectCredential.objects.get(project=self.project)
                self.assertEqual(cred.endpoint['tool_support'], answer)
                read = self.client.get(self._url())
                self.assertEqual(read.json()['tool_support'], answer)

    def test_a_blob_written_before_the_key_existed_reads_as_unknown(self):
        """No migration, because there is nothing to migrate: an absent key in an encrypted
        JSON payload reads as '' and '' warns nobody and refuses nothing."""
        cred = ProjectCredential.objects.create(project=self.project)
        cred.endpoint = {'base_url': SERVER, 'auth_token': KEY, 'models': list(MODELS)}
        cred.save()
        self.assertEqual(self.client.get(self._url()).json()['tool_support'], '')

    def test_disconnect_takes_it_off_with_the_rest(self):
        self._save('no-tools')
        resp = self.client.delete(self._url())
        self.assertEqual(resp.json()['tool_support'], '')
        self.assertEqual(ProjectCredential.objects.get(project=self.project).endpoint, {})
