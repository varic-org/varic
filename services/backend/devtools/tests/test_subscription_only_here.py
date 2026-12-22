"""A Claude subscription is only for a personal project that runs on this computer.

A team workspace never spends a Claude subscription: a create, a switch and a token save that
say otherwise are a 409 with one sentence, the capability fields and the create dialog's
options say so up front, and a row that already says `subscription` with a token stored
spends nothing -- it is a project with no credential. That holds whether or not the server
stores subscription tokens.

In a personal workspace (the desktop's backend) a project that runs here
(`local_box.runs_here`) may use either; one with no folder here may not.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_subscription_only_here
"""

import os
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from agentbuilder import model_access
from credentials_core import ANTHROPIC, ANTHROPIC_SUBSCRIPTION

from .. import api, subscription_llm
from ..credresolve import preferred_rows, write_secret
from ..factories import (
    _PRIMARY_KEY,
    _anthropic_ok,
    _gh_ok,
    attach_box,
    give_github,
    mkproject,
    repos_listed,
)
from ..models import Project, RunnerToken
from .test_box_inproc import _git

TOKEN = 'sk-ant-oat-FAKE-not-a-real-token'
MODEL = 'claude-sonnet-5-5'
OPTIONS = '/api/devtools/model-access/options/'
SENTENCE = (
    'A team project uses an Anthropic API key. A Claude subscription can only be used by '
    'a project that runs on your computer.'
)
NO = {'subscription_available': False, 'subscription_unavailable_reason': SENTENCE}
YES = {'subscription_available': True, 'subscription_unavailable_reason': ''}


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class _Base(TestCase):
    def setUp(self):
        for name, verdict in (
            ('devtools.code_hosts.github.repo_access', _gh_ok()),
            ('_validate_anthropic_key', _anthropic_ok()),
        ):
            patcher = patch(name if '.' in name else f'devtools.api.{name}', return_value=verdict)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.user = User.objects.create_user('only', 'only@example.com', 'pw')
        self.client.force_login(self.user)

    def project(self, access='api_key', here=False):
        project = mkproject(
            owner=self.user, name=f'p-{access}', github_repo='octo/hello', model_access=access
        )
        if here:
            attach_box(project, this_computer=True)
        return project

    def json(self, method, path, body=None):
        return getattr(self.client, method)(path, data=body, content_type='application/json')

    def create(self, **body):
        return self.json('post', '/api/devtools/projects/', {'name': 'p', **body})

    def switch(self, project):
        return self.json(
            'patch', f'/api/devtools/projects/{project.id}/', {'model_access': 'subscription'}
        )

    def put_token(self, project):
        return self.json(
            'put',
            f'/api/devtools/projects/{project.id}/credentials/',
            {'claude_oauth_token': TOKEN},
        )

    def status(self, project):
        body = self.client.get(f'/api/devtools/projects/{project.id}/credentials/').json()
        return {k: body[k] for k in NO}

    def c4(self, project):
        token, _ = RunnerToken.objects.get_or_create(project=project)
        return self.client.get(
            '/api/devtools/runner/credentials/', HTTP_AUTHORIZATION=f'Bearer {token.token}'
        )

    def refused(self, resp):
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertEqual(resp.json()['detail'], SENTENCE)


class _TeamNeverSpendsASubscription:
    def test_it_cannot_be_created_on_the_subscription(self):
        self.refused(self.create(github_repo='octo/hello', model_access='subscription'))
        self.assertEqual(Project.objects.count(), 0)

    def test_a_create_naming_nothing_is_on_a_key(self):
        resp = self.create(github_repo='octo/hello', harness_id='claude')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['model_access'], 'api_key')

    def test_it_cannot_switch_to_it(self):
        team = self.project()
        self.refused(self.switch(team))
        self.assertEqual(Project.objects.get(pk=team.pk).model_access, 'api_key')

    def test_it_is_told_so_before_anyone_presses(self):
        self.assertEqual(self.status(self.project()), NO)
        self.assertEqual(self.client.get(OPTIONS).json(), NO)

    def test_an_old_row_on_the_subscription_spends_nothing(self):
        project = self.project('subscription')
        write_secret(project, ANTHROPIC, TOKEN, kind=ANTHROPIC_SUBSCRIPTION)
        give_github(project, 'ghp_x')
        self.assertFalse(api._spends_subscription(project))
        self.assertEqual(model_access.ModelCall(project).kind, model_access.NONE)
        self.assertFalse(subscription_llm.available(project, MODEL))
        resp = self.c4(project)
        body = resp.json()
        self.assertEqual((body['auth_mode'], body['oauth_token']), ('api_key', None))
        self.assertNotIn(TOKEN, resp.content.decode())
        switched = self.json(
            'patch', f'/api/devtools/projects/{project.id}/', {'model_access': 'api_key'}
        )
        self.assertEqual(switched.status_code, 200, switched.content)


