"""A ChatGPT sign-in runs a project's setup on OpenAI models (ANY_MODEL_PLAN slice 9,
D6), the way a Claude subscription runs Claude's: on this computer it is the one credential its
OpenAI models spend, with no key beside it; a box is never handed it (R435) and says so.

Run:
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chatgpt_sign_in_runs
    infra/scripts/backend_tests.sh devtools.tests.test_chatgpt_sign_in_runs
"""

import json
import time

from django.test import override_settings, tag

from .. import agents_chatgpt, api, readiness, readiness_local, setup_models
from .. import vendor_matrix_harness as vm
from ..api import host_work as host_work_api
from ..models import Project
from .test_agents_chatgpt import auth_json
from .test_vendor_matrix_local import _OnThisComputer
from .test_vendor_matrix_setup import _Setup

OPENAI = vm.BY_KEY['openai']


def _sign_in(project) -> str:
    text = auth_json(time.time() + 9 * 86400, email='plan@example.com')
    agents_chatgpt.save(project, text)
    return text


# A sign-in is kept just me, on this computer (`PERSONAL_LOGINS_STORE`, the desktop's).
@override_settings(PERSONAL_LOGINS_STORE=True)
class OnThisComputer(_OnThisComputer):
    def test_a_signed_in_project_is_ready_with_no_openai_key(self):
        project = self.mine(OPENAI, paid=False)
        self.assertFalse(api._credentials_valid(project))
        _sign_in(project)
        self.assertTrue(api._credentials_valid(project))

    def test_setup_on_this_computer_spends_the_sign_in(self):
        project = self.mine(OPENAI)
        auth = _sign_in(project)
        out = host_work_api._here(project.box, project, secret=True)
        self.assertEqual(out['codex_auth'], auth)
        self.assertNotIn('provider_keys', out)
        self.assertEqual(setup_models.key_missing(project, 'openai'), '')

    def test_the_checklist_names_the_sign_in(self):
        project = self.mine(OPENAI, paid=False)
        todo = readiness_local._credentials(project)
        self.assertEqual(todo['state'], 'todo')
        self.assertIn('Sign in with ChatGPT', json.dumps(todo))
        _sign_in(project)
        done = readiness_local._credentials(project)
        self.assertEqual(done['state'], 'done')
        self.assertIn('ChatGPT sign-in', json.dumps(done))


@tag('desktop')
@override_settings(PERSONAL_LOGINS_STORE=True)  # one held anyway is still never handed over
class OnABox(_Setup):
    def test_a_box_is_never_handed_the_sign_in_and_says_so(self):
        project = vm.make(self.user, OPENAI, paid=False)
        auth = _sign_in(project)
        self.assertFalse(agents_chatgpt.spends(project))
        self.assertFalse(api._credentials_valid(Project.objects.get(pk=project.pk)))
        self.assertEqual(self.missing(project, here=False), setup_models.CHATGPT_HERE_ONLY)
        for proxy in (True, False):
            out, _ = self.box_creds(project, proxy=proxy)
            self.assertNotIn(auth, str(out))
        step = readiness._credentials(Project.objects.get(pk=project.pk))
        self.assertIn('a ChatGPT sign-in runs only projects on your computer', step['detail'])

    def test_a_box_project_with_a_key_runs_on_the_key(self):
        project = vm.make(self.user, OPENAI)
        _sign_in(project)
        self.assertTrue(api._credentials_valid(Project.objects.get(pk=project.pk)))
        self.assertEqual(self.missing(project, here=False), '')
