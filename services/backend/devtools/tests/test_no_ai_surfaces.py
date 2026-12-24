"""No AI chosen, said where it is asked (R577), and a server model said as it runs here.

- `GET /models/` tells the chat picker the project chose no AI (`ai_chosen`), so a send that
  names no model refuses in NO_AI while a model picked by name still runs.
- The rulebook rescan and its status say NO_AI, never "connect", when no AI is chosen.
- A server model on a server not through Test server stays on that server and asks for the test.

Run:
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_no_ai_surfaces
"""

from .. import ai_model, api, readiness_local
from ..ai_model import NO_MODEL
from ..api.core_rulebook import _rulebook_scan_status_label
from ..factories import vendor_model
from ..models import Project, ProjectRulebook
from .test_any_model_truth import OWN, _Project


class NoAIChosen(_Project):
    def setUp(self):
        super().setUp()
        self.project = self.here(name='Bare', access=Project.ModelAccess.API_KEY, model='')

    def listing(self, project):
        res = self.client.get(f'/api/devtools/models/?project_id={project.id}')
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def test_the_chat_picker_is_told_no_ai_is_chosen(self):
        body = self.listing(self.project)
        self.assertIs(body['ai_chosen'], False)
        self.assertEqual(body['chat_default_model'], '')
        self.project.model = vendor_model('openai')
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
        self.project.model = vendor_model('openai')
        self.project.save()
        ProjectRulebook.objects.create(project=self.project, scan_state='failed')
        res = self.client.post(f'/api/devtools/projects/{self.project.id}/rulebook/rescan/')
        self.assertEqual(res.status_code, 409, res.content)
        self.assertIn('Connect the model this project uses', res.json()['detail'])


class AServerModelAsItRunsHere(_Project):
    def setUp(self):
        super().setUp()
        self.project = self.here(name='Own', access=Project.ModelAccess.API_KEY, model=OWN)

    def test_an_untested_server_keeps_its_model_and_asks_for_test_server(self):
        self.serve(self.project, verdict='failed')
        self.project = Project.objects.get(pk=self.project.pk)
        self.assertEqual(ai_model.providers(self.project), {'endpoint'})
        self.assertEqual(ai_model.of(self.project), OWN)
        self.assertFalse(api._credentials_valid(self.project))
        self.assertEqual(readiness_local._credentials(self.project)['title'], 'Test your server')
