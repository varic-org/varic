"""No AI chosen, said where it is asked (R577), and built-ins said as they run here (R579).

- `GET /harnesses/` tells the chat picker the project chose no AI (`ai_chosen`), so its
  Project default refuses in NO_AI while a model picked by name still runs.
- The rulebook rescan and its status say NO_AI, never "connect", when no AI is chosen.
- A built-in is listed as it runs on this project: Quick Fix on a My model project names the
  server model, not Sonnet; the single-vendor AIs come first, by name.

Run:
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_no_ai_surfaces
"""

from .. import api, readiness_local
from ..api.core_harness import NO_MODEL
from ..api.core_rulebook import _rulebook_scan_status_label
from ..models import DevToolsHarness, Project, ProjectRulebook
from .test_any_model_truth import MODEL, OWN, _Project


class NoAIChosen(_Project):
    def setUp(self):
        super().setUp()
        self.project = self.here(name='Bare', access=Project.ModelAccess.API_KEY, harness=None)

    def listing(self, project):
        res = self.client.get(f'/api/devtools/harnesses/?project_id={project.id}')
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def test_the_chat_picker_is_told_no_ai_is_chosen(self):
        body = self.listing(self.project)
        self.assertIs(body['ai_chosen'], False)
        self.assertEqual(body['chat_default_model'], '')
        self.project.harness_id = 'codex'
        self.project.save()
        self.assertIs(self.listing(self.project)['ai_chosen'], True)

    def test_the_rulebook_rescan_and_its_status_say_no_ai_chosen(self):
        rb = ProjectRulebook.objects.create(project=self.project, scan_state='failed')
        res = self.client.post(f'/api/devtools/projects/{self.project.id}/rulebook/rescan/')
        self.assertEqual((res.status_code, res.json()['detail']), (409, NO_MODEL))
        rb.scan_state = 'pending'
        rb.save()
        self.assertEqual(_rulebook_scan_status_label(rb), NO_MODEL)

    def test_an_ai_chosen_but_unpaid_is_still_asked_to_connect(self):
        self.project.harness_id = 'codex'
        self.project.save()
        ProjectRulebook.objects.create(project=self.project, scan_state='failed')
        res = self.client.post(f'/api/devtools/projects/{self.project.id}/rulebook/rescan/')
        self.assertEqual(res.status_code, 409, res.content)
        self.assertIn('Connect the model this project uses', res.json()['detail'])


class BuiltinsAsTheyRunHere(_Project):
    def setUp(self):
        super().setUp()
        self.project = self.here(name='Own', access=Project.ModelAccess.API_KEY)
        self.serve(self.project)
        self.project.harness = self.my_model()
        self.project.save()

    def test_quick_fix_names_the_server_model_not_sonnet(self):
        res = self.client.get(f'/api/devtools/harnesses/?project_id={self.project.id}')
        quick = next(h for h in res.json()['harnesses'] if h['id'] == 'quick_fix')
        self.assertEqual((quick['worker_model'], quick['review_model']), (OWN, OWN))
        self.assertNotIn('Sonnet', quick['description'])
        self.assertIn(MODEL, quick['description'])
        cfg = api._harness_config(
            self.project, override=DevToolsHarness.objects.get(pk='quick_fix')
        )
        self.assertEqual(cfg['worker_model'], quick['worker_model'])

    def test_quick_fix_stays_on_an_untested_server_and_asks_for_test_server(self):
        self.serve(self.project, verdict='failed')
        self.project.harness = DevToolsHarness.objects.get(pk='quick_fix')
        self.project.save()
        self.project = Project.objects.get(pk=self.project.pk)
        self.assertEqual(api._harness_providers(self.project), {'endpoint'})
        cfg = api._harness_config(self.project)
        self.assertEqual((cfg['worker_model'], cfg['review_model']), (OWN, OWN))
        self.assertEqual(set(cfg['agent_models'].values()), {OWN})
        self.assertFalse(api._credentials_valid(self.project))
        self.assertEqual(readiness_local._credentials(self.project)['title'], 'Test your server')
        res = self.client.get(f'/api/devtools/harnesses/?project_id={self.project.id}')
        quick = next(h for h in res.json()['harnesses'] if h['id'] == 'quick_fix')
        self.assertNotIn('Sonnet', quick['description'])

    def test_no_vendor_is_listed_first_by_choice(self):
        res = self.client.get(f'/api/devtools/harnesses/?project_id={self.project.id}')
        listed = [
            h['name'] for h in res.json()['harnesses'] if h['listed'] and h['id'] != 'quick_fix'
        ]
        singles = [n for n in listed if '+' not in n and not n.startswith('My model')]
        self.assertEqual(singles, sorted(singles, key=str.lower))
        self.assertEqual(singles[0], 'ChatGPT')
        self.assertEqual(listed[: len(singles)], singles, 'single-vendor AIs before the crews')
