"""Your server (cloud plane): saving one that will not say what it serves.

The model the user named has to land in `endpoint_enc` as the stored list, because there is
no listing to re-derive it from and R351 forbids a re-probe on read.

Hermetic: the save adopts a hand-written Test server run. Nothing here dials anything.
"""

import json
from unittest import mock

from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from ..endpoint_checks_harness import finished_run, public_dns, tested
from ..factories import mkproject
from ..models import ProjectCredential

_PRIMARY_KEY = Fernet.generate_key().decode()

SERVER = 'https://api.vendor.example/anthropic'
KEY = 'sk-vendor-key'
NAMED = 'kimi-k2-0905-preview'


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class AServerThatListsNothingConnectsOnANamedModel(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ep_u', 'u@test.com', 'pw')
        self.project = mkproject(name='P', github_repo='o/r', owner=self.user)
        self.client.force_login(self.user)
        # A server with no listing: the run's answer is the name it was handed, as the list.
        finished_run(
            self.user,
            self.project,
            base_url=SERVER,
            token=KEY,
            model=NAMED,
            verdict=tested(models=(NAMED,)),
        )

    def _url(self):
        return f'/api/devtools/projects/{self.project.id}/endpoint/'

    def _put(self, model):
        with mock.patch('socket.getaddrinfo', side_effect=public_dns):
            return self.client.put(
                self._url(),
                data=json.dumps({'base_url': SERVER, 'token': KEY, 'model': model}),
                content_type='application/json',
            )

    def test_the_save_stands_on_the_run_that_tested_that_name(self):
        """The save adopts the Test server run for exactly this name; a run for another
        model is not the one being saved (R553)."""
        self.assertEqual(self._put('other').status_code, 409)
        self.assertEqual(self._put(NAMED).status_code, 200)

    def test_the_named_model_is_what_lands_in_the_blob_and_comes_back_out(self):
        self.assertEqual(self._put(NAMED).status_code, 200)
        cred = ProjectCredential.objects.get(project=self.project)
        self.assertEqual(cred.endpoint['models'], [NAMED])
        self.assertEqual(self.client.get(self._url()).json()['models'], [NAMED])
