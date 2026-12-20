"""The setup checklist on both planes, for all five AIs a project can choose, plus a project
that chose none (ANY_MODEL_PLAN slice 10).

What a person reads must be about the AI they chose: a ChatGPT project is asked for OpenAI,
a My model project for a tested server, a project with nothing chosen to choose an AI — and
none of them is ever asked for Claude.

The answers are also written down, once, in `apps/frontend/test/fixtures/
vendor_matrix_readiness.json`: the frontend matrix (`apps/frontend/test/vendor_matrix.test.mjs`)
feeds exactly these steps to the checklist and health-strip logic, so the server's sentences
and the client's decisions are tested as one contract. A change to a sentence here fails
`test_the_frontend_fixture_is_what_the_server_says`; rewrite the fixture with
`VARIC_WRITE_VENDOR_FIXTURE=1` and the frontend suite then says whether the UI still agrees.

Run:
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_vendor_matrix_readiness
"""

import json
import os
from pathlib import Path

from django.test import override_settings, tag

from .. import api, local_box, readiness
from .. import vendor_matrix_harness as vm
from ..api.core_harness import NO_MODEL
from ..models import Project, ProjectRulebook
from . import test_runs_here as base

FIXTURE = (
    Path(__file__).resolve().parents[4] / 'apps/frontend/test/fixtures/vendor_matrix_readiness.json'
)
#: A vendor's own word must never be one of these unless the project runs on Claude.
CLAUDE_WORDS = ('Claude', 'Anthropic')


def _keep(step, *fields):
    return {f: step[f] for f in fields}


@tag('desktop')
@override_settings(SETUP_CAGE_ENABLED=True)
class _Checklist(base._Here):
    def setUp(self):
        super().setUp()
        vm.resolve_dns(self)

    def cloud(self, vendor, paid=True):
        """A team server's project: the same rows judged off this computer."""
        project = vm.make(self.user, vendor, paid=paid)
        ProjectRulebook.objects.create(project=project, scan_state='pending')
        with self.settings(BOX_RPC_TRANSPORT='redis'):
            steps = {
                'credentials': readiness._credentials(project),
                'rulebook': readiness._rulebook(project, None),
            }
        return project, steps

    def local(self, vendor, paid=True):
        project = vm.make(self.user, vendor, paid=paid, github=False)
        local_box.attach(project, str(self.repo))
        ProjectRulebook.objects.create(project=project, scan_state='pending')
        project = Project.objects.get(pk=project.pk)
        _, steps = self.steps(project)
        return project, steps

    def answers(self) -> dict:
        """Every plane × vendor × paid/unpaid, and nothing chosen, as the client receives it."""
        out = {}
        for plane, read in (('cloud', self.cloud), ('local', self.local)):
            rows = {}
            for v in (*vm.VENDORS, None):
                for paid in (True, False) if v else (False,):
                    project, steps = read(v, paid)
                    with self.settings(BOX_RPC_TRANSPORT='redis' if plane == 'cloud' else 'inproc'):
                        status = api._credential_status_out(project)
                    rows[f'{v.key if v else "none"}:{"paid" if paid else "unpaid"}'] = {
                        'steps': [
                            _keep(
                                steps['credentials'],
                                'key',
                                'state',
                                'title',
                                'detail',
                                'reason',
                                'action',
                            ),
                            *(
                                _keep(s, 'key', 'state', 'title', 'reason', 'action')
                                for k, s in steps.items()
                                if k in ('rulebook', 'setup')
                            ),
                        ],  # fmt: skip
                        'harness_providers': sorted(status.harness_providers),
                        'provider_keys_set': sorted(status.provider_keys_set),
                        'endpoint_ready': bool(status.endpoint_ready),
                    }
            out[plane] = rows
        return out


class TheChecklistNamesTheChosenAI(_Checklist):
    def test_a_paid_project_is_done_and_names_its_own_vendor_on_both_planes(self):
        for plane in ('cloud', 'local'):
            for v in vm.VENDORS:
                with self.subTest(plane=plane, vendor=v.key):
                    _, steps = getattr(self, plane)(v)
                    cred = steps['credentials']
                    self.assertEqual(cred['state'], 'done', cred)
                    if v.provider != 'anthropic':
                        for word in CLAUDE_WORDS:
                            self.assertNotIn(word, json.dumps(steps))

    def test_an_unpaid_project_asks_for_its_own_vendor_never_for_claude(self):
        asks = {
            'openai': 'OpenAI',
            'google': 'Google Gemini',
            'endpoint-chat': 'server',
            'endpoint-messages': 'server',
        }
        for plane in ('cloud', 'local'):
            for v in vm.VENDORS:
                with self.subTest(plane=plane, vendor=v.key):
                    _, steps = getattr(self, plane)(v, paid=False)
                    cred = steps['credentials']
                    self.assertEqual(cred['state'], 'todo', cred)
                    if v.provider == 'anthropic':
                        continue
                    said = f'{cred["title"]} {cred["detail"]} {cred["reason"]}'
                    self.assertIn(asks[v.key], said)
                    for word in CLAUDE_WORDS:
                        self.assertNotIn(word, json.dumps(steps))

    def test_an_untested_server_model_is_sent_to_test_server_not_to_a_key(self):
        for plane in ('cloud', 'local'):
            for v in (vm.BY_KEY['endpoint-chat'], vm.BY_KEY['endpoint-messages']):
                with self.subTest(plane=plane, vendor=v.key):
                    _, steps = getattr(self, plane)(v, paid=False)
                    said = json.dumps(steps['credentials'], ensure_ascii=False)
                    self.assertRegex(said, r'(?i)\btest')
                    self.assertIn('your server', said.lower())
                    self.assertIn('Settings → AI → My model', said)
                    self.assertNotIn('AI providers', said)

    def test_nothing_chosen_asks_for_an_ai_and_blocks_the_rulebook_and_setup(self):
        for plane in ('cloud', 'local'):
            with self.subTest(plane=plane):
                _, steps = getattr(self, plane)(None, paid=False)
                self.assertEqual(steps['credentials']['state'], 'todo')
                said = ' '.join(steps['credentials'].get(k) or '' for k in ('detail', 'reason'))
                self.assertIn(NO_MODEL, said)
                self.assertEqual(
                    (steps['rulebook']['state'], steps['rulebook']['detail']), ('blocked', NO_MODEL)
                )
                if 'setup' in steps:
                    self.assertEqual(steps['setup']['state'], 'blocked')
                    self.assertEqual(steps['setup']['reason'], NO_MODEL)
                for word in CLAUDE_WORDS:
                    self.assertNotIn(word, json.dumps(steps))

    def test_the_health_strip_is_told_the_chosen_vendor_only(self):
        for v in vm.VENDORS:
            with self.subTest(vendor=v.key):
                project, _ = self.cloud(v)
                status = api._credential_status_out(project)
                self.assertEqual(status.harness_providers, [v.provider])
                self.assertIs(bool(status.endpoint_ready), v.on_server)


class TheFrontendSeesTheSameAnswers(_Checklist):
    def test_the_frontend_fixture_is_what_the_server_says(self):
        got = self.answers()
        if os.environ.get('VARIC_WRITE_VENDOR_FIXTURE'):
            FIXTURE.parent.mkdir(parents=True, exist_ok=True)
            FIXTURE.write_text(json.dumps(got, indent=2, ensure_ascii=False) + '\n')
        self.assertTrue(
            FIXTURE.exists(), f'{FIXTURE} is missing: run with VARIC_WRITE_VENDOR_FIXTURE=1'
        )
        self.assertEqual(json.loads(FIXTURE.read_text()), got)
