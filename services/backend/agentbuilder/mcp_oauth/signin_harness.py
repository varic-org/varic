"""What the sign-in endpoint tests share: a signed-in member, the fake Sentry sign-in server
wired in place of the network, and hosted settings. Beside the source, not in `tests/`, per
the rulebook; `_harness` keeps Django discovery from collecting it."""

from unittest import mock

from django.contrib.auth import get_user_model
from django.test import Client, override_settings

from devtools.factories import public_dns
from integrations.mcp._fakes import AS_META, TOKEN, sentry_as

from ..fixtures import project_for
from . import net

BASE = '/api/agent/workflow'
APP = 'https://app.varic.test'
REGISTER = AS_META['registration_endpoint']
TOKEN_URL = AS_META['token_endpoint']
CALLBACK = f'{APP}/api/agent/workflow/connections/oauth/callback/'


def fake_server(**extra):
    return sentry_as(**{REGISTER: (201, {'client_id': 'cid'}), TOKEN_URL: (200, TOKEN), **extra})


class SignInCase:
    """Mixed into a `TestCase`. `self.fake` answers every sign-in call."""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='asha', password='pw', first_name='Asha')
        self.project = project_for(self.user, name='p')
        self.workspace = self.project.workspace
        self.client = Client()
        self.client.force_login(self.user)
        self.fake = fake_server()
        hosted = override_settings(PUBLIC_APP_URL=APP, BOX_RPC_TRANSPORT='redis')
        hosted.enable()
        self.addCleanup(hosted.disable)
        for patcher in (
            mock.patch.object(net, 'guarded', lambda *a, **k: self.fake.client()),
            public_dns(),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def start(self, **body):
        body.setdefault('project_id', self.project.id)
        return self.client.post(f'{BASE}/connections/oauth/start/', body,
                                content_type='application/json')  # fmt: skip

    def status(self, conn_id):
        return self.client.get(f'{BASE}/connections/{conn_id}/oauth/status/').json()