@override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=True, BOX_RPC_TRANSPORT='redis')
class ATeamServerThatStoresTokens(_TeamNeverSpendsASubscription, _Base):
    def setUp(self):
        super().setUp()
        repos_listed(self)

    def test_it_cannot_store_a_token(self):
        team = self.project()
        self.refused(self.put_token(team))
        self.assertEqual(preferred_rows(team, ANTHROPIC), [])


@override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=False, BOX_RPC_TRANSPORT='redis')
class ATeamServerThatStoresNone(_TeamNeverSpendsASubscription, _Base):
    def setUp(self):
        super().setUp()
        repos_listed(self)

    def test_it_cannot_store_a_token(self):
        stored = self.put_token(self.project())
        self.assertEqual(stored.status_code, 409)
        self.assertIn('does not store Claude subscription tokens', stored.json()['detail'])


@tag('desktop')
@override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=True, BOX_RPC_TRANSPORT='inproc')
class OnTheDesktopAProjectWithNoFolderHereIsOnAKey(_Base):
    def test_it_cannot_switch_store_or_spend_it(self):
        nowhere = self.project()
        self.refused(self.switch(nowhere))
        self.refused(self.put_token(nowhere))
        self.assertEqual(self.status(nowhere), NO)
        old = self.project('subscription')
        write_secret(old, ANTHROPIC, TOKEN, kind=ANTHROPIC_SUBSCRIPTION)
        self.assertFalse(api._spends_subscription(old))
        self.assertFalse(api._credentials_valid(old))


@tag('desktop')
@override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=True, BOX_RPC_TRANSPORT='inproc')
class OnTheDesktopAProjectThatRunsHereMayUseEither(_Base):
    def test_it_is_created_on_the_subscription_from_its_folder(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix='only-here-'))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        home = Path(tmp, 'home')
        home.mkdir()
        env = patch.dict(os.environ, {'HOME': str(home)})
        env.start()
        self.addCleanup(env.stop)
        repo = Path(tmp, 'repo')
        repo.mkdir()
        (repo / 'notes.txt').write_text('committed\n')
        _git(repo, 'init', '-q', '-b', 'main')
        _git(repo, 'add', '-A')
        _git(repo, 'commit', '-q', '-m', 'first')
        for named in ({}, {'model_access': 'subscription'}, {'model_access': 'api_key'}):
            body = {
                'repo_path': str(repo),
                'rulebook_enabled': False,
                'harness_id': 'claude',
            }
            resp = self.create(**body, **named)
            self.assertEqual(resp.status_code, 200, resp.content)
            self.assertEqual(resp.json()['model_access'], named.get('model_access', 'subscription'))

    def test_it_switches_stores_a_token_and_is_served_it(self):
        here = self.project(here=True)
        self.assertEqual(self.status(here), YES)
        self.assertEqual(self.client.get(OPTIONS).json(), YES)
        self.assertEqual(self.switch(here).status_code, 200)
        self.assertEqual(self.put_token(here).status_code, 200)
        here = Project.objects.get(pk=here.pk)
        self.assertTrue(api._spends_subscription(here))
        self.assertEqual(model_access.ModelCall(here).kind, model_access.SUBSCRIPTION)
        self.assertTrue(subscription_llm.available(here, MODEL))
        body = self.c4(here).json()
        self.assertEqual((body['auth_mode'], body['oauth_token']), ('subscription', TOKEN))
