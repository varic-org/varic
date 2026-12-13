"""Only Varic's own repo-image card sets the project's choice, and only on a plain yes or no.

An agent command card can carry the same key (`env repo-image:7` grants as `repo-image:7`), and
"n" is no to the box: neither may be kept as the project's yes (QA, PR #1186).

Run: SQLITE_LANE_ALL=1 bash infra/scripts/backend_tests_sqlite.sh devtools.tests.test_setup_repo_image_keys
"""

from ..models import ProjectSetupRecipe
from .test_setup_box_talk import BoxTalkCase


class TestRepoImageKeyCollisions(BoxTalkCase):
    def _run_card(self, key, name, value, origin=''):
        self.press()
        unit = self.claim()
        self.beat(
            unit['work_id'],
            {
                'event': 'needs_you',
                'ask': {
                    'id': 'ask-x',
                    'kind': 'permission',
                    'question': f'Let setup run `{name}`?',
                    'options': ['yes', 'no'],
                    'name': name,
                    'key': key,
                    **({'origin': origin} if origin else {}),
                },
            },
        )
        self.press({'answer': {'id': 'ask-x', 'value': value}})
        row = ProjectSetupRecipe.objects.get(project=self.project)
        return (row.run_detail or {}).get('repo_image')

    def test_an_agent_command_card_must_not_set_the_project_choice(self):
        # grant_key(['env', 'repo-image:7']) == 'repo-image:7' (an agent-run command)
        self.assertIsNone(
            self._run_card(f'repo-image:{self.project.pk}', f'repo-image:{self.project.pk}', 'yes')
        )

    def test_varics_card_with_a_plain_no_is_kept(self):
        self.assertEqual(
            self._run_card(f'repo-image:{self.project.pk}', 'docker build .', 'no', origin='varic'),
            'no',
        )

    def test_varics_card_for_another_project_is_not_kept(self):
        self.assertIsNone(
            self._run_card('repo-image:999999', 'docker build .', 'yes', origin='varic')
        )

    def test_a_value_the_box_reads_as_no_is_not_kept_as_yes(self):
        # setup_engine.declines._yes('n') is False: the box sets up without the image
        self.assertNotEqual(
            self._run_card(f'repo-image:{self.project.pk}', 'docker build .', 'n', origin='varic'),
            'yes',
        )
