"""Run:
infra/scripts/backend_tests.sh devtools.tests.test_agents_chatgpt
infra/scripts/backend_tests_sqlite.sh devtools.tests.test_agents_chatgpt"""

import base64
import json
import os
import stat
import tempfile
import time
from pathlib import Path
from unittest import mock, skipIf

from django.contrib.auth.models import User
from django.test import TestCase, TransactionTestCase, override_settings, tag

from .. import agents_chatgpt, agents_login, execution
from ..factories import attach_box, mkproject


def _jwt(claims):
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip('=')
    return f'h.{body}.s'


def auth_json(exp, email='me@example.com', refresh='r1'):
    return json.dumps({'OPENAI_API_KEY': None, 'tokens': {
        'id_token': _jwt({'email': email}), 'access_token': _jwt({'exp': exp}),
        'refresh_token': refresh, 'account_id': 'acct'}})  # fmt: skip


FAKE_CODEX = """#!/bin/sh
echo 'Follow these steps to sign in with ChatGPT using device code authorization:'
echo '   \033[94mhttps://auth.openai.com/codex/device\033[0m'
echo '   \033[94mABCD-12345\033[0m'
sleep 0.3
cat > "$CODEX_HOME/auth.json" <<'J'
%s
J
"""


@tag('desktop')
@override_settings(PERSONAL_LOGINS_STORE=True)
@skipIf(os.name == 'nt', 'the fake codex is a shell script')
# Transaction: the CLI's thread writes the sign-in on its own connection.
class ChatGptTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(self.user)
        self.project = mkproject(owner=self.user, name='P', execution_mode='cloud')
        attach_box(self.project, this_computer=True)  # a sign-in runs agents here only
        folder = tempfile.mkdtemp()
        fake = Path(folder, 'codex')
        fake.write_text(FAKE_CODEX % auth_json(time.time() + 9 * 86400))
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        env = mock.patch.dict(os.environ, {'VARIC_CODEX_BIN': str(fake)})
        env.start()
        self.addCleanup(env.stop)

    def url(self, path=''):
        return f'/api/agents/chatgpt/{path}?project_id={self.project.id}'

    def test_a_device_code_sign_in_lands_on_the_project(self):
        r = self.client.post(self.url('login/'))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            (r.json()['url'], r.json()['code']),
            ('https://auth.openai.com/codex/device', 'ABCD-12345'),
        )
        for _ in range(50):
            state = self.client.get(self.url(f'login/{r.json()["login_id"]}/')).json()
            if state['state'] != 'pending':
                break
            time.sleep(0.1)
        self.assertEqual(state, {'state': 'done', 'account': 'me@example.com'})
        self.project.refresh_from_db()
        login = agents_login.for_box(execution.of_project(self.project), 'openai')
        self.assertEqual(json.loads(login['codex_auth'])['tokens']['refresh_token'], 'r1')
        status = self.client.get(f'/api/devtools/projects/{self.project.id}/credentials/').json()
        self.assertEqual(status['chatgpt_account'], 'me@example.com')
        self.assertEqual(self.client.delete(self.url()).status_code, 200)
        self.project.refresh_from_db()
        self.assertIsNone(agents_login.for_box(execution.of_project(self.project), 'openai'))

    def test_a_sign_in_close_to_expiry_is_renewed_before_a_turn(self):
        agents_chatgpt.save(self.project, auth_json(time.time() + 3600))
        new = {'access_token': _jwt({'exp': time.time() + 9 * 86400}), 'refresh_token': 'r2'}
        with mock.patch('httpx.post') as post:
            post.return_value.json.return_value = new
            text = agents_chatgpt.fresh(self.project)
        self.assertEqual(post.call_args.kwargs['json']['refresh_token'], 'r1')
        self.assertEqual(json.loads(text)['tokens']['refresh_token'], 'r2')
        self.assertEqual(agents_chatgpt.stored(self.project), text)
        with mock.patch('httpx.post') as post:
            agents_chatgpt.fresh(self.project)
        post.assert_not_called()

    def test_a_sign_in_codex_would_renew_mid_run_is_renewed_before_it_is_handed_out(self):
        from datetime import UTC, datetime, timedelta

        old = json.loads(auth_json(time.time() + 9 * 86400))
        old['last_refresh'] = (datetime.now(UTC) - timedelta(days=8)).isoformat()
        agents_chatgpt.save(self.project, json.dumps(old))
        with mock.patch('httpx.post') as post:
            post.return_value.json.return_value = {'refresh_token': 'r2'}
            text = agents_chatgpt.fresh(self.project)
        post.assert_called_once()
        self.assertEqual(json.loads(text)['tokens']['refresh_token'], 'r2')

    def test_another_project_cannot_read_a_sign_in_in_progress(self):
        other = mkproject(owner=self.user, name='Q', execution_mode='cloud')
        login_id = self.client.post(self.url('login/')).json()['login_id']
        r = self.client.get(f'/api/agents/chatgpt/login/{login_id}/?project_id={other.id}')
        self.assertEqual(r.json(), {'state': 'expired'})


@tag('desktop')
@override_settings(PERSONAL_LOGINS_STORE=True)
class ModelListTests(TestCase):
    def test_signing_in_lists_the_plans_models_at_once(self):
        user = User.objects.create_user('m', 'm@example.com', 'pw')
        project = mkproject(owner=user, name='P', execution_mode='cloud')
        attach_box(project, this_computer=True)
        keyed = [{'id': 'gpt-5.4-nano', 'name': 'nano'}]
        plan = [{'id': 'gpt-5.6-luna', 'name': 'luna'}]
        with mock.patch.object(agents_login, 'for_box', return_value={'provider': 'openai', 'key': 'sk-x'}), \
                mock.patch('agents_core.models.fetch', return_value=keyed):  # fmt: skip
            self.assertEqual(
                agents_login.list_models(execution.of_project(project), 'openai')['models'], keyed
            )
        agents_chatgpt.save(project, auth_json(time.time() + 9 * 86400))
        with mock.patch('agents_core.models.fetch', return_value=plan):
            self.assertEqual(
                agents_login.list_models(execution.of_project(project), 'openai')['models'], plan
            )
