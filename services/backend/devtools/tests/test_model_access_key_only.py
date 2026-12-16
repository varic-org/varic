"""A project whose only Claude connection is an API key runs on it.

Connect Claude offers a key or a plan. The switch between them (AI providers → "Which Claude
connection runs use") is shown only while both are held, so a project left on
`subscription` with no plan and an accepted key refused every chat turn with "Connect your
Claude subscription", and nothing on screen could change that.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_model_access_key_only
"""

from ..factories import give_anthropic
from .test_model_access import KEY, TOKEN, _Base


class TheKeyIsUsedWhenItIsTheOnlyClaudeConnection(_Base):
    def test_signing_out_of_the_plan_then_pasting_a_key_switches_to_the_key(self):
        project = self.project()
        self.put_credentials(project, claude_oauth_token=TOKEN)
        self.put_credentials(project, clear=['subscription'])
        self.assertEqual(self.status(project)['model_access'], 'subscription')  # nothing held
        resp = self.put_credentials(project, anthropic_key=KEY)
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['model_access'], 'api_key')

    def test_signing_out_of_the_plan_with_a_key_held_switches_to_the_key(self):
        project = self.project()
        give_anthropic(project, KEY)
        self.put_credentials(project, claude_oauth_token=TOKEN)
        resp = self.put_credentials(project, clear=['subscription'])
        self.assertEqual(resp.json()['model_access'], 'api_key')

    def test_a_key_beside_a_held_plan_leaves_the_choice_alone(self):
        project = self.project()
        self.put_credentials(project, claude_oauth_token=TOKEN)
        resp = self.put_credentials(project, anthropic_key=KEY)
        self.assertEqual(resp.json()['model_access'], 'subscription')
